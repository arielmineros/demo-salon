# -*- coding: utf-8 -*-
from collections import OrderedDict

from odoo import api, models


class ReportRetentionMonthly(models.AbstractModel):
    _name = 'report.sv_retenciones_renta.report_retention_monthly'
    _description = 'Reporte mensual de retenciones de renta'

    @api.model
    def _get_report_values(self, docids, data=None):
        records = self.env['sv.retention.record'].browse(docids).sorted(
            lambda r: (r.company_id.id, r.period_code or '', r.beneficiary_name or '', r.id))
        groups = OrderedDict()
        for record in records:
            key = (record.company_id, record.date.strftime('%m/%Y'))
            groups.setdefault(key, self.env['sv.retention.record'])
            groups[key] |= record
        return {
            'doc_ids': docids,
            'doc_model': 'sv.retention.record',
            'docs': records,
            'groups': [{'company': company, 'period': period, 'records': group}
                       for (company, period), group in groups.items()],
        }


class ReportRetentionAnnual(models.AbstractModel):
    _name = 'report.sv_retenciones_renta.report_retention_annual'
    _description = 'Reporte anual de retenciones de renta'

    @api.model
    def _get_report_values(self, docids, data=None):
        records = self.env['sv.retention.record'].browse(docids)
        result = []
        for company in records.mapped('company_id'):
            company_records = records.filtered(lambda r: r.company_id == company)
            for year in sorted(set(company_records.mapped('year'))):
                year_records = company_records.filtered(lambda r: r.year == year)
                lines = self.env['sv.retention.f910']._sv_annual_groups(year_records)
                totals = {key: sum(line[key] for line in lines)
                          for key in ['base_amount', 'amount'] + ['m%02d_%s' % (m, kind) for m in range(1, 13)
                                                                  for kind in ('base', 'tax')]}
                result.append({'company': company, 'year': year, 'lines': lines, 'totals': totals})
        return {
            'doc_ids': docids,
            'doc_model': 'sv.retention.record',
            'docs': records,
            'groups': result,
            'months': ['ENE', 'FEB', 'MAR', 'ABR', 'MAY', 'JUN', 'JUL', 'AGO', 'SEP', 'OCT', 'NOV', 'DIC'],
        }


class ReportRetentionAccounting(models.AbstractModel):
    _name = 'report.sv_retenciones_renta.report_retention_accounting'
    _description = 'Reporte contable de retenciones de renta'

    @api.model
    def _get_report_values(self, docids, data=None):
        records = self.env['sv.retention.record'].browse(docids)
        rows = []
        for record in records:
            for line in record._sv_accounting_lines().sorted(lambda l: (l.date, l.move_id.name or '', l.id)):
                rows.append({'record': record, 'line': line})
        return {
            'doc_ids': docids,
            'doc_model': 'sv.retention.record',
            'docs': records,
            'rows': rows,
            'total_debit': sum(row['line'].debit for row in rows),
            'total_credit': sum(row['line'].credit for row in rows),
            'companies': records.mapped('company_id'),
        }
