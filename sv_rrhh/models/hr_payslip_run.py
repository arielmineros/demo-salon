import base64
import io
from collections import defaultdict

import xlsxwriter
from babel.dates import format_date

from odoo import api, fields, models
from odoo.exceptions import UserError

# Mes del concepto del archivo de transferencia, como lo escribía Biggest ("OCTU")
TRANSFER_MONTHS = ['ENER', 'FEBR', 'MARZ', 'ABRI', 'MAYO', 'JUNI', 'JULI', 'AGOS', 'SEPT', 'OCTU', 'NOVI', 'DICI']

# Valores por empleado: clave -> códigos de regla que suma (ingresos en positivo)
INCOME_CODES = {
    'salary': ['BASIC'],  # ya rebajado por las llegadas tarde, como en Biggest
    'viaticos': ['SV_HOUSING'],
    'commission': ['SV_COMMISSION'],
    'night_shift': ['SV_NIGHT_SHIFT'],
    'ot_amount': ['SV_OT_DAY'],
    'holiday_amount': ['SV_HOLIDAY_DAY'],
    'vacation': ['SV_VACATION'],
}
# Descuentos: se guardan en positivo (en la planilla se muestran en negativo)
DEDUCTION_CODES = {
    'isss': ['SV_ISSS'],
    'pension': ['SV_PENSION'],
    'isr': ['SV_ISR', 'SV_ISR_RECALC', 'SV_ISR_FEES', 'SV_AGUINALDO_ISR'],
    'renta_bono': ['SV_HOUSING_TAX'],
    'loans': ['SV_FSV', 'SV_BANK_LOAN', 'SV_PGR', 'SV_PERSONAL_LOAN'],
}

# Tipos de columna: 'amount' monto, 'deduction' descuento (se muestra negativo), 'hours' horas,
# 'days' días, 'count' días de aguinaldo / meses y 'wage' salario base (estos tres no se suman en
# subtotales), 'text'.
NO_TOTAL_KINDS = ('days', 'count', 'wage', 'text')

# Columnas de la planilla de Biggest (formato de la planilla del Odoo 14), en el mismo orden.
# 'other_income' y 'other_deduction' recogen lo que no tiene columna propia, para que los totales
# cuadren con el neto; "Otros ingresos" solo aparece si alguna nómina del período lo tiene.
BIGGEST_COLUMNS = [
    ('wage', "SUELDO BASE", 'wage'), ('days', "DIAS", 'days'),
    ('salary', "SUELDO DEVENGADO", 'amount'), ('viaticos', "VIATICOS", 'amount'),
    ('renta_bono', "RENTA BONO", 'deduction'), ('commission', "COMISIONES", 'amount'),
    ('other_income', "OTROS INGRESOS", 'amount'),
    ('night_shift', "VALOR HORAS NOCTURNAS", 'amount'),
    ('ot_hours', "# DE HORAS EXTRAS", 'hours'), ('ot_amount', "VALOR HORAS EXTRAS", 'amount'),
    ('holiday_hours', "# DE HORAS ASUETO", 'hours'), ('holiday_amount', "VALOR HORAS ASUETO", 'amount'),
    ('earned', "TOTAL DEVENGADO", 'amount'),
    ('isss', "ISSS", 'deduction'), ('pension', "FONDO PENSIONES", 'deduction'), ('isr', "RENTA", 'deduction'),
    ('loans', "DESCUENTOS PRESTAMOS", 'deduction'), ('other_deduction', "OTROS DESCUENTOS", 'deduction'),
    ('deductions', "TOTAL DESCUENTOS", 'deduction'), ('net', "TOTAL A PAGAR", 'amount'),
]
OPTIONAL_COLUMNS = ('other_income',)

