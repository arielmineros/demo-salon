# -*- coding: utf-8 -*-
from odoo import fields, models

from .common import CLASSIFICATIONS, COST_TYPES, OPERATION_TYPES, SECTORS, SV_COUNTRY_CODE

# Reglas de sv_rrhh que se proponen por defecto (se pueden cambiar en Ajustes).
DEFAULT_RULES = {
    'sv_ret_isr_rule_ids': ['regular_rule_income_tax', 'regular_rule_income_tax_recalculation',
                            'aguinaldo_rule_income_tax'],
    'sv_ret_fees_rule_ids': ['regular_rule_income_tax_professional_services'],
    # Las mismas que suma la regla SV_ISR como ingreso (sin la llegada tarde, que no la incluye).
    'sv_ret_taxable_rule_ids': ['regular_rule_basic', 'vacation_rule_basic', 'sick_leave_rule_basic',
                                'regular_rule_overtime_day', 'regular_rule_night_shift',
                                'regular_rule_holiday_day', 'regular_rule_vacation_premium',
                                'regular_rule_commission'],
    'sv_ret_aguinaldo_rule_ids': ['aguinaldo_rule_basic', 'aguinaldo_rule_bonus'],
    'sv_ret_isss_rule_ids': ['regular_rule_isss'],
    'sv_ret_pension_rule_ids': ['regular_rule_pension'],
}


