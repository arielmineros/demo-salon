# -*- coding: utf-8 -*-
"""Retenciones de renta en las compras.

La retención se reconoce al publicar la factura del proveedor: el art. 156 y siguientes del Código
Tributario obligan a retener a quien pague *o acredite* la renta, y la factura publicada acredita el
monto al proveedor (cuenta por pagar). El impuesto de ISR de la factura ya hace el asiento (debe cuenta
por pagar / haber ISR por pagar): aquí solo se registra y se enlaza, sin otro asiento ni tocar pagos
o conciliaciones. Cuando la retención se decide después (al pagar), se registra como retención manual
con su propio asiento conciliado con la factura (ver sv.retention.record).
"""
from odoo import api, fields, models, _
from odoo.exceptions import UserError

from .common import PROTECTED_STATES

_PURCHASE_TYPES = ('in_invoice', 'in_refund')


class AccountMove(models.Model):
    _inherit = 'account.move'

    sv_retention_ids = fields.One2many('sv.retention.record', 'invoice_id', string="Retenciones de renta")
    sv_retention_count = fields.Integer(string="Retenciones", compute='_compute_sv_retention_count')

    @api.depends('sv_retention_ids')
    def _compute_sv_retention_count(self):
        for move in self:
            move.sv_retention_count = len(move.sv_retention_ids)

    @api.model
    def _sv_is_income_tax(self, tax, company):
        group = tax.tax_group_id
        return bool(
            (group.code or '').lower() == 'isr'
            or (company.tax_group_isr_id and group == company.tax_group_isr_id)
            or self.env['sv.retention.type'].sudo().search_count([('tax_ids', 'in', tax.id)], limit=1)
        )

    def _sv_income_tax_lines(self):
        self.ensure_one()
        return self.line_ids.filtered(
            lambda l: l.display_type == 'tax' and l.tax_line_id
            and self._sv_is_income_tax(l.tax_line_id, self.company_id))

    def _sv_retention_values(self, line):
        """Valores de la retención para una línea de impuesto de ISR de la compra."""
        self.ensure_one()
        Record = self.env['sv.retention.record']
        tax = line.tax_line_id
        rtype = self.env['sv.retention.type'].search([
            ('tax_ids', 'in', tax.id), ('company_id', 'in', (False, self.company_id.id))], limit=1)
        # Compra: el ISR es un crédito (balance negativo) y el retenido es positivo; en una nota de
        # crédito es al revés y la retención resta.
        amount = -line.balance
        base = abs(line.tax_base_amount) * (1 if amount >= 0 else -1)
        values = {
            'company_id': self.company_id.id,
            'origin': 'invoice',
            'partner_id': self.partner_id.commercial_partner_id.id,
            'invoice_id': self.id,
            'move_line_id': line.id,
            'move_id': self.id,
            'date': self.date,
            'retention_type_id': rtype.id,
            'base_amount': base,
            'amount': amount,
            'rate': abs(tax.amount) if tax.amount_type == 'percent' else 0.0,
            'state': 'posted',
        }
        if rtype:
            values.update({k: v for k, v in Record._sv_type_defaults(rtype, self.date).items()
                           if v and k != 'rate'})
            values['liability_account_id'] = line.account_id.id
        values.update(Record._sv_partner_beneficiary_values(self.partner_id))
        # Columnas S-V: las de la compra (sv_fe) tienen prioridad sobre las del tipo.
        for field_name, move_field in (('operation_type', 'tipo_operaciondte_compras'),
                                       ('f14_classification', 'clasificacion'),
                                       ('sector', 'sector'),
                                       ('cost_type', 'tipo_costo_gasto')):
            if self[move_field]:
                values[field_name] = self[move_field]
        return values

    def _sv_sync_income_tax_retentions(self):
        """Crea la retención de cada línea de ISR de las compras publicadas que aún no la tenga."""
        Record = self.env['sv.retention.record'].sudo()
        for move in self.filtered(lambda m: m.move_type in _PURCHASE_TYPES and m.state == 'posted'):
            lines = move._sv_income_tax_lines()
            if not lines:
                continue
            existing = Record.search([('move_line_id', 'in', lines.ids), ('state', '!=', 'cancel')])
            new_lines = lines - existing.mapped('move_line_id')
            if new_lines:
                records = Record.create([move._sv_retention_values(line) for line in new_lines])
                move.message_post(body=_("Retenciones de renta registradas: %s", ", ".join(records.mapped('name'))))

    def _post(self, soft=True):
        posted = super()._post(soft=soft)
        posted._sv_sync_income_tax_retentions()
        return posted

    def _sv_release_retentions(self):
        """Antes de pasar a borrador o cancelar: anula las retenciones de la compra. Si alguna ya está en
        una declaración, no se permite (habría que reabrir el período)."""
        records = self.sudo().sv_retention_ids.filtered(lambda r: r.state != 'cancel')
        declared = records.filtered(lambda r: r.state in PROTECTED_STATES)
        if declared:
            raise UserError(_(
                "La compra tiene retenciones de renta ya incluidas en una declaración (%s). Un administrador "
                "de retenciones debe reabrir el período antes de modificarla.", ", ".join(declared.mapped('name'))))
        manual = records.filtered(lambda r: r.origin == 'manual')
        if manual:
            raise UserError(_(
                "La compra tiene retenciones manuales (%s): cancélelas primero (revierte su asiento).",
                ", ".join(manual.mapped('name'))))
        if records:
            records._sv_system().action_cancel()

    def button_draft(self):
        self.filtered(lambda m: m.move_type in _PURCHASE_TYPES)._sv_release_retentions()
        return super().button_draft()

    def button_cancel(self):
        self.filtered(lambda m: m.move_type in _PURCHASE_TYPES)._sv_release_retentions()
        return super().button_cancel()

    def action_sv_view_retentions(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('sv_retenciones_renta.action_sv_retention_record')
        action['domain'] = [('invoice_id', '=', self.id)]
        action['context'] = {'default_invoice_id': self.id, 'default_partner_id': self.partner_id.id,
                             'default_company_id': self.company_id.id}
        return action