# Formatos de planilla: título, columnas (clave, encabezado, tipo).
LAYOUTS = {
    'semi-monthly': {'title': "PLANILLA QUINCENAL", 'columns': BIGGEST_COLUMNS},
    'monthly': {'title': "PLANILLA MENSUAL", 'columns': BIGGEST_COLUMNS},
    'quincena25': {
        'title': "PLANILLA 25",
        'columns': [
            ('wage', "SALARIO BASE", 'wage'), ('q25_percent', "PORCENTAJE", 'count'),
            ('net', "TOTAL A ENTREGAR", 'amount'),
        ],
    },
    # Mismas columnas que la planilla de vacaciones del Odoo 14
    'vacation': {
        'title': "PLANILLA DE VACACIONES",
        'columns': [
            ('wage', "SUELDO BASE", 'wage'), ('days', "DIAS", 'days'),
            ('salary', "SUELDO DEVENGADO", 'amount'), ('viaticos', "BONO", 'amount'),
            ('renta_bono', "RENTA BONO", 'deduction'), ('ot_hours', "# HORAS", 'hours'),
            ('ot_amount', "HORAS EXTRAS", 'amount'), ('night_shift', "VALOR HORAS NOCTURNAS", 'amount'),
            ('holiday_amount', "ASUETO", 'amount'),
            ('other_income', "OTROS INGRESOS", 'amount'), ('vacation', "VACACIONES", 'amount'),
            ('earned', "TOTAL DEVENGADO", 'amount'),
            ('isss', "ISSS", 'deduction'), ('pension', "FONDO PENSIONES", 'deduction'),
            ('loans', "DESCUENTOS PRESTAMOS", 'deduction'), ('other_deduction', "OTROS DESCUENTOS", 'deduction'),
            ('taxable', "SUJETO A RENTA", 'amount'), ('isr', "RENTA", 'deduction'),
            ('net', "TOTAL A PAGAR", 'amount'),
        ],
    },
    'sick_leave': {'title': "PLANILLA DE INCAPACIDADES", 'columns': BIGGEST_COLUMNS},
    'aguinaldo': {
        'title': "PLANILLA DE AGUINALDO",
        'columns': [
            ('wage', "SALARIO", 'wage'), ('aguinaldo_days', "DIAS DE AGUINALDO", 'count'),
            ('net', "TOTAL A ENTREGAR", 'amount'),
        ],
    },
}
# Estructura propia de cada formato; los demás usan la planilla ordinaria
LAYOUT_STRUCTURES = {
    'quincena25': 'sv_rrhh.structure_quincena25',
    'aguinaldo': 'sv_rrhh.structure_aguinaldo',
    'vacation': 'sv_rrhh.structure_vacation',
    'sick_leave': 'sv_rrhh.structure_sick_leave',
}


