# -*- coding: utf-8 -*-
"""Informe anual de retenciones F-910.

Estructura tomada del "Manual de Usuario para Carga de Archivos en Informe Anual de Retenciones F910"
de la DGII (700-DGII-MN-2019-20674, actualizado en enero de 2022), vigente para los ejercicios 2021 en
adelante:
* 51 columnas (A a AY): 14 de datos anuales, 36 de detalle mensual (gravado, retenido y AFP de enero a
  diciembre) y el año.
* Todas las columnas como texto; los montos sin punto decimal ni separadores (multiplicados por 100);
  las casillas sin valor llevan cero.
* Nombre como en la tarjeta de NIT, en mayúsculas, sin coma y de 40 caracteres como máximo.
* NIT de 14 caracteres; no domiciliados sin NIT: 14 ceros.
* CSV con separador punto y coma; nombre del archivo de 25 caracteres como máximo.
"""
import base64
from collections import OrderedDict, defaultdict

from odoo import api, fields, models, _
from odoo.exceptions import UserError

from .common import clean_name

F910_ANNUAL_COLUMNS = [
    # (campo, columna, ancho)
    ('base_amount', 'D', 15),
    ('bonus_amount', 'E', 15),
    ('amount', 'F', 15),
    ('aguinaldo_exempt', 'G', 15),
    ('aguinaldo_taxed', 'H', 15),
    ('isss_amount', 'I', 15),
    ('afp_amount', 'J', 15),
    ('ipsfa_amount', 'K', 15),
    ('cefafa_amount', 'L', 15),
    ('inpep_amount', 'M', 15),          # INPEP/ISSS IVM
    ('bienestar_amount', 'N', 15),
]
_RECORD_FIELDS = {
    'base_amount': ['base_amount'],
    'bonus_amount': ['bonus_amount'],
    'amount': ['amount'],
    'aguinaldo_exempt': ['aguinaldo_exempt'],
    'aguinaldo_taxed': ['aguinaldo_taxed'],
    'isss_amount': ['isss_amount'],
    'afp_amount': ['afp_amount'],
    'ipsfa_amount': ['ipsfa_amount'],
    'cefafa_amount': ['cefafa_amount'],
    'inpep_amount': ['inpep_amount', 'isss_ivm_amount'],
    'bienestar_amount': ['bienestar_amount'],
}
MONTH_KEYS = ['m%02d' % m for m in range(1, 13)]
# Códigos que en el detalle mensual llevan cero en el retenido y/o en la AFP (manual F-910).
_ZERO_TAX_CODES = ('60', '81', '83')
_ZERO_AFP_CODES = ('80', '81')


def cents(value):
    """Monto sin punto decimal: 12546.25 -> '1254625'."""
    return str(int(round((value or 0.0) * 100)))


