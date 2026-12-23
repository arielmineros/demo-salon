# -*- coding: utf-8 -*-
"""Reporte PDF de pagos a proveedores (Facturación / Proveedores)."""
from odoo import fields, models
from odoo.exceptions import UserError


def _es_transferencia(metodo_linea):
    """El método de pago es Transferencia: su nombre (o el del método base) dice 'transfer'."""
    nombres = ' '.join(filter(None, [metodo_linea.name, metodo_linea.payment_method_id.name])).lower()
    return 'transfer' in nombres


class sv_accounting_reporte_pagos_proveedor(models.TransientModel):
    _name = 'sv_accounting.reporte_pagos_proveedor'
    _description = 'Reporte de pagos a proveedores'

    fecha_desde = fields.Date("Desde", required=True,
                              default=lambda self: fields.Date.context_today(self).replace(day=1))
    fecha_hasta = fields.Date("Hasta", required=True, default=fields.Date.context_today)
    journal_id = fields.Many2one('account.journal', string="Diario de pago",
                                 domain="[('type', 'in', ('bank', 'cash'))]",
                                 help="Vacío: todos los diarios de banco y efectivo.")
    partner_id = fields.Many2one('res.partner', string="Proveedor",
                                 help="Vacío: todos los proveedores.")

    def _pagos(self):
        """Pagos a proveedores por Transferencia (salientes, no borrador ni cancelados) del período,
        por fecha y número."""
        self.ensure_one()
        dominio = [
            ('company_id', 'in', self.env.companies.ids),
            ('partner_type', '=', 'supplier'),
            ('payment_type', '=', 'outbound'),
            ('state', 'not in', ('draft', 'canceled', 'rejected')),
            ('date', '>=', self.fecha_desde),
            ('date', '<=', self.fecha_hasta),
        ]
        if self.journal_id:
            dominio.append(('journal_id', '=', self.journal_id.id))
        if self.partner_id:
            dominio.append(('partner_id', 'child_of', self.partner_id.commercial_partner_id.id))
        pagos = self.env['account.payment'].search(dominio, order='date, name, id')
        return pagos.filtered(lambda p: _es_transferencia(p.payment_method_line_id))

    def action_imprimir(self):
        self.ensure_one()
        if self.fecha_desde > self.fecha_hasta:
            raise UserError("La fecha 'Desde' no puede ser mayor que la fecha 'Hasta'.")
        return self.env.ref('sv_accounting.action_report_pagos_proveedor').report_action(self)
