# -*- coding: utf-8 -*-
from odoo import api, fields, models


class SvCitaCabina(models.Model):
    _name = 'sv.cita.cabina'
    _description = 'Cabina o estación de atención'
    _order = 'sequence, name'

    name = fields.Char(string='Nombre', required=True, translate=True)
    sequence = fields.Integer(string='Secuencia', default=10)
    active = fields.Boolean(string='Activo', default=True)
    company_id = fields.Many2one('res.company', string='Compañía',
                                 default=lambda self: self.env.company)


class SvCitaMotivoCancelacion(models.Model):
    _name = 'sv.cita.motivo.cancelacion'
    _description = 'Motivo de cancelación de cita'
    _order = 'sequence, name'

    name = fields.Char(string='Motivo', required=True, translate=True)
    sequence = fields.Integer(string='Secuencia', default=10)
    active = fields.Boolean(string='Activo', default=True)


class SvCitaKit(models.Model):
    _name = 'sv.cita.kit'
    _description = 'Kit de productos para citas'
    _order = 'sequence, name'

    name = fields.Char(string='Nombre', required=True)
    sequence = fields.Integer(string='Secuencia', default=10)
    active = fields.Boolean(string='Activo', default=True)
    descripcion = fields.Text(string='Descripción')
    company_id = fields.Many2one('res.company', string='Compañía',
                                 default=lambda self: self.env.company)
    linea_ids = fields.One2many('sv.cita.kit.linea', 'kit_id', string='Productos',
                                copy=True)

    def _preparar_lineas_cita(self, multiplicador=1.0, desde_tipo=False):
        """Valores de sv.cita.linea para cargar este kit en una cita."""
        self.ensure_one()
        return [{
            'product_id': linea.product_id.id,
            'product_uom_id': linea.product_uom_id.id,
            'cantidad': linea.cantidad * multiplicador,
            'facturable': linea.facturable,
            'desde_tipo': desde_tipo,
        } for linea in self.linea_ids]


class SvCitaKitLinea(models.Model):
    _name = 'sv.cita.kit.linea'
    _description = 'Producto de kit'
    _order = 'sequence, id'

    kit_id = fields.Many2one('sv.cita.kit', string='Kit', required=True,
                             ondelete='cascade', index=True)
    sequence = fields.Integer(string='Secuencia', default=10)
    product_id = fields.Many2one('product.product', string='Producto', required=True)
    product_uom_category_id = fields.Many2one(related='product_id.uom_id.category_id')
    product_uom_id = fields.Many2one(
        'uom.uom', string='Unidad', compute='_compute_product_uom_id',
        store=True, readonly=False, precompute=True,
        domain="[('category_id', '=', product_uom_category_id)]")
    cantidad = fields.Float(string='Cantidad', default=1.0,
                            digits='Product Unit of Measure', required=True)
    facturable = fields.Boolean(
        string='Cobrar al cliente', default=False,
        help='Si no se marca, el producto se descuenta del inventario como '
             'consumo interno pero no se incluye en la factura.')

    @api.depends('product_id')
    def _compute_product_uom_id(self):
        for linea in self:
            linea.product_uom_id = linea.product_id.uom_id
