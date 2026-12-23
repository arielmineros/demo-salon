# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class SvCita(models.Model):
    _name = 'sv.cita'
    _description = 'Cita'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'fecha_inicio desc, id desc'

    name = fields.Char(string='Número', readonly=True, copy=False, default='Nuevo')
    asunto = fields.Char(string='Asunto', tracking=True)
    partner_id = fields.Many2one('res.partner', string='Cliente', required=True,
                                 tracking=True, index=True)
    telefono = fields.Char(string='Teléfono', compute='_compute_contacto',
                           store=True, readonly=False)
    email = fields.Char(string='Correo', compute='_compute_contacto',
                        store=True, readonly=False)
    tipo_id = fields.Many2one('sv.cita.tipo', string='Tipo de cita', tracking=True)
    user_id = fields.Many2one('res.users', string='Responsable', required=True,
                              default=lambda self: self.env.user, tracking=True,
                              index=True)
    fecha_inicio = fields.Datetime(string='Inicio', required=True, tracking=True,
                                   default=lambda self: fields.Datetime.now().replace(minute=0, second=0, microsecond=0) + timedelta(hours=1))
    duracion = fields.Float(string='Duración (horas)', default=1.0, required=True)
    fecha_fin = fields.Datetime(string='Fin', compute='_compute_fecha_fin',
                                inverse='_inverse_fecha_fin', store=True)
    lugar = fields.Char(string='Lugar')
    notas = fields.Html(string='Notas')
    state = fields.Selection([
        ('borrador', 'Borrador'),
        ('confirmada', 'Confirmada'),
        ('en_curso', 'En curso'),
        ('realizada', 'Realizada'),
        ('cancelada', 'Cancelada'),
        ('no_asistio', 'No asistió'),
    ], string='Estado', default='borrador', required=True, tracking=True,
        copy=False, group_expand='_group_expand_states')
    color = fields.Integer(related='tipo_id.color')
    company_id = fields.Many2one('res.company', string='Compañía', required=True,
                                 default=lambda self: self.env.company)
    active = fields.Boolean(default=True)

    @api.model
    def _group_expand_states(self, states, domain, order):
        return [k for k, _v in self._fields['state'].selection]

    @api.depends('partner_id')
    def _compute_contacto(self):
        for rec in self:
            rec.telefono = rec.partner_id.phone
            rec.email = rec.partner_id.email

    @api.depends('fecha_inicio', 'duracion')
    def _compute_fecha_fin(self):
        for rec in self:
            if rec.fecha_inicio:
                rec.fecha_fin = rec.fecha_inicio + timedelta(hours=rec.duracion or 0.0)
            else:
                rec.fecha_fin = False

    def _inverse_fecha_fin(self):
        for rec in self:
            if rec.fecha_inicio and rec.fecha_fin:
                delta = rec.fecha_fin - rec.fecha_inicio
                rec.duracion = delta.total_seconds() / 3600.0

    @api.onchange('tipo_id')
    def _onchange_tipo_id(self):
        if self.tipo_id:
            self.duracion = self.tipo_id.duracion

    @api.constrains('duracion')
    def _check_duracion(self):
        for rec in self:
            if rec.duracion <= 0:
                raise ValidationError(_('La duración de la cita debe ser mayor a cero.'))

    @api.constrains('fecha_inicio', 'duracion', 'user_id', 'state')
    def _check_traslape(self):
        for rec in self:
            if rec.state in ('cancelada', 'no_asistio') or not rec.fecha_inicio:
                continue
            choque = self.search([
                ('id', '!=', rec.id),
                ('user_id', '=', rec.user_id.id),
                ('state', 'not in', ('cancelada', 'no_asistio')),
                ('fecha_inicio', '<', rec.fecha_fin),
                ('fecha_fin', '>', rec.fecha_inicio),
            ], limit=1)
            if choque:
                raise ValidationError(_(
                    'El responsable %(user)s ya tiene la cita %(cita)s en ese horario.',
                    user=rec.user_id.name, cita=choque.name))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', 'Nuevo') == 'Nuevo':
                vals['name'] = self.env['ir.sequence'].next_by_code('sv.cita') or 'Nuevo'
        return super().create(vals_list)

    @api.depends('name', 'partner_id.name')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = '%s - %s' % (rec.name, rec.partner_id.name) if rec.partner_id else rec.name

    def action_confirmar(self):
        self.write({'state': 'confirmada'})

    def action_iniciar(self):
        self.write({'state': 'en_curso'})

    def action_realizada(self):
        self.write({'state': 'realizada'})

    def action_cancelar(self):
        self.write({'state': 'cancelada'})

    def action_no_asistio(self):
        self.write({'state': 'no_asistio'})

    def action_borrador(self):
        self.write({'state': 'borrador'})
