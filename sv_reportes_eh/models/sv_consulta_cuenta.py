# -*- coding: utf-8 -*-
"""Consulta por Cuenta (sv_reportes_pandas) en el visor interactivo eh.

Igual que el Excel: por cada cuenta seleccionada su encabezado con el saldo
inicial, la fila SALDO INICIAL, los movimientos (Fecha, Concepto, Referencia,
Asiento, Debe, Haber, Saldo acumulado), opcionalmente los apuntes contables de
cada movimiento, y el TOTAL de la cuenta. Las cuentas se eligen con el filtro
"Cuentas" del visor (Más filtros).
"""
import re

from odoo import _, api, fields, models

from odoo.addons.sv_reportes_pandas.models.reports.base_report import ids_companias, sql_saldos_cuentas
from odoo.addons.sv_reportes_pandas.models.reports.consulta_cuenta import ConsultaCuenta

from .sv_handler_base import SV_UNSUPPORTED_OPTIONS

TEXTOS = ('fecha', 'referencia', 'asiento')
MONTOS = ('debe', 'haber', 'saldo')


class SvConsultaCuentaHandler(models.AbstractModel):
    _name = 'eh.account.dynamic.report.handler.sv_consulta_cuenta'
    _inherit = 'eh.account.dynamic.report.handler.sv_base'
    _description = "Consulta por Cuenta (El Salvador)"

    REPORT_CODE = 'sv_consulta_cuenta'
    REPORT_NAME = "Consulta por Cuenta"
    SV_REPORT_CLASS = ConsultaCuenta
    SV_WIZARD_REPORT_TYPE = 'consulta_cuenta'
    SV_CONTROLS = ('detalle',)
    SV_DETALLE_LABEL = "Mostrar apuntes contables"
    SV_PDF_LANDSCAPE = False  # el Excel cabe en vertical
    # El filtro "Cuentas" del visor es el parámetro "Cuentas" del reporte SV
    _UNSUPPORTED_OPTION_KEYS = SV_UNSUPPORTED_OPTIONS - {'account_ids'}
    SV_REQUIERE_CUENTAS = True
    SV_SALDO_ABS = False  # el Excel de Consulta escribe los saldos con signo

    @api.model
    def _sv_params(self, options):
        params = super()._sv_params(options)
        params['cuenta'] = [int(a) for a in (options.get('account_ids') or [])]
        if not params['date_from']:  # el reporte SV exige fecha inicial: inicio del mes
            params['date_from'] = params['date_to'][:8] + '01'
        return params

    def _sv_compute_lazy(self, options, params, currency, columns):
        """Pantalla: una línea por cuenta con Debe, Haber y Saldo final, plegada;
        SALDO INICIAL y movimientos se traen por páginas al desplegarla. Los
        apuntes de cada partida se ven abriendo la partida (clic en el movimiento)."""
        cuentas = self.SV_REPORT_CLASS(self.env).execute_query(dict(params, solo_cuentas=True)) or []
        saldo = (lambda v: abs(v)) if self.SV_SALDO_ABS else (lambda v: v)
        lines = []
        for cuenta in cuentas:
            previo = float(cuenta.get('previo') or 0)
            debe = float(cuenta.get('debe') or 0)
            haber = float(cuenta.get('haber') or 0)
            lines.append(self._sv_lazy_leaf(self._sv_consulta_line(
                'account-%s' % cuenta['id'],
                '%s - %s' % (cuenta.get('code') or '', self._sv_text(cuenta.get('name'))),
                {'debe': debe, 'haber': haber, 'saldo': saldo(previo + debe - haber)},
                0, currency, kind='section_header')))
        return self._sv_payload(options, params, lines, {}, columns=columns)

    def _sv_expand_page(self, options, line_id, offset, limit):
        account_id = self._expand_account_id_from_line_id(line_id)
        if account_id is None:
            return super()._sv_expand_page(options, line_id, offset, limit)
        params = self._sv_params(options)
        if self.SV_REQUIERE_CUENTAS and account_id not in params['cuenta']:
            return [], 0
        currency = self._sv_currency(options)
        saldo = (lambda v: abs(v)) if self.SV_SALDO_ABS else (lambda v: v)
        company = self.env['res.company'].browse(params['sv_company_id'])
        qparams = {
            # sql_saldos_cuentas (sv_reportes_pandas) filtra con `IN %(company_id)s`
            'account_id': account_id, 'company_id': ids_companias(params['company_id']),
            'root_company_id': str(company.root_id.id),
            'date_from': params['date_from'], 'date_to': params['date_to'],
        }
        posted = params['move_status'] == 'posted'
        cr = self.env.cr
        # Saldo anterior de la cuenta: la misma consulta de saldos del reporte
        cr.execute(sql_saldos_cuentas("aa.id = %(account_id)s", posted), qparams)
        cuenta = cr.dictfetchone()
        if not cuenta:
            return [], 0
        previo = float(cuenta.get('previo') or 0)
        con_inicial, sql_offset, sql_limit = self._sv_page_window(offset, limit, bool(previo))
        qparams.update(sv_offset=sql_offset, sv_limit=sql_limit)

        # Movimientos agrupados igual que el reporte SV (partida + concepto)
        estado = "AND am.state = 'posted'" if posted else ""
        movimientos = f"""
            FROM account_move_line aml
            INNER JOIN account_move am ON aml.move_id = am.id
            WHERE aml.account_id = %(account_id)s
              AND am.date >= %(date_from)s AND am.date <= %(date_to)s
              AND am.company_id IN %(company_id)s
              {estado}
            GROUP BY am.id, am.date, am.name, aml.name, am.ref"""
        cr.execute(f"SELECT COUNT(*) FROM (SELECT 1 {movimientos}) s", qparams)
        total = cr.fetchone()[0]
        cr.execute(f"""
            SELECT am.id AS move_id, am.date, am.name AS asiento_name, aml.name AS concepto,
                   am.ref AS referencia, SUM(aml.debit) AS debit, SUM(aml.credit) AS credit,
                   SUM(SUM(aml.debit) - SUM(aml.credit))
                       OVER (ORDER BY am.date, am.name, am.id, aml.name) AS acumulado
            {movimientos}
            ORDER BY am.date, am.name, am.id, aml.name
            OFFSET %(sv_offset)s LIMIT %(sv_limit)s""", qparams)
        filas = cr.dictfetchall()

        fecha_txt = lambda f: f.strftime('%d/%m/%Y') if f and hasattr(f, 'strftime') else (f or '')
        lines = []
        if con_inicial:
            lines.append(self._sv_consulta_line(
                'sv_saldo_inicial-%s' % account_id, _("SALDO INICIAL"),
                {'fecha': fecha_txt(fields.Date.to_date(params['date_from'])),
                 'debe': previo if previo > 0 else 0, 'haber': abs(previo) if previo < 0 else 0,
                 'saldo': saldo(previo)}, 1, currency))
        for i, row in enumerate(filas):
            lines.append(self._sv_consulta_line(
                # id único entre cuentas desplegadas: una partida toca varias cuentas
                'sv_move-%s-%s%07d' % (row['move_id'], account_id, sql_offset + i),
                row['concepto'] or '',
                {'fecha': fecha_txt(row['date']),
                 'referencia': row['referencia'] or '',
                 'asiento': row['asiento_name'] or '',
                 'debe': float(row['debit'] or 0), 'haber': float(row['credit'] or 0),
                 'saldo': saldo(previo + float(row['acumulado'] or 0))},
                1, currency))
        return lines, total + (1 if previo else 0)

    @api.model
    def _sv_options_from_wizard(self, wizard):
        options = super()._sv_options_from_wizard(wizard)
        options['account_ids'] = wizard.cuenta.ids
        return options

    def _sv_consulta_line(self, line_id, name, valores, level, currency, parent_id=None, kind=None):
        cols = [{'expression_label': k, 'value': valores.get(k) or ''} for k in TEXTOS]
        cols += [{'expression_label': k,
                  'value': self._eh_round_monetary(valores[k], currency=currency) if valores.get(k) else ''}
                 for k in MONTOS]
        return {'id': line_id, 'name': name, 'level': level, 'parent_id': parent_id,
                'columns': cols, 'unfoldable': False, 'meta': {'kind': kind} if kind else {}}

    def compute(self, options):
        params = self._sv_params(options)
        currency = self._sv_currency(options)
        columns = [
            {'expression_label': 'account', 'name': _("Concepto"), 'figure_type': 'string'},
            {'expression_label': 'fecha', 'name': _("Fecha"), 'figure_type': 'string'},
            {'expression_label': 'referencia', 'name': _("Referencia"), 'figure_type': 'string'},
            {'expression_label': 'asiento', 'name': _("Asiento"), 'figure_type': 'string'},
            {'expression_label': 'debe', 'name': _("Debe"), 'figure_type': 'monetary'},
            {'expression_label': 'haber', 'name': _("Haber"), 'figure_type': 'monetary'},
            {'expression_label': 'saldo', 'name': _("Saldo"), 'figure_type': 'monetary'},
        ]
        if self.SV_REQUIERE_CUENTAS and not params['cuenta']:
            # El reporte SV exige al menos una cuenta: se indica dónde elegirlas
            aviso = self._sv_consulta_line(
                'sv_sin_cuentas', _("Seleccione una o más cuentas en «Más filtros» → Cuentas"),
                {}, 0, currency, kind='section_header')
            return self._sv_payload(options, params, [aviso], {}, columns=columns)

        if self._sv_lazy(options):
            return self._sv_compute_lazy(options, params, currency, columns)

        # Mismo cálculo que el Excel de "Reportes Personalizados"
        data = self.SV_REPORT_CLASS(self.env).execute_query(dict(params)) or []
        saldo = (lambda v: abs(v)) if self.SV_SALDO_ABS else (lambda v: v)

        codes = [r.get('code') for r in data if r.get('tipo_fila') == 'cuenta' and r.get('code')]
        accounts = self.env['account.account'].with_company(params['sv_company_id']).search(
            [('code', 'in', codes)]) if codes else self.env['account.account']
        account_by_code = {a.code: a.id for a in accounts}
        fecha_txt = lambda f: f.strftime('%d/%m/%Y') if f and hasattr(f, 'strftime') else (f or '')

        lines = []
        cuenta_id = mov_id = None
        for n, row in enumerate(data):
            tipo = row.get('tipo_fila', 'cuenta')
            code = row.get('code') or ''
            valores = {'debe': float(row.get('debe_periodo') or 0),
                       'haber': float(row.get('haber_periodo') or 0)}
            if tipo == 'cuenta':
                account_id = account_by_code.get(code)
                cuenta_id = ('account-%s' % account_id) if account_id else ('sv_cuenta-%s' % code)
                lines.append(self._sv_consulta_line(
                    cuenta_id, '%s - %s' % (code, self._sv_text(row.get('name'))),
                    {'saldo': saldo(float(row.get('saldo_inicial') or 0))}, 0, currency, kind='section_header'))
            elif tipo == 'total_cuenta':
                valores['saldo'] = saldo(float(row.get('saldo_acumulado') or 0))
                lines.append(self._sv_consulta_line(
                    'sv_total_cuenta-%s' % n, row.get('concepto') or _("TOTAL"), valores, 1, currency,
                    parent_id=cuenta_id, kind='section_total'))
            elif tipo == 'apunte':
                lines.append(self._sv_consulta_line(
                    'sv_apunte-%s' % n, row.get('concepto') or '',
                    dict(valores, referencia=row.get('referencia') or ''), 2, currency,
                    parent_id=mov_id or cuenta_id))
            else:  # movimiento (incluye la fila SALDO INICIAL)
                # el reporte trae el id de la partida (buscarla por nombre cargaba
                # cada account.move completo, con sus DTE: MemoryError)
                move_id = row.get('move_id')
                mov_id = ('sv_move-%s-%s' % (move_id, n)) if move_id else ('sv_mov-%s' % n)
                valores.update({
                    'fecha': fecha_txt(row.get('date')),
                    'referencia': row.get('referencia') or '',
                    'asiento': row.get('asiento_name') or '',
                    'saldo': saldo(float(row.get('saldo_acumulado') or 0)),
                })
                lines.append(self._sv_consulta_line(
                    mov_id, row.get('concepto') or '', valores, 1, currency, parent_id=cuenta_id))

        return self._sv_payload(options, params, lines, {}, columns=columns)

    def get_drilldown_action(self, options, line_id):
        match = re.fullmatch(r'sv_move-(\d+)-\d+', line_id or '') if isinstance(line_id, str) else None
        if match:
            return {
                'type': 'ir.actions.act_window',
                'name': _("Asiento contable"),
                'res_model': 'account.move',
                'res_id': int(match.group(1)),
                'view_mode': 'form',
                'views': [(False, 'form')],
            }
        return super().get_drilldown_action(options, line_id)
