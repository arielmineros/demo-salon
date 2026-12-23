# -*- coding: utf-8 -*-
import calendar
from datetime import date

from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError

from .common import MONTHS


class SvRetentionPeriod(models.Model):
    _name = 'sv.retention.period'
    _description = 'Período fiscal de retenciones de renta'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'year desc, month desc'
    _check_company_auto = True

    name = fields.Char(string="Período", compute='_compute_name', store=True)
    company_id = fields.Many2one('res.company', string="Compañía", required=True, index=True,
                                 default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    year = fields.Integer(string="Año", required=True, default=lambda self: fields.Date.context_today(self).year)
    month = fields.Selection(MONTHS, string="Mes", required=True,
                             default=lambda self: str(fields.Date.context_today(self).month))
    date_from = fields.Date(string="Fecha inicial", compute='_compute_dates', store=True)
    date_to = fields.Date(string="Fecha final", compute='_compute_dates', store=True)
    state = fields.Selection(
        [('draft', 'Abierto'), ('validated', 'Validado'), ('presented', 'Presentado')],
        string="Estado", default='draft', required=True, tracking=True, copy=False)
    record_ids = fields.One2many('sv.retention.record', 'period_id', string="Retenciones")
    record_count = fields.Integer(string="Cantidad de retenciones", compute='_compute_totals')
    total_base = fields.Monetary(string="Total de bases imponibles", compute='_compute_totals')
    total_amount = fields.Monetary(string="Total retenido", compute='_compute_totals')
    validation_date = fields.Datetime(string="Fecha de validación", readonly=True, copy=False, tracking=True)
    presentation_date = fields.Date(string="Fecha de presentación", readonly=True, copy=False, tracking=True)
    user_id = fields.Many2one('res.users', string="Responsable", default=lambda self: self.env.user, tracking=True)
    validation_log = fields.Text(string="Resultado de la validación", readonly=True, copy=False)
    f14_ids = fields.One2many('sv.retention.f14', 'period_id', string="Declaración F-14")

    _sql_constraints = [
        ('period_unique', 'unique(company_id, year, month)', "Ya existe ese período para la compañía."),
    ]

    @api.depends('year', 'month')
    def _compute_name(self):
        for period in self:
            period.name = "%02d/%s" % (int(period.month or 0), period.year or '')

    @api.depends('year', 'month')
    def _compute_dates(self):
        for period in self:
            if period.year and period.month:
                month = int(period.month)
                period.date_from = date(period.year, month, 1)
                period.date_to = date(period.year, month, calendar.monthrange(period.year, month)[1])
            else:
                period.date_from = period.date_to = False

    @api.depends('record_ids.base_amount', 'record_ids.amount', 'record_ids.state')
    def _compute_totals(self):
        for period in self:
            records = period.record_ids.filtered(lambda r: r.state != 'cancel')
            period.record_count = len(records)
            period.total_base = sum(records.mapped('base_amount'))
            period.total_amount = sum(records.mapped('amount'))

    @api.constrains('year')
    def _check_year(self):
        for period in self:
            if not 2000 <= period.year <= 2100:
                raise ValidationError(_("Año inválido."))

    # ---------------------------------------------------------------------------------------------
    def _sv_candidate_domain(self):
        self.ensure_one()
        return [
            ('company_id', '=', self.company_id.id),
            ('date', '>=', self.date_from),
            ('date', '<=', self.date_to),
            ('period_id', '=', False),
            ('state', 'in', ('confirmed', 'posted')),
        ]

    def action_load_records(self):
        """Incluye en el período las retenciones confirmadas o contabilizadas del mes que no estén en otro."""
        for period in self:
            if period.state != 'draft':
                raise UserError(_("El período %s no está abierto.", period.name))
            records = self.env['sv.retention.record'].search(period._sv_candidate_domain())
            records._sv_system().write({'period_id': period.id, 'state': 'included'})
            drafts = self.env['sv.retention.record'].search_count([
                ('company_id', '=', period.company_id.id), ('date', '>=', period.date_from),
                ('date', '<=', period.date_to), ('state', '=', 'draft')])
            message = _("Se incluyeron %s retenciones.", len(records))
            if drafts:
                message += " " + _("Quedan %s en borrador sin incluir.", drafts)
            period.message_post(body=message)
        return True

    def action_remove_records(self):
        """Saca del período (abierto) todas sus retenciones para volver a cargarlas."""
        for period in self:
            if period.state != 'draft':
                raise UserError(_("El período %s no está abierto.", period.name))
            records = period.record_ids
            included = records.filtered(lambda r: r.state == 'included')
            included.filtered('move_id')._sv_system().write({'period_id': False, 'state': 'posted'})
            (included - included.filtered('move_id'))._sv_system().write({'period_id': False, 'state': 'confirmed'})
            records.filtered(lambda r: r.state == 'cancel')._sv_system().write({'period_id': False})
        return True

    def _sv_validate(self):
        """(errores, advertencias) de las retenciones del período."""
        self.ensure_one()
        errors, warnings = [], []
        records = self.record_ids.filtered(lambda r: r.state != 'cancel')
        if not records:
            errors.append(_("El período no tiene retenciones."))
        for record in records:
            record_errors, record_warnings = record._sv_validation_messages()
            errors += ["%s: %s" % (record.name, e) for e in record_errors]
            warnings += ["%s: %s" % (record.name, w) for w in record_warnings]
            if record.state == 'included' and not record.move_id:
                warnings.append(_("%s: no está contabilizada.", record.name))
        pending = self.env['sv.retention.record'].search(self._sv_candidate_domain())
        if pending:
            warnings.append(_("Hay %s retenciones del mes sin incluir: use 'Cargar retenciones'.", len(pending)))
        return errors, warnings

    def action_validate(self):
        for period in self:
            if period.state != 'draft':
                raise UserError(_("El período %s no está abierto.", period.name))
            errors, warnings = period._sv_validate()
            log = []
            if errors:
                log += [_("ERRORES:")] + ["- %s" % e for e in errors]
            if warnings:
                log += [_("ADVERTENCIAS:")] + ["- %s" % w for w in warnings]
            period.validation_log = "\n".join(log) or _("Sin observaciones.")
            if errors:
                # Se guarda el resultado y se avisa; el período sigue abierto.
                return {
                    'type': 'ir.actions.client', 'tag': 'display_notification',
                    'params': {'title': _("El período tiene errores"), 'type': 'danger', 'sticky': True,
                               'message': _("Revise 'Resultado de la validación' (%s errores).", len(errors)),
                               'next': {'type': 'ir.actions.act_window_close'}},
                }
            period.write({'state': 'validated', 'validation_date': fields.Datetime.now(),
                          'user_id': self.env.user.id})
        return True

    def action_reopen(self):
        """Solo administradores. Devuelve el período (y su F-14) a abierto, dejando constancia."""
        if not self.env.user.has_group('sv_retenciones_renta.group_sv_retention_manager'):
            raise UserError(_("Solo un administrador de retenciones puede reabrir un período."))
        for period in self:
            previous = dict(period._fields['state'].selection).get(period.state)
            period.record_ids.filtered(lambda r: r.state in ('declared', 'paid'))._sv_system().write(
                {'state': 'included'})
            period.f14_ids._sv_set_draft()
            period.write({'state': 'draft', 'validation_date': False, 'presentation_date': False})
            period.message_post(body=_("Período reabierto por %(user)s (estaba %(state)s).",
                                       user=self.env.user.name, state=previous))
        return True

    def action_view_records(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('sv_retenciones_renta.action_sv_retention_record')
        action['domain'] = [('period_id', '=', self.id)]
        action['context'] = {'create': False, 'search_default_group_type': 1}
        return action

    def action_print_monthly(self):
        records = self.record_ids.filtered(lambda r: r.state != 'cancel')
        return self.env.ref('sv_retenciones_renta.action_report_retention_monthly').report_action(records)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_closed(self):
        for period in self:
            if period.state != 'draft' or period.record_ids:
                raise UserError(_("Solo se eliminan períodos abiertos y sin retenciones (%s).", period.name))