class SvRetentionF910(models.Model):
    _name = 'sv.retention.f910'
    _description = 'Informe anual de retenciones F-910'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'year desc'
    _check_company_auto = True

    name = fields.Char(string="Informe", compute='_compute_name', store=True)
    company_id = fields.Many2one('res.company', string="Compañía", required=True, index=True,
                                 default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    year = fields.Integer(string="Ejercicio", required=True,
                          default=lambda self: fields.Date.context_today(self).year - 1)
    version = fields.Selection([('2022', 'F-910 (manual DGII, ejercicios 2021 en adelante)')],
                               string="Versión de la estructura", required=True, default='2022')
    state = fields.Selection(
        [('draft', 'Borrador'), ('validated', 'Validado'), ('generated', 'Archivo generado'),
         ('presented', 'Presentado')],
        string="Estado", default='draft', required=True, tracking=True, copy=False)
    line_ids = fields.One2many('sv.retention.f910.line', 'f910_id', string="Líneas")
    validation_log = fields.Text(string="Resultado de la validación", readonly=True, copy=False)
    file_data = fields.Binary(string="Archivo CSV", readonly=True, copy=False, attachment=True)
    file_name = fields.Char(string="Nombre del archivo", readonly=True, copy=False)
    presentation_file = fields.Binary(string="Comprobante de presentación", copy=False, attachment=True)
    presentation_file_name = fields.Char(copy=False)
    presentation_date = fields.Date(string="Fecha de presentación", copy=False, tracking=True)
    total_base = fields.Monetary(string="Total devengado", compute='_compute_totals')
    total_amount = fields.Monetary(string="Total retenido", compute='_compute_totals')

    _sql_constraints = [
        ('year_unique', 'unique(company_id, year)', "Ya existe el informe F-910 de ese ejercicio."),
    ]

    @api.depends('year')
    def _compute_name(self):
        for f910 in self:
            f910.name = _("F-910 %s", f910.year)

    @api.depends('line_ids.base_amount', 'line_ids.amount')
    def _compute_totals(self):
        for f910 in self:
            f910.total_base = sum(f910.line_ids.mapped('base_amount'))
            f910.total_amount = sum(f910.line_ids.mapped('amount'))

    # ---------------------------------------------------------------------------------------------
    def _sv_records(self):
        self.ensure_one()
        return self.env['sv.retention.record'].search([
            ('company_id', '=', self.company_id.id), ('year', '=', self.year),
            ('state', 'in', ('included', 'declared', 'paid'))])

    @api.model
    def _sv_annual_groups(self, records):
        """Agrupa retenciones por beneficiario y código de ingreso, con el detalle mensual.

        Servicios de carácter permanente: el manual pide informar todo el año en el 01 si hubo retención en
        al menos un mes y en el 60 si no la hubo en ningún mes; por eso 01 y 60 se unen por empleado.
        """
        by_person = defaultdict(lambda: self.env['sv.retention.record'])
        for record in records:
            nit, dui = record._sv_declaration_ids()
            by_person[(record.domicile, nit or dui or '0' * 14)] |= record
        groups = OrderedDict()
        for (domicile, ident), person_records in sorted(by_person.items(), key=lambda i: i[1][:1].beneficiary_name or ''):
            permanent = person_records.filtered(lambda r: r.income_code_id.code in ('01', '60'))
            if permanent:
                code = '01' if any(r.amount for r in permanent) else '60'
                groups[(ident, code)] = permanent
            for record in person_records - permanent:
                key = (ident, record.income_code_id.code)
                groups[key] = groups.get(key, self.env['sv.retention.record']) | record
        result = []
        for (ident, code), group in groups.items():
            first = group[:1]
            values = {
                'beneficiary_name': clean_name(first.beneficiary_name, 40),
                'nit': ident,
                'income_code': code,
                'partner_id': first.partner_id.id,
                'employee_id': first.employee_id.id,
                'record_ids': group,
            }
            for field_name, sources in _RECORD_FIELDS.items():
                values[field_name] = round(sum(sum(group.mapped(s)) for s in sources), 2)
            for month, key in enumerate(MONTH_KEYS, start=1):
                month_records = group.filtered(lambda r: r.month == month)
                values['%s_base' % key] = round(sum(month_records.mapped('base_amount')), 2)
                values['%s_tax' % key] = 0.0 if code in _ZERO_TAX_CODES else round(sum(month_records.mapped('amount')), 2)
                values['%s_afp' % key] = 0.0 if code in _ZERO_AFP_CODES else round(sum(month_records.mapped('afp_amount')), 2)
            result.append(values)
        return result

    def action_compute_lines(self):
        for f910 in self:
            if f910.state != 'draft':
                raise UserError(_("El informe %s no está en borrador.", f910.name))
            commands = [(5, 0, 0)]
            for values in self._sv_annual_groups(f910._sv_records()):
                values = dict(values, record_ids=[(6, 0, values['record_ids'].ids)])
                commands.append((0, 0, values))
            f910.write({'line_ids': commands, 'validation_log': False})
        return True

    def _sv_line_errors(self, line):
        errors, warnings = [], []
        label = "%s (%s)" % (line.beneficiary_name or '?', line.income_code or '?')
        if not line.beneficiary_name:
            errors.append(_("%s: falta el nombre.", label))
        if len(line.nit or '') == 9:
            warnings.append(_("%s: se informa el DUI (9 dígitos) porque no tiene NIT de 14; verifique que "
                              "Hacienda lo acepte.", label))
        elif len(line.nit or '') != 14:
            errors.append(_("%s: el NIT debe tener 14 caracteres.", label))
        for field_name, column, width in F910_ANNUAL_COLUMNS:
            if line[field_name] < 0:
                errors.append(_("%(l)s: la columna %(c)s es negativa.", l=label, c=column))
            if len(cents(line[field_name])) > width:
                errors.append(_("%(l)s: la columna %(c)s pasa de %(w)s caracteres.", l=label, c=column, w=width))
        monthly_base = sum(line['%s_base' % k] for k in MONTH_KEYS)
        monthly_tax = sum(line['%s_tax' % k] for k in MONTH_KEYS)
        monthly_afp = sum(line['%s_afp' % k] for k in MONTH_KEYS)
        if abs(monthly_base - line.base_amount) > 0.005:
            errors.append(_("%s: el gravado mensual no suma el monto devengado anual.", label))
        if line.income_code not in _ZERO_TAX_CODES and abs(monthly_tax - line.amount) > 0.005:
            errors.append(_("%s: el retenido mensual no suma el impuesto retenido anual.", label))
        if line.income_code not in _ZERO_AFP_CODES and abs(monthly_afp - line.afp_amount) > 0.005:
            errors.append(_("%s: la AFP mensual no suma la AFP anual.", label))
        if line.income_code in _ZERO_TAX_CODES and line.amount:
            errors.append(_("%s: el código %s no lleva impuesto retenido.", label, line.income_code))
        return errors, warnings

    def _sv_consistency_messages(self):
        """Cruces entre recibos de nómina, retenciones, asientos y el F-14 de cada mes."""
        self.ensure_one()
        errors, warnings = [], []
        records = self._sv_records()
        pending = self.env['sv.retention.record'].search_count([
            ('company_id', '=', self.company_id.id), ('year', '=', self.year),
            ('state', 'in', ('draft', 'confirmed', 'posted'))])
        if pending:
            warnings.append(_("Hay %s retenciones del ejercicio que no están en ningún período declarado.", pending))
        # Recibos confirmados del año sin retención registrada
        slips = self.env['hr.payslip'].search([
            ('company_id', '=', self.company_id.id), ('state', '=', 'done'),
            ('date_to', '>=', '%s-01-01' % self.year), ('date_to', '<=', '%s-12-31' % self.year)])
        isr_rules = self.company_id.sv_ret_isr_rule_ids | self.company_id.sv_ret_fees_rule_ids
        without = slips.filtered(lambda s: not s.sv_retention_ids.filtered(lambda r: r.state != 'cancel')
                                 and s.line_ids.filtered(lambda l: l.salary_rule_id in isr_rules and l.total))
        if without:
            warnings.append(_("%s recibos de nómina con ISR no tienen retención registrada.", len(without)))
        # Retenido por recibo == ISR del recibo
        for record in records.filtered(lambda r: r.origin == 'payroll' and r.payslip_id):
            slip_isr = abs(record.payslip_id._sv_rules_total(isr_rules))
            if record.payslip_id.credit_note:
                slip_isr = -slip_isr
            if abs(slip_isr - record.amount) > 0.005:
                errors.append(_("%(r)s: retenido %(a).2f distinto del ISR del recibo %(s).2f.",
                                r=record.name, a=record.amount, s=slip_isr))
        # Retenido por factura == apunte de impuesto
        for record in records.filtered(lambda r: r.origin == 'invoice' and r.move_line_id):
            if abs(-record.move_line_id.balance - record.amount) > 0.005:
                errors.append(_("%s: el retenido no coincide con el apunte del impuesto en la factura.", record.name))
        # Totales mensuales == F-14 de cada mes
        for f14 in self.env['sv.retention.f14'].search([
                ('company_id', '=', self.company_id.id), ('period_id.year', '=', self.year)]):
            month_key = MONTH_KEYS[int(f14.period_id.month) - 1]
            f910_tax = sum(l['%s_tax' % month_key] for l in self.line_ids)
            f14_tax = sum(f14.line_ids.filtered(lambda l: l.income_code not in _ZERO_TAX_CODES).mapped('amount'))
            if abs(f910_tax - f14_tax) > 0.005:
                errors.append(_("%(m)s: retenido mensual %(a).2f distinto del F-14 %(b).2f.",
                                m=f14.name, a=f910_tax, b=f14_tax))
        return errors, warnings

    def action_validate(self):
        for f910 in self:
            if f910.state != 'draft':
                raise UserError(_("El informe %s no está en borrador.", f910.name))
            f910.action_compute_lines()
            errors, warnings = f910._sv_consistency_messages()
            for line in f910.line_ids:
                line_errors, line_warnings = f910._sv_line_errors(line)
                errors += line_errors
                warnings += line_warnings
            if not f910.line_ids:
                errors.append(_("El informe no tiene líneas."))
            log = []
            if errors:
                log += [_("ERRORES:")] + ["- %s" % e for e in errors]
            if warnings:
                log += [_("ADVERTENCIAS:")] + ["- %s" % w for w in warnings]
            f910.validation_log = "\n".join(log) or _("Sin observaciones.")
            if errors:
                return {
                    'type': 'ir.actions.client', 'tag': 'display_notification',
                    'params': {'title': _("El informe tiene errores"), 'type': 'danger', 'sticky': True,
                               'message': _("Revise 'Resultado de la validación' (%s errores).", len(errors)),
                               'next': {'type': 'ir.actions.act_window_close'}},
                }
            f910.state = 'validated'
        return True

    def _sv_csv_rows(self):
        self.ensure_one()
        rows = []
        for line in self.line_ids.sorted(lambda l: (l.beneficiary_name, l.income_code)):
            row = [line.beneficiary_name or '', line.nit or '0' * 14, line.income_code or '']
            row += [cents(line[field_name]) for field_name, _col, _width in F910_ANNUAL_COLUMNS]
            for key in MONTH_KEYS:
                row += [cents(line['%s_base' % key]), cents(line['%s_tax' % key]), cents(line['%s_afp' % key])]
            row.append(str(self.year))
            rows.append(row)
        return rows

    def _sv_csv_content(self):
        self.ensure_one()
        text = "\r\n".join(";".join(row) for row in self._sv_csv_rows())
        encoding = self.company_id.sv_ret_file_encoding or 'windows-1252'
        try:
            return text.encode(encoding)
        except UnicodeEncodeError as error:
            raise UserError(_("El archivo tiene caracteres que no admite la codificación %(enc)s: %(txt)s",
                              enc=encoding, txt=text[error.start:error.end + 20]))

    def action_generate_file(self):
        for f910 in self:
            if f910.state not in ('validated', 'generated'):
                raise UserError(_("Valide el informe antes de generar el archivo."))
            name = "F910_%s.csv" % f910.year
            f910.write({'file_data': base64.b64encode(f910._sv_csv_content()), 'file_name': name[:25],
                        'state': 'generated'})
            f910.message_post(body=_("Archivo %s generado (%s líneas).", name, len(f910.line_ids)))
        return True

    def action_download_file(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_url',
            'url': '/web/content/sv.retention.f910/%s/file_data/%s?download=true' % (self.id, self.file_name),
            'target': 'self',
        }

    def action_present(self):
        for f910 in self:
            if f910.state != 'generated':
                raise UserError(_("Genere el archivo antes de marcar el informe como presentado."))
            f910.write({'state': 'presented', 'presentation_date': f910.presentation_date or fields.Date.context_today(f910)})
        return True

    def action_draft(self):
        if any(f910.state == 'presented' for f910 in self) and \
                not self.env.user.has_group('sv_retenciones_renta.group_sv_retention_manager'):
            raise UserError(_("Solo un administrador de retenciones puede reabrir un informe presentado."))
        for f910 in self:
            if f910.state == 'presented':
                f910.message_post(body=_("Informe reabierto por %s.", self.env.user.name))
        self.write({'state': 'draft', 'file_data': False, 'file_name': False})
        return True

    def action_print(self):
        self.ensure_one()
        return self.env.ref('sv_retenciones_renta.action_report_retention_annual').report_action(
            self.mapped('line_ids.record_ids'))

    @api.ondelete(at_uninstall=False)
    def _unlink_except_presented(self):
        for f910 in self:
            if f910.state == 'presented':
                raise UserError(_("No se puede eliminar un informe presentado (%s).", f910.name))


class SvRetentionF910Line(models.Model):
    _name = 'sv.retention.f910.line'
    _description = 'Línea del informe F-910'
    _order = 'beneficiary_name, income_code'

    f910_id = fields.Many2one('sv.retention.f910', string="Informe", required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one(related='f910_id.company_id', store=True)
    currency_id = fields.Many2one(related='f910_id.currency_id')
    record_ids = fields.Many2many('sv.retention.record', string="Retenciones")
    partner_id = fields.Many2one('res.partner', string="Contacto")
    employee_id = fields.Many2one('hr.employee', string="Empleado")
    beneficiary_name = fields.Char(string="A. Nombre o razón social")
    nit = fields.Char(string="B. NIT")
    income_code = fields.Char(string="C. Código de ingreso")
    base_amount = fields.Monetary(string="D. Monto devengado")
    bonus_amount = fields.Monetary(string="E. Bonificaciones y gratificaciones")
    amount = fields.Monetary(string="F. Impuesto retenido")
    aguinaldo_exempt = fields.Monetary(string="G. Aguinaldo exento")
    aguinaldo_taxed = fields.Monetary(string="H. Aguinaldo gravado")
    isss_amount = fields.Monetary(string="I. ISSS")
    afp_amount = fields.Monetary(string="J. AFP")
    ipsfa_amount = fields.Monetary(string="K. IPSFA")
    cefafa_amount = fields.Monetary(string="L. CEFAFA")
    inpep_amount = fields.Monetary(string="M. INPEP/ISSS IVM")
    bienestar_amount = fields.Monetary(string="N. Bienestar Magisterial")

    for _index, _key in enumerate(MONTH_KEYS, start=1):
        locals()['%s_base' % _key] = fields.Monetary(string="Gravado mes %s" % _index)
        locals()['%s_tax' % _key] = fields.Monetary(string="Retenido mes %s" % _index)
        locals()['%s_afp' % _key] = fields.Monetary(string="AFP mes %s" % _index)
    del _index, _key
