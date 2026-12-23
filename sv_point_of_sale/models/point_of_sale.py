import logging
from datetime import datetime
from markupsafe import Markup
from itertools import groupby
from collections import defaultdict
from random import randrange
from pprint import pformat

import psycopg2
import pytz

from odoo import api, fields, models, tools, _, Command
from odoo.tools import float_is_zero, float_round, float_repr, float_compare, formatLang
from odoo.exceptions import ValidationError, UserError
from odoo.osv.expression import AND
import base64

class PosOrder(models.Model):
    _inherit = 'pos.order'

    def crear_factura_pos(self):
        if len(self.company_id) > 1:
            raise UserError(_("You cannot invoice orders belonging to different companies."))
        self.write({'to_invoice': True})
        if self.company_id.anglo_saxon_accounting and self.session_id.update_stock_at_closing and self.session_id.state != 'closed':
            self._create_order_picking()
        return self._generate_pos_order_invoice2()
    
    
    @api.model
    def _prepare_invoice_vals(self):
        vals = super(PosOrder, self)._prepare_invoice_vals()
        self.ensure_one()
        
        documento = None
        if self.session_id.config_id:
            documentos = self.session_id.config_id.facturas_pos
            print('documentos', documentos)
            if self.ccf:
                documento_filtrado = documentos.filtered(lambda d: d.fe_tipo_doc_id.codigo == '03')
                documento = documento_filtrado[0].id if documento_filtrado else None
            else:
                documento_filtrado = documentos.filtered(lambda d: d.fe_tipo_doc_id.codigo == '01')
                documento = documento_filtrado[0].id if documento_filtrado else None
        
        vals['tipo_documento_id'] = documento
        
        return vals
    
    def _create_invoice(self, move_vals):
        invoice = super(PosOrder, self)._create_invoice(move_vals)
        if invoice.state== 'posted': 
            #invoice.cambiar_cuentas() 
            invoice.generar_solo_fe()
        return invoice
    
    
    # def _generate_pos_order_invoice2(self):
    #     moves = self.env['account.move']

    #     for order in self:
    #         # Force company for all SUPERUSER_ID action
    #         if order.account_move:
    #             moves += order.account_move
    #             continue

    #         if not order.partner_id:
    #             raise UserError(_('Please provide a partner for the sale.'))
    #         print('**************************************************************************************************************************')
    #         print(order.read())
    #         print('ccf', order.ccf)
    #         print('---------------------------------------------------------')
    #         move_vals = order._prepare_invoice_vals2()
    #         new_move = order._create_invoice2(move_vals)

    #         order.state = 'invoiced'
    #         new_move.sudo().with_company(order.company_id).with_context(**order._get_invoice_post_context())._post()

    #         moves += new_move
    #         payment_moves = order._apply_invoice_payments(order.session_id.state == 'closed')

    #         if self.env.context.get('generate_pdf', True):
    #             new_move.with_context(skip_invoice_sync=True)._generate_and_send()

    #         if order.session_id.state == 'closed':  # If the session isn't closed this isn't needed.
    #             # If a client requires the invoice later, we need to revers the amount from the closing entry, by making a new entry for that.
    #             order._create_misc_reversal_move(payment_moves)

    #     if not moves:
    #         return {}

    #     return {
    #         'name': _('Customer Invoice'),
    #         'view_mode': 'form',
    #         'view_id': self.env.ref('account.view_move_form').id,
    #         'res_model': 'account.move',
    #         'context': "{'move_type':'out_invoice'}",
    #         'type': 'ir.actions.act_window',
    #         'target': 'current',
    #         'res_id': moves and moves.ids[0] or False,
    #     }
    # def _create_invoice2(self, move_vals):
    #     self.ensure_one()
    #     invoice = self.env['account.move'].sudo()\
    #         .with_company(self.company_id)\
    #         .with_context(default_move_type=move_vals['move_type'], linked_to_pos=True)\
    #         .create(move_vals)

    #     if self.config_id.cash_rounding:
    #         line_ids_commands = []
    #         rate = invoice.invoice_currency_rate
    #         sign = invoice.direction_sign
    #         amount_paid = (-1 if self.amount_total < 0.0 else 1) * self.amount_paid
    #         difference_currency = sign * (amount_paid - invoice.amount_total)
    #         difference_balance = invoice.company_currency_id.round(difference_currency / rate) if rate else 0.0
    #         if not self.currency_id.is_zero(difference_currency):
    #             rounding_line = invoice.line_ids.filtered(lambda line: line.display_type == 'rounding' and not line.tax_line_id)
    #             if rounding_line:
    #                 line_ids_commands.append(Command.update(rounding_line.id, {
    #                     'amount_currency': rounding_line.amount_currency + difference_currency,
    #                     'balance': rounding_line.balance + difference_balance,
    #                 }))
    #             else:
    #                 if difference_currency > 0.0:
    #                     account = invoice.invoice_cash_rounding_id.loss_account_id
    #                 else:
    #                     account = invoice.invoice_cash_rounding_id.profit_account_id
    #                 line_ids_commands.append(Command.create({
    #                     'name': invoice.invoice_cash_rounding_id.name,
    #                     'amount_currency': difference_currency,
    #                     'balance': difference_balance,
    #                     'currency_id': invoice.currency_id.id,
    #                     'display_type': 'rounding',
    #                     'account_id': account.id,
    #                 }))
    #             existing_terms_line = invoice.line_ids\
    #                 .filtered(lambda line: line.display_type == 'payment_term')\
    #                 .sorted(lambda line: -abs(line.amount_currency))[:1]
    #             line_ids_commands.append(Command.update(existing_terms_line.id, {
    #                 'amount_currency': existing_terms_line.amount_currency - difference_currency,
    #                 'balance': existing_terms_line.balance - difference_balance,
    #             }))
    #             with self.env['account.move']._check_balanced({'records': invoice}):
    #                 invoice.with_context(skip_invoice_sync=True).line_ids = line_ids_commands
    #     invoice.message_post(body=_("This invoice has been created from the point of sale session: %s", self._get_html_link()))
    #     return invoice

    # def _prepare_invoice_vals2(self):
    #         self.ensure_one()
    #         timezone = pytz.timezone(self._context.get('tz') or self.env.user.tz or 'UTC')
    #         invoice_date = fields.Datetime.now() if self.session_id.state == 'closed' else self.date_order
    #         pos_refunded_invoice_ids = []
    #         for orderline in self.lines:
    #             if orderline.refunded_orderline_id and orderline.refunded_orderline_id.order_id.account_move:
    #                 pos_refunded_invoice_ids.append(orderline.refunded_orderline_id.order_id.account_move.id)
            
    #         documento = self.env['odoosv.fiscal.document'].search([('name', '=', 'COMPROBANTE DE CRÉDITO FISCAL')], limit=1)
            


    #         vals = {
    #             'invoice_origin': self.name,
    #             'pos_refunded_invoice_ids': pos_refunded_invoice_ids,
    #             'pos_order_ids': self.ids,
    #             'journal_id': self.session_id.config_id.invoice_journal_id.id,
    #             'move_type': 'out_invoice' if self.amount_total >= 0 else 'out_refund',
    #             'ref': self.name,
    #             'partner_id': self.partner_id.address_get(['invoice'])['invoice'],
    #             'partner_bank_id': self._get_partner_bank_id(),
    #             'currency_id': self.currency_id.id,
    #             'invoice_user_id': self.user_id.id,
    #             'invoice_date': invoice_date.astimezone(timezone).date(),
    #             'fiscal_position_id': self.fiscal_position_id.id,
    #             'invoice_line_ids': self._prepare_invoice_lines(),
    #             'invoice_payment_term_id': False,
    #             'invoice_cash_rounding_id': self.config_id.rounding_method.id,
    #             'tipo_documento_id': documento.id ,

    #         }
    #         #raise ValidationError(_(pformat(vals)))
    #         if self.refunded_order_id.account_move:
    #             vals['ref'] = _('Reversal of: %s', self.refunded_order_id.account_move.name)
    #             vals['reversed_entry_id'] = self.refunded_order_id.account_move.id
    #         if self.floating_order_name:
    #             vals.update({'narration': self.floating_order_name})
    #         return vals

    
   
    # @api.model
    # def _prepare_invoice_vals(self):
    #         vals = super(PosOrder, self)._prepare_invoice_vals()
    #         self.ensure_one()
    #         timezone = pytz.timezone(self._context.get('tz') or self.env.user.tz or 'UTC')
    #         invoice_date = fields.Datetime.now() if self.session_id.state == 'closed' else self.date_order
    #         pos_refunded_invoice_ids = []
    #         for orderline in self.lines:
    #             if orderline.refunded_orderline_id and orderline.refunded_orderline_id.order_id.account_move:
    #                 pos_refunded_invoice_ids.append(orderline.refunded_orderline_id.order_id.account_move.id)
           
    #         print('-----------------------------------------------prepare invoice----------------------------------------------------------------')
    #         if self.session_id.config_id:
    #             documentos = self.session_id.config_id.facturas_pos
    #             print('documentos', documentos)
    #             if self.ccf:
    #                 documento = documentos.filtered(lambda d: d.fe_tipo_doc_id.codigo == '03')
    #                 documento = documento[0].id if documento else None
    #                 print('entro en el 1////////////////////////////////////////////////////////////////////////////', documento)
    #             else:
    #                 documento = documentos.filtered(lambda d: d.fe_tipo_doc_id.codigo == '01')
    #                 documento = documento[0].id if documento else None
    #                 print('entro en el 2///////////////////////////////////////', documento)
    #         vals = {
    #             'invoice_origin': self.name,
    #             'pos_refunded_invoice_ids': pos_refunded_invoice_ids,
    #             'pos_order_ids': self.ids,
    #             'journal_id': self.session_id.config_id.invoice_journal_id.id,
    #             'move_type': 'out_invoice' if self.amount_total >= 0 else 'out_refund',
    #             'ref': self.name,
    #             'partner_id': self.partner_id.address_get(['invoice'])['invoice'],
    #             'partner_bank_id': self._get_partner_bank_id(),
    #             'currency_id': self.currency_id.id,
    #             'invoice_user_id': self.user_id.id,
    #             'invoice_date': invoice_date.astimezone(timezone).date(),
    #             'fiscal_position_id': self.fiscal_position_id.id,
    #             'invoice_line_ids': self._prepare_invoice_lines(),
    #             'invoice_payment_term_id': False,
    #             'invoice_cash_rounding_id': self.config_id.rounding_method.id,
    #             'tipo_documento_id': documento ,

    #         }
    #         #raise ValidationError(_(pformat(vals)))
    #         if self.refunded_order_id.account_move:
    #             vals['ref'] = _('Reversal of: %s', self.refunded_order_id.account_move.name)
    #             vals['reversed_entry_id'] = self.refunded_order_id.account_move.id
    #         if self.floating_order_name:
    #             vals.update({'narration': self.floating_order_name})
    #         return vals
   
    
   

  