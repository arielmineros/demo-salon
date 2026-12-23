from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    sv_attendance_approver_ids = fields.Many2many(
        'res.users', 'sv_attendance_approver_rel', 'company_id', 'user_id',
        string="Responsables de aprobar los cierres de asistencia",
        domain=[('share', '=', False)],
        help="Reciben la actividad \"Revisa y aprueba la Planilla…\" de cada cierre de quincena. "
             "Si no hay nadie, el cierre no crea actividades.")
