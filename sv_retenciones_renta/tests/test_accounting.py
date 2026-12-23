# -*- coding: utf-8 -*-
from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon


@tagged('post_install', '-at_install', 'sv_retenciones_renta')
class TestSvRetentionAccounting(AccountTestInvoicingCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.groups_id |= cls.env.ref('sv_retenciones_renta.group_sv_retention_manager')
        company = cls.company_data['company']
        cls.company = company
        cls.isr_account = cls.env['account.account'].create({
            'name': 'ISR retenido por pagar', 'code': '210199', 'account_type': 'liability_current',
        })
        group = cls.env['account.tax.group'].create({'name': 'ISR prueba', 'code': 'isr', 'company_id': company.id})
        cls.isr_tax = cls.env['account.tax'].create({
            'name': 'ISR 10 % (prueba)',
            'amount': -10.0,
            'amount_type': 'percent',
            'type_tax_use': 'purchase',
            'tax_group_id': group.id,
            'company_id': company.id,
            'invoice_repartition_line_ids': [
                Command.create({'repartition_type': 'base'}),
                Command.create({'repartition_type': 'tax', 'account_id': cls.isr_account.id}),
            ],
            'refund_repartition_line_ids': [
                Command.create({'repartition_type': 'base'}),
                Command.create({'repartition_type': 'tax', 'account_id': cls.isr_account.id}),
            ],
        })
        cls.rtype = cls.env['sv.retention.type'].create({
            'name': 'Servicios (prueba contable)',
            'code': 'TEST_ACC',
            'company_id': company.id,
            'origin': 'any',
            'income_code_id': cls.env.ref('sv_retenciones_renta.income_code_11').id,
            'tax_ids': [Command.set(cls.isr_tax.ids)],
            'liability_account_id': cls.isr_account.id,
            'operation_type': '1', 'f14_classification': '2', 'sector': '4', 'cost_type': '2',
            'rate_ids': [Command.create({'rate': 10.0, 'date_from': '2000-01-01'})],
        })
        cls.partner_a.write({'nit': '0614-010101-101-1', 'country_id': cls.env.ref('base.sv').id})
        plan = cls.env['account.analytic.plan'].create({'name': 'Centros de costo (prueba)'})
        cls.analytic = cls.env['account.analytic.account'].create({'name': 'CC prueba', 'plan_id': plan.id})
        cls.journal = cls.env['account.journal'].create({
            'name': 'Retenciones', 'code': 'RETR', 'type': 'general', 'company_id': company.id,
        })
        company.sv_ret_journal_id = cls.journal
        # sv_accounting numera las compras con la "Numeración" del diario
        cls.company_data['default_journal_purchase'].sv_sequence_id = cls.env['ir.sequence'].create({
            'name': 'Compras prueba', 'implementation': 'no_gap', 'prefix': 'COMP/', 'padding': 5,
            'company_id': company.id,
        })

    def _bill(self, amount=1000.0, taxes=None, move_type='in_invoice', post=True):
        bill = self.env['account.move'].create({
            'move_type': move_type,
            'partner_id': self.partner_a.id,
            'invoice_date': '2026-03-10',
            'date': '2026-03-10',
            'centro_costo_id': self.analytic.id,
            'invoice_line_ids': [Command.create({
                'name': 'Servicio',
                'quantity': 1,
                'price_unit': amount,
                'tax_ids': [Command.set((taxes if taxes is not None else self.isr_tax).ids)],
                'analytic_distribution': {str(self.analytic.id): 100},
            })],
        })
        if post:
            bill.action_post()
        return bill

    def test_retention_created_on_post_without_new_entry(self):
        moves_before = self.env['account.move'].search_count([])
        bill = self._bill()
        records = bill.sv_retention_ids
        self.assertEqual(len(records), 1)
        self.assertEqual(records.state, 'posted')
        self.assertEqual(records.origin, 'invoice')
        self.assertEqual(records.amount, 100.0)
        self.assertEqual(records.base_amount, 1000.0)
        self.assertEqual(records.rate, 10.0)
        self.assertEqual(records.move_id, bill)
        self.assertEqual(records.retention_type_id, self.rtype)
        self.assertEqual(records.liability_account_id, self.isr_account)
        self.assertEqual(self.env['account.move'].search_count([]), moves_before + 1)
        self.assertEqual(bill.amount_residual, 900.0)
        errors, _warnings = records._sv_validation_messages()
        self.assertFalse(errors)

    def test_reset_to_draft_cancels_and_repost_recreates(self):
        bill = self._bill()
        first = bill.sv_retention_ids
        bill.button_draft()
        self.assertEqual(first.state, 'cancel')
        bill.action_post()
        active = bill.sv_retention_ids.filtered(lambda r: r.state != 'cancel')
        self.assertEqual(len(active), 1)
        self.assertNotEqual(active, first)
        # Publicar de nuevo no duplica
        bill._sv_sync_income_tax_retentions()
        self.assertEqual(len(bill.sv_retention_ids.filtered(lambda r: r.state != 'cancel')), 1)

    def test_refund_is_negative(self):
        refund = self._bill(amount=300.0, move_type='in_refund')
        record = refund.sv_retention_ids
        self.assertEqual(record.amount, -30.0)
        self.assertEqual(record.base_amount, -300.0)

    def test_bill_without_isr_has_no_retention(self):
        bill = self._bill(taxes=self.env['account.tax'])
        self.assertFalse(bill.sv_retention_ids)

    def test_declared_retention_blocks_reset(self):
        bill = self._bill()
        period = self.env['sv.retention.period'].create({'company_id': self.company.id, 'year': 2026, 'month': '3'})
        period.action_load_records()
        self.assertEqual(bill.sv_retention_ids.state, 'included')
        with self.assertRaises(UserError):
            bill.button_draft()

    def test_manual_retention_entry_reconcile_and_reverse(self):
        bill = self._bill(taxes=self.env['account.tax'])
        self.assertEqual(bill.amount_residual, 1000.0)
        record = self.env['sv.retention.record'].create({
            'company_id': self.company.id,
            'origin': 'manual',
            'partner_id': self.partner_a.id,
            'invoice_id': bill.id,
            'retention_type_id': self.rtype.id,
            'income_code_id': self.rtype.income_code_id.id,
            'liability_account_id': self.isr_account.id,
            'date': '2026-03-20',
            'base_amount': 1000.0,
            'rate': 10.0,
            'amount': 100.0,
            'operation_type': '1', 'f14_classification': '2', 'sector': '4', 'cost_type': '2',
        })
        record.action_confirm()
        record.action_post()
        self.assertEqual(record.state, 'posted')
        move = record.move_id
        self.assertTrue(record.move_generated)
        self.assertEqual(move.state, 'posted')
        self.assertEqual(sum(move.line_ids.mapped('debit')), 100.0)
        self.assertEqual(move.line_ids.filtered(lambda l: l.account_id == self.isr_account).credit, 100.0)
        self.assertEqual(bill.amount_residual, 900.0)

        record.action_reverse()
        self.assertEqual(record.state, 'confirmed')
        self.assertTrue(record.reversal_move_id)
        self.assertEqual(bill.amount_residual, 1000.0)
        isr_lines = (move | record.reversal_move_id).line_ids.filtered(lambda l: l.account_id == self.isr_account)
        self.assertEqual(sum(isr_lines.mapped('balance')), 0.0)
        record.action_cancel()
        self.assertEqual(record.state, 'cancel')

    def test_accounting_report_lines(self):
        bill = self._bill()
        lines = bill.sv_retention_ids._sv_accounting_lines()
        self.assertEqual(lines.account_id, self.isr_account)
        self.assertEqual(lines.credit, 100.0)
