# -*- coding: utf-8 -*-
"""Balance de Comprobación (sv_reportes_pandas) en el visor interactivo eh.

Igual que el Excel: secciones ACTIVO, PASIVO, CAPITAL, INGRESOS, COSTOS y
GASTOS; jerarquía por prefijo de código (1 dígito, 2 dígitos y cuenta);
columnas Saldo Anterior, Debe, Haber y Saldo Actual; total por sección (suma de
las filas de primer nivel) y GRAN TOTAL.
"""
from odoo import _, models

from odoo.addons.sv_reportes_pandas.models.reports.balance_comprobacion import BalanceComprobacion

CATEGORIAS = ('ACTIVO', 'PASIVO', 'CAPITAL', 'INGRESOS', 'COSTOS', 'GASTOS')
LABELS = ('previo', 'debe', 'haber', 'saldo')
# Tipos de cuenta de cada categoría (los mismos de la consulta del reporte SV)
TIPOS = {
    'activo': ('asset_fixed', 'asset_cash', 'asset_current', 'asset_non_current', 'asset_receivable'),
    'pasivo': ('liability_current', 'liability_non_current', 'liability_payable'),
    'capital': ('equity',),
    'ingresos': ('income', 'income_other'),
    'costos': ('expense_direct_cost',),
    'gastos': ('expense',),
}


