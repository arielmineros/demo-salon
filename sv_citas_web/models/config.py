# -*- coding: utf-8 -*-
from odoo import fields, models


class SvCitaTipo(models.Model):
    _inherit = 'sv.cita.tipo'

    web_publicado = fields.Boolean(string='Agendar en línea',
                                   help='Los clientes pueden agendar este tipo de cita desde el sitio web.')
    categoria_id = fields.Many2one(
        'sv.cita.categoria', string='Categoría', check_company=True, index='btree_not_null',
        ondelete='set null',
        help='Categoría en la que los clientes encuentran este servicio al agendar en línea.')
    web_precio_desde = fields.Boolean(
        string='Precio "desde"',
        help='Muestra el precio como "desde", para servicios cuyo valor final depende '
             'del caso (p. ej. el largo del cabello).')
    web_descripcion = fields.Text(string='Descripción para el sitio web')
    imagen = fields.Image(string='Imagen', max_width=512, max_height=512)
    web_user_ids = fields.Many2many(
        'res.users', 'sv_cita_tipo_web_user_rel', 'tipo_id', 'user_id',
        string='Responsables en línea', domain=[('share', '=', False)],
        help='Quiénes ofrecen este servicio en línea. Vacío: todos los responsables '
             'que tienen un horario de atención.')


class ResCompany(models.Model):
    _inherit = 'res.company'

    sv_cita_web_dias = fields.Integer(string='Agendar con hasta (días)', default=30)
    sv_cita_web_horas_minimas = fields.Float(string='Anticipación mínima (horas)', default=2.0)
    sv_cita_web_intervalo = fields.Integer(string='Intervalo entre horarios (minutos)', default=30)
    sv_cita_web_confirmar = fields.Boolean(string='Confirmar automáticamente', default=True)
    sv_cita_web_permitir_cancelar = fields.Boolean(string='El cliente puede cancelar', default=True)
    sv_cita_web_horas_cancelacion = fields.Float(string='Cancelar hasta (horas antes)', default=24.0)
    sv_cita_web_mostrar_precio = fields.Boolean(string='Mostrar precios', default=True)


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    sv_cita_web_dias = fields.Integer(related='company_id.sv_cita_web_dias', readonly=False)
    sv_cita_web_horas_minimas = fields.Float(related='company_id.sv_cita_web_horas_minimas',
                                             readonly=False)
    sv_cita_web_intervalo = fields.Integer(related='company_id.sv_cita_web_intervalo',
                                           readonly=False)
    sv_cita_web_confirmar = fields.Boolean(related='company_id.sv_cita_web_confirmar',
                                           readonly=False)
    sv_cita_web_permitir_cancelar = fields.Boolean(
        related='company_id.sv_cita_web_permitir_cancelar', readonly=False)
    sv_cita_web_horas_cancelacion = fields.Float(
        related='company_id.sv_cita_web_horas_cancelacion', readonly=False)
    sv_cita_web_mostrar_precio = fields.Boolean(related='company_id.sv_cita_web_mostrar_precio',
                                                readonly=False)
