# -*- coding: utf-8 -*-
"""Libro Mayor (sv_reportes_pandas) en el visor interactivo eh.

Igual que el Excel: por cada cuenta (grupo del nivel elegido, dentro del rango
de cuentas) su SALDO INICIAL, los movimientos -o el consolidado por día- con
Saldo Anterior, Debe, Haber y Saldo acumulado, y el TOTAL de la cuenta; al
final Total Debe / Total Haber. Montos de saldo en valor absoluto, como el Excel.
"""
import re

from odoo import _, api, fields, models

from odoo.addons.sv_reportes_pandas.models.reports.libro_mayor import LibroMayor

LABELS = ('fecha', 'previo', 'debe', 'haber', 'saldo')


class SvLibroMayorHandler(models.AbstractModel):
    _name = 'eh.account.dynamic.report.handler.sv_libro_mayor'
    _inherit = 'eh.account.dynamic.report.handler.sv_base'
    _description = "Libro Mayor (El Salvador)"

    REPORT_CODE = 'sv_libro_mayor'
    REPORT_NAME = "Libro Mayor"
    SV_REPORT_CLASS = LibroMayor
    SV_WIZARD_REPORT_TYPE = 'libro_mayor'
    SV_CONTROLS = ('nivel', 'acumulativo', 'rango_cuentas', 'detalle')
    SV_PDF_LANDSCAPE = False  # el Excel cabe en vertical

    def _sv_mayor_line(self, line_id, name, valores, level, currency, parent_id=None, kind=None):
        cols = [{'expression_label': 'fecha', 'value': valores.get('fecha') or ''}]
        for label in LABELS[1:]:
            v = valores.get(label)
            cols.append({'expression_label': label,
                         'value': self._eh_round_monetary(v, currency=currency) if v else ''})
        return {'id': line_id, 'name': name, 'level': level, 'parent_id': parent_id,
                'columns': cols, 'unfoldable': False, 'meta': {'kind': kind} if kind else {}}

    def _sv_params(self, options):
        params = super()._sv_params(options)
        if not params['date_from']:  # el reporte SV exige fecha inicial: inicio del mes
            params['date_from'] = params['date_to'][:8] + '01'
        return params

    def _sv_mayor_columns(self):
        return [
            {'expression_label': 'account', 'name': _("Concepto"), 'figure_type': 'string'},
            {'expression_label': 'fecha', 'name': _("Fecha"), 'figure_type': 'string'},
            {'expression_label': 'previo', 'name': _("Saldo Anterior"), 'figure_type': 'monetary'},
            {'expression_label': 'debe', 'name': _("Debe"), 'figure_type': 'monetary'},
            {'expression_label': 'haber', 'name': _("Haber"), 'figure_type': 'monetary'},
            {'expression_label': 'saldo', 'name': _("Saldo"), 'figure_type': 'monetary'},
        ]

    def _sv_compute_lazy(self, options, params, currency):
        """Pantalla: una línea por cuenta (grupo del nivel) con Saldo Anterior,
        Debe, Haber y Saldo (los del TOTAL de la cuenta), plegada; los movimientos
        o el consolidado por día se traen por páginas al desplegarla."""
        data = LibroMayor(self.env).execute_query(
            dict(params, solo_totales=True, mostrar_detalle=False)) or []
        cuentas = []
        for row in data:
            tipo = row.get('tipo_fila')
            if tipo == 'cuenta':
                cuentas.append([row, None])
            elif tipo == 'total_cuenta' and cuentas:
                cuentas[-1][1] = row
        lines = []
        total_debe = total_haber = 0.0
        for row, total in cuentas:
            valores = {'previo': abs(float(row.get('previo') or 0)),
                       'saldo': abs(float(row.get('saldo_final') or 0))}
            if total:
                valores = {'previo': abs(float(total.get('previo') or 0)),
                           'debe': float(total.get('debe_periodo') or 0),
                           'haber': float(total.get('haber_periodo') or 0),
                           'saldo': abs(float(total.get('saldo_acumulado') or 0))}
                total_debe += valores['debe']
                total_haber += valores['haber']
            line = self._sv_mayor_line(
                'sv_group-%s' % row['group_id'],
                '%s - %s' % (row.get('code') or '', self._sv_text(row.get('name'))),
                valores, 0, currency, kind='section_header')
            lines.append(self._sv_lazy_leaf(line) if total else line)
        lines.append(self._sv_mayor_line(
            'sv_total_general', _("Total Debe / Total Haber"),
            {'debe': total_debe, 'haber': total_haber}, 0, currency, kind='computed_total'))
        r = lambda v: self._eh_round_monetary(v, currency=currency)
        return self._sv_payload(options, params, lines,
                                {'debe': r(total_debe), 'haber': r(total_haber)},
                                columns=self._sv_mayor_columns())

    # Tipos de cuenta que considera el Libro Mayor SV (libro_mayor.py)
    _SV_MAYOR_TIPOS = (
        'asset_fixed', 'asset_cash', 'asset_current', 'asset_non_current', 'asset_receivable',
        'liability_current', 'liability_non_current', 'liability_payable', 'equity',
        'income', 'expense', 'expense_direct_cost',
    )

    def _sv_expand_page(self, options, line_id, offset, limit):
        match = re.fullmatch(r'sv_group-(\d+)', line_id or '') if isinstance(line_id, str) else None
        if not match:
            return super()._sv_expand_page(options, line_id, offset, limit)
        group_id = int(match.group(1))
        params = self._sv_params(options)
        currency = self._sv_currency(options)
        cuentas = self._sv_group_account_ids(params['sv_company_id'], group_id)
        if not cuentas:
            return [], 0
        company = self.env['res.company'].browse(params['sv_company_id'])
        qparams = {
            'cuentas': cuentas, 'company_id': list(params['company_id']), 'tipos': self._SV_MAYOR_TIPOS,
            'date_from': params['date_from'], 'date_to': params['date_to'],
            'root_company_id': str(company.root_id.id),
        }
        # Mismos filtros que el reporte SV: cuentas del grupo, compañía, tipos de
        # cuenta y (si aplica) solo asientos publicados.
        where = """aml.account_id = ANY(%(cuentas)s) AND aml.company_id = ANY(%(company_id)s)
                   AND aa.account_type IN %(tipos)s"""
        if params['move_status'] == 'posted':
            where += " AND aml.parent_state = 'posted'"
        periodo = where + " AND aml.date >= %(date_from)s AND aml.date <= %(date_to)s"
        cr = self.env.cr

        # El saldo acumulado empieza en el saldo anterior solo si es acumulativo
        inicio = 0.0
        if params['acumulativo']:
            cr.execute(f"""SELECT COALESCE(SUM(aml.debit - aml.credit), 0)
                FROM account_move_line aml JOIN account_account aa ON aa.id = aml.account_id
                WHERE {where} AND aml.date < %(date_from)s""", qparams)
            inicio = float(cr.fetchone()[0] or 0)
        con_inicial, sql_offset, sql_limit = self._sv_page_window(offset, limit, bool(inicio))
        qparams.update(sv_offset=sql_offset, sv_limit=sql_limit)

        lines = []
        if con_inicial:
            lines.append(self._sv_mayor_line(
                'sv_saldo_inicial-%s' % group_id, _("SALDO INICIAL"), {'previo': abs(inicio)},
                1, currency))
        fecha_txt = lambda f: f.strftime('%d/%m/%Y') if f else ''
        if params['mostrar_detalle']:
            cr.execute(f"""SELECT COUNT(*) FROM account_move_line aml
                JOIN account_account aa ON aa.id = aml.account_id WHERE {periodo}""", qparams)
            total = cr.fetchone()[0]
            cr.execute(f"""SELECT aml.move_id, aml.date, aml.name, aml.debit, aml.credit,
                       aa.code_store->>%(root_company_id)s AS account_code,
                       SUM(aml.debit - aml.credit) OVER (ORDER BY aml.date, aml.move_name, aml.id) AS acumulado
                FROM account_move_line aml JOIN account_account aa ON aa.id = aml.account_id
                WHERE {periodo}
                ORDER BY aml.date, aml.move_name, aml.id
                OFFSET %(sv_offset)s LIMIT %(sv_limit)s""", qparams)
            for i, row in enumerate(cr.dictfetchall()):
                # id único entre cuentas desplegadas: una partida toca varias cuentas
                lines.append(self._sv_mayor_line(
                    'sv_move-%s-%s%07d' % (row['move_id'], group_id, sql_offset + i),
                    '[%s] %s' % (row['account_code'] or '', row['name'] or ''),
                    {'fecha': fecha_txt(row['date']),
                     'debe': float(row['debit'] or 0), 'haber': float(row['credit'] or 0),
                     'saldo': abs(inicio + float(row['acumulado'] or 0))},
                    1, currency))
        else:
            cr.execute(f"""SELECT COUNT(DISTINCT aml.date) FROM account_move_line aml
                JOIN account_account aa ON aa.id = aml.account_id WHERE {periodo}""", qparams)
            total = cr.fetchone()[0]
            cr.execute(f"""SELECT aml.date, SUM(aml.debit) AS debe, SUM(aml.credit) AS haber,
                       SUM(SUM(aml.debit - aml.credit)) OVER (ORDER BY aml.date) AS acumulado
                FROM account_move_line aml JOIN account_account aa ON aa.id = aml.account_id
                WHERE {periodo}
                GROUP BY aml.date ORDER BY aml.date
                OFFSET %(sv_offset)s LIMIT %(sv_limit)s""", qparams)
            for i, row in enumerate(cr.dictfetchall()):
                lines.append(self._sv_mayor_line(
                    'sv_dia_cuenta-%s-%s-%s' % (group_id, fields.Date.to_string(row['date']),
                                                sql_offset + i),
                    _("Movimientos"),
                    {'fecha': fecha_txt(row['date']),
                     'debe': float(row['debe'] or 0), 'haber': float(row['haber'] or 0),
                     'saldo': abs(inicio + float(row['acumulado'] or 0))},
                    1, currency))
        return lines, total + (1 if inicio else 0)

    def compute(self, options):
        params = self._sv_params(options)
        currency = self._sv_currency(options)
        if self._sv_lazy(options):
            return self._sv_compute_lazy(options, params, currency)
        # Mismo cálculo que el Excel de "Reportes Personalizados"
        data = LibroMayor(self.env).execute_query(dict(params)) or []

        codes = {r.get('code') for r in data if r.get('tipo_fila') == 'cuenta'}
        groups = self.env['account.group'].search(
            [('code_prefix_start', 'in', list(codes)), ('company_id', 'in', params['company_id'])])
        group_by_code = {g.code_prefix_start: g.id for g in groups}

        columns = [
            {'expression_label': 'account', 'name': _("Concepto"), 'figure_type': 'string'},
            {'expression_label': 'fecha', 'name': _("Fecha"), 'figure_type': 'string'},
            {'expression_label': 'previo', 'name': _("Saldo Anterior"), 'figure_type': 'monetary'},
            {'expression_label': 'debe', 'name': _("Debe"), 'figure_type': 'monetary'},
            {'expression_label': 'haber', 'name': _("Haber"), 'figure_type': 'monetary'},
            {'expression_label': 'saldo', 'name': _("Saldo"), 'figure_type': 'monetary'},
        ]
        fecha_txt = lambda f: f.strftime('%d/%m/%Y') if f else ''

        # Total Debe / Haber: suma de los TOTAL de cada cuenta (como el Excel)
        total_debe = sum(float(r.get('debe_periodo') or 0) for r in data if r.get('tipo_fila') == 'total_cuenta')
        total_haber = sum(float(r.get('haber_periodo') or 0) for r in data if r.get('tipo_fila') == 'total_cuenta')

        lines = []
        cuenta_id = None
        for n, row in enumerate(data):
            tipo = row.get('tipo_fila', 'cuenta')
            code = row.get('code') or ''
            if tipo == 'cuenta':
                group_id = group_by_code.get(code)
                cuenta_id = ('sv_group-%s' % group_id) if group_id else ('sv_cuenta-%s' % code)
                lines.append(self._sv_mayor_line(
                    cuenta_id, '%s - %s' % (code, self._sv_text(row.get('name'))), {}, 0, currency,
                    kind='section_header'))
                saldo_inicial = float(row.get('saldo_inicial') or 0)
                if saldo_inicial:
                    lines.append(self._sv_mayor_line(
                        'sv_saldo_inicial-%s' % n, _("SALDO INICIAL"), {'previo': abs(saldo_inicial)},
                        1, currency, parent_id=cuenta_id))
            elif tipo == 'total_cuenta':
                lines.append(self._sv_mayor_line(
                    'sv_total_cuenta-%s' % n, row.get('concepto') or _("TOTAL"),
                    {'previo': abs(float(row.get('previo') or 0)),
                     'debe': float(row.get('debe_periodo') or 0),
                     'haber': float(row.get('haber_periodo') or 0),
                     'saldo': abs(float(row.get('saldo_acumulado') or 0))},
                    1, currency, parent_id=cuenta_id, kind='section_total'))
            else:  # movimiento o consolidado_dia
                if tipo == 'movimiento':
                    # el reporte trae el id de la partida (buscarla por nombre cargaba
                    # cada account.move completo, con sus DTE: MemoryError)
                    move_id = row.get('move_id')
                    line_id = ('sv_move-%s-%s' % (move_id, n)) if move_id else ('sv_mov-%s' % n)
                elif cuenta_id and cuenta_id.startswith('sv_group-'):
                    line_id = 'sv_dia_cuenta-%s-%s-%s' % (
                        cuenta_id.split('-', 1)[-1], fields.Date.to_string(row.get('date')), n)
                else:
                    line_id = 'sv_mov-%s' % n
                lines.append(self._sv_mayor_line(
                    line_id, row.get('concepto') or '',
                    {'fecha': fecha_txt(row.get('date')),
                     'debe': float(row.get('debe_periodo') or 0),
                     'haber': float(row.get('haber_periodo') or 0),
                     'saldo': abs(float(row.get('saldo_acumulado') or 0))},
                    1, currency, parent_id=cuenta_id))

        lines.append(self._sv_mayor_line(
            'sv_total_general', _("Total Debe / Total Haber"),
            {'debe': total_debe, 'haber': total_haber}, 0, currency, kind='computed_total'))
        r = lambda v: self._eh_round_monetary(v, currency=currency)
        return self._sv_payload(options, params, lines,
                                {'debe': r(total_debe), 'haber': r(total_haber)}, columns=columns)

    @api.model
    def _sv_group_domain(self, options, group_id):
        # El mayor lista los movimientos del período (el saldo anterior va aparte)
        params = self._sv_params(options)
        date_from = params['date_from'] or params['date_to'][:8] + '01'
        domain = [
            ('account_id', 'in', self._sv_group_account_ids(params['sv_company_id'], group_id)),
            ('company_id', 'in', params['company_id']),
            ('date', '>=', date_from),
            ('date', '<=', params['date_to']),
        ]
        if params['move_status'] == 'posted':
            domain.append(('move_id.state', '=', 'posted'))
        return domain

    def get_drilldown_action(self, options, line_id):
        if isinstance(line_id, str):
            match = re.fullmatch(r'sv_move-(\d+)-\d+', line_id)
            if match:
                return {
                    'type': 'ir.actions.act_window',
                    'name': _("Asiento contable"),
                    'res_model': 'account.move',
                    'res_id': int(match.group(1)),
                    'view_mode': 'form',
                    'views': [(False, 'form')],
                }
            # Consolidado del día: apuntes de la cuenta en ese día
            match = re.fullmatch(r'sv_dia_cuenta-(\d+)-(\d{4}-\d{2}-\d{2})-\d+', line_id)
            if match:
                domain = [d for d in self._sv_group_domain(options, int(match.group(1)))
                          if not (isinstance(d, tuple) and d[0] == 'date')]
                domain.append(('date', '=', match.group(2)))
                return {
                    'type': 'ir.actions.act_window',
                    'name': _("Apuntes del %s") % match.group(2),
                    'res_model': 'account.move.line',
                    'view_mode': 'list,form',
                    'views': [(False, 'list'), (False, 'form')],
                    'domain': domain,
                }
        return super().get_drilldown_action(options, line_id)
