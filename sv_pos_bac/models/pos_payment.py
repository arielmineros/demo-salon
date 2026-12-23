# -*- coding: utf-8 -*-
from odoo import fields, models


class PosPayment(models.Model):
    _inherit = "pos.payment"

    # Número de factura enviado al datáfono en la venta; la anulación lo vuelve a necesitar.
    bac_invoice = fields.Char(string="Factura BAC", readonly=True, copy=False)
