# -*- coding: utf-8 -*-
# Part of the Codfy module suite for Odoo. See LICENSE file for full terms.
# Copyright (C) 2026 Codfy (https://www.codfy.mx)
# License: LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0).
from odoo import _, api, fields, models
from odoo.tools.date_utils import get_timedelta


class SaleSubscriptionPlan(models.Model):
    """Recurring billing plan: how often a subscription is invoiced and which
    self-service actions the customer is allowed to perform on the portal."""
    _name = 'sale.subscription.plan'
    _description = 'Plan de suscripción'
    _order = 'sequence, id'

    active = fields.Boolean(default=True)
    name = fields.Char(string="Nombre", translate=True, required=True, default="Mensual")
    sequence = fields.Integer(default=10)
    company_id = fields.Many2one('res.company', string="Compañía")

    # --- Billing period (use the `billing_period` property for the timedelta) ---
    billing_period_value = fields.Integer(
        string="Periodo de facturación", required=True, default=1)
    billing_period_unit = fields.Selection(
        [("week", "Semanas"), ("month", "Meses"), ("year", "Años")],
        string="Unidad", required=True, default='month')
    billing_period_display = fields.Char(
        string="Periodicidad", compute='_compute_billing_period_display')

    # Align all invoices to the first day of each billing period.
    billing_first_day = fields.Boolean(
        string="Alinear al inicio del periodo", default=False,
        help="Alinea todas las facturas de la suscripción al primer día de cada periodo.")

    # --- Self-service (customer portal) ---
    user_closable = fields.Boolean(
        string="El cliente puede cancelar", default=False,
        help="Permite que el cliente cierre su suscripción desde el portal.")
    user_extend = fields.Boolean(
        string="El cliente puede renovar", default=False,
        help="Permite que el cliente genere una cotización de renovación de su suscripción.")
    user_quantity = fields.Boolean(
        string="El cliente puede agregar productos", default=False,
        help="Permite que el cliente cree una cotización de venta adicional para ajustar "
             "las cantidades de su suscripción.")
    user_closable_options = fields.Selection(
        [("at_date", "En la fecha"), ("end_of_period", "Al final del periodo")],
        string="Opción de cierre", required=True, default='at_date')

    # --- Invoicing ---
    auto_close_limit = fields.Integer(
        string="Cierre automático (días)", default=15,
        help="Las suscripciones con el pago vencido (p. ej. el cobro automático falla "
             "de forma continua) se cerrarán automáticamente después de estos días.")
    auto_close_limit_display = fields.Char(
        string="Cierre automático tras", compute="_compute_auto_close_limit_display")
    invoice_mail_template_id = fields.Many2one(
        'mail.template', string="Plantilla de correo de factura",
        domain=[('model', '=', 'account.move')],
        default=lambda self: self.env.ref('account.email_template_edi_invoice', raise_if_not_found=False),
        help="Plantilla usada para enviar la factura por correo automáticamente.\n"
             "Déjala vacía si no quieres enviar el correo automático.")

    # --- UX ---
    active_subs_count = fields.Integer(
        string="Suscripciones activas", compute="_compute_active_subs_count")

    _sql_constraints = [
        ('check_billing_period_value',
         'CHECK(billing_period_value > 0)',
         "El periodo de facturación debe ser un número positivo."),
    ]

    @property
    def billing_period(self):
        """Return the billing period as a relativedelta (or False)."""
        if not self.billing_period_unit or not self.billing_period_value:
            return False
        return get_timedelta(self.billing_period_value, self.billing_period_unit)

    @api.depends_context('lang')
    @api.depends('billing_period_value', 'billing_period_unit')
    def _compute_billing_period_display(self):
        labels = {'week': (_('1 semana'), _('%s semanas')),
                  'month': (_('1 mes'), _('%s meses')),
                  'year': (_('1 año'), _('%s años'))}
        for plan in self:
            value = plan.billing_period_value
            singular, plural = labels.get(plan.billing_period_unit, ('', '%s'))
            plan.billing_period_display = singular if value == 1 else plural % value

    @api.depends('auto_close_limit')
    def _compute_auto_close_limit_display(self):
        for plan in self:
            plan.auto_close_limit_display = _('%s días', plan.auto_close_limit)

    def _compute_active_subs_count(self):
        groups = dict(self.env['sale.order']._read_group(
            [('plan_id', 'in', self.ids), ('is_subscription', '=', True),
             ('subscription_state', 'in', ['3_progress', '4_paused'])],
            ['plan_id'], ['__count'],
        ))
        for plan in self:
            plan.active_subs_count = groups.get(plan, 0)

    def action_open_active_subs(self):
        self.ensure_one()
        return {
            'name': _('Suscripciones'),
            'type': 'ir.actions.act_window',
            'res_model': 'sale.order',
            'view_mode': 'list,form',
            'domain': [('plan_id', '=', self.id), ('is_subscription', '=', True),
                       ('subscription_state', 'in', ['3_progress', '4_paused'])],
            'context': {'create': False},
        }
