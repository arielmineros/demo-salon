# -*- coding: utf-8 -*-
from odoo import fields, models



class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    sv_ret_struct_ids = fields.Many2many(related='company_id.sv_ret_struct_ids', readonly=False)
    sv_ret_isr_rule_ids = fields.Many2many(related='company_id.sv_ret_isr_rule_ids', readonly=False)
    sv_ret_fees_rule_ids = fields.Many2many(related='company_id.sv_ret_fees_rule_ids', readonly=False)
    sv_ret_taxable_rule_ids = fields.Many2many(related='company_id.sv_ret_taxable_rule_ids', readonly=False)
    sv_ret_bonus_rule_ids = fields.Many2many(related='company_id.sv_ret_bonus_rule_ids', readonly=False)
    sv_ret_aguinaldo_rule_ids = fields.Many2many(related='company_id.sv_ret_aguinaldo_rule_ids', readonly=False)
    sv_ret_isss_rule_ids = fields.Many2many(related='company_id.sv_ret_isss_rule_ids', readonly=False)
    sv_ret_pension_rule_ids = fields.Many2many(related='company_id.sv_ret_pension_rule_ids', readonly=False)
    sv_ret_inpep_rule_ids = fields.Many2many(related='company_id.sv_ret_inpep_rule_ids', readonly=False)
    sv_ret_cefafa_rule_ids = fields.Many2many(related='company_id.sv_ret_cefafa_rule_ids', readonly=False)
    sv_ret_bienestar_rule_ids = fields.Many2many(related='company_id.sv_ret_bienestar_rule_ids', readonly=False)
    sv_ret_isss_ivm_rule_ids = fields.Many2many(related='company_id.sv_ret_isss_ivm_rule_ids', readonly=False)
    sv_ret_payroll_type_id = fields.Many2one(related='company_id.sv_ret_payroll_type_id', readonly=False)
    sv_ret_fees_type_id = fields.Many2one(related='company_id.sv_ret_fees_type_id', readonly=False)
    sv_ret_payroll_operation_type = fields.Selection(related='company_id.sv_ret_payroll_operation_type', readonly=False)
    sv_ret_payroll_classification = fields.Selection(related='company_id.sv_ret_payroll_classification', readonly=False)
    sv_ret_payroll_sector = fields.Selection(related='company_id.sv_ret_payroll_sector', readonly=False)
    sv_ret_payroll_cost_type = fields.Selection(related='company_id.sv_ret_payroll_cost_type', readonly=False)
    sv_ret_journal_id = fields.Many2one(related='company_id.sv_ret_journal_id', readonly=False)
    sv_ret_afp_cap = fields.Float(related='company_id.sv_ret_afp_cap', readonly=False)
    sv_ret_isss_cap = fields.Float(related='company_id.sv_ret_isss_cap', readonly=False)
    sv_ret_file_encoding = fields.Selection(related='company_id.sv_ret_file_encoding', readonly=False)