class SvBalanceComprobacionHandler(models.AbstractModel):
    _name = 'eh.account.dynamic.report.handler.sv_balance_comprobacion'
    _inherit = 'eh.account.dynamic.report.handler.sv_base'
    _description = "Balance de Comprobación (El Salvador)"

    REPORT_CODE = 'sv_balance_comprobacion'
    REPORT_NAME = "Balance de Comprobación"
    SV_REPORT_CLASS = BalanceComprobacion
    SV_WIZARD_REPORT_TYPE = 'balance_comprobacion'
    SV_PDF_LANDSCAPE = False  # el Excel es vertical
    SV_CONTROLS = ('acumulativo', 'firmas')  # el reporte SV no tiene nivel de detalle

    def compute(self, options):
        params = self._sv_params(options)
        currency = self._sv_currency(options)
        # Mismo cálculo que el Excel de "Reportes Personalizados"
        data = BalanceComprobacion(self.env).execute_query(dict(params)) or []

        codes = [r['code'] for r in data if not r.get('es_total') and r.get('code')]
        accounts = self.env['account.account'].with_company(params['sv_company_id']).search(
            [('code', 'in', codes)]) if codes else self.env['account.account']
        account_by_code = {a.code: a.id for a in accounts}

        columns = [
            {'expression_label': 'account', 'name': _("Cuenta"), 'figure_type': 'string'},
            {'expression_label': 'previo', 'name': _("Saldo Anterior"), 'figure_type': 'monetary'},
            {'expression_label': 'debe', 'name': _("Debe"), 'figure_type': 'monetary'},
            {'expression_label': 'haber', 'name': _("Haber"), 'figure_type': 'monetary'},
            {'expression_label': 'saldo', 'name': _("Saldo Actual"), 'figure_type': 'monetary'},
        ]
        num = lambda row: [float(row.get(k, 0) or 0) for k in LABELS]

        lines = []
        gran_total = [0.0] * 4
        # Categorías ordenadas por el menor código de sus cuentas (1, 2, 4, 5...)
        # en lugar del orden fijo del reporte SV.
        leaves_by_cat = {}
        for r in data:
            if not r.get('es_total') and r.get('code'):
                leaves_by_cat.setdefault(r.get('categoria'), []).append(r)
        categorias = sorted(
            (c for c in CATEGORIAS if leaves_by_cat.get(c)),
            key=lambda c: (min(r['code'] for r in leaves_by_cat[c]), CATEGORIAS.index(c)))
        group_names = self._sv_group_names(data, params['sv_company_id'])
        for categoria in categorias:
            rows = self._sv_full_hierarchy(leaves_by_cat[categoria], group_names)
            section_id = 'sv_%s' % categoria.lower()
            lines.append(self._sv_values_line(
                'section-%s-header' % section_id, categoria, LABELS, [0] * 4, 0, currency,
                kind='section_header', extra_meta={'section_id': section_id}))
            total = [0.0] * 4
            for row in rows:
                code = row.get('code') or ''
                nivel = row['nivel_display']
                es_total = bool(row.get('es_total'))
                if nivel == 0 and es_total:  # como el Excel: solo el primer nivel suma
                    total = [a + b for a, b in zip(total, num(row))]
                if es_total:
                    line_id = 'sv_prefix-%s-%s' % (categoria.lower(), code)
                else:
                    account_id = account_by_code.get(code)
                    line_id = ('account-%s' % account_id) if account_id else ('sv_cuenta-%s' % code)
                parent_id = ('sv_prefix-%s-%s' % (categoria.lower(), row['parent_code'])
                             if row.get('parent_code') else None)
                lines.append(self._sv_values_line(
                    line_id, '%s %s' % (code, self._sv_text(row.get('name'))),
                    LABELS, num(row), nivel + 1, currency, parent_id=parent_id,
                    kind='account_group' if es_total else None,
                    extra_meta={'section_id': section_id, 'code_prefix': code}))
            gran_total = [a + b for a, b in zip(gran_total, total)]
            lines.append(self._sv_values_line(
                'section-%s-total' % section_id, _("TOTAL %s") % categoria, LABELS, total, 0,
                currency, kind='section_total', extra_meta={'section_id': section_id}))

        lines.append(self._sv_values_line(
            'sv_gran_total', _("GRAN TOTAL"), LABELS, gran_total, 0, currency, kind='computed_total'))
        r = lambda v: self._eh_round_monetary(v, currency=currency)
        return self._sv_payload(options, params, lines, dict(zip(LABELS, map(r, gran_total))),
                                columns=columns)

    def _sv_group_names(self, data, company_id):
        """Nombre de cada prefijo: grupos de cuenta (account.group) y filas padre del reporte SV."""
        names = {r['code']: r.get('name') for r in data if r.get('es_total') and r.get('code')}
        groups = self.env['account.group'].with_company(company_id).search([])
        for g in groups:
            if g.code_prefix_start:
                names[g.code_prefix_start] = g.name
        return names

    def _sv_full_hierarchy(self, leaves, group_names):
        """Devuelve filas (grupos + cuentas) con TODOS los niveles intermedios.

        Un prefijo es nivel intermedio si tiene 1-2 dígitos (como antes) o si
        existe un grupo de cuentas con ese código_prefix_start.
        """
        def chain(code):
            return [code[:n] for n in range(1, max(len(code) - 1, 1) + 1)
                    if n <= 2 or code[:n] in group_names]
        leaves = sorted(leaves, key=lambda r: r['code'])
        totals = {}
        for r in leaves:
            for prefix in chain(r['code']):
                acc = totals.setdefault(prefix, dict.fromkeys(LABELS, 0.0))
                for k in LABELS:
                    acc[k] += float(r.get(k, 0) or 0)
        result, seen = [], set()
        for r in leaves:
            ancestors = chain(r['code'])
            for depth, prefix in enumerate(ancestors):
                if prefix in seen:
                    continue
                seen.add(prefix)
                result.append(dict(
                    totals[prefix], code=prefix, name=group_names.get(prefix) or '',
                    es_total=True, nivel_display=depth,
                    parent_code=ancestors[depth - 1] if depth else None))
            leaf = dict(r, nivel_display=len(ancestors), es_total=False,
                        parent_code=ancestors[-1] if ancestors else None)
            result.append(leaf)
        return result

    def get_drilldown_action(self, options, line_id):
        # Clic en un nivel superior (1 o 2 dígitos): apuntes de todas sus cuentas
        if isinstance(line_id, str) and line_id.startswith('sv_prefix-'):
            _, categoria, prefix = line_id.split('-', 2)
            if not prefix.isdigit() or categoria not in TIPOS:
                return None
            params = self._sv_params(options)
            domain = [
                ('account_id.code', '=like', prefix + '%'),
                ('account_id.account_type', 'in', TIPOS[categoria]),
                ('company_id', 'in', params['company_id']),
                ('date', '<=', params['date_to']),
            ]
            if params['date_from'] and not params['acumulativo']:
                domain.append(('date', '>=', params['date_from']))
            if params['move_status'] == 'posted':
                domain.append(('move_id.state', '=', 'posted'))
            return {
                'type': 'ir.actions.act_window',
                'name': _("Apuntes: %s") % prefix,
                'res_model': 'account.move.line',
                'view_mode': 'list,form',
                'views': [(False, 'list'), (False, 'form')],
                'domain': domain,
                'context': {'search_default_group_by_account': 1},
            }
        return super().get_drilldown_action(options, line_id)
