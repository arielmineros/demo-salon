# -*- coding: utf-8 -*-
"""Reportes Excel con xlsxwriter (ya lo usa sv_rrhh), sin depender del módulo report_xlsx."""
import io

import xlsxwriter

from ..models.common import RECORD_STATES

_STATES = dict(RECORD_STATES)
_MONTHS = ['ENE', 'FEB', 'MAR', 'ABR', 'MAY', 'JUN', 'JUL', 'AGO', 'SEP', 'OCT', 'NOV', 'DIC']


def _workbook():
    output = io.BytesIO()
    workbook = xlsxwriter.Workbook(output, {'in_memory': True})
    styles = {
        'title': workbook.add_format({'bold': True, 'font_size': 13}),
        'header': workbook.add_format({'bold': True, 'bg_color': '#D9E1F2', 'border': 1, 'text_wrap': True,
                                       'valign': 'vcenter', 'align': 'center'}),
        'text': workbook.add_format({'border': 1}),
        'date': workbook.add_format({'border': 1, 'num_format': 'dd/mm/yyyy'}),
        'money': workbook.add_format({'border': 1, 'num_format': '#,##0.00'}),
        'total': workbook.add_format({'bold': True, 'border': 1, 'num_format': '#,##0.00', 'top': 2}),
        'total_label': workbook.add_format({'bold': True, 'border': 1, 'top': 2}),
    }
    return output, workbook, styles


def _write_table(sheet, styles, row, headers, rows, money_from, widths=None, no_total=()):
    for col, header in enumerate(headers):
        sheet.write(row, col, header, styles['header'])
        if widths:
            sheet.set_column(col, col, widths[col])
    row += 1
    first = row
    for values in rows:
        for col, value in enumerate(values):
            if col >= money_from and isinstance(value, (int, float)):
                sheet.write_number(row, col, value, styles['money'])
            elif hasattr(value, 'strftime'):
                sheet.write_datetime(row, col, value, styles['date'])
            else:
                sheet.write(row, col, value if value not in (False, None) else '', styles['text'])
        row += 1
    sheet.write(row, max(money_from - 1, 0), "TOTAL", styles['total_label'])
    for col in range(money_from, len(headers)):
        if col not in no_total and rows and isinstance(rows[0][col], (int, float)):
            total = sum(r[col] for r in rows)
            sheet.write_number(row, col, total, styles['total'])
    return row + 2, first


def _header(sheet, styles, records, title):
    companies = ", ".join(records.mapped('company_id.name'))
    sheet.write(0, 0, companies, styles['title'])
    sheet.write(1, 0, title, styles['title'])
    dates = records.mapped('date')
    if dates:
        sheet.write(2, 0, "Del %s al %s" % (min(dates).strftime('%d/%m/%Y'), max(dates).strftime('%d/%m/%Y')))
    return 4


def _origin_document(record):
    return record.invoice_id.name or record.payslip_id.number or record.payslip_id.name or record.move_id.name or ''


def build_monthly(env, records, title="Reporte mensual"):
    output, workbook, styles = _workbook()
    sheet = workbook.add_worksheet("Mensual")
    row = _header(sheet, styles, records, title)
    headers = ["Período", "Fecha", "Número", "Beneficiario", "NIT", "DUI", "Tipo de retención", "Código",
               "Documento origen", "Estado", "Base imponible", "Porcentaje", "Importe retenido"]
    rows = []
    for r in records:
        rows.append([r.period_code or '', r.date, r.name, r.beneficiary_name or '', r.beneficiary_nit or '',
                     r.beneficiary_dui or '', r.retention_type_id.name or '', r.income_code_id.code or '',
                     _origin_document(r), _STATES.get(r.state, r.state), r.base_amount, r.rate, r.amount])
    _write_table(sheet, styles, row, headers, rows, money_from=10,
                 widths=[9, 11, 16, 40, 16, 11, 30, 7, 20, 18, 15, 10, 15], no_total=(11,))
    workbook.close()
    return output.getvalue()


def build_annual(env, records, title="Reporte anual"):
    output, workbook, styles = _workbook()
    sheet = workbook.add_worksheet("Anual")
    row = _header(sheet, styles, records, title)
    groups = env['sv.retention.f910']._sv_annual_groups(records)
    headers = ["Beneficiario", "NIT", "Código", "Total de ingresos", "Total retenido"]
    for month in _MONTHS:
        headers += ["%s gravado" % month, "%s retenido" % month]
    rows = []
    for group in groups:
        values = [group['beneficiary_name'], group['nit'], group['income_code'], group['base_amount'],
                  group['amount']]
        for m in range(1, 13):
            values += [group['m%02d_base' % m], group['m%02d_tax' % m]]
        rows.append(values)
    _write_table(sheet, styles, row, headers, rows, money_from=3, widths=[40, 16, 7] + [14] * 26)
    workbook.close()
    return output.getvalue()


def build_accounting(env, records, title="Reporte contable"):
    output, workbook, styles = _workbook()
    sheet = workbook.add_worksheet("Contable")
    row = _header(sheet, styles, records, title)
    headers = ["Retención", "Asiento", "Fecha", "Cuenta contable", "Beneficiario", "Documento relacionado",
               "Debe", "Haber"]
    rows = []
    for record in records:
        for line in record._sv_accounting_lines():
            rows.append([record.name, line.move_id.name, line.date,
                         "%s %s" % (line.account_id.code or '', line.account_id.name or ''),
                         record.beneficiary_name or line.partner_id.name or '', _origin_document(record),
                         line.debit, line.credit])
    _write_table(sheet, styles, row, headers, rows, money_from=6, widths=[16, 18, 11, 40, 40, 20, 14, 14])
    workbook.close()
    return output.getvalue()
