# -*- coding: utf-8 -*-
from odoo import fields, models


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
