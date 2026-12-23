# -*- coding: utf-8 -*-
import base64
import io
import zipfile
from datetime import date

from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged

from odoo.addons.sv_retenciones_renta.models.common import clean_name, only_digits, valid_fiscal_combination

from .common import SvRetentionCommon


@tagged('post_install', '-at_install', 'sv_retenciones_renta')
class TestSvRetention(SvRetentionCommon):

    def test_income_code_catalog(self):
        """El apéndice del manual F-14 v16 trae 48 códigos; 01/60 son de planilla y 30 es de no domiciliados."""
        codes = self.env['sv.retention.income.code'].search([])
        self.assertEqual(len(codes), 48)
        self.assertTrue(self.code_01.payroll)
        self.assertEqual(self.code_60.category, 'sin_retencion')
        self.assertTrue(self.env.ref('sv_retenciones_renta.income_code_30').non_domiciled)
        with self.assertRaises(ValidationError):
            self.env['sv.retention.income.code'].create({'code': '1', 'name': 'x', 'category': 'acreditable'})

    def test_rates_by_validity(self):
        rtype = self.env['sv.retention.type'].create({
            'name': 'Vigencias', 'code': 'VIG', 'company_id': self.company.id,
            'income_code_id': self.code_11.id,
            'rate_ids': [(0, 0, {'rate': 10.0, 'date_from': date(2020, 1, 1), 'date_to': date(2023, 12, 31)}),
                         (0, 0, {'rate': 12.0, 'date_from': date(2024, 1, 1)})],
        })
        self.assertIsNone(rtype._get_rate(date(2019, 6, 1)))
        self.assertEqual(rtype._get_rate(date(2023, 6, 1)), 10.0)
        self.assertEqual(rtype._get_rate(date(2026, 6, 1)), 12.0)
        with self.assertRaises(ValidationError):
            rtype.write({'rate_ids': [(0, 0, {'rate': 5.0, 'date_from': date(2025, 1, 1)})]})
        with self.assertRaises(ValidationError):
            rtype.write({'rate_ids': [(0, 0, {'rate': 0.0, 'date_from': date(1990, 1, 1),
                                               'date_to': date(1990, 12, 31)})]})

    def test_helpers(self):
        self.assertEqual(clean_name('Pérez Muñoz, José "Pepe"'), 'PEREZ MUÑOZ JOSE PEPE')
        self.assertEqual(clean_name('a' * 50, 40), 'A' * 40)
        self.assertEqual(only_digits('0614-010101-101-1'), '06140101011011')
        self.assertEqual(only_digits('NA'), '')
        self.assertFalse(valid_fiscal_combination('1', '2', '4', '2'))
        self.assertFalse(valid_fiscal_combination('1', '1', '1', '7'))
        self.assertTrue(valid_fiscal_combination('1', '1', '2', '7'))   # mano de obra solo en industria
        self.assertTrue(valid_fiscal_combination('1', '2', '4', '5'))   # gasto con tipo de costo
        self.assertTrue(valid_fiscal_combination('9', '2', '4', '2'))   # 9 en las cuatro
        self.assertFalse(valid_fiscal_combination('9', '9', '9', '9'))

    def test_beneficiary_and_rate_validation(self):
        record = self._record(state='draft')
        self.assertTrue(record.name.startswith('RET/'))
        self.assertEqual(record.beneficiary_name, 'PEREZ LOPEZ JUAN')
        self.assertEqual(record.beneficiary_dui, '012345678')
        self.assertEqual(record._sv_declaration_ids(), ('', '012345678'))
        record.amount = 90.0
        errors, _warnings = record._sv_validation_messages()
        self.assertTrue(any('porcentaje' in e for e in errors))
        with self.assertRaises(UserError):
            record.action_confirm()
        record.amount = 100.0
        record.action_confirm()
        self.assertEqual(record.state, 'confirmed')

    def test_non_domiciled_requires_country_code(self):
        record = self._record(partner_id=self.foreign.id, state='draft')
        self.assertEqual(record.domicile, '2')
        errors, _warnings = record._sv_validation_messages()
        self.assertTrue(any('país' in e for e in errors))
        self.env.ref('base.us').sv_mh_code = '9450'
        record2 = self._record(partner_id=self.foreign.id, state='draft')
        self.assertEqual(record2.country_code, '9450')
        self.assertEqual(record2._sv_declaration_ids(), ('0' * 14, ''))

    def test_declared_records_are_protected(self):
        record = self._record()
        period = self.env['sv.retention.period'].create({'company_id': self.company.id, 'year': 2026, 'month': '3'})
        period.action_load_records()
        self.assertEqual(record.state, 'included')
        self.assertEqual(record.period_id, period)
        with self.assertRaises(UserError):
            record.amount = 1.0
        with self.assertRaises(UserError):
            record.unlink()
        record.note = "Se puede anotar"
        # Un segundo período del mismo mes no existe y la retención no entra dos veces
        with self.assertRaises(Exception):
            with self.env.cr.savepoint():
                self.env['sv.retention.period'].create({'company_id': self.company.id, 'year': 2026, 'month': '3'})

    def test_multi_company_isolation(self):
        other = self.env['res.company'].create({'name': 'Otra SV', 'currency_id': self.env.ref('base.USD').id})
        mine = self._record()
        theirs = self._record(company_id=other.id, retention_type_id=False)
        period = self.env['sv.retention.period'].create({'company_id': self.company.id, 'year': 2026, 'month': '3'})
        period.action_load_records()
        self.assertIn(mine, period.record_ids)
        self.assertNotIn(theirs, period.record_ids)
        self.assertEqual(theirs.state, 'posted')

    def test_reports_render(self):
        """PDF (HTML de QWeb) y Excel de los reportes mensual, anual y contable, y el asistente con filtros."""
        records = self._record() | self._record(partner_id=self.partner_company.id, base_amount=200.0, amount=20.0)
        for report in ('action_report_retention_monthly', 'action_report_retention_annual',
                       'action_report_retention_accounting'):
            html, _fmt = self.env['ir.actions.report']._render_qweb_html(
                'sv_retenciones_renta.%s' % report, records.ids)
            self.assertIn(b'PEREZ LOPEZ JUAN' if report != 'action_report_retention_accounting' else b'TOTAL', html)
        wizard = self.env['sv.retention.report.wizard'].create({
            'company_ids': [(6, 0, self.company.ids)], 'date_from': date(2026, 3, 1), 'date_to': date(2026, 3, 31),
            'output': 'xlsx', 'partner_ids': [(6, 0, self.partner.ids)],
        })
        for report_type in ('monthly', 'annual', 'accounting'):
            wizard.report_type = report_type
            action = wizard.action_print()
            self.assertEqual(action['type'], 'ir.actions.act_url')
            content = base64.b64decode(wizard.file_data)
            self.assertTrue(zipfile.is_zipfile(io.BytesIO(content)))
        self.assertEqual(len(wizard._sv_records()), 1)
