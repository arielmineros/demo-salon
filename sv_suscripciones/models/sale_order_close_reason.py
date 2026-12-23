# -*- coding: utf-8 -*-
# Part of the Codfy module suite for Odoo. See LICENSE file for full terms.
# Copyright (C) 2026 Codfy (https://www.codfy.mx)
# License: LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0).
from odoo import fields, models


class SaleOrderCloseReason(models.Model):
    """Reason why a subscription was cancelled (churn analysis)."""
    _name = 'sale.order.close.reason'
    _description = 'Razón de cierre de suscripción'
    _order = 'sequence, id'

    name = fields.Char(string="Razón", required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
