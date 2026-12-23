# -*- coding: utf-8 -*-
##############################################################################
#
#    Odoo
#
##############################################################################
import logging
from odoo import fields, models
_logger = logging.getLogger(__name__)
class sv_fe_product_template(models.Model):
    _inherit='product.template'

    precio_sugerido=fields.Float(string="Precio Sugerido",digits='Product Price',default=0.0)


class sv_fe_product_product(models.Model):
    _inherit='product.product'

    precio_sugerido=fields.Float(string="Precio Sugerido",digits='Product Price',default=0.0)

   
