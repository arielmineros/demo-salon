import logging
from odoo import fields, models
_logger = logging.getLogger(__name__)
class AccountMoveReversal(models.TransientModel):
    _inherit = 'account.move.reversal'
    tipo_documento_id=fields.Many2one(comodel_name='odoosv.fiscal.document',store=True,string="Tipo de documento")
    
    def _prepare_default_reversal(self, move):
        vals = super()._prepare_default_reversal(move)

        primer_move = self.move_ids[:1]  
        if primer_move and primer_move.tipo_documento_id.fe_tipo_doc_id.codigo == "03":
            nota = primer_move.tipo_documento_id.nota_relacionada
            vals['tipo_documento_id'] = nota.id if nota else False
            vals['doc_relacionado'] = primer_move.id

        return vals

class OdooFiscalDocument(models.Model):
    _inherit='odoosv.fiscal.document'
    nota_relacionada=fields.Many2one(comodel_name='odoosv.fiscal.document',store=True,string="Tipo de documento")
