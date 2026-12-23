
import base64
import json
import requests
import logging
import time
import uuid
from datetime import datetime,timedelta
from collections import OrderedDict
from odoo import api, fields, models,_
from odoo.exceptions import ValidationError
from odoo.exceptions import UserError
from odoo.tools.safe_eval import safe_eval
_logger = logging.getLogger(__name__)
import traceback
import re
import json

from odoo.exceptions import UserError


class Cotizaciones(models.Model):
    _name = 'sv.cotizaciones'
    _description = 'Modelo para gestionar las cotizaciones'
    _inherit = ['mail.thread', 'mail.activity.mixin']
         
    name = fields.Char(string="Nombre", copy=False)
    fecha = fields.Datetime(string="Fecha de pedido", tracking=True)
    partner_id = fields.Many2one('res.partner', string="Cliente", required=True, tracking=True)
    user_id = fields.Many2one('res.users', string="Usuario", default=lambda self: self.env.user, tracking=True)
    payment_term_id = fields.Many2one('account.payment.term', string="Terminos de pago")
    cotizaciones_line_ids = fields.One2many('sv.cotizaciones.line', 'cotizacion_id', string="Lineas de cotizaciones")
    sale_order_id = fields.Many2one('sale.order', string="Orden de venta",copy=False)    
    tax_json = fields.Text(string="Impuestos JSON", compute='_compute_tax_totals', store=True, traking=True)
    tax_totals_html = fields.Html(string="Totales", compute='_compute_tax_totals_html', store=True)
    total_untaxed = fields.Float(string="Total sin impuestos", compute='_compute_tax_totals', store=True, tracking=True)
    total_tax = fields.Float(string="Total de impuestos", compute='_compute_tax_totals', store=True, tracking=True)
    total_amount = fields.Float(string="Total", compute='_compute_tax_totals', store=True, tracking=True)
    cotizaciones_count = fields.Integer(string='Cantidad de cotizaciones', compute='_count_cotizaciones')
    description_general=fields.Html(string="Descripción general")
    company_id = fields.Many2one(
        'res.company',
        string='Compañía',
        
        default=lambda self: self.env.company,
        index=True
    )    
    state = fields.Selection([
        ('draft', 'Borrador'),
        ('confirmed', 'Confirmado'),
        ('cancelled', 'Cancelado')
    ], string="Estado", default='draft', tracking=True)
    
    order_line_id = fields.One2many('sale.order.line', 'cotizacion_line_id', string="Linea de venta")
    
    @api.depends('sale_order_id')
    def _count_cotizaciones(self):
        for record in self:
            record.cotizaciones_count=self.env['sale.order'].search_count([
                ('cotizacion_id', '=', record.id)
            ])
            
        
    
    def action_open_cotizaciones(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': 'cotizaciones ',
            'res_model': 'sale.order',
            'view_mode': 'list,form',
            'domain': [('cotizacion_id', '=', self.id)],
            'context': {'cotizacion_id': self.id},
        }
    
    
    @api.depends('cotizaciones_line_ids.price_subtotal', 'cotizaciones_line_ids.price_tax', 'cotizaciones_line_ids.price_total')
    def _compute_tax_totals(self):
        """Calcula los totales de impuestos similar a account.move"""
        for cotizacion in self:
            if not cotizacion.cotizaciones_line_ids:
                cotizacion.total_untaxed = 0.0
                cotizacion.total_tax = 0.0
                cotizacion.total_amount = 0.0
                cotizacion.tax_json = '{}'
                continue
            
            # Calcular totales por línea
            total_untaxed = sum(line.price_subtotal for line in cotizacion.cotizaciones_line_ids)
            total_tax = sum(line.price_tax for line in cotizacion.cotizaciones_line_ids)
            total_amount = sum(line.price_total for line in cotizacion.cotizaciones_line_ids)
            
            tax_groups = {}
            
            for line in cotizacion.cotizaciones_line_ids:
                if line.impuestos_id:
                    if line.price_include_override == 'tax_included':
                        total_tax_factor = 1.0
                        line_taxes = {}
                        
                        for tax in line.impuestos_id:
                            if tax.amount_type == 'percent':
                                tax_rate = tax.amount / 100
                                total_tax_factor += tax_rate
                                
                                base_amount = (line.price_unit * line.quantity) / total_tax_factor
                                tax_amount = base_amount * tax_rate
                                
                                tax_key = tax.id
                                if tax_key not in tax_groups:
                                    tax_groups[tax_key] = {
                                        'name': tax.name,
                                        'amount': tax.amount,
                                        'base': 0.0,
                                        'tax_amount': 0.0
                                    }
                                
                                tax_groups[tax_key]['base'] += base_amount
                                tax_groups[tax_key]['tax_amount'] += tax_amount
                    else:
                        tax_details = line.impuestos_id.compute_all(
                            line.price_unit, 
                            quantity=line.quantity,
                            partner=cotizacion.partner_id,
                            product=line.product_id
                        )
                        
                        for tax_line in tax_details['taxes']:
                            tax = self.env['account.tax'].browse(tax_line['id'])
                            tax_key = tax.id
                            
                            if tax_key not in tax_groups:
                                tax_groups[tax_key] = {
                                    'name': tax.name,
                                    'amount': tax.amount,
                                    'base': 0.0,
                                    'tax_amount': 0.0
                                }
                            
                            tax_groups[tax_key]['base'] += tax_line['base']
                            tax_groups[tax_key]['tax_amount'] += tax_line['amount']
            
            cotizacion.total_untaxed = total_untaxed
            cotizacion.total_tax = total_tax
            cotizacion.total_amount = total_amount
            cotizacion.tax_json = json.dumps(tax_groups, indent=2)

    @api.depends('total_untaxed', 'total_tax', 'total_amount', 'tax_json')
    def _compute_tax_totals_html(self):
        """Genera HTML para mostrar los totales estilo Odoo"""
        for cotizacion in self:
            if not cotizacion.cotizaciones_line_ids:
                cotizacion.tax_totals_html = """
                    <div class="oe_subtotal_footer" style="text-align: right; font-size: 13px; width: 100%;">
                        <div style="border-bottom: 1px solid #ddd; padding: 3px 0; margin: 2px 0;">
                            <span>Subtotal:</span>
                            <span style="float: right; margin-left: 20px;">$ 0.00</span>
                            <div style="clear: both;"></div>
                        </div>
                        <div style="border-top: 2px solid #000; padding: 5px 0; margin: 5px 0; font-weight: bold;">
                            <span>Total:</span>
                            <span style="float: right; margin-left: 20px;">$ 0.00</span>
                            <div style="clear: both;"></div>
                        </div>
                    </div>
                """
                continue

            currency = self.env.company.currency_id
            
            html = ['<div class="oe_subtotal_footer" style="text-align: right; font-size: 13px; width: 100%; min-width: 200px;">']
            
            html.append(f"""
                <div style="border-bottom: 1px solid #ddd; padding: 3px 0; margin: 2px 0;">
                    <span>Subtotal:</span>
                    <span style="float: right; margin-left: 20px;">{currency.format(cotizacion.total_untaxed)}</span>
                    <div style="clear: both;"></div>
                </div>
            """)
            
            try:
                tax_groups = json.loads(cotizacion.tax_json) if cotizacion.tax_json else {}
                for tax_key, tax_data in tax_groups.items():
                    tax_name = tax_data.get('name', 'Impuesto')
                    tax_amount = tax_data.get('tax_amount', 0.0)
                    tax_rate = tax_data.get('amount', 0.0)
                    
                    has_included_taxes = any(line.price_include_override == 'tax_included' 
                                           for line in cotizacion.cotizaciones_line_ids 
                                           if line.impuestos_id)
                    
                    tax_label = f"{tax_name} ({tax_rate}%)"
                    if has_included_taxes:
                        tax_label += " (incluido)"
                    
                    html.append(f"""
                        <div style="padding: 2px 0; margin: 1px 0;">
                            <span>{tax_label}:</span>
                            <span style="float: right; margin-left: 20px;">{currency.format(tax_amount)}</span>
                            <div style="clear: both;"></div>
                        </div>
                    """)
            except:
                if cotizacion.total_tax > 0:
                    html.append(f"""
                        <div style="padding: 2px 0; margin: 1px 0;">
                            <span>Impuestos:</span>
                            <span style="float: right; margin-left: 20px;">{currency.format(cotizacion.total_tax)}</span>
                            <div style="clear: both;"></div>
                        </div>
                    """)
            
            html.append(f"""
                <div style="border-top: 2px solid #000; padding: 5px 0; margin: 5px 0; font-weight: bold; font-size: 14px;">
                    <span>Total:</span>
                    <span style="float: right; margin-left: 20px;">{currency.format(cotizacion.total_amount)}</span>
                    <div style="clear: both;"></div>
                </div>
            """)
            
            html.append('</div>')
            
            cotizacion.tax_totals_html = ''.join(html)
            
            
    def copy(self, default=None):
        new_move = super(Cotizaciones, self).copy(default)

        for record in self:
            if record.cotizaciones_line_ids:
                for line in record.cotizaciones_line_ids:
                    self.env['sv.cotizaciones.line'].create({
                        'product_id': line.product_id.id,
                        'quantity': line.quantity,
                        'price_unit': line.price_unit,
                        'cotizacion_id': new_move.id,  
                        'description': line.description,
                        'impuestos_id': [(6, 0, line.impuestos_id.ids)],
                    })

        return new_move
    def action_draf(self):
        self.state = 'draft'
    
    def action_confirm(self):
        self.state = 'confirmed'
        self.asignar_secuencia()
    
    def action_cancel(self):
        self.state = 'cancelled'
    
    def asignar_secuencia(self):
        self.ensure_one()
        for record in self:
            if not record.name:
                sequence = self.env['ir.sequence'].next_by_code('sv.cotizaciones.model')
                record.name = sequence
                
    def print_cotizacion(self):
        self.ensure_one()  
        return self.env.ref('sv_cotizaciones.action_report_cotizacion_oferta_tecnica').report_action(self)
    def print_cotizacion_1hoja(self):
        self.ensure_one()
        return self.env.ref('sv_cotizaciones.action_report_cotizacion_oferta_tecnica_odoo').report_action(self)
    def print_cotizacion_mym(self):
        self.ensure_one()
        return self.env.ref('sv_cotizaciones.action_report_cotizacion_oferta_tecnica_mym').with_context(lang='es_ES').report_action(self)   
                
    def crear_sale_order(self):
        self.ensure_one()
        if self.state != 'confirmed':
            raise UserError("La cotización debe estar en estado 'Confirmado' para crear una orden de venta.")
        
        SaleOrder = self.env['sale.order']
        order_vals = {
            'partner_id': self.partner_id.id,
            'date_order': self.fecha or fields.Datetime.now(),
            'user_id': self.user_id.id,
            'payment_term_id': self.payment_term_id.id,
            'company_id': self.company_id.id,
            'cotizacion_id': self.id,
        }
        
        sale_order = SaleOrder.create(order_vals)
        
        for line in self.cotizaciones_line_ids:
            line_vals = {
                'order_id': sale_order.id,
                'product_id': line.product_id.id if line.product_id else None,  
                'name': line.description,
                'product_uom_qty': line.quantity,
                'price_unit': line.price_unit,
                'is_cotizacion': True,
                'tax_id': [(6, 0, line.impuestos_id.ids)],
            }
            SaleOrderLine = self.env['sale.order.line']
            sale_line = SaleOrderLine.create(line_vals)
        self.sale_order_id = sale_order.id
        
        return {
            'name': _('Orden de Venta'),
            'type': 'ir.actions.act_window',
            'res_model': 'sale.order',
            'view_mode': 'form',
            'res_id': sale_order.id,
            'target': 'current',
        }
    
    def unlink(self):
        for rec in self:
            if rec.state == "confirmed":
                raise UserError(
                    _("No se puede eliminar la cotización %s porque está confirmada.") % rec.name
                )
            elif rec.sale_order_id:
                raise UserError(
                    _("No se puede eliminar la cotización %s porque ya tiene una orden de venta asociada.") % rec.name
                )
        return super(Cotizaciones, self).unlink()
    
    
