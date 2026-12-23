# -*- coding: utf-8 -*-
# Part of Odoo. See LICENSE file for full copyright and licensing details.
import logging
from datetime import datetime
from markupsafe import Markup
from itertools import groupby
from collections import defaultdict
from random import randrange
from pprint import pformat
from odoo import models, fields, api
import qrcode
import base64
from io import BytesIO
import logging
import psycopg2
import pytz

from odoo import api, fields, models, tools, _, Command
from odoo.tools import float_is_zero, float_round, float_repr, float_compare, formatLang
from odoo.exceptions import ValidationError, UserError
from odoo.osv.expression import AND, OR
import base64
_logger = logging.getLogger(__name__)


class PosOrder(models.Model):
    _inherit = "pos.order"
    devoluciones_detectadas = fields.Boolean(compute='validarDEV', store=True,readonly=False)
    cantidad_devoluciones = fields.Integer(compute='validarDEV', store=True,readonly=False)
    factura = fields.Boolean(string='Es Factura', default=False)
    ccf = fields.Boolean(string='Es Crédito Fiscal', default=False)
    estado_factura_actualizada = fields.Boolean(compute='_check_cancelar_factura', store=True)
    dte_estado = fields.Char(related='account_move.dte_estado', string='Estado DTE', store=True, readonly=False)
    propinas = fields.Float(
        string='Propinas',
        compute='compute_propinas',
        store=True,
        digits='Product Price',
        help="Propina a aplicar en las facturas generadas desde el POS."
    )
    
    @api.depends('lines.product_id', 'lines.price_subtotal')
    def compute_propinas(self):
        for r in self:
            propina_id = r.session_id.config_id.producto_propina.id if r.session_id and r.session_id.config_id and r.session_id.config_id.producto_propina else None
            if propina_id:
                propinas = r.lines.filtered(lambda l: l.product_id.id == propina_id)
                r.propinas = sum(propinas.mapped('price_subtotal'))
            else:
                r.propinas = 0.0

            


    @api.depends('lines.refund_orderline_ids', 'lines.refunded_orderline_id')
    def validarDEV(self):
        for order in self:
            refunded_orders = order.mapped('lines.refund_orderline_ids.order_id')
            order.devoluciones_detectadas = bool(refunded_orders)
            order.cantidad_devoluciones = len(refunded_orders)
            

    @api.depends('devoluciones_detectadas', 'cantidad_devoluciones', 'factura')
    def _check_cancelar_factura(self):
        for order in self:
            if order.devoluciones_detectadas and order.cantidad_devoluciones > 0 and order.factura:
                order.CancelarFactura()
class PosPaymentMethodInherit(models.Model):
    _inherit = "pos.payment.method"

    requires_pin = fields.Boolean(string="Requiere PIN", default=False)
    payment_pin = fields.Char(string="PIN del Método de Pago")
    requires_supervisor_pin = fields.Boolean(
        string="Requiere PIN de supervisor",
        help="Al elegir este método de pago en el POS se pide el PIN de un supervisor "
             "(empleado de Derechos avanzados de la caja).")

    @api.constrains("payment_pin")
    def _check_payment_pin_numeric(self):
        for record in self:
            if record.payment_pin and not record.payment_pin.isdigit():
                raise ValidationError("El PIN del método de pago debe contener solo números.")

    def _load_pos_data_fields(self, config_id):
        result = super()._load_pos_data_fields(config_id)
        result += ["requires_pin", "payment_pin", "requires_supervisor_pin"]
        return result

    @api.model
    def _load_pos_self_data_domain(self, data):
        # Por defecto el kiosko solo carga métodos de pago Adyen/Stripe; sin
        # esas integraciones el kiosko nunca muestra la pantalla de pago.
        # Se agregan también los métodos sin terminal asignados al kiosko
        # (ya no puede haber métodos de efectivo ahí, lo impide una
        # restricción del core), para poder simular el cobro en el kiosko.
        domain = super()._load_pos_self_data_domain(data)
        if data['pos.config']['data'][0]['self_ordering_mode'] == 'kiosk':
            domain = OR([domain, [
                ('is_cash_count', '=', False),
                ('id', 'in', data['pos.config']['data'][0]['payment_method_ids']),
            ]])
        return domain

    def _payment_request_from_kiosk(self, order):
        # El kiosko (self_ordering_mode='kiosk') siempre exige pagar ahí
        # mismo y llama a este método; sin una integración de terminal real
        # (Stripe/Adyen/Razorpay) la base de Odoo no hace nada y el pago
        # queda sin completarse para siempre. Para poder demostrar el flujo
        # completo (kiosko → cocina) sin hardware, se simula el cobro
        # inmediato cuando el método de pago no tiene terminal configurada.
        if self.use_payment_terminal:
            return super()._payment_request_from_kiosk(order)

        order.add_payment({
            'pos_order_id': order.id,
            'amount': order.amount_total - order.amount_paid,
            'payment_method_id': self.id,
        })
        if order.state == 'draft' and order._is_pos_order_paid():
            order._process_saved_order(False)

        # El kiosko no navega solo a la pantalla de confirmación: espera un
        # evento PAYMENT_STATUS con el pedido actualizado, tal como lo hacen
        # las integraciones reales (ver pos_self_order_adyen/controllers).
        config = order.config_id
        order.config_id._notify('PAYMENT_STATUS', {
            'payment_result': 'Success',
            'data': {
                'pos.order': order.read(order._load_pos_self_data_fields(config.id), load=False),
                'pos.order.line': order.lines.read(order.lines._load_pos_self_data_fields(config.id), load=False),
            },
        })
        return True


