# -*- coding: utf-8 -*-
from odoo import fields, models


class sv_accounting_partner_bank(models.Model):
    """Tipo de cuenta de la cuenta bancaria del contacto (se imprime en el recibo de pago)."""
    _inherit = 'res.partner.bank'

    tipo_cuenta = fields.Selection(
        [('ahorro', 'Ahorro'), ('corriente', 'Corriente')],
        string="Tipo de cuenta")
