# -*- coding: utf-8 -*-
from odoo import api, fields, models

class KardexLines(models.Model):
    _name = 'kardex.lines'
    _description = 'Líneas de Kardex Pre-calculadas'
    _order = 'product_id, sequence'
    
    # Relación con kardex
    kardex_id = fields.Many2one('sv.kardex', string='Kardex', required=True, ondelete='cascade', index=True)
    product_id = fields.Many2one('product.product', string='Producto', required=True, index=True)
    sequence = fields.Integer(string='Secuencia', required=True)
    
    # Información de la transacción
    fecha = fields.Datetime(string='Fecha', required=True)
    bodega_sucursal = fields.Char(string='Bodega/Sucursal')
    uom_name = fields.Char(string='Unidad de Medida')
    transaccion = fields.Char(string='Transacción')
    tipo_mov = fields.Char(string='Tipo de Movimiento')
    tipo_doc = fields.Char(string='Tipo de Documento')
    no_doc = fields.Char(string='No. Documento')
    partner_name = fields.Char(string='Cliente/Proveedor')
    partner_nrc = fields.Char(string='NIT/NRC')
    
    # Entradas
    entrada_cantidad = fields.Float(string='Entrada Cantidad', digits=(16, 4))
    entrada_costo = fields.Float(string='Entrada Costo', digits=(16, 4))
    entrada_valor = fields.Float(string='Entrada Valor', digits=(16, 2))
    
    # Salidas
    salida_cantidad = fields.Float(string='Salida Cantidad', digits=(16, 4))
    salida_costo = fields.Float(string='Salida Costo', digits=(16, 4))
    salida_valor = fields.Float(string='Salida Valor', digits=(16, 2))
    
    # Saldos
    saldo_cantidad = fields.Float(string='Saldo Cantidad', digits=(16, 4))
    saldo_costo = fields.Float(string='Saldo Costo', digits=(16, 4))
    saldo_valor = fields.Float(string='Saldo Valor', digits=(16, 2))
