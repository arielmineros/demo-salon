# -*- coding: utf-8 -*-
import logging
from odoo import api, fields, models, _
from odoo.exceptions import UserError
_logger = logging.getLogger(__name__)


class sv_fe_activar_normativa(models.TransientModel):
    """Transición de una empresa a otra normativa FE.

    Solo cambia la normativa con la que se emiten los DTE nuevos: los ya sellados por MH
    conservan su esquema y se pueden seguir invalidando."""
    _name='sv_fe.activar_normativa'
    _description='Activar normativa FE'

    company_id=fields.Many2one(comodel_name='res.company',string="Empresa",required=True)
    normativa_actual_id=fields.Many2one(related='company_id.fe_normativa_id',string="Normativa actual")
    normativa_id=fields.Many2one(comodel_name='sv_fe.normativa',string="Nueva normativa",required=True)
    bloqueos=fields.Text("Impide la activación",compute='_compute_revision')
    advertencias=fields.Text("Advertencias",compute='_compute_revision')

    def _documentos_fiscales(self):
        return self.env['odoosv.fiscal.document'].search([
            ('fe_tipo_doc_id', '!=', False),
            '|', ('company_id', '=', self.company_id.id), ('company_id', '=', False),
        ])

    @api.depends('company_id', 'normativa_id')
    def _compute_revision(self):
        Esquema = self.env['sv_fe.esquema_dte']
        for w in self:
            bloqueos, advertencias = [], []
            if w.company_id and w.normativa_id:
                for doc in w._documentos_fiscales():
                    codigo = doc.fe_tipo_doc_id.codigo
                    if doc.fe_esquema_id and doc.fe_esquema_id.normativa_id != w.normativa_id:
                        advertencias.append(_("%(doc)s: se quitará el esquema fijado %(esquema)s.",
                                              doc=doc.name, esquema=doc.fe_esquema_id.display_name))
                    elif doc.fe_esquema_id:
                        continue
                    if not Esquema.search_count([('codigo', '=', codigo), ('normativa_id', '=', w.normativa_id.id),
                                                 ('implementado', '=', True)]):
                        bloqueos.append(_("%(doc)s (DTE %(codigo)s) no tiene un esquema implementado en %(normativa)s.",
                                          doc=doc.name, codigo=codigo, normativa=w.normativa_id.name))
                if w.normativa_id._desde('2.0'):
                    emisor = w.company_id._fe_partner_emisor()
                    if not emisor.fe_distrito_id:
                        bloqueos.append(_("La empresa emisora (%s) no tiene Distrito.", emisor.name))
                    sin_distrito = self.env['res.partner'].search_count([
                        ('fe_municipio_id', '!=', False), ('fe_distrito_id', '=', False)])
                    if sin_distrito:
                        advertencias.append(_(
                            "%s contactos tienen municipio pero no distrito: sus DTE se bloquearán hasta completarlo.",
                            sin_distrito))
                pendientes = self.env['account.move'].search_count([
                    ('company_id', '=', w.company_id.id), ('state', '=', 'posted'),
                    ('sello', '=', False), ('doc_firmado', '!=', False)])
                if pendientes:
                    advertencias.append(_(
                        "%s documentos firmados sin sello de MH (rechazados o en contingencia) se reemitirán "
                        "con la nueva normativa.", pendientes))
            w.bloqueos = "\n".join(bloqueos) or False
            w.advertencias = "\n".join(advertencias) or False

    def action_activar(self):
        self.ensure_one()
        if self.bloqueos:
            raise UserError(self.bloqueos)
        self._documentos_fiscales().filtered(
            lambda d: d.fe_esquema_id and d.fe_esquema_id.normativa_id != self.normativa_id
        ).write({'fe_esquema_id': False})
        _logger.info("Empresa %s: normativa FE %s -> %s (usuario %s)", self.company_id.name,
                     self.company_id.fe_normativa_id.name, self.normativa_id.name, self.env.user.login)
        self.company_id.fe_normativa_id = self.normativa_id
        return {'type': 'ir.actions.act_window_close'}
