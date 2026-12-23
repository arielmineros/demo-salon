# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class SvCitaCancelarWizard(models.TransientModel):
    _name = 'sv.cita.cancelar.wizard'
    _description = 'Cancelar citas'

    cita_ids = fields.Many2many('sv.cita', string='Citas',
                                default=lambda self: self._default_cita_ids())
    motivo_id = fields.Many2one('sv.cita.motivo.cancelacion', string='Motivo', required=True)
    detalle = fields.Text(string='Detalle')
    enviar_correo = fields.Boolean(string='Avisar al cliente por correo')
    plantilla_id = fields.Many2one(
        'mail.template', string='Plantilla', domain="[('model', '=', 'sv.cita')]",
        default=lambda self: self.env.ref('sv_citas.mail_template_cita_cancelada',
                                          raise_if_not_found=False))

    @api.model
    def _default_cita_ids(self):
        if self.env.context.get('active_model') == 'sv.cita':
            return [fields.Command.set(self.env.context.get('active_ids', []))]
        return False

    def action_cancelar(self):
        self.ensure_one()
        citas = self.cita_ids.filtered(lambda c: c.state not in ('cancelada', 'realizada'))
        if not citas:
            raise UserError(_('No hay citas que se puedan cancelar.'))
        citas._cancelar(self.motivo_id, self.detalle)
        if self.enviar_correo and self.plantilla_id:
            citas._enviar_plantilla(self.plantilla_id)
        return {'type': 'ir.actions.act_window_close'}


class SvCitaReprogramarWizard(models.TransientModel):
    _name = 'sv.cita.reprogramar.wizard'
    _description = 'Reprogramar citas'

    cita_ids = fields.Many2many('sv.cita', string='Citas',
                                default=lambda self: self._default_cita_ids())
    horas = fields.Float(string='Mover (horas)',
                         help='Horas a mover las citas seleccionadas. Use un valor '
                              'negativo para adelantarlas.')
    user_id = fields.Many2one('res.users', string='Nuevo responsable',
                              help='Opcional: asigna las citas a otro responsable.')

    @api.model
    def _default_cita_ids(self):
        if self.env.context.get('active_model') == 'sv.cita':
            return [fields.Command.set(self.env.context.get('active_ids', []))]
        return False

    def action_reprogramar(self):
        self.ensure_one()
        if not self.horas and not self.user_id:
            raise UserError(_('Indique las horas a mover o un nuevo responsable.'))
        citas = self.cita_ids.filtered(lambda c: c.state in ('borrador', 'confirmada'))
        if not citas:
            raise UserError(_('Solo se pueden reprogramar citas en borrador o confirmadas.'))
        citas.reprogramar(self.horas, self.user_id)
        return {'type': 'ir.actions.act_window_close'}
