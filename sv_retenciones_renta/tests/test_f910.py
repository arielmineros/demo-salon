# -*- coding: utf-8 -*-
import base64
from datetime import date

from odoo.tests import tagged

from .common import SvRetentionCommon


@tagged('post_install', '-at_install', 'sv_retenciones_renta')
class TestSvRetentionF910(SvRetentionCommon):

    def _payroll_record(self, month, amount, base=1000.0, afp=72.5):
        code = self.code_01 if amount else self.code_60
        return self._record(origin='payroll', retention_type_id=self.company.sv_ret_payroll_type_id.id,
                            income_code_id=code.id, date=date(2025, month, 28), base_amount=base, amount=amount,
                            rate=0.0, afp_amount=afp, isss_amount=30.0)

    def _declare_year(self):
        for month in range(1, 13):
            period = self.env['sv.retention.period'].create(
                {'company_id': self.company.id, 'year': 2025, 'month': str(month)})
            period.action_load_records()

    def test_f910_annual_structure(self):
        self._payroll_record(1, 25.0)
        self._payroll_record(2, 0.0)        # mes sin retención (60): se informa en el 01 del año
        self._payroll_record(3, 30.0)
        self._record(date=date(2025, 5, 10))   # servicios (11) del mismo beneficiario
        self._declare_year()
        wizard = self.env['sv.retention.f910.wizard'].create({'company_id': self.company.id, 'year': 2025})
        f910 = self.env['sv.retention.f910'].browse(wizard.action_prepare()['res_id'])
        self.assertEqual(len(f910.line_ids), 2)
        payroll = f910.line_ids.filtered(lambda l: l.income_code == '01')
        self.assertEqual(payroll.base_amount, 3000.0)
        self.assertEqual(payroll.amount, 55.0)
        self.assertEqual(payroll.afp_amount, 217.5)
        self.assertEqual((payroll.m01_tax, payroll.m02_tax, payroll.m03_tax), (25.0, 0.0, 30.0))
        self.assertEqual(payroll.m02_base, 1000.0)

        f910.action_validate()
        self.assertEqual(f910.state, 'validated', f910.validation_log)
        f910.action_generate_file()
        content = base64.b64decode(f910.file_data).decode('windows-1252')
        rows = [line.split(';') for line in content.split('\r\n')]
        self.assertEqual(len(rows), 2)
        for row in rows:
            self.assertEqual(len(row), 51)
            self.assertEqual(row[50], '2025')
            self.assertLessEqual(len(row[0]), 40)
            self.assertTrue(all(value.isdigit() for value in row[3:50]), row)
        payroll_row = next(row for row in rows if row[2] == '01')
        self.assertEqual(payroll_row[3], '300000')      # 3,000.00 sin punto decimal
        self.assertEqual(payroll_row[5], '5500')
        self.assertEqual(payroll_row[14:17], ['100000', '2500', '7250'])   # enero: gravado, renta, AFP

    def test_year_without_retentions_is_code_60(self):
        self._payroll_record(4, 0.0)
        self._declare_year()
        f910 = self.env['sv.retention.f910'].create({'company_id': self.company.id, 'year': 2025})
        f910.action_compute_lines()
        self.assertEqual(f910.line_ids.income_code, '60')
        self.assertEqual(f910.line_ids.m04_tax, 0.0)

    def test_undeclared_records_are_excluded(self):
        self._payroll_record(6, 40.0)
        f910 = self.env['sv.retention.f910'].create({'company_id': self.company.id, 'year': 2025})
        f910.action_compute_lines()
        self.assertFalse(f910.line_ids)
        f910.action_validate()
        self.assertEqual(f910.state, 'draft')
        self.assertIn('no están en ningún período', f910.validation_log)
