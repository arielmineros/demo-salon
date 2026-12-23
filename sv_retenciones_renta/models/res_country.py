# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class ResCountry(models.Model):
    _inherit = 'res.country'

    sv_mh_code = fields.Char(
        string="Código de país MH",
        size=4,
        help="Código de 4 dígitos de la tabla de países del manual del anexo F-14 (columna B), "
             "p. ej. 9300 para El Salvador. Es obligatorio para los sujetos no domiciliados.")

    @api.constrains('sv_mh_code')
    def _check_sv_mh_code(self):
        for country in self:
            if country.sv_mh_code and (len(country.sv_mh_code) != 4 or not country.sv_mh_code.isdigit()):
                raise ValidationError(_("El código de país MH de %s debe tener 4 dígitos.", country.name))
