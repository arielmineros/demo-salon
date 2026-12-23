"""Aprobar o rechazar horas extra, con las horas que se pagan de cada día."""
from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Command


class SvOvertimeReview(models.TransientModel):
    _name = 'sv.overtime.review'
    _description = 'Revisar horas extra'

    mode = fields.Selection([('approve', "Aprobar"), ('refuse', "Rechazar")], required=True, default='approve')
    overtime_ids = fields.Many2many('sv.overtime', string="Horas extra")
    line_ids = fields.One2many('sv.overtime.review.line', 'review_id', string="Días")
    note = fields.Char(string="Comentario")

    @api.model
    def default_get(self, fields_list):
        result = super().default_get(fields_list)
        overtime_ids = self.env.context.get('default_overtime_ids') or []
        if 'line_ids' in fields_list and overtime_ids:
            result['line_ids'] = [
                Command.create({'overtime_id': overtime.id, 'hours': overtime.proposed_day_hours,
                                'night_hours': overtime.proposed_night_hours})
                for overtime in self.env['sv.overtime'].browse(overtime_ids)
            ]
        return result

    def action_confirm(self):
        self.ensure_one()
        if self.mode == 'refuse':
            if not self.note:
                raise UserError(self.env._("Escribe el motivo del rechazo."))
            self.line_ids.overtime_id.action_refuse(note=self.note)
        else:
            for line in self.line_ids:
                if line.hours < 0 or line.hours > line.proposed_day_hours + 0.001:
                    raise UserError(self.env._(
                        "%(employee)s: las horas normales a pagar no pueden pasar de las que marcó fuera del turno "
                        "(%(hours)s).", employee=line.employee_id.name, hours=line.proposed_day_hours))
                if line.night_hours < 0 or line.night_hours > line.proposed_night_hours + 0.001:
                    raise UserError(self.env._(
                        "%(employee)s: las horas nocturnas a pagar no pueden pasar de las que marcó en la franja "
                        "nocturna (%(hours)s).", employee=line.employee_id.name, hours=line.proposed_night_hours))
                line.overtime_id.action_approve(
                    hours=line.hours + line.night_hours, night_hours=line.night_hours, note=self.note or None)
        return {'type': 'ir.actions.act_window_close'}


class SvOvertimeReviewLine(models.TransientModel):
    _name = 'sv.overtime.review.line'
    _description = 'Día de horas extra a revisar'

    review_id = fields.Many2one('sv.overtime.review', required=True, ondelete='cascade')
    overtime_id = fields.Many2one('sv.overtime', required=True, ondelete='cascade')
    employee_id = fields.Many2one(related='overtime_id.employee_id')
    date = fields.Date(related='overtime_id.date')
    kind = fields.Selection(related='overtime_id.kind')
    check_in = fields.Datetime(related='overtime_id.check_in')
    check_out = fields.Datetime(related='overtime_id.check_out')
    proposed_day_hours = fields.Float(related='overtime_id.proposed_day_hours', string="Normales propuestas")
    proposed_night_hours = fields.Float(related='overtime_id.proposed_night_hours', string="Nocturnas propuestas")
    hours = fields.Float(string="Normales a pagar")
    night_hours = fields.Float(string="Nocturnas a pagar")
