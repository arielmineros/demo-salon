from odoo import api, fields, models

import logging

_logger = logging.getLogger(__name__)


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'
    @api.onchange("pos_iface_tipproduct")
    def pasar_config(self): 
        for r in self:
            r.pos_config_id.propinas_activo=r.pos_iface_tipproduct
            print("--------------------------------------------------------")
            print("se paso el valor de ", r.pos_iface_tipproduct)
           
    @api.onchange("pos_tip_product_id")
    def pasar_config2(self):
        for r in self:
            r.pos_config_id.producto_propina=r.pos_tip_product_id.id
    
    
class PosConfigInherit(models.Model):
    _inherit = 'pos.config'
    propinas_activo=fields.Boolean(string="habilita los tips")
    producto_propina= fields.Many2one(
        comodel_name='product.product',
     
    )
