# Reportes de la Planilla Mensual (PDF, Excel y CSV): recrean los 4 reportes de JasperServer del Odoo 14
# de Biggest (Reporte de Renta, Planilla Mensual, Planilla Patronal y Planilla Única del ISSS/AFP).
# Cada reporte devuelve la misma estructura (ver _sv_pm_finish) que consumen una sola plantilla QWeb
# y un solo escritor de Excel.
import base64
import csv
import io
import re
import unicodedata

import xlsxwriter

from odoo import api, models
from odoo.exceptions import UserError

# reporte -> (nombre, método que arma los datos, acción del PDF, hoja de Excel)
REPORTES = {
    'renta': ("Reporte de Renta", '_sv_reporte_renta', 'sv_rrhh.action_report_planilla_mensual_renta', "Renta"),
    'mensual': ("Planilla Mensual", '_sv_reporte_mensual', 'sv_rrhh.action_report_planilla_mensual_mensual',
                "Planilla Mensual"),
    'patronal': ("Planilla Patronal", '_sv_reporte_patronal', 'sv_rrhh.action_report_planilla_mensual_patronal',
                 "Planilla Patronal"),
    'unica': ("Planilla Única", '_sv_reporte_unica', 'sv_rrhh.action_report_planilla_mensual_unica',
              "Planilla Unica"),
}


def _digits(value):
    return re.sub(r'\D', '', value or '')


def _sort_key(value):
    """Orden alfabético sin distinguir mayúsculas ni tildes (ALBAÑILES después de Administración)."""
    return unicodedata.normalize('NFKD', value or '').encode('ascii', 'ignore').decode().lower()


def _format_dui(value):
    digits = _digits(value)
    return '%s-%s' % (digits[:8], digits[8:]) if len(digits) == 9 else digits


def _format_nit(value, dui):
    digits = _digits(value)
    if not digits or len(digits) == 9:
        return _format_dui(digits or dui)  # homologación NIT = DUI: se muestra como DUI
    if len(digits) == 14:
        return '%s-%s-%s-%s' % (digits[:4], digits[4:10], digits[10:13], digits[13:])
    return digits


