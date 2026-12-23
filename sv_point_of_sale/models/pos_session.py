from odoo import models, fields, api

class PosSession(models.Model):
    _inherit = 'pos.session'

    def _loader_params_partner(self):
  
        result = super()._loader_params_partner()
        result['search_params']['fields'].append('nit')
        return result