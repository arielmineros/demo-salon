# -*- coding: utf-8 -*-
import base64
from datetime import date

from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import SvRetentionCommon


@tagged('post_install', '-at_install', 'sv_retenciones_renta')
class TestSvRetentionF14(SvRetentionCommon):

    def _prepare(self):
        wizard = self.env['sv.retention.f14.wizard'].create({'company_id': self.company.id, 'year': 2026,
                                                             'month': '3'})
        action = wizard.action_prepare()
        return self.env['sv.retention.f14'].browse(action['res_id'])

    def test_f14_file_structure(self):
        self._record()                                          # persona natural con DUI
        self._record(date=date(2026, 3, 20), base_amount=500.0, amount=50.0)  # mismo beneficiario: se suma
        self._record(partner_id=self.partner_company.id, base_amount=200.0, amount=20.0)
        f14 = self._prepare()
        self.assertEqual(len(f14.line_ids), 2)
        self.assertEqual(f14.total_amount, 170.0)
        self.assertEqual(f14.total_acreditable, 170.0)

        f14.action_validate()
        self.assertEqual(f14.state, 'validated', f14.validation_log)
        f14.action_generate_file()
        self.assertEqual(f14.state, 'generated')
        self.assertEqual(f14.file_name, 'F14_032026.csv')
        self.assertLessEqual(len(f14.file_name), 25)

        content = base64.b64decode(f14.file_data).decode('windows-1252')
        lines = content.split('\r\n')
        self.assertEqual(len(lines), 2)
        self.assertFalse(content.endswith('\r\n'))
        rows = {row[2]: row for row in (line.split(';') for line in lines)}
        for row in rows.values():
            self.assertEqual(len(row), 23)
            self.assertEqual(row[22], '032026')
        natural = rows['PEREZ LOPEZ JUAN']
        self.assertEqual(natural[:6], ['1', '9300', 'PEREZ LOPEZ JUAN', '', '012345678', '11'])
        self.assertEqual(natural[6], '1500.00')
        self.assertEqual(natural[8], '150.00')
        self.assertEqual(natural[18:22], ['1', '2', '4', '2'])
        company_row = rows['SERVICIOS TECNICOS S.A. DE C.V.']
        self.assertEqual(company_row[3], '06140101011011')
        self.assertEqual(company_row[4], '')

    def test_presented_declaration_locks_records(self):
        record = self._record()
        f14 = self._prepare()
        f14.action_validate()
        f14.action_generate_file()
        f14.action_present()
        self.assertEqual(record.state, 'declared')
        self.assertEqual(f14.period_id.state, 'presented')
        with self.assertRaises(UserError):
            record.amount = 1.0
        f14.action_mark_paid()
        self.assertEqual(record.state, 'paid')
        # Reabrir (administrador): la retención vuelve a incluida y la declaración a borrador
        f14.period_id.action_reopen()
        self.assertEqual(record.state, 'included')
        self.assertEqual(f14.state, 'draft')
        self.assertFalse(f14.file_data)

    def test_validation_errors_block_file(self):
        self._record(amount=80.0)                       # no es el 10 %
        self._record(partner_id=self.partner_company.id, afp_amount=500.0)  # supera el tope de AFP
        f14 = self._prepare()
        f14.action_validate()
        self.assertEqual(f14.state, 'draft')
        self.assertEqual(f14.period_id.state, 'draft')
        self.assertIn('porcentaje', f14.period_id.validation_log)
        self.assertIn('porcentaje', f14.validation_log)
        with self.assertRaises(UserError):
            f14.action_generate_file()

    def test_afp_cap(self):
        self._record(partner_id=self.partner_company.id, afp_amount=500.0)
        f14 = self._prepare()
        f14.period_id.action_validate()
        self.assertEqual(f14.period_id.state, 'validated')
        f14.action_validate()
        self.assertEqual(f14.state, 'draft')
        self.assertIn('AFP', f14.validation_log)

    def test_before_february_2024_uses_zero_columns(self):
        self._record(date=date(2024, 1, 10), operation_type=False, f14_classification=False, sector=False,
                     cost_type=False)
        wizard = self.env['sv.retention.f14.wizard'].create({'company_id': self.company.id, 'year': 2024,
                                                             'month': '1'})
        f14 = self.env['sv.retention.f14'].browse(wizard.action_prepare()['res_id'])
        line = f14.line_ids
        self.assertEqual((line.operation_type, line.f14_classification, line.sector, line.cost_type),
                         ('0', '0', '0', '0'))