class CotizacionesLine(models.Model):
    _name = 'sv.cotizaciones.line'
    _description = 'Lineas de cotizaciones'
    
    cotizacion_id = fields.Many2one('sv.cotizaciones', string="Cotizacion")
    product_id = fields.Many2one('product.product', string="Producto")
    quantity = fields.Float(string="Cantidad", default=1.0)
    price_unit = fields.Float(string="Precio unitario")
    
    price_include_override = fields.Selection([
        ('tax_included', 'Impuestos incluidos'),
        ('tax_excluded', 'Impuestos no incluidos')
    ], string="Tipo de precio", default='tax_excluded')
    
    price_subtotal = fields.Float(string="Subtotal", compute='_compute_amount', store=True)
    price_tax = fields.Float(string="Impuestos", compute='_compute_amount', store=True)
    price_total = fields.Float(string="Total", compute='_compute_amount', store=True)
    
    description = fields.Text(string="Descripcion")
    impuestos_id = fields.Many2many('account.tax', string="Impuestos")
    producto = fields.Char(string="Nombre del producto", store=True)
    prod = fields.Html('Productos')

    @api.depends('quantity', 'price_unit', 'impuestos_id', 'price_include_override')
    def _compute_amount(self):
        """Calcula los montos con impuestos considerando si están incluidos o excluidos"""
        for line in self:
            if not line.impuestos_id:
                line.price_subtotal = line.quantity * line.price_unit
                line.price_tax = 0.0
                line.price_total = line.price_subtotal
            else:
                partner = line.cotizacion_id.partner_id if line.cotizacion_id else self.env['res.partner']
                
                price_include = line.price_include_override == 'tax_included'
                
                if price_include:
                 
                    total_tax_factor = 1.0
                    for tax in line.impuestos_id:
                        if tax.amount_type == 'percent':
                            total_tax_factor += (tax.amount / 100)
                        elif tax.amount_type == 'fixed':
                            
                            pass
                    
                    price_unit_excluded = line.price_unit / total_tax_factor
                    total_excluded = price_unit_excluded * line.quantity
                    total_included = line.price_unit * line.quantity
                    total_tax = total_included - total_excluded
                    
                    line.price_subtotal = total_excluded
                    line.price_tax = total_tax
                    line.price_total = total_included
                    
                else:
                    tax_details = line.impuestos_id.compute_all(
                        line.price_unit,
                        quantity=line.quantity,
                        partner=partner,
                        product=line.product_id
                    )
                    
                    line.price_subtotal = tax_details['total_excluded']
                    line.price_tax = tax_details['total_included'] - tax_details['total_excluded']
                    line.price_total = tax_details['total_included']

    @api.onchange('product_id')
    def _onchange_product_id(self):
        """Autocompletar datos del producto"""
        if self.product_id:
            self.description = self.product_id.name
            self.producto = self.product_id.name
            self.price_unit = self.product_id.list_price
            
            if self.product_id.taxes_id:
                self.impuestos_id = [(6, 0, self.product_id.taxes_id.ids)]
            if self.impuestos_id:
                has_included_taxes = any(tax.price_include for tax in self.impuestos_id)
                self.price_include_override = 'tax_included' if has_included_taxes else 'tax_excluded'
            else:
                self.price_include_override = 'tax_excluded'
