# Planilla Mensual: consolidado del mes por empleado para la declaración del ISSS.
# Port de la "Planilla Mensual" del Odoo 14 de Biggest (modelos x_planilla_mensual y
# x_planilla_mensual_empleado, acciones de servidor "Procesar Planilla" y "Agregar Observacion"
# y reporte de texto "archivo isss"); ver ~/Escritorio/Biggest/informe_planilla_mensual.md.
#
# Igual que en el Odoo 14: suma las nóminas de los lotes del mes también en borrador. Cambios: las comisiones entran en el pago adicional (allá no, y lo declarado no
# cuadraba con el ISSS/AFP cobrado sobre ellas); los días de incapacidad que paga la empresa se suman
# a los días y la observación 06 se pone sola si hubo incapacidad en el mes; un solo botón hace
# las dos acciones (las observaciones ya no se pierden al reprocesar), el tope de salario usa el
# contrato de las nóminas (no el actual del empleado), no se cuentan de más las líneas repetidas,
# no entran las nóminas canceladas y el archivo del ISSS es de ancho fijo. Observación 2 = 04
# (pensionado: solo cotiza al sistema previsional) para quien no cotiza ISSS pero sí AFP.
import calendar
from collections import defaultdict

from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_is_zero

# Columnas de la planilla -> códigos de regla de sv_rrhh (equivalentes a las categorías del Odoo 14)
PLANILLA_CODES = {
    'salario': ['BASIC'],                                            # Sueldo
    'pago_adicional': ['SV_OT_DAY', 'SV_NIGHT_SHIFT', 'SV_HOLIDAY_DAY',   # horas, horasn, horasas
                       'SV_COMMISSION'],  # comi: cotiza ISSS/AFP, así que se declara
    'viaticos': ['SV_HOUSING'],                                      # viaticos
    'renta_viatico': ['SV_HOUSING_TAX'],                             # BR (BonoRenta)
    'monto_vacacion': ['SV_VACATION', 'SV_AGUINALDO_BONUS'],         # OI (Otros Ingresos)
    'renta': ['SV_ISR', 'SV_ISR_RECALC', 'SV_ISR_FEES', 'SV_AGUINALDO_ISR'],  # isr
    'isss': ['SV_ISSS'],                                             # isssl
    'isss_patronal': ['SV_ISSS_ER'],                                 # isssp
    'afp': ['SV_PENSION'],                                           # afpl
    'afp_patronal': ['SV_PENSION_ER'],                               # afpp
}
OBSERVACIONES_ISSS = [('05', "05 - Licencia"), ('06', "06 - Incapacidad")]


