from odoo import models, fields, api, _
from odoo.exceptions import UserError
import base64
from datetime import datetime
import io
from PIL import Image, ImageDraw, ImageFont
import qrcode
from odoo.tools import html_escape
from odoo import http
from odoo.http import request
from io import BytesIO
from lxml import html
import time
import subprocess
from dateutil.relativedelta import relativedelta
from datetime import date, datetime, timedelta
import requests
import calendar
import logging

_logger = logging.getLogger(__name__)


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"
    is_compra = fields.Boolean(string="Es compra")

    @api.depends("product_id", "product_uom_id")
    def _compute_price_unit(self):
        for line in self:
            if (
                not line.product_id
                or line.display_type in ("line_section", "line_note")
                or line.is_imported
            ):
                continue
            if line.move_id.is_sale_document(include_receipts=True):
                document_type = "sale"
            elif line.move_id.is_purchase_document(include_receipts=True):
                document_type = "purchase"
            else:
                document_type = "other"
            if line.is_compra:
                continue
            else:
                line.price_unit = line.product_id._get_tax_included_unit_price(
                    line.move_id.company_id,
                    line.move_id.currency_id,
                    line.move_id.date,
                    document_type,
                    fiscal_position=line.move_id.fiscal_position_id,
                    product_uom=line.product_uom_id,
                )
    def _compute_name(self):
        """
        En las líneas que vienen del DTE (is_compra) se conserva la descripción
        del proveedor al asignar el producto real; las demás se comportan igual.
        """
        descripciones = {
            line: line.name
            for line in self
            if line.is_compra
            and line.display_type == 'product'
            and line.name
            and line.move_id.inalterable_hash is False
        }
        super()._compute_name()
        for line, descripcion in descripciones.items():
            line.name = descripcion

    @api.depends('product_id', 'product_uom_id')
    def _compute_tax_ids(self):
        """
        comentar esta accion para que no cambie los impuesto cuando solo cuando sea compra por correo
        """
        for line in self:
            if line.display_type in ('line_section', 'line_note', 'payment_term') or line.is_imported:
                continue
            if line.product_id or (line.display_type != 'discount' and (line.account_id.tax_ids or not line.tax_ids)):
                #esta es la modifcaiones con el if 
                if line.is_compra:
                    continue
                else:
                    line.tax_ids = line._get_computed_taxes()
