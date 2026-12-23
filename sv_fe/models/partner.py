import logging
from odoo import fields, models
from .dte_account_move import (
    TIPO_INGRESODTE, TIPO_OPERACIONDTE, TIPO_OPERACIONDTE_COMPRAS,
    CLASIFICACION, TIPO_COSTO_GASTO, SECTOR,
)
_logger = logging.getLogger(__name__)

class sv_fe_partner(models.Model):
    _inherit='res.partner'
    otrodoc=fields.Char(String="Otro documento ")
    pasaporte=fields.Char(String="Pasaporte")
    carnet_residente=fields.Char(String="Carnet De Residente")

    # Valores por defecto de los anexos; se copian a la factura al elegir el contacto
    tipo_ingresodte=fields.Selection(selection=TIPO_INGRESODTE, string='Tipo de Ingreso DTE', tracking=True)
    tipo_operaciondte=fields.Selection(selection=TIPO_OPERACIONDTE, string='Tipo de Operación DTE (Ventas)', tracking=True)
    tipo_operaciondte_compras=fields.Selection(selection=TIPO_OPERACIONDTE_COMPRAS, string='Tipo de Operación DTE (Compras)', tracking=True)
    clasificacion=fields.Selection(selection=CLASIFICACION, string='Clasificación', tracking=True)
    tipo_costo_gasto=fields.Selection(selection=TIPO_COSTO_GASTO, string='Tipo de costo/gasto', tracking=True)
    sector=fields.Selection(selection=SECTOR, string='Sector', tracking=True)
