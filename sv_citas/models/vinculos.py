# -*- coding: utf-8 -*-
"""Vínculos de facturas, movimientos de inventario y contactos con las citas."""
from odoo import fields, models


class AccountMove(models.Model):
    _inherit = 'account.move'

    sv_cita_id = fields.Many2one('sv.cita', string='Cita', copy=False, index='btree_not_null',
                                 readonly=True)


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
