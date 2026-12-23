# -*- coding: utf-8 -*-
"""Reporte PDF de cheques emitidos (Facturación / Informes / Administración).

Por banco (diario): toma los pagos con método de pago Cheque hechos en ese diario y los asientos
contables marcados como Cheque que estén en ese diario o que muevan su cuenta de banco (asientos hechos
en otro diario, p. ej. Varios). No repite los asientos que vienen de un pago ya incluido. Los datos salen de los mismos métodos del voucher.
"""
from odoo import fields, models
from odoo.exceptions import UserError


class sv_accounting_reporte_cheques(models.TransientModel):
    _name = 'sv_accounting.reporte_cheques'
    _description = 'Reporte de cheques emitidos'

    journal_id = fields.Many2one('account.journal', string="Banco", required=True,
                                 domain="[('type', '=', 'bank')]")
    fecha_desde = fields.Date("Desde", required=True,
                              default=lambda self: fields.Date.context_today(self).replace(day=1))
    fecha_hasta = fields.Date("Hasta", required=True, default=fields.Date.context_today)

    def _cheques(self):
        """Lista de cheques del período, ordenada por fecha y número: dicts con fecha, numero,
        pagar_a, concepto, total y moneda."""
        self.ensure_one()
        companias = self.env.companies.ids
        pagos = self.env['account.payment'].search([
            ('company_id', 'in', companias),
            ('journal_id', '=', self.journal_id.id),
            ('payment_type', '=', 'outbound'),
            ('state', 'not in', ('draft', 'rejected')),
            ('date', '>=', self.fecha_desde),
            ('date', '<=', self.fecha_hasta),
        ]).filtered('es_cheque')
        cuenta_banco = self.journal_id.default_account_id
        asientos = self.env['account.move'].search([
            ('company_id', 'in', companias),
            ('cheque', '=', True),
            '|', ('journal_id', '=', self.journal_id.id),
            ('line_ids.account_id', '=', cuenta_banco.id or 0),
            ('state', 'in', ('posted', 'cancel')),
            ('date', '>=', self.fecha_desde),
            ('date', '<=', self.fecha_hasta),
        ]).filtered(lambda m: m.origin_payment_id not in pagos)
        cheques = [{
            'fecha': doc.date,
            'numero': doc._voucher_numero_cheque(),
            'pagar_a': doc._voucher_a_favor_de(),
            'concepto': doc._voucher_concepto(),
            'total': doc._voucher_importe(),
            'moneda': doc.currency_id or doc.company_id.currency_id,
            # Pago 'canceled' o asiento 'cancel': se lista marcado como anulado y no suma al total
            'anulado': doc.state in ('canceled', 'cancel'),
        } for doc in list(pagos) + list(asientos)]
        return sorted(cheques, key=lambda c: (c['fecha'], c['numero'] or ''))

    def action_imprimir(self):
        self.ensure_one()
        if self.fecha_desde > self.fecha_hasta:
            raise UserError("La fecha 'Desde' no puede ser mayor que la fecha 'Hasta'.")
        return self.env.ref('sv_accounting.action_report_cheques_emitidos').report_action(self)
