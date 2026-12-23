# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import ValidationError

from .common import INCOME_CODE_CATEGORIES


class SvRetentionIncomeCode(models.Model):
    _name = 'sv.retention.income.code'
    _description = 'Código de ingreso (retenciones de renta)'
    _order = 'code'
    _rec_names_search = ['code', 'name']

    code = fields.Char(string="Código", size=2, required=True)
    name = fields.Char(string="Descripción", required=True, translate=False)
    category = fields.Selection(INCOME_CODE_CATEGORIES, string="Categoría", required=True)
    non_domiciled = fields.Boolean(
        string="Sujetos no domiciliados",
        help="Código propio de rentas o servicios de sujetos no domiciliados.")
    payroll = fields.Boolean(
        string="Servicios de carácter permanente",
        help="Código de servicios con subordinación o dependencia laboral (01, 60, 80 a 83). En el "
             "F-910 se informan en su totalidad, con o sin retención.")
    active = fields.Boolean(default=True)
    note = fields.Text(string="Observaciones")

    _sql_constraints = [
        ('code_unique', 'unique(code)', "El código de ingreso ya existe."),
    ]

    @api.depends('code', 'name')
    def _compute_display_name(self):
        for income in self:
            income.display_name = "%s - %s" % (income.code, income.name) if income.code else income.name

    @api.constrains('code')
    def _check_code(self):
        for income in self:
            if not income.code or len(income.code) != 2 or not income.code.isdigit():
                raise ValidationError(_("El código de ingreso debe tener 2 dígitos (p. ej. 01)."))
