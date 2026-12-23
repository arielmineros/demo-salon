# -*- coding: utf-8 -*-
# Part of the Codfy module suite for Odoo. See LICENSE file for full terms.
# Copyright (C) 2026 Codfy (https://www.codfy.mx)
# License: LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0).
from odoo import _, api, fields, models

EVENT_TYPES = [
    ('0_creation', 'Nueva suscripción'),
    ('1_expansion', 'Expansión'),
    ('15_contraction', 'Contracción'),
    ('3_churn', 'Cancelación'),
]


class SaleOrderLog(models.Model):
    """One row per MRR-changing event of a subscription. Feeds the MRR / churn
    reports (pivot & graph)."""
    _name = 'sale.order.log'
    _description = 'Registro de suscripción (MRR)'
    _order = 'event_date desc, id desc'

    order_id = fields.Many2one(
        'sale.order', string="Suscripción", required=True, ondelete='cascade',
        index=True, readonly=True)
    event_date = fields.Date(
        string="Fecha del evento", required=True, index=True,
        default=fields.Date.context_today)
    event_type = fields.Selection(
        EVENT_TYPES, string="Tipo de evento", required=True, readonly=True, index=True)
    recurring_monthly = fields.Monetary(
        string="MRR", required=True, readonly=True,
        help="MRR de la suscripción después de este evento.")
    amount_signed = fields.Monetary(
        string="Variación de MRR", required=True, readonly=True,
        help="Cambio en el MRR provocado por este evento (positivo o negativo).")

    # Stored related fields so the reports can group/filter quickly.
    currency_id = fields.Many2one(related='order_id.currency_id', store=True, readonly=True)
    plan_id = fields.Many2one(related='order_id.plan_id', store=True, readonly=True)
    partner_id = fields.Many2one(related='order_id.partner_id', store=True, readonly=True)
    company_id = fields.Many2one(related='order_id.company_id', store=True, readonly=True)
    user_id = fields.Many2one(related='order_id.user_id', store=True, readonly=True)
    team_id = fields.Many2one(related='order_id.team_id', store=True, readonly=True)

    def _compute_display_name(self):
        for log in self:
            log.display_name = _("Registro de MRR #%s", log.id)
