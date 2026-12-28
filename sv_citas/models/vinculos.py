# -*- coding: utf-8 -*-
"""Vínculos de facturas, movimientos de inventario y contactos con las citas."""
from odoo import api, fields, models


class AccountMove(models.Model):
    _inherit = 'account.move'

    sv_cita_id = fields.Many2one('sv.cita', string='Cita', copy=False, index='btree_not_null',
                                 readonly=True)
    # Una factura puede cobrar todas las citas de una misma visita.
    sv_cita_ids = fields.Many2many(
        'sv.cita', 'sv_cita_factura_rel', 'move_id', 'cita_id', string='Citas',
        compute='_compute_sv_cita_ids', store=True, copy=False)

    @api.depends('sv_cita_id', 'line_ids.sv_cita_linea_id.cita_id')
    def _compute_sv_cita_ids(self):
        for move in self:
            move.sv_cita_ids = move.sv_cita_id | move.line_ids.sv_cita_linea_id.cita_id


class AccountMoveLine(models.Model):
    _inherit = 'account.move.line'

    sv_cita_linea_id = fields.Many2one('sv.cita.linea', string='Línea de cita', copy=False,
                                       index='btree_not_null', readonly=True)


class StockMove(models.Model):
    _inherit = 'stock.move'

    sv_cita_id = fields.Many2one('sv.cita', string='Cita', copy=False, index='btree_not_null',
                                 readonly=True)
    sv_cita_linea_id = fields.Many2one('sv.cita.linea', string='Línea de cita', copy=False,
                                       index='btree_not_null', readonly=True)


class ResPartner(models.Model):
    _inherit = 'res.partner'

    sv_cita_count = fields.Integer(string='Citas', compute='_compute_sv_cita_count',
                                   groups='sv_citas.group_sv_citas_usuario')

    def _compute_sv_cita_count(self):
        datos = dict(self.env['sv.cita']._read_group(
            [('partner_id', 'in', self.ids)], ['partner_id'], ['__count']))
        for partner in self:
            partner.sv_cita_count = datos.get(partner, 0)

    def action_ver_sv_citas(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('sv_citas.action_sv_cita')
        action['domain'] = [('partner_id', '=', self.id)]
        action['context'] = {'default_partner_id': self.id}
        action['view_mode'] = 'list,calendar,form'
        action['views'] = [(False, 'list'), (False, 'calendar'), (False, 'form')]
        return action
