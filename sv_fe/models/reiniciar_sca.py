from odoo import models
from odoo.exceptions import UserError


class ReiniciarSca(models.Model):
    _inherit = "odoosv.fiscal.document"

    def reiniciar_sca(self):
        try:
            documentos = self.env["odoosv.fiscal.document"].search(
                [("sequencia_id", "!=", False)], 
                limit=5 
            )
            secuencias = documentos.mapped("sequencia_id")

            secuencias_a_reiniciar = secuencias.filtered(
                lambda s: s.prefix and s.prefix.startswith("DTE")
            )

            if secuencias_a_reiniciar:
                secuencias_a_reiniciar.write({"number_next_actual": 1})

        except Exception as e:
            raise UserError("Error al reiniciar SCA: %s" % str(e))
        return True
