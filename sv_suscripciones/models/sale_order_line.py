# -*- coding: utf-8 -*-
# Part of the Codfy module suite for Odoo. See LICENSE file for full terms.
# Copyright (C) 2026 Codfy (https://www.codfy.mx)
# License: LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0).
from odoo import api, fields, models


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    # --- Keep the subscription MRR logs in sync with line edits ---
    @api.model_create_multi
    def create(self, vals_list):
        order_ids = [v['order_id'] for v in vals_list if v.get('order_id')]
        orders = self.env['sale.order'].browse(set(order_ids))
        before = orders._mrr_snapshot()
        lines = super().create(vals_list)
        lines.order_id._log_mrr_change(before)
        return lines

    def write(self, vals):
        orders = self.order_id
        before = orders._mrr_snapshot()
        res = super().write(vals)
        orders._log_mrr_change(before)
        return res

    def unlink(self):
        orders = self.order_id
        before = orders._mrr_snapshot()
        res = super().unlink()
        orders.exists()._log_mrr_change(before)
        return res

    # Mirror of the product flag so the order can detect recurring lines and the
    # views can highlight them without crossing into product.product each time.
    recurring_invoice = fields.Boolean(
        related='product_id.recurring_invoice', store=True, string="Recurrente")

    @api.depends('recurring_invoice', 'price_subtotal')
    def _compute_recurring_subtotal(self):
        for line in self:
            line.recurring_subtotal = line.price_subtotal if line.recurring_invoice else 0.0

    recurring_subtotal = fields.Monetary(
        compute='_compute_recurring_subtotal', string="Subtotal recurrente")
