# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import ValidationError

from .common import (
    CLASSIFICATIONS,
    COST_TYPES,
    OPERATION_TYPES,
    SECTORS,
    TAX_CLASSIFICATIONS,
)


class SvRetentionType(models.Model):
    _name = 'sv.retention.type'
    _description = 'Tipo de retención de renta'
    _inherit = ['mail.thread']
    _order = 'sequence, name'
    _check_company_auto = True

    sequence = fields.Integer(default=10)
    name = fields.Char(string="Nombre", required=True, tracking=True)
    code = fields.Char(string="Código interno", required=True, tracking=True)
    description = fields.Text(string="Descripción")
    active = fields.Boolean(default=True, tracking=True)
    company_id = fields.Many2one(
        'res.company', string="Compañía",
        help="Vacío: el tipo se puede usar en todas las compañías.")

    beneficiary_type = fields.Selection(
        [('natural', 'Persona natural'), ('juridica', 'Persona jurídica'), ('ambos', 'Ambos')],
        string="Tipo de beneficiario", required=True, default='ambos')
    domicile = fields.Selection(
        [('1', 'Domiciliado'), ('2', 'No domiciliado')],
        string="Domicilio del beneficiario", required=True, default='1')
    origin = fields.Selection(
        [('invoice', 'Facturas de proveedor'), ('payroll', 'Nómina'), ('manual', 'Manual'),
         ('any', 'Cualquiera')],
        string="Origen", required=True, default='any',
        help="Documento del que proviene la retención.")
    classification = fields.Selection(
        TAX_CLASSIFICATIONS, string="Clasificación tributaria", required=True, default='acreditable',
        tracking=True)
    base_type = fields.Selection(
        [('untaxed', 'Monto sin IVA del documento'),
         ('gross', 'Monto bruto pagado o acreditado'),
         ('payroll', 'Ingreso gravado de la nómina (tablas de retención)')],
        string="Base de cálculo", required=True, default='untaxed')
    rate_ids = fields.One2many('sv.retention.type.rate', 'type_id', string="Porcentajes")
    current_rate = fields.Float(
        string="Porcentaje vigente", compute='_compute_current_rate', digits=(5, 2))
    legal_article = fields.Char(string="Artículo legal aplicable", tracking=True)
    income_code_id = fields.Many2one(
        'sv.retention.income.code', string="Código de ingreso", required=True, tracking=True)

    # Columnas S, T, U y V del F-14 (valor por defecto cuando el documento no las trae)
    operation_type = fields.Selection(OPERATION_TYPES, string="Tipo de operación (F-14)")
    f14_classification = fields.Selection(CLASSIFICATIONS, string="Clasificación (F-14)")
    sector = fields.Selection(SECTORS, string="Sector (F-14)")
    cost_type = fields.Selection(COST_TYPES, string="Tipo de costo/gasto (F-14)")

    tax_ids = fields.Many2many(
        'account.tax', 'sv_retention_type_tax_rel', 'type_id', 'tax_id',
        string="Impuestos de ISR", check_company=True,
        domain="[('type_tax_use', '=', 'purchase')]",
        help="Impuestos de compras que generan esta retención al publicar la factura.")
    liability_account_id = fields.Many2one(
        'account.account', string="Cuenta de pasivo (ISR por pagar)", check_company=True,
        tracking=True)
    counterpart_account_id = fields.Many2one(
        'account.account', string="Cuenta de contrapartida", check_company=True,
        help="Solo para retenciones manuales: cuenta que se debita (normalmente la cuenta por pagar "
             "al proveedor). Vacío: la cuenta por pagar del contacto.")
    date_from = fields.Date(string="Vigente desde")
    date_to = fields.Date(string="Vigente hasta")
    note = fields.Text(string="Observaciones")

    _sql_constraints = [
        ('code_company_unique', 'unique(code, company_id)', "Ya existe un tipo de retención con ese código."),
    ]

    @api.depends('rate_ids.rate', 'rate_ids.date_from', 'rate_ids.date_to')
    def _compute_current_rate(self):
        today = fields.Date.context_today(self)
        for rtype in self:
            rate = rtype._get_rate_line(today)
            rtype.current_rate = rate.rate if rate else 0.0

    @api.constrains('date_from', 'date_to')
    def _check_dates(self):
        for rtype in self:
            if rtype.date_from and rtype.date_to and rtype.date_from > rtype.date_to:
                raise ValidationError(_("La vigencia del tipo %s termina antes de empezar.", rtype.name))

    def _is_valid_on(self, date):
        self.ensure_one()
        return (not self.date_from or self.date_from <= date) and (not self.date_to or date <= self.date_to)

    def _get_rate_line(self, date):
        self.ensure_one()
        return self.rate_ids.filtered(
            lambda r: (not r.date_from or r.date_from <= date) and (not r.date_to or date <= r.date_to)
        ).sorted(lambda r: r.date_from or fields.Date.to_date('1900-01-01'), reverse=True)[:1]

    def _get_rate(self, date):
        """Porcentaje vigente en la fecha; None si el tipo no tiene porcentaje para esa fecha."""
        line = self._get_rate_line(date)
        return line.rate if line else None


class SvRetentionTypeRate(models.Model):
    _name = 'sv.retention.type.rate'
    _description = 'Porcentaje de retención por vigencia'
    _order = 'date_from desc, id desc'

    type_id = fields.Many2one('sv.retention.type', string="Tipo de retención", required=True, ondelete='cascade')
    rate = fields.Float(string="Porcentaje", required=True, digits=(5, 2))
    date_from = fields.Date(string="Desde", required=True)
    date_to = fields.Date(string="Hasta")
    legal_basis = fields.Char(string="Base legal")

    @api.constrains('rate', 'date_from', 'date_to', 'type_id')
    def _check_rate(self):
        for line in self:
            if not 0 < line.rate <= 100:
                raise ValidationError(_("El porcentaje de retención debe ser mayor que 0 y no mayor que 100."))
            if line.date_to and line.date_to < line.date_from:
                raise ValidationError(_("La vigencia del porcentaje termina antes de empezar."))
            for other in line.type_id.rate_ids - line:
                if line.date_from <= (other.date_to or fields.Date.to_date('9999-12-31')) and \
                        other.date_from <= (line.date_to or fields.Date.to_date('9999-12-31')):
                    raise ValidationError(_(
                        "El tipo %s tiene dos porcentajes con vigencias que se traslapan.", line.type_id.name))
