# -*- coding: utf-8 -*-
"""Anexo de retenciones de la declaración F-14.

Estructura tomada del "Manual de Usuario para la carga de Archivo del Anexo de Retenciones de Impuesto
sobre la Renta a sujetos domiciliados y no domiciliados ... F-14 V16, octubre 2025" (Ministerio de
Hacienda), págs. 2 a 7:
* 23 columnas (A a W), sin encabezados, todas como texto.
* Archivo CSV con separador punto y coma (el manual pide configurar el separador de listas en ';').
* Montos con punto decimal, máximo dos decimales y sin separador de miles.
* Nombre del archivo de 25 caracteres como máximo.
"""
import base64
from collections import OrderedDict

from odoo import api, fields, models, _
from odoo.exceptions import UserError

from .common import (
    CLASSIFICATIONS,
    COST_TYPES,
    DOMICILE,
    OPERATION_TYPES,
    SECTORS,
    TAX_CLASSIFICATIONS,
)

# (campo de la línea, columna, ancho máximo en caracteres, tipo)
F14_V16_LAYOUT = [
    ('domicile', 'A', 1, 'text'),
    ('country_code', 'B', 4, 'text'),
    ('beneficiary_name', 'C', 100, 'text'),
    ('nit', 'D', 14, 'text'),
    ('dui', 'E', 9, 'text'),
    ('income_code', 'F', 2, 'text'),
    ('base_amount', 'G', 12, 'amount'),
    ('bonus_amount', 'H', 12, 'amount'),
    ('amount', 'I', 12, 'amount'),
    ('aguinaldo_exempt', 'J', 6, 'amount'),
    ('aguinaldo_taxed', 'K', 12, 'amount'),
    ('afp_amount', 'L', 6, 'amount'),
    ('isss_amount', 'M', 5, 'amount'),
    ('inpep_amount', 'N', 5, 'amount'),
    ('ipsfa_amount', 'O', 5, 'amount'),
    ('cefafa_amount', 'P', 5, 'amount'),
    ('bienestar_amount', 'Q', 5, 'amount'),
    ('isss_ivm_amount', 'R', 5, 'amount'),
    ('operation_type', 'S', 1, 'text'),
    ('f14_classification', 'T', 1, 'text'),
    ('sector', 'U', 1, 'text'),
    ('cost_type', 'V', 1, 'text'),
    ('period_code', 'W', 6, 'text'),
]
F14_LAYOUTS = {'16': F14_V16_LAYOUT}

# Porcentaje máximo de cotización sobre el monto devengado (manual F-14 v16, columnas N a R).
F14_V16_CONTRIBUTION_LIMITS = {
    'inpep_amount': 7.5,
    'ipsfa_amount': 9.5,
    'cefafa_amount': 5.0,
    'bienestar_amount': 3.58,
    'isss_ivm_amount': 7.5,
}

_AMOUNT_FIELDS = ['base_amount', 'bonus_amount', 'amount', 'aguinaldo_exempt', 'aguinaldo_taxed', 'afp_amount',
                  'isss_amount', 'inpep_amount', 'ipsfa_amount', 'cefafa_amount', 'bienestar_amount',
                  'isss_ivm_amount']


def format_amount(value):
    return '%.2f' % round(value or 0.0, 2)


