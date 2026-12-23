# models/mi_modelo.py
import logging
from odoo import models, api, fields
from datetime import timedelta
from odoo.exceptions import UserError
_logger = logging.getLogger(__name__)
import hmac
import hashlib
import secrets
import qrcode
import base64
from io import BytesIO

class AccountMoveCustom(models.Model):
    _inherit = 'account.move'
    access_token = fields.Char(string='Token de acceso', readonly=True)
    _secret_key = secrets.token_bytes(32)
    link_qr = fields.Char(string='Link QR', compute='compute_qr_factura', store=True)
    qr_invoice = fields.Binary("QR Code invoice", attachment=True,  store=True)
    base64_qr_invoice = fields.Char( string="QR Code Base64 invoce", store=True)
    proceso_invalidacion = fields.Boolean(string="Proceso de invalidación", default=False, help="Indica si se está en proceso de invalidación de la factura")
    propinas = fields.Float(
        string='Propinas',
        compute='compute_propinas',
        store=True,
        digits='Product Price',
        help="Propina a aplicar en las facturas generadas desde el POS."
    )
    base_imponible_menos_propinas = fields.Float(
        string='Base Imponible menos Propinas',
        compute='compute_base_imponible_menos_propinas',
        store=True,
        digits='Product Price',
        help="Base Imponible menos las propinas en las facturas generadas desde el POS."
    )
    @api.onchange('invoice_line_ids.product_id', 'invoice_line_ids.price_subtotal', 'pos_order_ids')
    @api.depends('invoice_line_ids.product_id', 'invoice_line_ids.price_subtotal', 'pos_order_ids')
    def compute_propinas(self):
        for r in self:
            propina_id = False
            if r.pos_order_ids:
                propina_id = next(
                    (pos.config_id.producto_propina.id for pos in r.pos_order_ids if pos.config_id.producto_propina),
                    False
                )

            if propina_id:
                propinas = r.invoice_line_ids.filtered(lambda l: l.product_id.id == propina_id)
                r.propinas = sum(propinas.mapped('price_subtotal'))
            else:
                r.propinas = 0.0

    @api.depends('amount_untaxed', 'propinas')
    def compute_base_imponible_menos_propinas(self):
        for r in self:
            if r.amount_untaxed and r.propinas:
                r.base_imponible_menos_propinas = r.amount_untaxed - r.propinas
            else:
                r.base_imponible_menos_propinas = 0.0
    
    def generate_invoice_token(self):
        for record in self:
            if not record.access_token:
                msg = str(record.id).encode()
                token = hmac.new(self._secret_key, msg, hashlib.sha256).hexdigest()
                record.access_token = token
                
   
    def compute_qr_factura(self):
        for record in self:
            try:
                if not record.access_token:
                    record.generate_invoice_token()

                qr_url = f"http://test.asia.ipcomla.net/pos/invoice/public/{record.id}?token={record.access_token}"
                record.link_qr = qr_url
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
                qr_image_bytes = buffer.getvalue()
                qr_image_base64 = base64.b64encode(qr_image_bytes)
                record.qr_invoice = qr_image_base64
                record.base64_qr_invoice = f"data:image/png;base64,{qr_image_base64.decode('utf-8')}"
            except Exception as e:
                _logger.error(f"Error al generar código QR para la factura {record.id}: {str(e)}")
                record.qr_invoice = False
                record.base64_qr_invoice = False

    
    
    def generar_fe(self):
        resultado = super().generar_fe()
        for rec in self:
            if rec.state== 'posted':
                try:
                    rec.generate_invoice_token()
                    rec.compute_qr_factura()
                    if rec.control:
                        rec.compute_qr()
                except Exception as e:
                    _logger.error(f"Error adicional al extender generar_fe: {str(e)}")
             
        return resultado
      
    def generar_solo_fe(self):
        resultado = super().generar_solo_fe()
        for rec in self:
            if rec.state== 'posted':
                try:
                    rec.generate_invoice_token()
                    rec.compute_qr_factura()
                    if rec.control:
                        rec.compute_qr()
                except Exception as e:
                    _logger.error(f"Error adicional al extender generar_solo_fe: {str(e)}")
             
        return resultado
    
    def cambiar_cuentas(self):
        for move in self:
            
            cuenta_ingreso = move.pos_order_ids.config_id.cuenta_ingreso_pos_id
            cuenta_costo = move.pos_order_ids.config_id.cuenta_costo_pos_id
            id_propina = move.pos_order_ids.config_id.producto_propina.id
            if not cuenta_ingreso and not cuenta_costo:
                continue
            for line in move.line_ids:
                if line.product_id.id == id_propina:
                    continue
                if line.display_type == 'product':
                    if cuenta_ingreso:
                        line.account_id = cuenta_ingreso.id
                if line.display_type == 'cogs' and line.debit > 0:
                    if cuenta_costo:
                        line.account_id = cuenta_costo.id
    def _post(self, soft=True):
        for move in self:
            if move.pos_order_ids:
                move.cambiar_cuentas()
        return super()._post(soft=soft)