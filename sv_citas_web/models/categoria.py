# -*- coding: utf-8 -*-
from odoo import fields, models

ICONOS = [
    ('fa-scissors', 'Tijeras'),
    ('fa-hand-paper-o', 'Mano'),
    ('fa-leaf', 'Hoja'),
    ('fa-eye', 'Ojo'),
    ('fa-tint', 'Gota'),
    ('fa-paint-brush', 'Brocha'),
    ('fa-magic', 'Varita'),
    ('fa-smile-o', 'Rostro'),
    ('fa-male', 'Caballero'),
    ('fa-heart-o', 'Corazón'),
    ('fa-star-o', 'Estrella'),
    ('fa-diamond', 'Diamante'),
    ('fa-gift', 'Regalo'),
    ('fa-tag', 'Etiqueta'),
]


class SvCitaCategoria(models.Model):
    _name = 'sv.cita.categoria'
    _description = 'Categoría de servicios'
    _order = 'sequence, name, id'

    name = fields.Char(string='Nombre', required=True, translate=True)
    sequence = fields.Integer(string='Secuencia', default=10)
    active = fields.Boolean(string='Activo', default=True)
    descripcion = fields.Char(string='Descripción', translate=True,
                              help='Frase corta que ven los clientes al entrar a la categoría.')
    icono = fields.Selection(ICONOS, string='Ícono', default='fa-star-o', required=True,
                             help='Se muestra cuando la categoría no tiene imagen.')
    imagen = fields.Image(string='Imagen', max_width=800, max_height=800)
    company_id = fields.Many2one('res.company', string='Compañía',
                                 default=lambda self: self.env.company)
    tipo_ids = fields.One2many('sv.cita.tipo', 'categoria_id', string='Servicios')