class SvPlanillaMensual(models.Model):
    _inherit = 'sv.planilla.mensual'

    # -------------------------------------------------------------------------
    # Utilidades
    # -------------------------------------------------------------------------

    def _sv_reporte_check(self):
        """Avisa (UserError, sin traceback) si la planilla aún no tiene líneas."""
        for planilla in self:
            if not planilla.linea_ids:
                raise UserError(self.env._("Procese la planilla antes de imprimir los reportes."))

    @staticmethod
    def _sv_pm_cell(value, kind, total=False):
        """Texto de una celda: money $1,234.56 / $-18.20, int 31, float1 31.0, plain2 430.00."""
        if kind in ('text', 'center'):
            return value or ''
        if total and kind != 'money':
            return ''
        if value is None or value == '':
            return ''
        if kind == 'money':
            value = round(value, 2) + 0.0
            if not value:
                return "$0.00"
            return "$-{:,.2f}".format(-value) if value < 0 else "${:,.2f}".format(value)
        if kind == 'int':
            return str(int(value))
        if kind == 'float1':
            return "%.1f" % value
        if kind == 'plain2':
            return "%.2f" % (round(value, 2) + 0.0)
        return str(value)

    def _sv_pm_finish(self, titles, columns, groups, super_headers=None, totals_label=None, note=None,
                      signatures=None, css_class='', totals=True):
        """Arma la estructura común; suma las columnas 'money' de cada grupo y el total general."""
        money_keys = [key for key, _label, kind in columns if kind == 'money']
        grand = dict.fromkeys(money_keys, 0.0)
        for group in groups:
            if group.get('subtotal'):
                group['totals'] = dict.fromkeys(money_keys, 0.0)
            for row in group['rows']:
                for key in money_keys:
                    grand[key] += row.get(key) or 0.0
                    if group.get('subtotal'):
                        group['totals'][key] += row.get(key) or 0.0
        keys = [key for key, _label, _kind in columns]
        return {
            'titles': titles,
            'super_headers': super_headers,
            'columns': columns,
            'label_idx': keys.index('nombre') if 'nombre' in keys else 0,
            'groups': groups,
            'totals_label': totals_label if totals else None,
            'totals': grand if totals else None,
            'note': note,
            'signatures': signatures or [],
            'css_class': css_class,
        }

    def _sv_pm_signatures(self, extra=False):
        company = self.company_id
        signatures = [
            (self.env._("Elaborado por"), company.sv_payroll_prepared_name, company.sv_payroll_prepared_job),
            (self.env._("Revisado por"), company.sv_payroll_reviewed_name, company.sv_payroll_reviewed_job),
            (self.env._("Autorizado por"), company.sv_payroll_authorized_name, company.sv_payroll_authorized_job),
        ]
        if extra:
            # Cuarta firma (Planilla Patronal): parámetros del sistema, sin columnas nuevas en la compañía.
            params = self.env['ir.config_parameter'].sudo()
            name = params.get_param('sv_rrhh.firma_autorizado2_nombre')
            if name:
                signatures.append((self.env._("Autorizado por"), name,
                                   params.get_param('sv_rrhh.firma_autorizado2_cargo') or ''))
        return signatures

    @staticmethod
    def _sv_pm_full_name(employee):
        """'Apellido1 Apellido2, Nombre1 Nombre2' con los datos desglosados; si no hay, el nombre normal."""
        surnames = " ".join(p for p in (employee.sv_first_surname, employee.sv_second_surname) if p)
        names = " ".join(p for p in (employee.sv_first_name, employee.sv_middle_name) if p)
        if surnames and names:
            return "%s, %s" % (surnames, names)
        return surnames or names or employee.name or ''

    # -------------------------------------------------------------------------
    # A) Reporte de Renta
    # -------------------------------------------------------------------------

    def _sv_reporte_renta(self):
        self.ensure_one()
        self._sv_reporte_check()
        company = self.company_id
        rows = []
        for linea in self.linea_ids:
            employee = linea.empleado_id.sudo()
            devengado = linea.salario + linea.pago_adicional  # sin vacación ni viáticos, como el Odoo 14
            afp = linea.afp if linea.tipo_planilla != 'IPS' else 0.0
            ipsfa = linea.afp if linea.tipo_planilla == 'IPS' else 0.0
            rows.append({
                'dui': _format_dui(employee.sv_dui),
                'nit': _format_nit(employee.sv_nit, employee.sv_dui),
                'nombre': self._sv_pm_full_name(employee),
                'devengado': devengado,
                'isss': linea.isss,
                'afp': afp,
                'ipsfa': ipsfa,
                'imponible': devengado + linea.isss + afp + ipsfa,
                'renta_cp': linea.renta if linea.tipo_planilla != 'HON' else 0.0,
                'viatico': linea.renta_viatico,
                'renta_10': linea.renta if linea.tipo_planilla == 'HON' else 0.0,
            })
        rows.sort(key=lambda row: _sort_key(row['nombre']))
        for index, row in enumerate(rows, start=1):
            row['idx'] = index
        columns = [
            ('idx', "Nº", 'center'), ('dui', "DUI", 'center'), ('nit', "NIT", 'center'),
            ('nombre', "NOMBRES", 'center'), ('devengado', "TOTAL DEVENGADO", 'money'),
            ('isss', "ISSS", 'money'), ('afp', "AFP", 'money'), ('ipsfa', "IPSFA", 'money'),
            ('imponible', "MONTO IMPONIBLE", 'money'), ('renta_cp', "RENTA C.P.", 'money'),
            ('viatico', "VIATICO", 'money'), ('renta_10', "RENTA 10%", 'money'),
        ]
        return self._sv_pm_finish(
            [company.name.upper(), "REPORTE DE RENTA", "SERVICIOS DE CARÁCTER PERMANENTE " + company.name.upper()],
            columns, [{'name': None, 'rows': rows}], totals_label="TOTALES",
            note="NOTA: EL VALOR A INCLUIR EN MONTO GRAVADO ES EL VALOR SUJETO A RENTA, ISSS Y AFP",
            css_class='sv-pm-renta')

    # -------------------------------------------------------------------------
    # B) Planilla Mensual
    # -------------------------------------------------------------------------

    def _sv_reporte_mensual(self):
        self.ensure_one()
        self._sv_reporte_check()
        company = self.company_id
        rows = []
        for index, linea in enumerate(self.linea_ids, start=1):
            rows.append({
                'idx': index,
                'nombre': linea.empleado_id.name,
                'salario': linea.salario,
                'adicional': linea.pago_adicional,
                'vacacion': linea.monto_vacacion,
                'dias': linea.dias_trabajados,
                'dias_vac': linea.dias_vacacion,
                'comentario': linea.comentario or '',
                'isss': -linea.isss,
                'afp': -linea.afp,
                'gravado': linea.salario + linea.isss + linea.afp,
                'renta': -linea.renta,
            })
        columns = [
            ('idx', "Nº", 'center'), ('nombre', "NOMBRES", 'center'), ('salario', "TOTAL DEVENGA", 'money'),
            ('adicional', "PAGOS ADICIONALES", 'money'), ('vacacion', "MONTO DE VACACION", 'money'),
            ('dias', "DIAS TRABAJADOS", 'int'), ('dias_vac', "DIAS DE VACACION", 'int'),
            ('comentario', "COMENTARIO", 'center'), ('isss', "ISSS", 'money'), ('afp', "AFP", 'money'),
            ('gravado', "MONTO GRAVADO", 'money'), ('renta', "RENTA", 'money'),
        ]
        return self._sv_pm_finish(
            [company.name.upper(), "REPORTE DE PLANILLA MENSUAL",
             "SERVICIOS DE CARÁCTER PERMANENTE " + company.name.upper()],
            columns, [{'name': None, 'rows': rows}], totals_label="TOTALES", css_class='sv-pm-mensual')

    # -------------------------------------------------------------------------
    # C) Planilla Patronal
    # -------------------------------------------------------------------------

    def _sv_reporte_patronal(self):
        self.ensure_one()
        self._sv_reporte_check()
        company = self.company_id
        lineas = self.linea_ids.sorted(lambda l: (
            not l.empleado_id.department_id, _sort_key(l.empleado_id.department_id.name),
            _sort_key(l.empleado_id.name)))
        groups = []
        index = 0
        for department, dept_lineas in lineas.grouped(lambda l: l.empleado_id.department_id).items():
            rows = []
            for linea in dept_lineas:
                index += 1
                employee = linea.empleado_id.sudo()
                devengado = linea.salario + linea.pago_adicional + linea.monto_vacacion
                total_isss = -linea.isss + linea.isss_patronal
                total_afp = -linea.afp + linea.afp_patronal
                rows.append({
                    'idx': index,
                    'codigo': employee.sv_employee_code or '',
                    'nombre': employee.name,
                    'sueldo_mensual': linea.contract_id.wage,
                    'horas': linea.horas,
                    'dias': None if linea.tipo_planilla == 'HON' else float(linea.dias_trabajados),
                    'salario': linea.salario,
                    'adicional': linea.pago_adicional,
                    'vacacion': linea.monto_vacacion,
                    'devengado': devengado,
                    'isss_l': -linea.isss,
                    'isss_p': linea.isss_patronal,
                    'isss_t': total_isss,
                    'afp_l': -linea.afp,
                    'afp_p': linea.afp_patronal,
                    'afp_t': total_afp,
                    'aportaciones': total_isss + total_afp,
                })
            groups.append({'name': department.name or self.env._("Sin departamento"), 'rows': rows,
                           'subtotal': True})
        columns = [
            ('idx', "#", 'center'), ('codigo', "Cod.", 'center'), ('nombre', "NOMBRES", 'center'),
            ('sueldo_mensual', "SUELDO MENSUAL", 'money'), ('horas', "HORAS", 'int'),
            ('dias', "DIAS", 'float1'), ('salario', "SUELDO DEVENGADO", 'money'),
            ('adicional', "ADICIONAL", 'money'), ('vacacion', "VACACIONES", 'money'),
            ('devengado', "TOTAL DEVENGADO", 'money'), ('isss_l', "ISSS LABORAL", 'money'),
            ('isss_p', "ISSS PATRONAL", 'money'), ('isss_t', "TOTAL ISSS", 'money'),
            ('afp_l', "AFP LABORAL", 'money'), ('afp_p', "AFP PATRONAL", 'money'),
            ('afp_t', "TOTAL AFP", 'money'), ('aportaciones', "TOTAL APORTACIONES PATRONALES", 'money'),
        ]
        super_headers = [("", 10), ("ISSS", 3), ("AFP", 3), ("", 1)]
        return self._sv_pm_finish(
            [company.name.upper(), "NIT: " + (company.vat or ''), self.name.upper() + " (PLANILLA PATRONAL)"],
            columns, groups, super_headers=super_headers, totals_label="TOTALES GENERALES",
            signatures=self._sv_pm_signatures(extra=True), css_class='sv-pm-patronal')

    # -------------------------------------------------------------------------
    # D) Planilla Única (archivo del portal ISSS/AFP)
    # -------------------------------------------------------------------------

    def _sv_reporte_unica(self):
        self.ensure_one()
        self._sv_reporte_check()
        company = self.company_id
        period = self.fecha.strftime('%m%Y')
        rows = []
        for linea in self.linea_ids.filtered(lambda l: l.tipo_planilla != 'HON'):
            employee = linea.empleado_id.sudo()
            afp = employee.sv_afp_id
            rows.append({
                'nit_patronal': _digits(company.vat),
                'isss_patronal': _digits(company.sv_isss_employer_number),
                'periodo': period,
                'cct': (employee.sv_isss_workplace or '').strip().zfill(3) if (employee.sv_isss_workplace or '').strip()
                       else '',
                'dui': _digits(employee.sv_dui),
                'td': '01',
                'isss_empleado': _digits(employee.sv_isss_number) or '0',
                'afp': '' if not afp or afp.regime == 'ipsfa' else (afp.code or ''),
                'nombre1': employee.sv_first_name or '',
                'nombre2': employee.sv_middle_name or '',
                'apellido1': employee.sv_first_surname or '',
                'apellido2': employee.sv_second_surname or '',
                'casada': employee.sv_married_surname or '',
                'salario': linea.salario,
                'adicional': linea.pago_adicional,
                'vacacion': linea.monto_vacacion,
                'dias': linea.dias_trabajados,
                'horas': linea.horas,
                'dias_vac': linea.dias_vacacion,
                'ob1': linea.ob1 or '',
                'ob2': linea.ob2 or '',
            })
        columns = [
            ('nit_patronal', "Nit empleador", 'text'), ('isss_patronal', "Isss Patronal", 'text'),
            ('periodo', "Periodo", 'text'), ('cct', "CCT", 'text'), ('dui', "DUI", 'text'), ('td', "TD", 'text'),
            ('isss_empleado', "Isss empleado", 'text'), ('afp', "AFP", 'text'), ('nombre1', "Nombre 1", 'text'),
            ('nombre2', "Nombre 2", 'text'), ('apellido1', "Apellido 1", 'text'),
            ('apellido2', "Apellido 2", 'text'), ('casada', "Ap. Casada", 'text'),
            ('salario', "Salario", 'plain2'), ('adicional', "P. Adicional", 'plain2'),
            ('vacacion', "Vacacion", 'plain2'), ('dias', "Días", 'int'), ('horas', "Hora", 'int'),
            ('dias_vac', "D. Vac", 'int'), ('ob1', "Ob. 1", 'text'), ('ob2', "Ob. 2", 'text'),
        ]
        return self._sv_pm_finish([], columns, [{'name': None, 'rows': rows}], css_class='sv-pm-unica',
                                  totals=False)

    def _sv_unica_check_data(self):
        """Avisa (UserError, sin traceback) qué datos faltan para el archivo de la Planilla Única."""
        problems = []
        for planilla in self:
            company = planilla.company_id
            if not _digits(company.vat):
                problems.append(self.env._("- Compañía %(company)s: NIT (Ajustes › Compañía)", company=company.name))
            if not _digits(company.sv_isss_employer_number):
                problems.append(self.env._("- Compañía %(company)s: número patronal ISSS (Ajustes › Compañía)",
                                           company=company.name))
            lineas = planilla.linea_ids.filtered(lambda l: l.tipo_planilla != 'HON')
            for employee in lineas.empleado_id.sudo().sorted('name'):
                faltan = []
                if not _digits(employee.sv_dui):
                    faltan.append(self.env._("DUI"))
                if not _digits(employee.sv_isss_number) and not employee.sv_isss_exempt:
                    faltan.append(self.env._("número de afiliación ISSS"))
                if not (employee.sv_first_name or '').strip():
                    faltan.append(self.env._("primer nombre"))
                if not (employee.sv_first_surname or '').strip():
                    faltan.append(self.env._("primer apellido"))
                if faltan:
                    problems.append("- %s: %s" % (employee.name, ", ".join(faltan)))
        if problems:
            raise UserError(self.env._(
                "No se puede generar el archivo de la Planilla Única. Complete estos datos (ficha del empleado › "
                "Información privada › Identificación (El Salvador)) y vuelva a generarlo:\n\n%(problems)s",
                problems="\n".join(problems)))

    def _sv_planilla_unica_csv_content(self):
        """Una fila por empleado SIN encabezado (el portal lo rechaza), separada por coma y LF, en UTF-8."""
        self.ensure_one()
        self._sv_reporte_check()
        self._sv_unica_check_data()
        data = self._sv_reporte_unica()
        output = io.StringIO()
        writer = csv.writer(output, lineterminator='\n')
        for row in data['groups'][0]['rows']:
            writer.writerow([self._sv_pm_cell(row[key], kind) for key, _label, kind in data['columns']])
        return output.getvalue()

    # -------------------------------------------------------------------------
    # Excel y descargas
    # -------------------------------------------------------------------------

    def _sv_reporte_xlsx(self, data, sheet_name):
        """Excel genérico para la estructura de datos de los reportes."""
        columns = data['columns']
        ncols = len(columns)
        output = io.BytesIO()
        workbook = xlsxwriter.Workbook(output, {'in_memory': True})
        sheet = workbook.add_worksheet(sheet_name)
        base = {'font_name': 'Arial', 'font_size': 8, 'border': 1, 'valign': 'vcenter'}
        bold = {'font_name': 'Arial', 'bold': True, 'font_size': 10, 'align': 'center'}
        title = workbook.add_format(bold)
        header = workbook.add_format(dict(base, bold=True, align='center', text_wrap=True))
        text = workbook.add_format(base)
        center = workbook.add_format(dict(base, align='center'))
        group_fmt = workbook.add_format(dict(base, bold=True, align='center'))
        label_fmt = workbook.add_format(dict(base, bold=True, align='center', bg_color='#EEEEEE'))
        number_formats = {'money': '"$"#,##0.00;"$"-#,##0.00', 'int': '0', 'float1': '0.0', 'plain2': '0.00'}
        cell = {kind: workbook.add_format(dict(base, num_format=fmt, align='right'))
                for kind, fmt in number_formats.items()}
        total_cell = {kind: workbook.add_format(dict(base, num_format=fmt, align='right', bg_color='#EEEEEE'))
                      for kind, fmt in number_formats.items()}
        blank_total = workbook.add_format(dict(base, bg_color='#EEEEEE'))
        plain = workbook.add_format({'font_name': 'Arial', 'font_size': 8})
        sign = workbook.add_format({'font_name': 'Arial', 'font_size': 9, 'align': 'center', 'top': 1})
        sign_text = workbook.add_format({'font_name': 'Arial', 'font_size': 8, 'align': 'center'})
        label_idx = data['label_idx']

        row = 0
        for line in data['titles']:
            sheet.merge_range(row, 0, row, ncols - 1, line, title)
            row += 1
        if data['titles']:
            row += 1
        if data['super_headers']:
            col = 0
            for label, span in data['super_headers']:
                if span > 1:
                    sheet.merge_range(row, col, row, col + span - 1, label, header)
                else:
                    sheet.write(row, col, label, header)
                col += span
            row += 1
        for col, (_key, label, _kind) in enumerate(columns):
            sheet.write(row, col, label, header)
        sheet.set_row(row, 30)
        sheet.freeze_panes(row + 1, 0)
        row += 1

        def write_row(row, values, total=False):
            for col, (key, _label, kind) in enumerate(columns):
                value = values.get(key)
                if kind in ('text', 'center'):
                    if total and col == label_idx:
                        sheet.write(row, col, values.get('_label') or '', label_fmt)
                    elif total:
                        sheet.write_blank(row, col, None, blank_total)
                    else:
                        sheet.write(row, col, value or '', center if kind == 'center' else text)
                elif total and kind != 'money':
                    sheet.write_blank(row, col, None, blank_total)
                elif value is None:
                    sheet.write_blank(row, col, None, text)
                else:
                    number = round(value, 2) + 0.0
                    sheet.write_number(row, col, number, (total_cell if total else cell)[kind])

        for group in data['groups']:
            if group['name']:
                for col in range(label_idx):
                    sheet.write_blank(row, col, None, text)
                sheet.merge_range(row, label_idx, row, ncols - 1, group['name'].upper(), group_fmt)
                row += 1
            for values in group['rows']:
                write_row(row, values)
                row += 1
            if group.get('totals') is not None:
                write_row(row, dict(group['totals'], _label=self.env._("Sub Total")), total=True)
                row += 1
        if data['totals'] is not None:
            write_row(row, dict(data['totals'], _label=data['totals_label']), total=True)
            row += 1
        if data['note']:
            row += 1
            sheet.write(row, 0, data['note'], plain)
            row += 1
        if data['signatures']:
            row += 3
            width = max(ncols // len(data['signatures']), 1)
            for index, (label, name, job) in enumerate(data['signatures']):
                first = index * width
                last = min(first + width - 2, ncols - 1)
                if last > first:
                    sheet.merge_range(row, first, row, last, label, sign)
                    sheet.merge_range(row + 1, first, row + 1, last, name or '', sign_text)
                    sheet.merge_range(row + 2, first, row + 2, last, (job or '').upper(), sign_text)
                else:
                    sheet.write(row, first, label, sign)
                    sheet.write(row + 1, first, name or '', sign_text)
                    sheet.write(row + 2, first, (job or '').upper(), sign_text)

        for col, (_key, _label, kind) in enumerate(columns):
            sheet.set_column(col, col, 30 if col == label_idx and kind != 'text' else (
                12 if kind in ('money', 'text', 'center') else 8))
        sheet.set_landscape()
        sheet.set_paper(1)
        sheet.fit_to_pages(1, 0)
        workbook.close()
        return output.getvalue()

    def _sv_reporte_download(self, reporte, formato):
        """Acción que descarga el Excel (o el CSV de la Planilla Única) del reporte."""
        self.ensure_one()
        self._sv_reporte_check()
        label, method, _action, sheet_name = REPORTES[reporte]
        if formato == 'csv':
            if reporte != 'unica':
                raise UserError(self.env._("El formato CSV solo existe para la Planilla Única."))
            content = self._sv_planilla_unica_csv_content().encode('utf-8')
            name = "planilla_unica_%s.csv" % self.fecha.strftime('%m%Y')
            mimetype = 'text/csv'
        else:
            content = self._sv_reporte_xlsx(getattr(self, method)(), sheet_name)
            name = "%s - %s.xlsx" % (label, self.name)
            mimetype = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        attachment = self.env['ir.attachment'].create({
            'name': name,
            'datas': base64.b64encode(content),
            'res_model': self._name,
            'res_id': self.id,
            'mimetype': mimetype,
        })
        return {
            'type': 'ir.actions.act_url',
            'url': '/web/content/%s?download=true' % attachment.id,
            'target': 'download',
        }

    def action_sv_planilla_unica_csv(self):
        return self._sv_reporte_download('unica', 'csv')

    def _sv_reporte_wizard_action(self, reporte):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': REPORTES[reporte][0],
            'res_model': 'sv.planilla.mensual.reporte.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_planilla_id': self.id, 'default_reporte': reporte},
        }

    def action_sv_reporte_renta(self):
        return self._sv_reporte_wizard_action('renta')

    def action_sv_reporte_mensual(self):
        return self._sv_reporte_wizard_action('mensual')

    def action_sv_reporte_patronal(self):
        return self._sv_reporte_wizard_action('patronal')

    def action_sv_reporte_unica(self):
        return self._sv_reporte_wizard_action('unica')


