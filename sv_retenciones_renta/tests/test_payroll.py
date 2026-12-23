# -*- coding: utf-8 -*-
from datetime import date

from odoo import Command
from odoo.tests import tagged

from .common import SvRetentionCommon


@tagged('post_install', '-at_install', 'sv_retenciones_renta')
class TestSvRetentionPayroll(SvRetentionCommon):
    """Los recibos se arman con líneas fijas para no depender del cálculo de sv_rrhh: lo que se prueba es
    la lectura de las reglas configuradas, no la planilla."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.groups_id |= cls.env.ref('om_hr_payroll.group_hr_payroll_manager')
        Category = cls.env['hr.salary.rule.category']
        cls.cat_basic = Category.create({'name': 'Básico prueba', 'code': 'TBASIC'})
        cls.cat_ded = Category.create({'name': 'Deducción prueba', 'code': 'TDED'})
        Rule = cls.env['hr.salary.rule']

        def rule(code, category):
            return Rule.create({'name': code, 'code': code, 'category_id': category.id, 'sequence': 10,
                                'amount_select': 'fix', 'amount_fix': 0.0})
        cls.rule_basic = rule('T_BASIC', cls.cat_basic)
        cls.rule_isr = rule('T_ISR', cls.cat_ded)
        cls.rule_fees = rule('T_ISR_FEES', cls.cat_ded)
        cls.rule_isss = rule('T_ISSS', cls.cat_ded)
        cls.rule_afp = rule('T_AFP', cls.cat_ded)
        cls.rule_agui = rule('T_AGUI', cls.cat_basic)
        cls.structure = cls.env['hr.payroll.structure'].create({
            'name': 'Estructura prueba', 'code': 'TEST_RET',
            'rule_ids': [Command.set((cls.rule_basic | cls.rule_isr | cls.rule_isss | cls.rule_afp
                                      | cls.rule_agui | cls.rule_fees).ids)],
        })
        cls.company.write({
            'sv_ret_struct_ids': [Command.set(cls.structure.ids)],
            'sv_ret_isr_rule_ids': [Command.set(cls.rule_isr.ids)],
            'sv_ret_fees_rule_ids': [Command.set(cls.rule_fees.ids)],
            'sv_ret_taxable_rule_ids': [Command.set(cls.rule_basic.ids)],
            'sv_ret_aguinaldo_rule_ids': [Command.set(cls.rule_agui.ids)],
            'sv_ret_isss_rule_ids': [Command.set(cls.rule_isss.ids)],
            'sv_ret_pension_rule_ids': [Command.set(cls.rule_afp.ids)],
            'sv_ret_payroll_sector': '4',
        })
        cls.employee = cls.env['hr.employee'].create({
            'name': 'Empleada Prueba',
            'company_id': cls.company.id,
            'sv_first_name': 'Ana',
            'sv_middle_name': 'María',
            'sv_first_surname': 'Gómez',
            'sv_second_surname': 'Ruiz',
            'sv_dui': '04567890-1',
            'sv_afp_id': cls.env.ref('sv_rrhh.afp_confia').id,
        })
        cls.contract = cls.env['hr.contract'].create({
            'name': 'Contrato prueba', 'employee_id': cls.employee.id, 'company_id': cls.company.id,
            'wage': 1200.0, 'date_start': date(2025, 1, 1), 'struct_id': cls.structure.id, 'state': 'open',
        })

    def _slip(self, amounts, date_from=date(2026, 3, 1), date_to=date(2026, 3, 31), state='done'):
        slip = self.env['hr.payslip'].create({
            'name': 'Recibo prueba', 'employee_id': self.employee.id, 'contract_id': self.contract.id,
            'struct_id': self.structure.id, 'company_id': self.company.id,
            'date_from': date_from, 'date_to': date_to,
        })
        lines = []
        for rule, amount in amounts.items():
            lines.append(Command.create({
                'name': rule.name, 'code': rule.code, 'category_id': rule.category_id.id,
                'salary_rule_id': rule.id, 'employee_id': self.employee.id, 'contract_id': self.contract.id,
                'amount': amount, 'quantity': 1.0, 'rate': 100.0, 'sequence': 10,
            }))
        slip.write({'line_ids': lines, 'state': state})
        return slip

    def test_payroll_retention_values(self):
        slip = self._slip({self.rule_basic: 1200.0, self.rule_isr: -55.30, self.rule_isss: -30.0,
                           self.rule_afp: -87.0})
        wizard = self.env['sv.retention.payroll.wizard'].create({
            'company_id': self.company.id, 'date_from': date(2026, 3, 1), 'date_to': date(2026, 3, 31)})
        self.assertEqual(wizard.payslip_count, 1)
        wizard.action_generate()
        record = slip.sv_retention_ids
        self.assertEqual(len(record), 1)
        self.assertEqual(record.state, 'draft')
        self.assertEqual(record.origin, 'payroll')
        self.assertEqual(record.income_code_id.code, '01')
        self.assertEqual(record.base_amount, 1200.0)
        self.assertEqual(record.amount, 55.30)
        self.assertEqual(record.isss_amount, 30.0)
        self.assertEqual(record.afp_amount, 87.0)
        self.assertEqual(record.beneficiary_name, 'GOMEZ RUIZ ANA MARIA')
        self.assertEqual(record._sv_declaration_ids(), ('', '045678901'))
        self.assertEqual((record.operation_type, record.f14_classification, record.sector, record.cost_type),
                         ('1', '2', '4', '2'))
        self.assertFalse(record.move_id, "La nómina no genera otro asiento")
        # Volver a procesar no duplica
        self.assertFalse(slip._sv_create_retentions())
        wizard.invalidate_recordset(['payslip_count'])
        self.assertEqual(wizard.payslip_count, 0)
        record.action_confirm()
        self.assertEqual(record.state, 'confirmed')

    def test_no_withholding_uses_code_60(self):
        slip = self._slip({self.rule_basic: 400.0, self.rule_isss: -12.0})
        record = slip._sv_create_retentions()
        self.assertEqual(record.income_code_id.code, '60')
        self.assertEqual(record.amount, 0.0)

    def test_fees_use_code_11(self):
        slip = self._slip({self.rule_basic: 800.0, self.rule_fees: -80.0})
        record = slip._sv_create_retentions()
        self.assertEqual(record.income_code_id.code, '11')
        self.assertEqual(record.amount, 80.0)
        self.assertEqual(record.afp_amount, 0.0)

    def test_aguinaldo_split_exempt_taxed(self):
        exempt = self.env['sv.rule.parameter']._get_parameter_from_code('sv_aguinaldo_isr_exempt', date(2026, 12, 15))
        slip = self._slip({self.rule_agui: exempt + 100.0}, date_from=date(2026, 12, 1), date_to=date(2026, 12, 15))
        record = slip._sv_create_retentions()
        self.assertAlmostEqual(record.aguinaldo_exempt, exempt)
        self.assertAlmostEqual(record.aguinaldo_taxed, 100.0)

    def test_draft_payslips_are_ignored_and_cancel_cancels(self):
        draft = self._slip({self.rule_basic: 500.0}, state='draft')
        self.assertFalse(draft._sv_create_retentions())
        done = self._slip({self.rule_basic: 500.0, self.rule_isr: -10.0})
        record = done._sv_create_retentions()
        done.action_payslip_cancel()
        self.assertEqual(record.state, 'cancel')
