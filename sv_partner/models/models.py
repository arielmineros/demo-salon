# -*- coding: utf-8 -*-
##############################################################################
#
#    Odoo
#
##############################################################################
import base64
import json
import re
import requests
import logging
import time
from datetime import datetime
from collections import OrderedDict
from odoo import api, fields, models,_
from odoo.exceptions import ValidationError
from odoo.tools.safe_eval import safe_eval
_logger = logging.getLogger(__name__)


    
class odoosv_category(models.Model):
    _inherit='product.category'
    code=fields.Integer("Codigo",select=True)

class odoosv_user(models.Model):
    _inherit='res.users'
    code=fields.Integer("Codigo",select=True)

class odoosv_partner(models.Model):
    _inherit='res.partner'
    _sql_constraints = [
        ('NIT_Unico', 'unique (company_id,nit)', 'NIT debe ser unico por Compania'),
        ('NRC_Unico', 'unique (company_id,nrc)', 'NRC debe ser unico por Compania'),
        ('DUI_Unico', 'unique (company_id,dui)', 'DUI/CEDULA debe ser unico por Compania')
    ]
    nrc=fields.Char("NRC",copy=False)
    nit=fields.Char("NIT",select=True,copy=False)
    giro=fields.Char("Giro")
    dui=fields.Char("DUI/Cedula",copy=False)
    nombres=fields.Char("Nombres")
    apellidos=fields.Char("Apellidos")
    razon_social=fields.Char("Razón social")
    referencia_ids=fields.One2many(comodel_name='odoosv.partner.referencia',inverse_name='partner_id',string='Referencias')
    customer_code = fields.Char(string='Código de Cliente')
    contract_number = fields.Char(string='Número de Contrato')

    # ------------------------------------------------------------------
    # NIT y DUI: se guardan sin guiones ni espacios
    #   DUI: 9 dígitos (00000000-0 -> 000000000)
    #   NIT: 14 dígitos (0000-000000-000-0) o 9 si es el DUI homologado como NIT
    # 'NA' se acepta como "no aplica". El largo solo se valida en contactos de El Salvador o sin
    # país: a los clientes del exterior (exportación) el NIT es su identificación fiscal extranjera.
    # ------------------------------------------------------------------
    @api.model
    def _sv_limpiar_documento(self, valor):
        if not valor:
            return valor
        limpio = re.sub(r'[\s-]', '', valor)
        return 'NA' if limpio.upper() == 'NA' else limpio

    @api.model
    def _sv_limpiar_vals(self, vals):
        for campo in ('nit', 'dui'):
            if vals.get(campo):
                vals[campo] = self._sv_limpiar_documento(vals[campo])
        return vals

    @api.model_create_multi
    def create(self, vals_list):
        return super().create([self._sv_limpiar_vals(dict(vals)) for vals in vals_list])

    def write(self, vals):
        return super().write(self._sv_limpiar_vals(dict(vals)))

    @api.onchange('nit')
    def _onchange_sv_nit(self):
        if self.nit:
            self.nit = self._sv_limpiar_documento(self.nit)

    @api.onchange('dui')
    def _onchange_sv_dui(self):
        if self.dui:
            self.dui = self._sv_limpiar_documento(self.dui)

    @api.constrains('nit', 'dui', 'country_id')
    def _check_sv_nit_dui(self):
        for partner in self:
            if partner.country_id and partner.country_id.code != 'SV':
                continue
            if partner.dui and partner.dui != 'NA' and not re.fullmatch(r'\d{9}', partner.dui):
                raise ValidationError(_(
                    "El DUI de %(nombre)s debe tener 9 dígitos, sin guiones (ej. 012345678).",
                    nombre=partner.display_name))
            if partner.nit and partner.nit != 'NA' and not re.fullmatch(r'\d{14}|\d{9}', partner.nit):
                raise ValidationError(_(
                    "El NIT de %(nombre)s debe tener 14 dígitos sin guiones (ej. 06140101011011), "
                    "o 9 si es el DUI homologado como NIT.", nombre=partner.display_name))

    @api.constrains('nit', 'dui')
    def _check_sv_documento_unico(self):
        """Un mismo DUI o NIT no puede estar en dos contactos (sería el mismo cliente/proveedor duplicado).

        La restricción SQL unique(company_id, nit) no lo impide en los contactos compartidos (sin
        compañía), porque PostgreSQL no compara los NULL. Aquí se compara cruzado (el DUI de uno contra
        el NIT homologado de otro), se incluyen los archivados y se ignoran 'NA' y los contactos de la
        misma empresa (direcciones y personas de contacto)."""
        for partner in self:
            valores = [v for v in {partner.nit, partner.dui} if v and v != 'NA']
            if not valores:
                continue
            otro = self.with_context(active_test=False).search([
                ('id', '!=', partner.id),
                ('commercial_partner_id', '!=', partner.commercial_partner_id.id),
                '|', ('nit', 'in', valores), ('dui', 'in', valores),
            ], limit=1)
            if otro:
                campo, valor = ('NIT', otro.nit) if otro.nit in valores else ('DUI', otro.dui)
                raise ValidationError(_(
                    "El número %(valor)s ya está registrado como %(campo)s del contacto %(otro)s%(archivado)s. "
                    "Búsquelo y úselo en vez de crear uno nuevo.",
                    valor=valor, campo=campo, otro=otro.display_name,
                    archivado=_(" (archivado)") if not otro.active else ''))


class odoosv_move(models.Model):
    _inherit='account.move'
    nit=fields.Char("NIT",related='partner_id.nit',store=True)

class odoosv_referencia(models.Model):
    _name='odoosv.partner.referencia'
    _description='Referencia crediticia'

    name=fields.Char("Nombre")
    telefono=fields.Char("Telefono")
    email=fields.Char("Email")
    comentario=fields.Char("Comentario")
    partner_id=fields.Many2one('res.partner',string="Contacto")

class resPartner(models.Model):
    _inherit = 'res.partner'
    telefono=fields.Char("Telefono")
    comentario=fields.Char("Comentario")
    referencia_ids = fields.One2many('odoosv.partner.referencia', 'partner_id', string="Referencias")