class SvRetentionF14(models.Model):
    _name = 'sv.retention.f14'
    _description = 'Declaración F-14 (anexo de retenciones de renta)'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'period_id desc'
    _check_company_auto = True

    name = fields.Char(string="Declaración", compute='_compute_name', store=True)
    period_id = fields.Many2one('sv.retention.period', string="Período fiscal", required=True, index=True,
                                ondelete='restrict', check_company=True)
    company_id = fields.Many2one(related='period_id.company_id', store=True, index=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    version = fields.Selection([('16', 'F-14 v16 (manual de octubre 2025)')], string="Versión de la estructura",
                               required=True, default='16')
    state = fields.Selection(
        [('draft', 'Borrador'), ('validated', 'Validada'), ('generated', 'Archivo generado'),
         ('presented', 'Presentada'), ('paid', 'Pagada')],
        string="Estado", default='draft', required=True, tracking=True, copy=False)
    line_ids = fields.One2many('sv.retention.f14.line', 'f14_id', string="Líneas del anexo")
    validation_log = fields.Text(string="Resultado de la validación", readonly=True, copy=False)

    file_data = fields.Binary(string="Archivo CSV", readonly=True, copy=False, attachment=True)
    file_name = fields.Char(string="Nombre del archivo", readonly=True, copy=False)
    presentation_file = fields.Binary(string="Comprobante de presentación", copy=False, attachment=True)
    presentation_file_name = fields.Char(copy=False)
    payment_file = fields.Binary(string="Comprobante de pago", copy=False, attachment=True)
    payment_file_name = fields.Char(copy=False)
    presentation_date = fields.Date(string="Fecha de presentación", copy=False, tracking=True)
    payment_date = fields.Date(string="Fecha de pago", copy=False, tracking=True)

    total_base = fields.Monetary(string="Total devengado", compute='_compute_totals', store=True)
    total_amount = fields.Monetary(string="Total retenido", compute='_compute_totals', store=True)
    total_acreditable = fields.Monetary(string="Retenciones acreditables", compute='_compute_totals', store=True)
    total_definitiva = fields.Monetary(string="Retenciones definitivas", compute='_compute_totals', store=True)
    total_no_domiciliado = fields.Monetary(string="Retenciones a no domiciliados", compute='_compute_totals',
                                           store=True)
    total_financiera = fields.Monetary(string="Retenciones por operaciones financieras", compute='_compute_totals',
                                       store=True)

    _sql_constraints = [
        ('period_unique', 'unique(period_id)', "El período ya tiene una declaración F-14."),
    ]

    @api.depends('period_id.name')
    def _compute_name(self):
        for f14 in self:
            f14.name = _("F-14 %s", f14.period_id.name or '')

    @api.depends('line_ids.base_amount', 'line_ids.amount', 'line_ids.tax_classification')
    def _compute_totals(self):
        for f14 in self:
            lines = f14.line_ids
            f14.total_base = sum(lines.mapped('base_amount'))
            f14.total_amount = sum(lines.mapped('amount'))
            for key in ('acreditable', 'definitiva', 'no_domiciliado', 'financiera'):
                f14['total_%s' % key] = sum(lines.filtered(lambda l: l.tax_classification == key).mapped('amount'))

    # ---------------------------------------------------------------------------------------------
    # Consolidación
    # ---------------------------------------------------------------------------------------------
    def _sv_line_key(self, record):
        nit, dui = record._sv_declaration_ids()
        return (record.domicile, record.country_code or '', record.beneficiary_name or '', nit, dui,
                record.income_code_id.code or '', record.operation_type or '', record.f14_classification or '',
                record.sector or '', record.cost_type or '', record.period_code or '')

    def action_compute_lines(self):
        for f14 in self:
            if f14.state != 'draft':
                raise UserError(_("La declaración %s no está en borrador.", f14.name))
            records = f14.period_id.record_ids.filtered(lambda r: r.state != 'cancel')
            before_feb_2024 = (f14.period_id.year, int(f14.period_id.month)) < (2024, 2)
            groups = OrderedDict()
            for record in records.sorted(lambda r: (r.beneficiary_name or '', r.income_code_id.code or '')):
                groups.setdefault(f14._sv_line_key(record), self.env['sv.retention.record'])
                groups[f14._sv_line_key(record)] |= record
            commands = [(5, 0, 0)]
            for key, group in groups.items():
                domicile, country, name, nit, dui, code, s, t, u, v, period_code = key
                if before_feb_2024:
                    s = t = u = v = '0'
                values = {
                    'domicile': domicile, 'country_code': country, 'beneficiary_name': name, 'nit': nit,
                    'dui': dui, 'income_code': code, 'operation_type': s, 'f14_classification': t,
                    'sector': u, 'cost_type': v, 'period_code': period_code,
                    'partner_id': group[:1].partner_id.id, 'employee_id': group[:1].employee_id.id,
                    'tax_classification': group[:1].tax_classification,
                    'record_ids': [(6, 0, group.ids)],
                }
                for field_name in _AMOUNT_FIELDS:
                    values[field_name] = round(sum(group.mapped(field_name)), 2)
                commands.append((0, 0, values))
            f14.write({'line_ids': commands, 'validation_log': False})
        return True

    # ---------------------------------------------------------------------------------------------
    # Validación
    # ---------------------------------------------------------------------------------------------
    def _sv_line_errors(self, line):
        company = self.company_id
        errors = []
        layout = F14_LAYOUTS[self.version]
        label = "%s (%s)" % (line.beneficiary_name or '?', line.income_code or '?')
        codes = set(self.env['sv.retention.income.code'].with_context(active_test=False).search([]).mapped('code'))
        if line.income_code not in codes:
            errors.append(_("%(l)s: el código de ingreso %(c)s no está en el catálogo.", l=label, c=line.income_code))
        for field_name, column, width, kind in layout:
            value = line[field_name]
            if kind == 'amount':
                if value < 0:
                    errors.append(_("%(l)s: la columna %(c)s es negativa (%(v).2f).", l=label, c=column, v=value))
                if len(format_amount(value)) > width:
                    errors.append(_("%(l)s: la columna %(c)s pasa de %(w)s caracteres.", l=label, c=column, w=width))
            elif value and len(value) > width:
                errors.append(_("%(l)s: la columna %(c)s pasa de %(w)s caracteres.", l=label, c=column, w=width))
        if not line.beneficiary_name:
            errors.append(_("%s: falta el nombre.", label))
        if line.domicile == '1' and not line.nit and not line.dui:
            errors.append(_("%s: falta el NIT o el DUI.", label))
        if line.domicile == '2' and not line.country_code:
            errors.append(_("%s: falta el código de país.", label))
        if line.afp_amount > company.sv_ret_afp_cap + 0.005:
            errors.append(_("%(l)s: AFP %(v).2f supera el tope de %(t).2f.", l=label, v=line.afp_amount,
                            t=company.sv_ret_afp_cap))
        if line.isss_amount > company.sv_ret_isss_cap + 0.005:
            errors.append(_("%(l)s: ISSS %(v).2f supera el tope de %(t).2f.", l=label, v=line.isss_amount,
                            t=company.sv_ret_isss_cap))
        for field_name, percent in F14_V16_CONTRIBUTION_LIMITS.items():
            if line[field_name] > round(line.base_amount * percent / 100.0, 2) + 0.01:
                errors.append(_("%(l)s: %(f)s supera el %(p)s %% del monto devengado.", l=label,
                                f=line._fields[field_name].string, p=percent))
        if line.aguinaldo_taxed > line.base_amount + 0.005 and line.income_code != '60':
            errors.append(_("%s: el aguinaldo gravado no puede ser mayor que el monto devengado.", label))
        if line.period_code != '%02d%s' % (int(self.period_id.month), self.period_id.year):
            errors.append(_("%s: el período no corresponde a la declaración.", label))
        return errors

    def action_validate(self):
        for f14 in self:
            if f14.state != 'draft':
                raise UserError(_("La declaración %s no está en borrador.", f14.name))
            period = f14.period_id
            if period.state == 'draft':
                period.action_validate()
                if period.state == 'draft':
                    # Sin excepción, para que quede guardado el resultado de la validación del período.
                    f14.validation_log = _("El período %(p)s tiene errores:\n%(log)s",
                                           p=period.name, log=period.validation_log)
                    return {
                        'type': 'ir.actions.client', 'tag': 'display_notification',
                        'params': {'title': _("El período tiene errores"), 'type': 'danger', 'sticky': True,
                                   'message': _("Revise 'Resultado de la validación'."),
                                   'next': {'type': 'ir.actions.act_window_close'}},
                    }
            f14.action_compute_lines()
            errors = []
            for line in f14.line_ids:
                errors += f14._sv_line_errors(line)
            if not f14.line_ids:
                errors.append(_("La declaración no tiene líneas."))
            log = [_("ERRORES:")] + ["- %s" % e for e in errors] if errors else [_("Sin errores.")]
            if period.validation_log:
                log += ["", _("Período:"), period.validation_log]
            f14.validation_log = "\n".join(log)
            if errors:
                return {
                    'type': 'ir.actions.client', 'tag': 'display_notification',
                    'params': {'title': _("La declaración tiene errores"), 'type': 'danger', 'sticky': True,
                               'message': _("Revise 'Resultado de la validación' (%s errores).", len(errors)),
                               'next': {'type': 'ir.actions.act_window_close'}},
                }
            f14.state = 'validated'
        return True

    # ---------------------------------------------------------------------------------------------
    # Archivo
    # ---------------------------------------------------------------------------------------------
    def _sv_csv_rows(self):
        self.ensure_one()
        rows = []
        for line in self.line_ids.sorted(lambda l: (l.beneficiary_name, l.income_code)):
            row = []
            for field_name, _column, _width, kind in F14_LAYOUTS[self.version]:
                value = line[field_name]
                row.append(format_amount(value) if kind == 'amount' else (value or ''))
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
        for f14 in self:
            if f14.state not in ('validated', 'generated'):
                raise UserError(_("Valide la declaración antes de generar el archivo."))
            name = "F14_%s.csv" % f14.period_id.date_from.strftime('%m%Y')
            f14.write({'file_data': base64.b64encode(f14._sv_csv_content()), 'file_name': name[:25],
                       'state': 'generated'})
            f14.message_post(body=_("Archivo %s generado (%s líneas).", name, len(f14.line_ids)))
        return True

    def action_download_file(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_url',
            'url': '/web/content/sv.retention.f14/%s/file_data/%s?download=true' % (self.id, self.file_name),
            'target': 'self',
        }

    # ---------------------------------------------------------------------------------------------
    # Presentación y pago (se registran a mano: no hay conexión con Hacienda)
    # ---------------------------------------------------------------------------------------------
    def _sv_records(self):
        return self.mapped('line_ids.record_ids').filtered(lambda r: r.state != 'cancel')

    def action_present(self):
        for f14 in self:
            if f14.state != 'generated':
                raise UserError(_("Genere el archivo antes de marcar la declaración como presentada."))
            f14._sv_records()._sv_system().write({'state': 'declared'})
            date = f14.presentation_date or fields.Date.context_today(f14)
            f14.write({'state': 'presented', 'presentation_date': date})
            f14.period_id.write({'state': 'presented', 'presentation_date': date})
        return True

    def action_mark_paid(self):
        for f14 in self:
            if f14.state != 'presented':
                raise UserError(_("Solo se marcan como pagadas las declaraciones presentadas."))
            f14._sv_records()._sv_system().write({'state': 'paid'})
            f14.write({'state': 'paid', 'payment_date': f14.payment_date or fields.Date.context_today(f14)})
        return True

    def _sv_set_draft(self):
        self.write({'state': 'draft', 'file_data': False, 'file_name': False})

    def action_draft(self):
        for f14 in self:
            if f14.state in ('presented', 'paid'):
                raise UserError(_("La declaración ya se presentó: un administrador debe reabrir el período."))
        self._sv_set_draft()
        return True

    def action_view_lines_pivot(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _("Resumen %s", self.name),
            'res_model': 'sv.retention.f14.line',
            'view_mode': 'pivot,list',
            'domain': [('f14_id', '=', self.id)],
            'context': {'pivot_row_groupby': ['tax_classification', 'income_code'],
                        'pivot_measures': ['base_amount', 'amount']},
        }

    def action_view_records(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('sv_retenciones_renta.action_sv_retention_record')
        action['domain'] = [('id', 'in', self._sv_records().ids)]
        action['context'] = {'create': False, 'search_default_group_type': 1}
        return action

    @api.ondelete(at_uninstall=False)
    def _unlink_except_presented(self):
        for f14 in self:
            if f14.state in ('presented', 'paid'):
                raise UserError(_("No se puede eliminar una declaración presentada (%s).", f14.name))


class SvRetentionF14Line(models.Model):
    _name = 'sv.retention.f14.line'
    _description = 'Línea del anexo F-14'
    _order = 'beneficiary_name, income_code'

    f14_id = fields.Many2one('sv.retention.f14', string="Declaración", required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one(related='f14_id.company_id', store=True)
    currency_id = fields.Many2one(related='f14_id.currency_id')
    record_ids = fields.Many2many('sv.retention.record', string="Retenciones")
    partner_id = fields.Many2one('res.partner', string="Contacto")
    employee_id = fields.Many2one('hr.employee', string="Empleado")
    tax_classification = fields.Selection(TAX_CLASSIFICATIONS, string="Clasificación tributaria")

    domicile = fields.Selection(DOMICILE, string="A. Domicilio")
    country_code = fields.Char(string="B. País")
    beneficiary_name = fields.Char(string="C. Nombre o razón social")
    nit = fields.Char(string="D. NIT/NIF")
    dui = fields.Char(string="E. DUI")
    income_code = fields.Char(string="F. Código de ingreso")
    base_amount = fields.Monetary(string="G. Monto devengado")
    bonus_amount = fields.Monetary(string="H. Bonificaciones y gratificaciones")
    amount = fields.Monetary(string="I. Impuesto retenido")
    aguinaldo_exempt = fields.Monetary(string="J. Aguinaldo exento")
    aguinaldo_taxed = fields.Monetary(string="K. Aguinaldo gravado")
    afp_amount = fields.Monetary(string="L. AFP")
    isss_amount = fields.Monetary(string="M. ISSS")
    inpep_amount = fields.Monetary(string="N. INPEP")
    ipsfa_amount = fields.Monetary(string="O. IPSFA")
    cefafa_amount = fields.Monetary(string="P. CEFAFA")
    bienestar_amount = fields.Monetary(string="Q. Bienestar Magisterial")
    isss_ivm_amount = fields.Monetary(string="R. ISSS IVM")
    operation_type = fields.Selection(OPERATION_TYPES, string="S. Tipo de operación")
    f14_classification = fields.Selection(CLASSIFICATIONS, string="T. Clasificación")
    sector = fields.Selection(SECTORS, string="U. Sector")
    cost_type = fields.Selection(COST_TYPES, string="V. Tipo de costo/gasto")
    period_code = fields.Char(string="W. Período")