class PosConfigInherit(models.Model):
    _inherit = 'pos.config'
    default_partner_id = fields.Many2one('res.partner', string="Select Customer")
    allow_pdf_download = fields.Boolean('Permirtir descar', default=True)
    facturas_pos=fields.Many2many(comodel_name='odoosv.fiscal.document', string='Tipo de Documento')
    porcentaje_propina = fields.Float(string='Porcentaje', default=0.0, digits='Product Price', help="Porcentaje de propina a aplicar en las facturas generadas desde el POS.")
    fiscal_position_id = fields.Many2one('account.fiscal.position', string='Posición Fiscal por Defecto')
    default_opening_cash = fields.Float(
        string="Efectivo de Apertura por Defecto", default=0.0
    )
    administrador_caja = fields.Many2many("hr.employee", string="Administrador de Caja")
    categorias_permitidas_ids = fields.Many2many(
        comodel_name="product.category",
        relation="product_config_categorias_permitidas_rel",
        column1="config_id",
        column2="category_id",
        string="Categorías Permitidas",
        help="Categorías de productos permitidas en este Punto de Venta.",
    )
    cuenta_ingreso_pos_id = fields.Many2one(
        "account.account",
        string="Cuenta de Ingreso por Defecto",
    )
    cuenta_costo_pos_id = fields.Many2one(
        "account.account",
        string="Cuenta de Gasto por costo",
    )

class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'
    pos_allow_pdf_download = fields.Boolean(related='pos_config_id.allow_pdf_download', readonly=False)
class AccountMove(models.Model):
    _inherit = 'account.move'

    qr = fields.Binary("QR Code", attachment=True,  store=True)
    base64_qr = fields.Char( string="QR Code Base64", store=True)
    
  
    def compute_qr(self):
        for record in self:
            if record.uuid and record.invoice_date:
                try:
                    if self.company_id.fe_ambiente_id.codigo=="00":
                        ambiente = "00" 
                    else:
                        ambiente="01" 
                    
                    qr_url = f"https://admin.factura.gob.sv/consultaPublica?ambiente={ambiente}&codGen={record.uuid}&fechaEmi={record.date.strftime('%Y-%m-%d')}"
                    
                    qr = qrcode.QRCode(
                        version=1,
                        error_correction=qrcode.constants.ERROR_CORRECT_L,
                        box_size=10,
                        border=4,
                    )          
                    qr.add_data(qr_url)
                    qr.make(fit=True)
                    img = qr.make_image(fill_color="black", back_color="white")
                    buffer = BytesIO()
                    img.save(buffer, format="PNG")
                    qr_image = base64.b64encode(buffer.getvalue())
                    
                    record.qr = qr_image
                    self.base64();
                    

                except Exception as e:
                    _logger.error(f"Error al generar código QR: {str(e)}")
                    record.qr = False
            else:
                record.qr = False
    def base64(self):
        for r in self:  
            if r.qr:
                if isinstance(r.qr, bytes):
                    r.base64_qr = f"data:image/png;base64,{r.qr.decode('utf-8')}"
                else:
                    r.base64_qr = f"data:image/png;base64,{r.qr}"
            else:
                r.base64_qr = False
