from odoo import fields, models


class ResUsers(models.Model):
    _inherit = 'res.users'

    sv_pos_config_ids = fields.Many2many(
        'pos.config', 'sv_pos_config_res_users_rel', 'user_id', 'config_id',
        string='Cajas asignadas',
        help='Si se asigna una o más cajas, el usuario solo ve esas cajas del '
             'punto de venta (y sus sesiones). Vacío = ve todas, como siempre.')
