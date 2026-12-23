# -*- coding: utf-8 -*-
# Part of Odoo. See LICENSE file for full copyright and licensing details.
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


_logger = logging.getLogger(__name__)


ORDER_TYPES = [
    ('dine_in', 'Para comer aquí'),
    ('takeout', 'Para llevar'),
    ('delivery', 'Delivery'),
]


class PosOrder(models.Model):
    _inherit = "pos.order"

    sv_order_type = fields.Selection(
        ORDER_TYPES, string='Tipo de pedido', default='dine_in', copy=False,
        help='Para comer aquí, para llevar o delivery. Se muestra en el ticket y en las pantallas de cocina.')

    sv_customer_name = fields.Char(
        string='Nombre del cliente', copy=False,
        help='Nombre escrito en el POS al tomar el pedido. Sale en el ticket y en las pantallas de cocina.')

    def _process_saved_order(self, draft):
        order_id = super()._process_saved_order(draft)
        # Al validar y pagar la orden (state in paid/done/invoiced), se envían
        # automáticamente a cocina los productos pertenecientes a categorías permitidas.
        # Las devoluciones (refunded_order_id) se ignoran.
        if (
            not draft
            and self.state in ('paid', 'done', 'invoiced')
            and not self.refunded_order_id
            and self.amount_total >= 0
        ):
            self._auto_send_kitchen_tickets()
        if not draft and self.state in ('paid', 'done', 'invoiced'):
            # Avisa si los ingredientes usados quedaron agotados o bajo su mínimo.
            # Nunca debe impedir que la orden se guarde.
            try:
                with self.env.cr.savepoint():
                    self._sv_create_extras_picking()
            except Exception:
                _logger.exception('No se pudo descontar el stock de los extras de la orden %s', self.name)
            try:
                with self.env.cr.savepoint():
                    self.env['pos.stock.alert'].evaluate_order(self)
            except Exception:
                _logger.exception('No se pudieron evaluar las alertas de stock de la orden %s', self.name)
        return order_id

    def _auto_send_kitchen_tickets(self):
        self.ensure_one()
        config = self.config_id
        allowed_categ_ids = set(config.categorias_permitidas_ids.ids)

        items = []
        lines_sent = self.env['pos.order.line']
        for line in self.lines:
            # Si esta linea es hija de un combo, se omite como item independiente
            # (ya se incluye dentro de la linea madre del combo)
            if hasattr(line, 'combo_parent_id') and line.combo_parent_id:
                continue

            product = line.product_id
            # Los servicios (cargos por delivery o empaque) no se cocinan
            if product.type == 'service':
                continue
            if allowed_categ_ids and product.categ_id.id not in allowed_categ_ids:
                continue
            # Solo se manda lo que aun no se envio (a mano o en un intento
            # previo de este mismo metodo), para no duplicar el ticket.
            pendiente = line.qty - line.cantidad_enviada_cocina
            if pendiente <= 0:
                continue

            pos_categ = product.product_tmpl_id.pos_categ_ids[-1:]
            category_name = pos_categ.name or product.categ_id.name or ''

            combo_details = False
            combo_components = []
            if hasattr(line, 'combo_line_ids') and line.combo_line_ids:
                components = []
                for child in line.combo_line_ids:
                    c_name = child.full_product_name or child.product_id.display_name
                    if child.note:
                        c_name += f" ({child.note})"
                    components.append(c_name)
                    c_pos_categ = child.product_id.product_tmpl_id.pos_categ_ids[-1:]
                    combo_components.append({
                        'name': c_name,
                        'category_name': c_pos_categ.name or child.product_id.categ_id.name or '',
                    })
                    lines_sent |= child
                if components:
                    combo_details = "\n".join(components)

            items.append({
                'product_name': line.full_product_name or product.display_name,
                'quantity': pendiente,
                'category_name': category_name,
                'notes': line.note or '',
                'combo_details': combo_details,
                'combo_components': combo_components,
            })
            lines_sent |= line

        if not items:
            return

        order_ref = self.pos_reference or self.name
        self.env['pos.kitchen.ticket'].sudo().create_from_pos(
            config.id, order_ref, items, partner_name=self.sv_customer_name or self.partner_id.name or None,
            order_type=self.sv_order_type or 'dine_in',
        )
        for line in lines_sent:
            line.write({'cantidad_enviada_cocina': line.qty, 'sent_to_kitchen': True})

    # def _refund(self):
    #     super_refunds = super()._refund()
    #     refund_orders = self.env['pos.order']
    #     for order in self:
    #         current_session = order.session_id.config_id.current_session_id
    #         if not current_session:
    #             raise UserError(_('To return product(s), you need to open a session in the POS %s' % order.session_id.config_id.display_name))

    #         refund_order = order.copy(order._prepare_refund_values(current_session))

    #         for line in order.lines:
    #             PosOrderLineLot = self.env['pos.pack.operation.lot']
    #             for pack_lot in line.pack_lot_ids:
    #                 PosOrderLineLot += pack_lot.copy()
    #             line.copy(line._prepare_refund_data(refund_order, PosOrderLineLot))

    #         refund_orders |= refund_order

    #         order.CancelarFactura()

    #     return super_refunds,refund_orders


    def CancelarFactura(self):
        self.ensure_one()
        _logger.info("Intentando cancelar factura para el pedido %s", self.name)
        print('😈🔥😈🔥😈🔥😈🔥😈🔥😈🔥😈🔥😈🔥😈🔥😈🔥😈🔥😈🔥😈🔥😈🔥😈🔥😈🔥😈🔥😈🔥😈🔥😈🔥')
        if self.account_move and self.account_move.state == "posted":
            self.account_move.proceso_invalidacion = True
            if self.account_move.dte_estado == "PROCESADO":
                self.account_move.revertir_fe()
            # if self.account_move.dte_estado== "RECHAZADO":
            #     self.account_move.button_cancel()
            #     _logger.info("Factura cancelada para el pedido %s", self.name)


    def _pos_data_process(self, loaded_data):
        result = super()._pos_data_process(loaded_data)
        
        if 'res.partner' in loaded_data:
            partner_fields = loaded_data['res.partner']['fields']
            if 'nit' not in partner_fields:
                partner_fields.append('nit')
                
        return result
    def _generate_pos_order_invoice(self):
        """
        VERSIÓN FINAL:
        Se elimina la lógica de 'Send and Print' para que
        NO envíe correo Y NO adjunte el PDF al chatter.
        """
        moves = self.env['account.move']

        for order in self:
            # Force company for all SUPERUSER_ID action
            if order.account_move:
                moves += order.account_move
                continue

            if not order.partner_id:
                raise UserError(_('Please provide a partner for the sale.'))

            move_vals = order._prepare_invoice_vals()
            new_move = order._create_invoice(move_vals)

            order.state = 'invoiced'
            new_move.sudo().with_company(order.company_id).with_context(**order._get_invoice_post_context())._post()

            moves += new_move
            payment_moves = order._apply_invoice_payments(order.session_id.state == 'closed')

            # -----------------------------------------------
            # --- INICIO DE LA MODIFICACIÓN ---
            # -----------------------------------------------
            
            # Send and Print
            if self.env.context.get('generate_pdf', True):
                # Bloque intencionalmente vacío.
                # new_move.with_context(skip_invoice_sync=True)._generate_and_send()
                pass

            # -----------------------------------------------
            # --- FIN DE LA MODIFICACIÓN ---
            # -----------------------------------------------

            if order.session_id.state == 'closed':  # If the session isn't closed this isn't needed.
                # If a client requires the invoice later, we need to revers the amount from the closing entry, by making a new entry for that.
                order._create_misc_reversal_move(payment_moves)

        if not moves:
            return {}

        return {
            'name': _('Customer Invoice'),
            'view_mode': 'form',
            'view_id': self.env.ref('account.view_move_form').id,
            'res_model': 'account.move',
            'context': "{'move_type':'out_invoice'}",
            'type': 'ir.actions.act_window',
            'target': 'current',
            'res_id': moves and moves.ids[0] or False,
        }