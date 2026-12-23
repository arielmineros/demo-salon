# -*- coding: utf-8 -*-
"""Anexos Estados Financieros (sv_reportes_pandas) en el visor interactivo eh.

Igual que el Excel: una fila por cuenta de resultados, columnas Enero..Diciembre
y Total, secciones INGRESOS / COSTOS / GASTOS (solo si tienen datos) y montos
en valor absoluto.
"""
from odoo import _, models

from odoo.addons.sv_reportes_pandas.models.reports.anexo_estados_financieros import (
    AnexosEstadosFinancieros,
)

MESES = ('Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio', 'Julio',
         'Agosto', 'Septiembre', 'Octubre', 'Noviembre', 'Diciembre')

# (categoría SV, id de sección, título, etiqueta del total) -- como el Excel
SECCIONES = (
    ('INGRESOS', 'sv_ingresos', 'INGRESOS', 'INGRESOS'),
    ('COSTOS', 'sv_costos', 'COSTOS', 'TOTAL COSTOS'),
    ('GASTOS', 'sv_gastos', 'GASTOS', 'TOTAL GASTOS'),
)


class SvAnexosEstadosFinancierosHandler(models.AbstractModel):
    _name = 'eh.account.dynamic.report.handler.sv_anexos_estados_financieros'
    _inherit = 'eh.account.dynamic.report.handler.sv_base'
    _description = "Anexos Estados Financieros (El Salvador)"

    REPORT_CODE = 'sv_anexos_estados_financieros'
    REPORT_NAME = "Anexos Estados Financieros"
    SV_REPORT_CLASS = AnexosEstadosFinancieros
    SV_WIZARD_REPORT_TYPE = 'anexos_estados_financieros'
    SV_CONTROLS = ()  # el reporte SV solo usa fechas, compañía y estado de asientos

    def _sv_row(self, line_id, name, values, level, kind, currency, section_id):
        """12 meses + total en valor absoluto, como el Excel."""
        return self._sv_values_line(line_id, name, self._sv_value_labels(),
                                    [abs(v) for v in values], level, currency,
                                    kind=kind, extra_meta={'section_id': section_id})

    def _sv_value_labels(self):
        return ['m%d' % m for m in range(1, 13)] + ['total']

    def compute(self, options):
        params = self._sv_params(options)
        if not params['date_from']:  # el reporte SV exige fecha inicial
            params['date_from'] = params['date_to'][:4] + '-01-01'
        currency = self._sv_currency(options)
        # Mismo cálculo que el Excel de "Reportes Personalizados"
        data = AnexosEstadosFinancieros(self.env).execute_query(dict(params)) or []

        codes = [r.get('code') for r in data if r.get('code')]
        accounts = self.env['account.account'].with_company(params['sv_company_id']).search(
            [('code', 'in', codes)]) if codes else self.env['account.account']
        account_by_code = {a.code: a.id for a in accounts}

        columns = [{'expression_label': 'account', 'name': _("Cuenta"), 'figure_type': 'string'}]
        columns += [{'expression_label': 'm%d' % m, 'name': MESES[m - 1], 'figure_type': 'monetary'}
                    for m in range(1, 13)]
        columns.append({'expression_label': 'total', 'name': _("Total"), 'figure_type': 'monetary'})

        lines = []
        totals = {}
        for categoria, section_id, titulo, etiqueta_total in SECCIONES:
            rows = [r for r in data if r.get('categoria') == categoria]
            if not rows:
                continue
            lines.append(self._sv_row('section-%s-header' % section_id, titulo,
                                      [0] * 13, 0, 'section_header', currency, section_id))
            mensual = [0.0] * 12
            total = 0.0
            for row in rows:
                saldos = [row['monthly_balance'].get(m, 0.0) for m in range(1, 13)]
                mensual = [a + b for a, b in zip(mensual, saldos)]
                total += row.get('total', 0.0)
                account_id = account_by_code.get(row.get('code'))
                lines.append(self._sv_row(
                    ('account-%s' % account_id) if account_id else ('sv_cuenta-%s' % row.get('code')),
                    '%s %s' % (row.get('code') or '', self._sv_text(row.get('name'))),
                    saldos + [row.get('total', 0.0)], 1, None, currency, section_id))
            lines.append(self._sv_row('section-%s-total' % section_id, etiqueta_total,
                                      mensual + [total], 0, 'section_total', currency, section_id))
            totals[section_id] = self._eh_round_monetary(abs(total), currency=currency)

        return self._sv_payload(options, params, lines, totals, columns=columns)