class SvPlanillaMensual(models.Model):
    _name = 'sv.planilla.mensual'
    _description = 'Planilla Mensual'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'fecha desc, id desc'

    @api.model
    def _default_fecha(self):
        today = fields.Date.context_today(self)
        return today.replace(day=calendar.monthrange(today.year, today.month)[1])

    name = fields.Char(string="Nombre", required=True, tracking=True)
    fecha = fields.Date(
        string="Fecha", required=True, default=_default_fecha, tracking=True,
        help="Último día del mes. Da el período del archivo del ISSS; si es día 31, quien tiene 30 días "
             "trabajados pasa a 31.")
    company_id = fields.Many2one('res.company', string="Compañía", required=True,
                                 default=lambda self: self.env.company)
    horas = fields.Integer(string="Horas trabajadas", default=8,
                           help="Horas de la jornada que se reportan al ISSS para cada empleado.")
    payslip_run_ids = fields.Many2many(
        'hr.payslip.run', 'sv_planilla_mensual_payslip_run_rel', 'planilla_id', 'run_id', string="Lotes",
        domain="[('company_id', '=', company_id)]",
        help="Lotes de nómina del mes (quincenas, vacaciones, incapacidades…).")
    linea_ids = fields.One2many('sv.planilla.mensual.linea', 'planilla_id', string="Empleados")
    procesada = fields.Datetime(string="Procesada el", readonly=True, copy=False)

    def action_procesar(self):
        """"Procesar Planilla" y "Agregar Observacion" del Odoo 14 en un paso."""
        for planilla in self:
            slips = planilla.payslip_run_ids.slip_ids.filtered(
                lambda s: s.state != 'cancel' and s.struct_id != self.env.ref('sv_rrhh.structure_severance'))
            if not slips:
                raise UserError(self.env._("Los lotes de %(name)s no tienen nóminas.", name=planilla.name))
            planilla.linea_ids.unlink()
            by_employee = sorted(slips.grouped('employee_id').items(),
                                 key=lambda item: (item[0].name or '', item[0].id))
            planilla.linea_ids = [fields.Command.create(planilla._sv_valores_empleado(employee_slips))
                                  for _employee, employee_slips in by_employee]
            planilla.procesada = fields.Datetime.now()
        return True

    def _sv_valores_empleado(self, slips):
        """Una línea por empleado con lo sumado de todas sus nóminas del mes, ya ajustada."""
        self.ensure_one()
        slips = slips.sorted(lambda s: (s.date_to, s.id))
        last = slips[-1]
        employee = last.employee_id
        regular = self.env.ref('sv_rrhh.structure_regular')
        aguinaldo = self.env.ref('sv_rrhh.structure_aguinaldo')
        vacation = self.env.ref('sv_rrhh.structure_vacation')

        totals = defaultdict(float)
        for slip in slips:
            for line in slip.line_ids:
                code = line.code
                if code == 'BASIC' and slip.struct_id == aguinaldo:
                    code = 'SV_AGUINALDO_BONUS'  # en el Odoo 14 el aguinaldo era "Otros Ingresos"
                totals[code] += line.total
        values = {key: sum(totals[code] for code in codes) for key, codes in PLANILLA_CODES.items()}

        # Días: la planilla ordinaria (no honorarios) más los días de incapacidad que paga la empresa
        # (allá estos no se sumaban y el ISSS recibía menos días que el salario declarado)
        sick_leave = self.env.ref('sv_rrhh.structure_sick_leave')
        worked = sum(slip._sv_slip_days() for slip in slips
                     if slip.struct_id == regular and not slip.contract_id.sv_professional_services)
        worked += sum(slip._sv_slip_days() for slip in slips if slip.struct_id == sick_leave)
        worked = min(worked, last._rule_parameter('sv_days_per_month'))
        vacation_days = sum(slip._sv_slip_days() for slip in slips if slip.struct_id == vacation)
        # Observación: la que se puso a mano en la nómina; si no hay, 06 cuando hubo incapacidad en el mes
        comentario = next((slip.sv_isss_observation for slip in reversed(slips) if slip.sv_isss_observation),
                          False)
        if not comentario and self._sv_tuvo_incapacidad(employee, slips):
            comentario = '06'
        if last.contract_id.sv_professional_services:
            tipo = 'HON'
        elif employee.sv_afp_id.regime == 'ipsfa':
            tipo = 'IPS'
        else:
            tipo = 'BAS'
        values.update({
            'empleado_id': employee.id,
            'contract_id': last.contract_id.id,
            'tipo_planilla': tipo,
            'dias_trabajados': int(worked),  # entero como en el Odoo 14 (trunca)
            'dias_vacacion': int(vacation_days),
            'horas': self.horas,
            'comentario': comentario,
        })
        self._sv_ajustar(values, last.contract_id.wage, employee)
        return values

    def _sv_tuvo_incapacidad(self, employee, slips):
        """Hubo incapacidad en el mes: nómina de incapacidad o ausencia aprobada de tipo incapacidad."""
        if slips.filtered(lambda slip: slip.struct_id == self.env.ref('sv_rrhh.structure_sick_leave')):
            return True
        return bool(self.env['hr.leave'].sudo().search_count([
            ('employee_id', '=', employee.id),
            ('state', '=', 'validate'),
            ('holiday_status_id.sv_categoria', '=', 'incapacidad'),
            ('request_date_from', '<=', self.fecha),
            ('request_date_to', '>=', self.fecha.replace(day=1)),
        ], limit=1))

    def _sv_ajustar(self, values, wage, employee):
        """Acción "Agregar Observacion" del Odoo 14: topes, mes de 31 días y códigos del ISSS."""
        def zero(amount):
            return float_is_zero(amount or 0.0, precision_digits=2)

        # Lo que pasa del salario del contrato y de la vacación teórica (15 días + 30 %) es pago adicional
        if values['salario'] > wage:
            values['pago_adicional'] += values['salario'] - wage
            values['salario'] = wage
        teoric_vac = (wage / 2) * 0.3
        if values['monto_vacacion'] > teoric_vac:
            values['pago_adicional'] += values['monto_vacacion'] - teoric_vac
            values['monto_vacacion'] = teoric_vac
        if self.fecha.day == 31 and values['dias_trabajados'] == 30:
            values['dias_trabajados'] = 31

        adicional, vacacion = values['pago_adicional'], values['monto_vacacion']
        dias_vacacion, comentario = values['dias_vacacion'], values['comentario']
        ob1, ob2 = '', '00'
        if zero(adicional) and not dias_vacacion and zero(vacacion) and comentario not in ('05', '06'):
            ob1 = '01'
        elif adicional > 0 and not dias_vacacion and zero(vacacion):
            ob1 = '02'
        elif vacacion > 0 and dias_vacacion > 0 and zero(adicional):
            ob1 = '09'
        elif vacacion > 0 and adicional > 0:
            ob1 = '10'
        elif comentario in ('05', '06'):
            ob1 = comentario
        if not employee.sv_afp_id or employee.sv_afp_id.regime == 'ipsfa':
            ob2 = '13'
        # Pensionado (no cotiza ISSS) que sí cotiza a una AFP: código 04 del catálogo del SPU
        if ob2 == '00' and employee.sudo().sv_isss_exempt:
            ob2 = '04'
        if ob2 == '00' and comentario in ('05', '06') and ob1 not in ('05', '06'):
            ob2 = comentario
        values.update({'ob1': ob1, 'ob2': ob2})

    # -------------------------------------------------------------------------
    # Archivo del ISSS (reporte de texto "archivo isss" del Odoo 14)
    # -------------------------------------------------------------------------

    @staticmethod
    def _sv_isss_money(amount):
        """9 dígitos sin punto decimal, como el Odoo 14: 425.50 -> 000042550."""
        return ('%.2f' % (amount or 0.0)).replace('.', '').zfill(9)

    def _sv_isss_check_data(self):
        """Avisa (UserError, sin traceback) qué datos faltan para el archivo del ISSS: el número
        patronal de la compañía y, por empleado, el número de afiliación y/o el correlativo del
        centro de trabajo."""
        problems = []
        for planilla in self:
            if not (planilla.company_id.sv_isss_employer_number or '').replace('-', '').strip():
                problems.append(self.env._("- Compañía %(company)s: número patronal ISSS (Ajustes › Compañía)",
                                           company=planilla.company_id.name))
            for employee in planilla.linea_ids.empleado_id.sudo().sorted('name'):
                faltan = []
                if not (employee.sv_isss_number or '').strip():
                    faltan.append(self.env._("número de afiliación ISSS"))
                if not (employee.sv_isss_workplace or '').strip():
                    faltan.append(self.env._("correlativo del centro de trabajo ISSS"))
                if faltan:
                    problems.append("- %s: %s" % (employee.name, ", ".join(faltan)))
        if problems:
            raise UserError(self.env._(
                "No se puede generar el archivo del ISSS. Complete estos datos (ficha del empleado › Información "
                "privada › Identificación (El Salvador)) y vuelva a imprimirlo:\n\n%(problems)s",
                problems="\n".join(problems)))

    def _sv_isss_file_lines(self):
        """Una fila de ancho fijo por empleado: patronal (9), período AAAAMM (6), correlativo (3),
        afiliación (9), nombre (40), salario, pago adicional y vacación (9 c/u), días (2), horas (2),
        días de vacación (2), observación 1 (2) y observación 2 (2)."""
        self.ensure_one()
        self._sv_isss_check_data()
        patronal = (self.company_id.sv_isss_employer_number or '').replace('-', '').strip()
        lines = []
        for linea in self.linea_ids:
            employee = linea.empleado_id
            lines.append("".join([
                patronal.zfill(9)[-9:],
                self.fecha.strftime('%Y%m'),
                employee.sv_isss_workplace.strip().zfill(3)[-3:],
                employee.sv_isss_number.replace('-', '').strip().zfill(9)[-9:],
                (employee.name or '')[:40].ljust(40),
                self._sv_isss_money(linea.salario),
                self._sv_isss_money(linea.pago_adicional),
                self._sv_isss_money(linea.monto_vacacion),
                str(linea.dias_trabajados).zfill(2)[-2:],
                str(linea.horas).zfill(2)[-2:],
                str(linea.dias_vacacion).zfill(2)[-2:],
                (linea.ob1 or '').zfill(2),
                (linea.ob2 or '').zfill(2),
            ]))
        return lines

    def _sv_isss_file_content(self):
        """Contenido del archivo (filas separadas por CRLF, como el Odoo 14), sin escapar caracteres."""
        return Markup("".join(f"{line}\r\n" for line in self._sv_isss_file_lines()))