class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'
    cotizacion_line_id = fields.Many2one('sv.cotizaciones', string="Linea de cotizacion")
    is_cotizacion = fields.Boolean(string="Es cotización", store=True)
    @api.depends('product_id', 'product_uom', 'product_uom_qty')
    def _compute_price_unit(self):
        def has_manual_price(line):
         
            
            currency = (
                line.currency_id
                or line.company_id.currency_id
                or line.env.company.currency_id
            )
            return currency.compare_amounts(line.technical_price_unit, line.price_unit)

        force_recompute = self.env.context.get('force_price_recomputation')
        for line in self:
            if line.is_cotizacion:
                continue
            if not line.order_id:
                continue
            # check if the price has been manually set or there is already invoiced amount.
            # if so, the price shouldn't change as it might have been manually edited.
            if (
                (not force_recompute and has_manual_price(line))
                or line.qty_invoiced > 0
                or (line.product_id.expense_policy == 'cost' and line.is_expense)
            ):
                continue
            line = line.with_context(sale_write_from_compute=True)
            if not line.product_uom or not line.product_id:
                line.price_unit = 0.0
                line.technical_price_unit = 0.0
            else:
                line._reset_price_unit()
                
    def _reset_price_unit(self):
        self.ensure_one()

        line = self.with_company(self.company_id)
        price = line._get_display_price()
        product_taxes = line.product_id.taxes_id._filter_taxes_by_company(line.company_id)
        price_unit = line.product_id._get_tax_included_unit_price_from_price(
            price,
            product_taxes=product_taxes,
            fiscal_position=line.order_id.fiscal_position_id,
        )
        line.update({
            'price_unit': price_unit,
            'technical_price_unit': price_unit,
        })

    
    
class SaleOrder(models.Model):
    _inherit = 'sale.order'
    cotizacion_id = fields.Many2one('sv.cotizaciones', string="Cotizacion", copy=False)
    
