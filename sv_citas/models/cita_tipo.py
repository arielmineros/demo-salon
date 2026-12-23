# -*- coding: utf-8 -*-
from odoo import fields, models

POLITICAS_FACTURACION = [
    ('al_final', 'Facturar al finalizar'),
    ('cualquier_momento', 'Facturar en cualquier momento'),
    ('anticipado', 'Facturar por anticipado'),
    ('sin_factura', 'No facturar'),
]


class SvCitaTipo(models.Model):
    _name = 'sv.cita.tipo'
    _description = 'Tipo de cita'
    _order = 'sequence, name'

    name = fields.Char(string='Nombre', required=True, translate=True)
    sequence = fields.Integer(string='Secuencia', default=10)
    duracion = fields.Float(string='Duración (horas)', default=1.0,
                            help='Duración predeterminada de las citas de este tipo.')
    color = fields.Integer(string='Color')
    descripcion = fields.Text(string='Descripción')
    active = fields.Boolean(string='Activo', default=True)
    company_id = fields.Many2one('res.company', string='Compañía',
                                 default=lambda self: self.env.company)
    product_id = fields.Many2one(
        'product.product', string='Servicio a cobrar', check_company=True,
        domain="[('sale_ok', '=', True)]",
        help='Producto o servicio que se agrega automáticamente a la cita '
             'al elegir este tipo.')
    kit_id = fields.Many2one(
        'sv.cita.kit', string='Kit de productos', check_company=True,
        help='Productos que se cargan a la cita al elegir este tipo '
             '(por ejemplo, insumos que se consumen en el servicio).')
    politica_facturacion = fields.Selection(
        POLITICAS_FACTURACION, string='Política de facturación',
        help='Si se deja vacío se usa la política configurada en la compañía.')
    dias_seguimiento = fields.Integer(
        string='Próxima visita en (días)',
        help='Al terminar la cita se sugiere la próxima visita del cliente '
             'tantos días después. Con 0 se usa el valor de la compañía.')