class SvPlanillaMensualLinea(models.Model):
    _name = 'sv.planilla.mensual.linea'
    _description = 'Línea de la Planilla Mensual'
    _order = 'planilla_id, id'

    planilla_id = fields.Many2one('sv.planilla.mensual', string="Planilla Mensual", required=True,
                                  ondelete='cascade', index=True)
    company_id = fields.Many2one(related='planilla_id.company_id', store=True)
    empleado_id = fields.Many2one('hr.employee', string="Empleado", required=True)
    contract_id = fields.Many2one('hr.contract', string="Contrato")
    tipo_planilla = fields.Selection(
        [('BAS', "Normal"), ('HON', "Honorarios"), ('IPS', "IPSFA")], string="Tipo")
    # Sin redondear, como los campos del Odoo 14 (las reglas tampoco redondean entre sí)
    salario = fields.Float(string="Salario")
    pago_adicional = fields.Float(string="Pago adicional")
    viaticos = fields.Float(string="Viáticos")
    renta_viatico = fields.Float(string="Renta viáticos")
    monto_vacacion = fields.Float(string="Monto de vacación")
    renta = fields.Float(string="Renta")
    isss = fields.Float(string="ISSS")
    isss_patronal = fields.Float(string="ISSS patronal")
    afp = fields.Float(string="AFP")
    afp_patronal = fields.Float(string="AFP patronal")
    dias_trabajados = fields.Integer(string="Días trabajados")
    horas = fields.Integer(string="Horas")
    dias_vacacion = fields.Integer(string="Días de vacación")
    comentario = fields.Selection(OBSERVACIONES_ISSS, string="Comentario")
    ob1 = fields.Char(string="Observación 1")
    ob2 = fields.Char(string="Observación 2")


class ReportPlanillaMensualIsss(models.AbstractModel):
    """Valida los datos antes de renderizar la plantilla: un UserError lanzado dentro de QWeb
    llega envuelto en QWebException y el usuario ve un traceback en vez de un aviso."""
    _name = 'report.sv_rrhh.report_planilla_mensual_isss'
    _description = 'Archivo ISSS de la Planilla Mensual'

    @api.model
    def _get_report_values(self, docids, data=None):
        docs = self.env['sv.planilla.mensual'].browse(docids)
        docs._sv_isss_check_data()
        return {'doc_ids': docids, 'doc_model': 'sv.planilla.mensual', 'docs': docs}