class ResCompany(models.Model):
    _inherit = 'res.company'

    # --- Nómina -------------------------------------------------------------------------------
    sv_ret_struct_ids = fields.Many2many(
        'hr.payroll.structure', 'sv_ret_company_struct_rel', 'company_id', 'struct_id',
        string="Estructuras salariales (retenciones)",
        help="Estructuras cuyos recibos generan retenciones. Vacío: todas.")
    sv_ret_isr_rule_ids = fields.Many2many(
        'hr.salary.rule', 'sv_ret_company_isr_rule_rel', 'company_id', 'rule_id',
        string="Reglas de ISR (empleados)")
    sv_ret_fees_rule_ids = fields.Many2many(
        'hr.salary.rule', 'sv_ret_company_fees_rule_rel', 'company_id', 'rule_id',
        string="Reglas de ISR de honorarios")
    sv_ret_taxable_rule_ids = fields.Many2many(
        'hr.salary.rule', 'sv_ret_company_taxable_rule_rel', 'company_id', 'rule_id',
        string="Reglas de monto devengado",
        help="Columna G del F-14: devengado sin aguinaldo ni bonificaciones; para el código 01 incluye "
             "AFP y cotizaciones (es el devengado bruto).")
    sv_ret_bonus_rule_ids = fields.Many2many(
        'hr.salary.rule', 'sv_ret_company_bonus_rule_rel', 'company_id', 'rule_id',
        string="Reglas de bonificaciones y gratificaciones")
    sv_ret_aguinaldo_rule_ids = fields.Many2many(
        'hr.salary.rule', 'sv_ret_company_aguinaldo_rule_rel', 'company_id', 'rule_id',
        string="Reglas de aguinaldo",
        help="Se separa en exento y gravado con el parámetro de sv_rrhh 'sv_aguinaldo_isr_exempt'.")
    sv_ret_isss_rule_ids = fields.Many2many(
        'hr.salary.rule', 'sv_ret_company_isss_rule_rel', 'company_id', 'rule_id',
        string="Reglas de ISSS (laboral)")
    sv_ret_pension_rule_ids = fields.Many2many(
        'hr.salary.rule', 'sv_ret_company_pension_rule_rel', 'company_id', 'rule_id',
        string="Reglas de AFP/IPSFA (laboral)",
        help="Va a la columna AFP; si la AFP del empleado es del régimen IPSFA, a la columna IPSFA.")
    sv_ret_inpep_rule_ids = fields.Many2many(
        'hr.salary.rule', 'sv_ret_company_inpep_rule_rel', 'company_id', 'rule_id', string="Reglas de INPEP")
    sv_ret_cefafa_rule_ids = fields.Many2many(
        'hr.salary.rule', 'sv_ret_company_cefafa_rule_rel', 'company_id', 'rule_id', string="Reglas de CEFAFA")
    sv_ret_bienestar_rule_ids = fields.Many2many(
        'hr.salary.rule', 'sv_ret_company_bienestar_rule_rel', 'company_id', 'rule_id',
        string="Reglas de Bienestar Magisterial")
    sv_ret_isss_ivm_rule_ids = fields.Many2many(
        'hr.salary.rule', 'sv_ret_company_isss_ivm_rule_rel', 'company_id', 'rule_id',
        string="Reglas de ISSS IVM")
    sv_ret_payroll_type_id = fields.Many2one(
        'sv.retention.type', string="Tipo de retención de empleados")
    sv_ret_fees_type_id = fields.Many2one(
        'sv.retention.type', string="Tipo de retención de honorarios en nómina")
    sv_ret_payroll_operation_type = fields.Selection(OPERATION_TYPES, string="Tipo de operación (nómina)", default='1')
    sv_ret_payroll_classification = fields.Selection(CLASSIFICATIONS, string="Clasificación (nómina)", default='2')
    sv_ret_payroll_sector = fields.Selection(SECTORS, string="Sector (nómina)")
    sv_ret_payroll_cost_type = fields.Selection(COST_TYPES, string="Tipo de costo/gasto (nómina)", default='2')

    # --- Contabilidad -------------------------------------------------------------------------
    sv_ret_journal_id = fields.Many2one(
        'account.journal', string="Diario de retenciones manuales",
        domain="[('type', '=', 'general'), ('company_id', '=', id)]")

    # --- Validación y archivos ----------------------------------------------------------------
    sv_ret_afp_cap = fields.Float(
        string="Tope mensual AFP (F-14)", default=472.93,
        help="Monto máximo de cotización AFP que acepta el anexo (manual F-14 v16: $472.93).")
    sv_ret_isss_cap = fields.Float(
        string="Tope mensual ISSS (F-14)", default=30.00,
        help="Monto máximo de cotización ISSS que acepta el anexo (manual F-14 v16: $30.00).")
    sv_ret_file_encoding = fields.Selection(
        [('windows-1252', 'Windows-1252 (CSV de Excel)'), ('utf-8', 'UTF-8')],
        string="Codificación de los archivos", default='windows-1252', required=True,
        help="Los manuales no indican la codificación; el archivo que se genera desde Excel en "
             "Windows es Windows-1252.")

    def _sv_ret_apply_defaults(self):
        """Completa la configuración vacía con las reglas y los tipos de sv_rrhh y de este módulo."""
        def refs(names):
            records = self.env['hr.salary.rule']
            for name in names:
                records |= self.env.ref('sv_rrhh.%s' % name, raise_if_not_found=False) or records.browse()
            return records

        payroll_type = self.env.ref('sv_retenciones_renta.retention_type_payroll', raise_if_not_found=False)
        fees_type = self.env.ref('sv_retenciones_renta.retention_type_payroll_fees', raise_if_not_found=False)
        for company in self:
            values = {}
            for field_name, names in DEFAULT_RULES.items():
                if not company[field_name]:
                    rules = refs(names)
                    if rules:
                        values[field_name] = [(6, 0, rules.ids)]
            if not company.sv_ret_payroll_type_id and payroll_type:
                values['sv_ret_payroll_type_id'] = payroll_type.id
            if not company.sv_ret_fees_type_id and fees_type:
                values['sv_ret_fees_type_id'] = fees_type.id
            if values:
                company.write(values)
        salvador = self.env.ref('base.sv', raise_if_not_found=False)
        if salvador and not salvador.sv_mh_code:
            salvador.sv_mh_code = SV_COUNTRY_CODE
