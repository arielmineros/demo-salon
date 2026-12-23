"""Parámetros legales con vigencia por fecha (tasas, topes y tablas de El Salvador).

Equivalente Community de hr.rule.parameter de la nómina Enterprise: cada parámetro tiene
versiones con fecha de inicio y la nómina usa la vigente a la fecha final del período.
Para un cambio de ley se agrega una versión nueva; no se modifica el código.
"""
import ast

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError


class SvRuleParameter(models.Model):
    _name = 'sv.rule.parameter'
    _description = 'Parámetro legal de planilla'
    _order = 'name'

    name = fields.Char(string="Nombre", required=True)
    code = fields.Char(string="Código", required=True, help="Código usado en las reglas salariales.")
    description = fields.Html(string="Descripción")
    parameter_version_ids = fields.One2many(
        'sv.rule.parameter.value', 'rule_parameter_id', string="Versiones")

    _sql_constraints = [
        ('sv_rule_parameter_code_unique', 'unique(code)', "Ya existe un parámetro con ese código."),
    ]

    @api.model
    def _get_parameter_from_code(self, code, date=None):
        """Valor (ya interpretado) del parámetro vigente a la fecha indicada (hoy si no se indica)."""
        date = date or fields.Date.context_today(self)
        version = self.env['sv.rule.parameter.value'].sudo().search([
            ('code', '=', code),
            ('date_from', '<=', date),
        ], order='date_from desc', limit=1)
        if not version:
            raise UserError(self.env._(
                "No hay un valor vigente al %(date)s para el parámetro legal '%(code)s'.",
                date=date, code=code))
        return ast.literal_eval(version.parameter_value)


class SvRuleParameterValue(models.Model):
    _name = 'sv.rule.parameter.value'
    _description = 'Versión de parámetro legal de planilla'
    _order = 'date_from desc'
    _rec_name = 'rule_parameter_id'

    rule_parameter_id = fields.Many2one(
        'sv.rule.parameter', string="Parámetro", required=True, ondelete='cascade', index=True)
    code = fields.Char(related='rule_parameter_id.code', store=True, index=True)
    date_from = fields.Date(string="Vigente desde", required=True)
    parameter_value = fields.Text(
        string="Valor", required=True,
        help="Literal de Python: número, lista, tupla o diccionario (ver la descripción del parámetro).")

    _sql_constraints = [
        ('sv_rule_parameter_value_unique', 'unique(rule_parameter_id, date_from)',
         "Un parámetro no puede tener dos versiones con la misma fecha de inicio."),
    ]

    @api.constrains('parameter_value')
    def _check_parameter_value(self):
        for version in self:
            try:
                ast.literal_eval(version.parameter_value)
            except (ValueError, SyntaxError, TypeError) as error:
                raise ValidationError(self.env._(
                    "El valor del parámetro %(code)s no es válido: %(error)s",
                    code=version.code, error=error)) from error
