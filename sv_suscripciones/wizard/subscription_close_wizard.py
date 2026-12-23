# -*- coding: utf-8 -*-
# Part of the Codfy module suite for Odoo. See LICENSE file for full terms.
# Copyright (C) 2026 Codfy (https://www.codfy.mx)
# License: LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0).
from odoo import fields, models


class SubscriptionCloseWizard(models.TransientModel):
    _name = 'sv.subscription.close.wizard'
    _description = 'Asistente de cierre de suscripción'

    order_id = fields.Many2one('sale.order', string="Suscripción", required=True)
    close_reason_id = fields.Many2one(
        'sale.order.close.reason', string="Razón de cierre", required=True)
    end_date = fields.Date(
        string="Fecha de cierre", required=True,
        default=lambda self: fields.Date.context_today(self))

    def action_close(self):
        self.ensure_one()
        self.order_id._subscription_set_closed(
            close_reason=self.close_reason_id, end_date=self.end_date)
        return {'type': 'ir.actions.act_window_close'}