class HrPayslipRun(models.Model):
    _inherit = 'hr.payslip.run'

    # om_hr_payroll no tiene compañía en el período; la planilla la usa en el encabezado
    company_id = fields.Many2one(
        'res.company', string="Compañía", required=True, default=lambda self: self.env.company)
    sv_struct_id = fields.Many2one(
        'hr.payroll.structure', string="Estructura",
        help="Estructura de las nóminas que se generan en este período (Aguinaldo, Quincena 25, Vacaciones, "
             "Incapacidad, Liquidación). Vacío: la del contrato de cada empleado (planilla ordinaria).")
    sv_severance_rate = fields.Float(
        string="Porcentaje de indemnización", default=1.0,
        help="Campo \"Calculo\" del lote de indemnización del Odoo 14 de Biggest: la antigüedad por retiro "
             "es salario × porcentaje / 365 × días de antigüedad (mínimo: en despido el salario de 15 días; "
             "en renuncia $182.50). "
             "1 = un salario por año (despido), con el salario topado en 4 salarios mínimos; "
             "0.5 = medio salario por año (renuncia), topado en 2 salarios mínimos.")
    sv_is_severance = fields.Boolean(compute='_compute_sv_is_severance')
    sv_department_ids = fields.Many2many(
        'hr.department', 'sv_payslip_run_department_rel', 'run_id', 'department_id', string="Departamentos",
        help="Departamentos del lote (incluye sus subdepartamentos). Al generar nóminas se proponen sus "
             "empleados con contrato vigente; la lista se puede ajustar a mano. Vacío: se eligen los "
             "empleados a mano.")
    sv_transfer_concept = fields.Char(
        string="Concepto de la transferencia", compute='_compute_sv_transfer_concept', store=True,
        readonly=False,
        help="Texto que va en cada línea del archivo de transferencia al banco. Se propone como en el "
             "Odoo 14 (\"Sueldo2a Quin  OCTU 2026\") y se puede cambiar.")
    # Qué planillas se pueden imprimir en el período (botones del menú de la tarjeta)
    sv_has_semi_monthly = fields.Boolean(compute='_compute_sv_planilla_layouts')
    sv_has_monthly = fields.Boolean(compute='_compute_sv_planilla_layouts')
    sv_has_quincena25 = fields.Boolean(compute='_compute_sv_planilla_layouts')
    sv_has_aguinaldo = fields.Boolean(compute='_compute_sv_planilla_layouts')
    sv_has_vacation = fields.Boolean(compute='_compute_sv_planilla_layouts')
    sv_has_sick_leave = fields.Boolean(compute='_compute_sv_planilla_layouts')
    # Aviso: la quincena ya no paga los días de incapacidad a cargo de la empresa (van en la planilla de
    # incapacidad al 75 %); si a alguien le falta esa planilla, no cobraría esos días. Como en el Odoo 14,
    # la planilla de incapacidad puede hacerse en una quincena posterior (cuando llega la constancia del
    # ISSS): una del mismo período o de uno posterior quita el aviso
    sv_sick_leave_warning = fields.Char(compute='_compute_sv_sick_leave_warning')

    @api.depends('date_start')
    def _compute_sv_transfer_concept(self):
        for run in self:
            start = run.date_start
            run.sv_transfer_concept = start and "Sueldo%s Quin  %s %s" % (
                '1a' if start.day <= 15 else '2a', TRANSFER_MONTHS[start.month - 1], start.year)

    def action_sv_export_transfer(self):
        """Archivo de transferencia al banco, igual que el reporte "archivo para transferencia" del lote
        en el Odoo 14: una línea por nómina con neto a pagar, ordenadas por empleado, separadas por
        tabulador (4, cuenta, neto, concepto, nombre), saltos de línea de Windows y sin salto final."""
        self.ensure_one()
        slips = self.slip_ids.filtered(lambda s: s.state != 'cancel').sorted(lambda s: s.employee_id.name or '')
        rows, missing = [], []
        for slip in slips:
            net = sum(slip.line_ids.filtered(lambda line: line.code == 'NET').mapped('total'))
            if self.company_id.currency_id.compare_amounts(net, 0.0) <= 0:
                continue
            account = slip.employee_id.bank_account_id.acc_number
            if not account:
                missing.append(slip.employee_id.name)
                continue
            rows.append('\t'.join(['4', account.strip(), '%.2f' % net, self.sv_transfer_concept or '',
                                   slip.employee_id.name or '']))
        if missing:
            raise UserError(self.env._(
                "Estos empleados no tienen cuenta bancaria (ficha del empleado, pestaña Información "
                "privada):\n%s", "\n".join(sorted(missing))))
        if not rows:
            raise UserError(self.env._("El lote no tiene nóminas con neto a pagar."))
        attachment = self.env['ir.attachment'].create({
            'name': f"archivo para transferencia - {self.name}.txt",
            'raw': '\r\n'.join(rows).encode('utf-8'),
            'res_model': self._name,
            'res_id': self.id,
            'mimetype': 'text/plain',
        })
        return {
            'type': 'ir.actions.act_url',
            'url': f'/web/content/{attachment.id}?download=true',
            'target': 'download',
        }

    def _compute_sv_is_severance(self):
        severance = self.env.ref('sv_rrhh.structure_severance')
        for run in self:
            run.sv_is_severance = run.sv_struct_id == severance

    def _compute_sv_sick_leave_warning(self):
        regular = self.env.ref('sv_rrhh.structure_regular')
        sick_leave = self.env.ref('sv_rrhh.structure_sick_leave')
        for run in self:
            missing = []
            for slip in run.slip_ids.filtered(lambda s: s.state != 'cancel' and s.struct_id == regular):
                days = slip._sv_employer_sick_days()
                if days and not self.env['hr.payslip'].search_count([
                        ('employee_id', '=', slip.employee_id.id),
                        ('struct_id', '=', sick_leave.id),
                        ('state', '!=', 'cancel'),
                        ('date_to', '>=', slip.date_from)], limit=1):
                    missing.append("%s (%g %s)" % (slip.employee_id.name, days,
                                                   self.env._("día") if days == 1 else self.env._("días")))
            run.sv_sick_leave_warning = ", ".join(missing)

    def _compute_sv_planilla_layouts(self):
        for run in self:
            run.sv_has_semi_monthly = bool(run._sv_layout_slips('semi-monthly'))
            run.sv_has_monthly = bool(run._sv_layout_slips('monthly'))
            run.sv_has_quincena25 = bool(run._sv_layout_slips('quincena25'))
            run.sv_has_aguinaldo = bool(run._sv_layout_slips('aguinaldo'))
            run.sv_has_vacation = bool(run._sv_layout_slips('vacation'))
            run.sv_has_sick_leave = bool(run._sv_layout_slips('sick_leave'))

    # -------------------------------------------------------------------------
    # Datos de la planilla (compartidos por el PDF y el Excel)
    # -------------------------------------------------------------------------

    def _sv_layout_slips(self, layout):
        """Nóminas del período que corresponden al formato de planilla."""
        self.ensure_one()
        slips = self.slip_ids.filtered(lambda s: s.state != 'cancel')
        if layout in LAYOUT_STRUCTURES:
            return slips.filtered(lambda s: s.struct_id == self.env.ref(LAYOUT_STRUCTURES[layout]))
        regular = self.env.ref('sv_rrhh.structure_regular')
        return slips.filtered(lambda s: s.struct_id == regular and s.contract_id.schedule_pay == layout)

    def _sv_default_layout(self):
        """Formato que corresponde al período, según sus nóminas."""
        self.ensure_one()
        for layout in ('quincena25', 'aguinaldo', 'vacation', 'sick_leave', 'semi-monthly', 'monthly'):
            if self._sv_layout_slips(layout):
                return layout
        return 'semi-monthly'

    def _sv_payslip_values(self, slip, layout):
        totals = defaultdict(float)
        for line in slip.line_ids:
            totals[line.code] += line.total
        quantities = defaultdict(float)
        for input_line in slip.input_line_ids:
            quantities[input_line.code] += input_line.amount

        values = {key: sum(totals[code] for code in codes) for key, codes in INCOME_CODES.items()}
        values.update({key: -sum(totals[code] for code in codes) for key, codes in DEDUCTION_CODES.items()})
        wage = slip.contract_id.wage
        if layout == 'vacation':
            wage *= slip._sv_period_factor()  # la planilla de vacaciones muestra el sueldo del período
        values.update({
            'code': slip.employee_id.sv_employee_code or '',
            'wage': wage,
            'days': slip._sv_slip_days(),
            'ot_hours': quantities['SV_OT_DAY'],
            'holiday_hours': quantities['SV_HOLIDAY_DAY'],
            'q25_percent': totals['SV_Q25_PERCENT'],
            'aguinaldo_days': totals['SV_AGUINALDO_DAYS'],
            'net': totals['NET'],
        })
        values['deductions'] = -sum(line.total for line in slip.line_ids if line.total < 0
                                    and line.category_id.code not in ('NET', 'GROSS'))
        values['earned'] = values['net'] + values['deductions']
        # Sujeto a renta: lo devengado sin viáticos (no gravados), menos ISSS y AFP
        values['taxable'] = values['earned'] - values['viaticos'] - values['isss'] - values['pension']

        # Lo que no tiene columna propia en este formato va a "Otros ingresos" / "Otros descuentos"
        shown = {key for key, _label, _kind in LAYOUTS[layout]['columns']}
        values['other_income'] = values['earned'] - sum(values[key] for key in shown & INCOME_CODES.keys())
        values['other_deduction'] = values['deductions'] - sum(
            values[key] for key in shown & DEDUCTION_CODES.keys())
        return values

    def _sv_planilla_period_label(self, layout):
        """Tercera línea del encabezado: 'Segunda quincena del mes de Octubre del año 2026'."""
        self.ensure_one()
        month = format_date(self.date_end, 'MMMM', locale='es').capitalize()
        year = self.date_end.year
        if layout == 'semi-monthly':
            half = "Primera" if self.date_start.day <= 15 else "Segunda"
            return f"{half} quincena del mes de {month} del año {year}"
        if layout == 'monthly':
            return f"Mes de {month} del año {year}"
        return f"{LAYOUTS[layout]['title'].capitalize()} {year}"

    def _sv_planilla_applied(self):
        """La planilla está aplicada cuando todas sus nóminas están confirmadas."""
        self.ensure_one()
        slips = self.slip_ids.filtered(lambda s: s.state != 'cancel')
        return bool(slips) and all(slip.state == 'done' for slip in slips)

    def _sv_planilla_data(self, layout=None):
        """Planilla del formato indicado: filas por departamento, subtotales y totales generales."""
        self.ensure_one()
        layout = layout or self._sv_default_layout()
        config = LAYOUTS[layout]
        # Por departamento y, dentro de cada uno, de mayor a menor sueldo (como la planilla de Biggest)
        slips = self._sv_layout_slips(layout).sorted(
            lambda s: (s.employee_id.department_id.name or '', -s.contract_id.wage, s.employee_id.name or ''))
        if not slips:
            raise UserError(self.env._(
                "El período %(run)s no tiene nóminas para la %(title)s.",
                run=self.name, title=config['title'].lower()))

        groups = [(department, [{'employee': slip.employee_id, 'values': self._sv_payslip_values(slip, layout)}
                                for slip in dept_slips])
                  for department, dept_slips in slips.grouped(lambda s: s.employee_id.department_id).items()]
        # Las columnas opcionales solo se muestran si alguna nómina tiene monto en ellas
        currency = self.company_id.currency_id
        columns = [column for column in config['columns'] if column[0] not in OPTIONAL_COLUMNS
                   or any(not currency.is_zero(row['values'][column[0]]) for _dep, rows in groups for row in rows)]
        sum_keys = [key for key, _label, kind in columns if kind != 'text']

        departments = []
        grand_totals = dict.fromkeys(sum_keys, 0.0)
        index = 0
        for department, rows in groups:
            dept_totals = dict.fromkeys(sum_keys, 0.0)
            for row in rows:
                index += 1  # la numeración sigue de un departamento al siguiente
                row['index'] = index
                for key in sum_keys:
                    dept_totals[key] += row['values'].get(key, 0.0)
            for key in sum_keys:
                grand_totals[key] += dept_totals[key]
            departments.append({
                'name': department.name or self.env._("Sin departamento"),
                'rows': rows,
                'totals': dept_totals,
            })
        company = self.company_id
        return {
            'title': config['title'],
            'heading': self.name.upper(),
            'period': self._sv_planilla_period_label(layout),
            'columns': columns,
            'departments': departments,
            'totals': grand_totals,
            'applied': self._sv_planilla_applied(),
            'signatures': [
                (self.env._("Elaborado por"), company.sv_payroll_prepared_name, company.sv_payroll_prepared_job),
                (self.env._("Revisado por"), company.sv_payroll_reviewed_name, company.sv_payroll_reviewed_job),
                (self.env._("Autorizado por"), company.sv_payroll_authorized_name, company.sv_payroll_authorized_job),
            ],
        }

    def _sv_planilla_cell(self, value, kind, total=False):
        """Texto de una celda como en la planilla de Biggest: $1,750.00 / $-15.00 / 6.0 / 15.00."""
        if kind == 'text':
            return value or ''
        if total and kind in NO_TOTAL_KINDS:
            return ''
        if kind == 'hours':
            return f"{value:.1f}"
        if kind == 'days':
            return f"{value:.2f}"
        if kind == 'count':
            return f"{round(value, 2):g}"
        if kind == 'deduction':
            value = -value
        return f"${value + 0.0:,.2f}" if round(value, 2) else "$0.00"

    def action_sv_recompute_slips(self):
        """Vuelve a calcular todas las nóminas en borrador del período (las confirmadas no se tocan)."""
        self.ensure_one()
        slips = self.slip_ids.filtered(lambda s: s.state in ('draft', 'verify'))
        if not slips:
            raise UserError(self.env._("El período %s no tiene nóminas en borrador para calcular.", self.name))
        slips.compute_sheet()
        skipped = len(self.slip_ids.filtered(lambda s: s.state == 'done'))
        message = self.env._("Se calcularon %s nóminas.", len(slips))
        if skipped:
            message += " " + self.env._("%s confirmadas no se tocaron.", skipped)
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': self.env._("Nóminas calculadas"),
                'message': message,
                'type': 'success',
                'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'},
            },
        }

    def action_sv_print_receipts(self):
        """Recibos de pago de todas las nóminas del período, uno por página."""
        self.ensure_one()
        slips = self.slip_ids.filtered(lambda s: s.state != 'cancel').sorted(
            lambda s: (s.employee_id.department_id.name or '', s.employee_id.name or ''))
        if not slips:
            raise UserError(self.env._("El período %s no tiene nóminas.", self.name))
        # config=False: el recibo no usa el diseño de documentos de la compañía, no hace falta configurarlo
        return self.env.ref('sv_rrhh.action_report_payslip_receipt').report_action(slips, config=False)

    def action_sv_send_receipts(self):
        """Envía a cada empleado su recibo de pago (PDF) por correo, solo de las nóminas confirmadas del
        período. El envío y el aviso con el resultado están en hr.payslip._sv_send_receipt_emails."""
        self.ensure_one()
        slips = self.slip_ids.filtered(lambda s: s.state == 'done').sorted(lambda s: s.employee_id.name or '')
        if not slips:
            raise UserError(self.env._("El período %s no tiene nóminas confirmadas.", self.name))
        return slips._sv_send_receipt_emails()

    # -------------------------------------------------------------------------
    # Exportación a Excel
    # -------------------------------------------------------------------------

    def action_sv_export_planilla_xlsx(self):
        self.ensure_one()
        attachment = self.env['ir.attachment'].create({
            'name': f"Planilla {self.name}.xlsx",
            'datas': base64.b64encode(self._sv_planilla_xlsx()),
            'res_model': self._name,
            'res_id': self.id,
            'mimetype': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        })
        return {
            'type': 'ir.actions.act_url',
            'url': f'/web/content/{attachment.id}?download=true',
            'target': 'download',
        }

    def _sv_planilla_xlsx(self, layout=None):
        data = self._sv_planilla_data(layout)
        columns = data['columns']

        output = io.BytesIO()
        workbook = xlsxwriter.Workbook(output, {'in_memory': True})
        sheet = workbook.add_worksheet("Planilla")
        base = {'font_name': 'Arial', 'font_size': 8, 'border': 1, 'valign': 'vcenter'}
        title = workbook.add_format({'font_name': 'Arial', 'bold': True, 'font_size': 12, 'align': 'center'})
        subtitle = workbook.add_format({'font_name': 'Arial', 'bold': True, 'font_size': 9, 'align': 'center'})
        header = workbook.add_format(dict(base, font_size=6, align='center', text_wrap=True))
        department_fmt = workbook.add_format(dict(base, font_size=10, align='center'))
        text = workbook.add_format(base)
        name_fmt = workbook.add_format(dict(base, align='center'))
        subtotal_label = workbook.add_format(dict(base, font_size=11, align='center'))
        totals_label = workbook.add_format(dict(base, font_size=6, align='center', bg_color='#EEEEEE'))
        number_formats = {'amount': '"$"#,##0.00', 'deduction': '"$"#,##0.00', 'wage': '"$"#,##0.00',
                          'hours': '0.0', 'days': '0.00', 'count': 'General'}
        cell = {kind: workbook.add_format(dict(base, num_format=fmt, align='right'))
                for kind, fmt in number_formats.items()}
        total_cell = {kind: workbook.add_format(dict(base, num_format=fmt, align='right', bg_color='#EEEEEE'))
                      for kind, fmt in number_formats.items()}
        plain = workbook.add_format({'font_name': 'Arial', 'font_size': 9})
        sign = workbook.add_format({'font_name': 'Arial', 'font_size': 10, 'align': 'center', 'top': 1})
        sign_text = workbook.add_format({'font_name': 'Arial', 'font_size': 9, 'align': 'center'})

        last_col = len(columns) + 2
        sheet.merge_range(0, 0, 0, last_col, self.company_id.name.upper(), title)
        sheet.merge_range(1, 0, 1, last_col, data['heading'], title)
        sheet.merge_range(2, 0, 2, last_col, data['period'], subtitle)

        row = 4
        for col, label in enumerate(["#", "Cod.", "NOMBRES"] + [label for _key, label, _kind in columns]):
            sheet.write(row, col, label, header)
        sheet.set_row(row, 30)
        sheet.freeze_panes(row + 1, 3)
        row += 1

        def write_values(row, values, formats, total=False):
            for col, (key, _label, kind) in enumerate(columns, start=3):
                if total and kind in NO_TOTAL_KINDS:
                    sheet.write_blank(row, col, None, formats['amount'])
                elif kind == 'text':
                    sheet.write(row, col, values.get(key) or '', text)
                else:
                    value = values.get(key, 0.0)
                    sheet.write_number(row, col, round(-value if kind == 'deduction' else value, 2), formats[kind])

        index = 0
        for department in data['departments']:
            sheet.write_blank(row, 0, None, text)
            sheet.write_blank(row, 1, None, text)
            sheet.merge_range(row, 2, row, last_col, department['name'].upper(), department_fmt)
            row += 1
            for line in department['rows']:
                index += 1
                sheet.write_number(row, 0, index, text)
                sheet.write(row, 1, line['values']['code'], text)
                sheet.write(row, 2, line['employee'].name, name_fmt)
                write_values(row, line['values'], cell)
                row += 1
            sheet.write_blank(row, 0, None, text)
            sheet.write_blank(row, 1, None, text)
            sheet.write(row, 2, self.env._("Sub Total"), subtotal_label)
            write_values(row, department['totals'], cell, total=True)
            row += 1
        sheet.write_blank(row, 0, None, totals_label)
        sheet.write_blank(row, 1, None, totals_label)
        sheet.write(row, 2, self.env._("TOTALES GENERALES"), totals_label)
        write_values(row, data['totals'], total_cell, total=True)
        row += 2

        sheet.write(row, 0, self.env._("Notas:"), plain)
        row += 4
        for col, (label, name, job) in enumerate(data['signatures']):
            first = 1 + col * ((last_col - 1) // 3)
            last = first + (last_col - 1) // 3 - 2
            sheet.merge_range(row, first, row, last, label, sign)
            sheet.merge_range(row + 1, first, row + 1, last, name or '', sign_text)
            sheet.merge_range(row + 2, first, row + 2, last, (job or '').upper(), sign_text)
        if data['applied']:
            sheet.merge_range(row + 4, 0, row + 4, last_col, self.env._("PLANILLA APLICADA"), title)

        sheet.set_column(0, 0, 3)
        sheet.set_column(1, 1, 7)
        sheet.set_column(2, 2, 30)
        sheet.set_column(3, last_col, 9)
        sheet.set_landscape()
        sheet.set_paper(1)  # Carta
        sheet.fit_to_pages(1, 0)
        workbook.close()
        return output.getvalue()
