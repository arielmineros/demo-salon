# -*- coding: utf-8 -*-
"""Libro Diario (sv_reportes_pandas) en el visor interactivo eh.

Igual que el Excel: por cada día una "Partida del <fecha>", sus movimientos
(Fecha, Asiento, Referencia, Cuenta, Concepto, Debe, Haber) y el "TOTAL DEL
DÍA"; al final el Total General (suma de los movimientos).
"""
import re

from odoo import _, fields, models

from odoo.addons.sv_reportes_pandas.models.reports.base_report import ids_companias
from odoo.addons.sv_reportes_pandas.models.reports.libro_diario_general import LibroDiarioGeneral

LABELS = ('fecha', 'asiento', 'referencia', 'concepto', 'debe', 'haber')
TEXTOS = ('fecha', 'asiento', 'referencia', 'concepto')


class SvLibroDiarioHandler(models.AbstractModel):
    _name = 'eh.account.dynamic.report.handler.sv_libro_diario'
    _inherit = 'eh.account.dynamic.report.handler.sv_base'
    _description = "Libro Diario (El Salvador)"

    REPORT_CODE = 'sv_libro_diario'
    REPORT_NAME = "Libro Diario"
    SV_REPORT_CLASS = LibroDiarioGeneral
    SV_WIZARD_REPORT_TYPE = 'libro_diario_general'
    SV_PDF_LANDSCAPE = False  # formato oficial: vertical (Código | Descripción | Cheque | Debe | Haber)
    SV_CONTROLS = ()  # el reporte SV solo usa fechas, compañía y estado de asientos

    def _sv_diario_line(self, line_id, name, valores, level, currency, parent_id=None, kind=None):
        cols = []
        for label in LABELS:
            v = valores.get(label)
            if label in TEXTOS:
                cols.append({'expression_label': label, 'value': v or ''})
            else:
                cols.append({'expression_label': label,
                             'value': self._eh_round_monetary(v, currency=currency) if v else ''})
        return {'id': line_id, 'name': name, 'level': level, 'parent_id': parent_id,
                'columns': cols, 'unfoldable': False, 'meta': {'kind': kind} if kind else {}}

    def _sv_params(self, options):
        params = super()._sv_params(options)
        if not params['date_from']:  # el reporte SV exige fecha inicial: inicio del mes
            params['date_from'] = params['date_to'][:8] + '01'
        return params

    def _sv_diario_sql(self, params):
        """Consulta de movimientos del reporte SV (la misma del Excel) y sus parámetros."""
        company = self.env['res.company'].browse(params['sv_company_id'])
        # La consulta de sv_reportes_pandas filtra con `IN %(company_id)s` (una o varias compañías)
        qparams = dict(params, company_id=ids_companias(params['company_id']),
                       root_company_id=str(company.root_id.id))
        return LibroDiarioGeneral(self.env).get_query(qparams), qparams

    def _sv_diario_mov_line(self, row, line_id, currency):
        fecha = row.get('date')
        return self._sv_diario_line(
            line_id,
            '%s - %s' % (row.get('cuenta_code') or '', self._sv_text(row.get('cuenta_name'))),
            {'fecha': fecha.strftime('%d/%m/%Y') if fecha else '',
             'asiento': row.get('asiento_name') or '',
             'referencia': row.get('referencia') or '',
             'concepto': row.get('concepto') or '',
             'debe': float(row.get('debe', row.get('debit')) or 0),
             'haber': float(row.get('haber', row.get('credit')) or 0)},
            1, currency)

    def _sv_diario_columns(self):
        columns = [{'expression_label': 'account', 'name': _("Cuenta"), 'figure_type': 'string'}]
        columns += [
            {'expression_label': 'fecha', 'name': _("Fecha"), 'figure_type': 'string'},
            {'expression_label': 'asiento', 'name': _("Asiento"), 'figure_type': 'string'},
            {'expression_label': 'referencia', 'name': _("Referencia"), 'figure_type': 'string'},
            {'expression_label': 'concepto', 'name': _("Concepto"), 'figure_type': 'string'},
            {'expression_label': 'debe', 'name': _("Debe"), 'figure_type': 'monetary'},
            {'expression_label': 'haber', 'name': _("Haber"), 'figure_type': 'monetary'},
        ]
        return columns

    def _sv_compute_lazy(self, options, params, currency):
        """Pantalla: una línea por día con su total, plegada; los movimientos
        del día se traen por páginas al desplegarla (_sv_expand_page)."""
        report = LibroDiarioGeneral(self.env)
        query, qparams = self._sv_diario_sql(params)
        self.env.cr.execute(
            f"""SELECT q.date, COALESCE(SUM(q.debit), 0) AS debe, COALESCE(SUM(q.credit), 0) AS haber
                FROM ({query}) q GROUP BY q.date ORDER BY q.date""", qparams)
        lines = []
        total_debe = total_haber = 0.0
        for row in self.env.cr.dictfetchall():
            debe, haber = float(row['debe'] or 0), float(row['haber'] or 0)
            total_debe += debe
            total_haber += haber
            lines.append(self._sv_lazy_leaf(self._sv_diario_line(
                'sv_dia-%s' % fields.Date.to_string(row['date']),
                _("Partida del %s") % report._format_date_spanish(row['date']),
                {'debe': debe, 'haber': haber}, 0, currency, kind='section_header')))
        lines.append(self._sv_diario_line(
            'sv_total_general', _("Total General"),
            {'debe': total_debe, 'haber': total_haber}, 0, currency, kind='computed_total'))
        r = lambda v: self._eh_round_monetary(v, currency=currency)
        return self._sv_payload(options, params, lines,
                                {'debe': r(total_debe), 'haber': r(total_haber)},
                                columns=self._sv_diario_columns())

    def _sv_expand_page(self, options, line_id, offset, limit):
        match = re.fullmatch(r'sv_dia-(\d{4}-\d{2}-\d{2})', line_id or '') \
            if isinstance(line_id, str) else None
        if not match:
            return super()._sv_expand_page(options, line_id, offset, limit)
        dia = match.group(1)
        params = self._sv_params(options)
        if not (params['date_from'] <= dia <= params['date_to']):
            return [], 0
        currency = self._sv_currency(options)
        query, qparams = self._sv_diario_sql(dict(params, date_from=dia, date_to=dia))
        cr = self.env.cr
        cr.execute(f"SELECT COUNT(*) FROM ({query}) q", qparams)
        total = cr.fetchone()[0]
        cr.execute(
            f"""SELECT * FROM ({query}) q
                ORDER BY q.move_id, q.cuenta_code, q.concepto, q.debit, q.credit
                OFFSET %(sv_offset)s LIMIT %(sv_limit)s""",
            dict(qparams, sv_offset=offset, sv_limit=limit))
        lines = [
            self._sv_diario_mov_line(
                row, ('sv_move-%s-%s' % (row['move_id'], offset + i)) if row.get('move_id')
                else ('sv_mov-%s-%s' % (dia, offset + i)), currency)
            for i, row in enumerate(cr.dictfetchall())
        ]
        return lines, total

    def compute(self, options):
        params = self._sv_params(options)
        currency = self._sv_currency(options)
        if self._sv_lazy(options):
            return self._sv_compute_lazy(options, params, currency)
        report = LibroDiarioGeneral(self.env)
        # Mismo cálculo que el Excel de "Reportes Personalizados"
        data = report.execute_query(dict(params)) or []

        columns = self._sv_diario_columns()

        lines = []
        total_debe = total_haber = 0.0
        dia_id = None
        for n, row in enumerate(data):
            tipo = row.get('tipo_fila', 'movimiento')
            fecha = row.get('date')
            if tipo == 'header_dia':
                dia_id = 'sv_dia-%s' % fields.Date.to_string(fecha)
                lines.append(self._sv_diario_line(
                    dia_id, _("Partida del %s") % report._format_date_spanish(fecha),
                    {}, 0, currency, kind='section_header'))
            elif tipo == 'total_dia':
                lines.append(self._sv_diario_line(
                    'sv_total_dia-%s' % fields.Date.to_string(fecha), row.get('concepto') or _("TOTAL DEL DÍA"),
                    {'debe': row.get('debe'), 'haber': row.get('haber')}, 1, currency,
                    parent_id=dia_id, kind='section_total'))
            else:
                debe = float(row.get('debe', 0) or 0)
                haber = float(row.get('haber', 0) or 0)
                total_debe += debe
                total_haber += haber
                # la consulta del reporte ya trae el id de la partida (buscarla por
                # nombre fallaba con borradores '/' y nombres repetidos)
                move_id = row.get('move_id')
                lines.append(self._sv_diario_line(
                    ('sv_move-%s-%s' % (move_id, n)) if move_id else ('sv_mov-%s' % n),
                    '%s - %s' % (row.get('cuenta_code') or '', self._sv_text(row.get('cuenta_name'))),
                    {'fecha': fecha.strftime('%d/%m/%Y') if fecha else '',
                     'asiento': row.get('asiento_name') or '',
                     'referencia': row.get('referencia') or '',
                     'concepto': row.get('concepto') or '',
                     'debe': debe, 'haber': haber},
                    1, currency, parent_id=dia_id))

        lines.append(self._sv_diario_line(
            'sv_total_general', _("Total General"),
            {'debe': total_debe, 'haber': total_haber}, 0, currency, kind='computed_total'))
        r = lambda v: self._eh_round_monetary(v, currency=currency)
        return self._sv_payload(options, params, lines,
                                {'debe': r(total_debe), 'haber': r(total_haber)}, columns=columns)

    def get_drilldown_action(self, options, line_id):
        if not isinstance(line_id, str):
            return None
        # Movimiento: abre el asiento contable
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
        # Partida del día: apuntes de ese día
        match = re.fullmatch(r'sv_(?:dia|total_dia)-(\d{4}-\d{2}-\d{2})', line_id)
        if match:
            params = self._sv_params(options)
            domain = [('date', '=', match.group(1)), ('company_id', 'in', params['company_id'])]
            if params['move_status'] == 'posted':
                domain.append(('move_id.state', '=', 'posted'))
            return {
                'type': 'ir.actions.act_window',
                'name': _("Apuntes del %s") % match.group(1),
                'res_model': 'account.move.line',
                'view_mode': 'list,form',
                'views': [(False, 'list'), (False, 'form')],
                'domain': domain,
                'context': {'search_default_group_by_move': 1},
            }
        return None