class _ReportPlanillaMensualBase(models.AbstractModel):
    """Valida antes de renderizar: un UserError dentro de QWeb llega envuelto en QWebException."""
    _name = 'report.sv_rrhh.report_planilla_mensual_base'
    _description = 'Reporte de la Planilla Mensual'

    @api.model
    def _get_report_values(self, docids, data=None):
        docs = self.env['sv.planilla.mensual'].browse(docids)
        docs._sv_reporte_check()
        return {'doc_ids': docids, 'doc_model': 'sv.planilla.mensual', 'docs': docs}


class ReportPlanillaMensualRenta(models.AbstractModel):
    _name = 'report.sv_rrhh.report_planilla_mensual_renta'
    _inherit = 'report.sv_rrhh.report_planilla_mensual_base'
    _description = 'Reporte de Renta de la Planilla Mensual'


class ReportPlanillaMensualMensual(models.AbstractModel):
    _name = 'report.sv_rrhh.report_planilla_mensual_mensual'
    _inherit = 'report.sv_rrhh.report_planilla_mensual_base'
    _description = 'Reporte de Planilla Mensual'


class ReportPlanillaMensualPatronal(models.AbstractModel):
    _name = 'report.sv_rrhh.report_planilla_mensual_patronal'
    _inherit = 'report.sv_rrhh.report_planilla_mensual_base'
    _description = 'Planilla Patronal de la Planilla Mensual'


class ReportPlanillaMensualUnica(models.AbstractModel):
    _name = 'report.sv_rrhh.report_planilla_mensual_unica'
    _inherit = 'report.sv_rrhh.report_planilla_mensual_base'
    _description = 'Planilla Única de la Planilla Mensual'
