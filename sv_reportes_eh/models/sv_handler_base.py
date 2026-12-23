# -*- coding: utf-8 -*-
"""Base común para mostrar reportes de sv_reportes_pandas en el visor eh.

Cada reporte salvadoreño se registra como un handler de
sv_visor_eh. El cálculo lo sigue haciendo la clase del reporte
de sv_reportes_pandas; aquí solo se traducen las opciones del visor a los
parámetros del reporte SV y el resultado a líneas del visor.
"""
from io import BytesIO

from openpyxl import load_workbook

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from odoo.addons.sv_reportes_pandas.models.reports.base_report import dte_filtro_activo

from ..tools.xlsx_pdf import xlsx_to_html

# Filtros del visor que la lógica SV no aplica: se ocultan en pantalla y se
# eliminan de las opciones para no mostrar cifras "filtradas" que no lo están.
SV_UNSUPPORTED_OPTIONS = frozenset({
    'journal_ids', 'partner_ids', 'account_ids', 'account_type_ids',
    'analytic_account_ids', 'analytic_plan_ids',
    'analytic_column_account_ids', 'analytic_column_plan_ids',
    'presentation_currency_id', 'show_zero', 'horizontal_group_by',
})

SV_NIVELES = (1, 2, 4, 6, 8, 10, 12)

# Versión de la lógica SV. Forma parte de las opciones (y de la llave de caché
# de eh): súbela cuando cambie el cálculo de un reporte en sv_reportes_pandas o
# aquí, para que eh no sirva resultados calculados con la lógica anterior.
SV_ENGINE_VERSION = '2026.11.10.2'

# Filas máximas del Excel que se convierte a PDF (unas 100 páginas). Más que eso
# son miles de páginas: tarda minutos y puede agotar la memoria del proceso.
SV_PDF_MAX_FILAS = 5000


class SvEhHandlerBase(models.AbstractModel):
    _name = 'eh.account.dynamic.report.handler.sv_base'
    _inherit = 'eh.account.dynamic.report.handler'
    _description = "Base de reportes SV en el visor eh"

    _UNSUPPORTED_OPTION_KEYS = SV_UNSUPPORTED_OPTIONS
    # Clase del reporte en sv_reportes_pandas (la define cada handler concreto)
    SV_REPORT_CLASS = None
    # Valor de report_type en custom.report.wizard
    SV_WIZARD_REPORT_TYPE = ''
    # Orientación del PDF (igual que el Excel: dos columnas -> horizontal)
    SV_PDF_LANDSCAPE = True
    # Controles SV que muestra el visor (según los parámetros del reporte SV)
    SV_CONTROLS = ('nivel', 'acumulativo', 'firmas')
    # Texto del control 'detalle' (si el reporte lo usa)
    SV_DETALLE_LABEL = "Mostrar detalle de movimientos"

    # ------------------------------------------------------------------
    # Opciones
    # ------------------------------------------------------------------
    @api.model
    def normalize_options(self, options):
        normalized = super().normalize_options(options)
        normalized['sv_engine_version'] = SV_ENGINE_VERSION
        # El filtro de DTE depende del ambiente de FE de la compañía: forma parte
        # de la llave de caché para que un cambio de ambiente recalcule.
        company_ids = normalized.get('company_ids') or [self.env.company.id]
        company_id = int(normalized.get('primary_company_id') or company_ids[0])
        normalized['sv_dte_filtro'] = bool(dte_filtro_activo(self.env, company_id))
        return normalized

    @api.model
    def build_default_options(self):
        options = super().build_default_options()
        today = fields.Date.context_today(self)
        options['date'] = {
            'mode': 'range',
            # Por defecto el mes en curso (un año de movimientos es pesado)
            'date_from': today.replace(day=1).isoformat(),
            'date_to': today.isoformat(),
        }
        options.update({
            'sv_nivel_detalle': 4,
            'sv_acumulativo': False,
            'sv_representante': '',
            'sv_contador': '',
            'sv_auditor': '',
        })
        return options

    @api.model
    def _sv_params(self, options):
        """Traduce las opciones del visor a los parámetros del reporte SV."""
        options = options or {}
        date_block = options.get('date') or {}
        date_to = date_block.get('date_to') or fields.Date.context_today(self).isoformat()
        date_from = None
        if date_block.get('mode') != 'as_of':
            date_from = date_block.get('date_from') or None
        company_ids = options.get('company_ids') or [self.env.company.id]
        company_id = int(options.get('primary_company_id') or company_ids[0])
        # Consolida las compañías marcadas que son de la misma empresa que la principal
        # (la principal y sus sucursales): comparten plan de cuentas y moneda.
        Company = self.env['res.company']
        raiz = Company.browse(company_id).root_id
        consolidadas = sorted(c.id for c in Company.browse([int(i) for i in company_ids])
                              if c.root_id == raiz) or [company_id]
        try:
            nivel = int(options.get('sv_nivel_detalle') or 4)
        except (TypeError, ValueError):
            nivel = 4
        if nivel not in SV_NIVELES:
            nivel = 4
        return {
            'date_from': date_from,
            'date_to': date_to,
            # Lista de compañías: los reportes SV filtran con IN / ANY
            'company_id': consolidadas,
            # Compañía principal: para leer códigos y grupos de cuentas (with_company)
            'sv_company_id': company_id,
            'nivel_detalle': nivel,
            'acumulativo': bool(options.get('sv_acumulativo')),
            'move_status': 'posted' if options.get('posted_only', True) else 'all',
            'representante': options.get('sv_representante') or '',
            'contador': options.get('sv_contador') or '',
            'auditor': options.get('sv_auditor') or '',
            # Libro Mayor / Auxiliar
            'cuenta_desde': (options.get('sv_cuenta_desde') or '1').strip() or '1',
            'cuenta_hasta': (options.get('sv_cuenta_hasta') or '9').strip() or '9',
            'mostrar_detalle': bool(options.get('sv_mostrar_detalle', True)),
        }

    @api.model
    def _sv_options_from_wizard(self, wizard):
        """Opciones iniciales del visor a partir de custom.report.wizard."""
        today = fields.Date.context_today(self)
        date_to = wizard.date_to or today
        date_from = wizard.date_from or date_to.replace(day=1)
        options = {
            'date': {
                'mode': 'range',
                'date_from': fields.Date.to_string(date_from),
                'date_to': fields.Date.to_string(date_to),
            },
            'posted_only': (wizard.move_status or 'posted') == 'posted',
            'sv_nivel_detalle': int(wizard.nivel_detalle or 4),
            'sv_acumulativo': bool(wizard.acumulativo),
            'sv_representante': wizard.representante or '',
            'sv_contador': wizard.contador or '',
            'sv_auditor': wizard.auditor or '',
            'sv_cuenta_desde': wizard.cuenta_desde or '1',
            'sv_cuenta_hasta': wizard.cuenta_hasta or '9',
            'sv_mostrar_detalle': bool(wizard.mostrar_detalle),
        }
        if wizard.company_id:
            options['company_ids'] = [wizard.company_id.id]
        return options

    # ------------------------------------------------------------------
    # Construcción de líneas
    # ------------------------------------------------------------------
    @api.model
    def _sv_currency(self, options):
        return self._eh_monetary_currency(
            options=options, company_ids=options.get('company_ids'),
        )

    @api.model
    def _sv_columns(self, label=None, amount=None):
        return [
            {'expression_label': 'account', 'name': label or _("Cuenta"),
             'figure_type': 'string'},
            {'expression_label': 'amount', 'name': amount or _("Saldo"),
             'figure_type': 'monetary'},
        ]

    @api.model
    def _sv_line(self, line_id, name, amount, level, parent_id=None,
                 kind=None, currency=None, extra_meta=None):
        meta = {'kind': kind} if kind else {}
        meta.update(extra_meta or {})
        return {
            'id': line_id,
            'name': name,
            'level': level,
            'parent_id': parent_id,
            'columns': [{
                'expression_label': 'amount',
                'value': '' if amount is None else self._eh_round_monetary(
                    amount, currency=currency),
            }],
            'unfoldable': False,
            'meta': meta,
        }

    @api.model
    def _sv_group_lines(self, rows, section_id, present_ids, currency):
        """Filas de grupos SV (con jerarquía) -> líneas del visor.
        Devuelve (líneas, total). El total usa la misma regla que el Excel de
        sv_reportes_pandas: la sumatoria del PRIMER grupo de nivel superior y,
        si es 0, la suma de los grupos del segundo nivel."""
        lines = []
        total = 0.0
        for row in rows:
            if int(row.get('nivel_display') or 0) == 0:
                total = row.get('sumatoria', 0) or 0.0
                break
        if total == 0:
            total = sum(row.get('sumatoria', 0) or 0.0 for row in rows
                        if int(row.get('nivel_display') or 0) == 1)
        for row in rows:
            group_id = row.get('group_id')
            parent = row.get('parent_id')
            nivel_display = int(row.get('nivel_display') or 0)
            monto = row.get('sumatoria') or 0.0
            lines.append(self._sv_line(
                'sv_group-%s' % group_id,
                '%s %s' % (row.get('code') or '', row.get('name') or ''),
                monto,
                nivel_display + 1,
                parent_id=('sv_group-%s' % parent) if parent in present_ids else None,
                kind='account_group',
                currency=currency,
                extra_meta={'group_id': group_id, 'depth': nivel_display + 1,
                            'section_id': section_id},
            ))
        return lines, total

    @api.model
    def _sv_section(self, title, section_id, rows, present_ids, currency, extra_lines=()):
        """Encabezado + grupos (+ líneas extra) + total de una sección."""
        lines = [self._sv_line('section-%s-header' % section_id, title, None, 0,
                               kind='section_header', currency=currency,
                               extra_meta={'section_id': section_id})]
        group_lines, total = self._sv_group_lines(rows, section_id, present_ids, currency)
        lines += group_lines
        for line_id, name, amount in extra_lines:
            lines.append(self._sv_line(line_id, name, amount, 1, kind='computed',
                                       currency=currency, extra_meta={'section_id': section_id}))
            total += amount
        lines.append(self._sv_line('section-%s-total' % section_id, _("TOTAL %s") % title,
                                   total, 0, kind='section_total', currency=currency,
                                   extra_meta={'section_id': section_id}))
        return lines, total

    @api.model
    def _sv_text(self, value):
        """Nombre traducible (jsonb) -> texto legible."""
        if isinstance(value, dict):
            for key in ('es_ES', self.env.lang, 'es_419', 'en_US'):
                if value.get(key):
                    return value[key]
            return next(iter(value.values()), '')
        return value or ''

    @api.model
    def _sv_payload(self, options, params, lines, totals, columns=None):
        meta = self._sv_meta(options, params)
        meta['sv_params'] = {k: ('' if v is None else v) for k, v in meta['sv_params'].items()}
        meta['sv_controls'] = list(self.SV_CONTROLS)
        meta['sv_detalle_label'] = self.SV_DETALLE_LABEL
        return {
            'columns': columns or self._sv_columns(),
            'lines': lines,
            'totals': totals,
            'generated_at': fields.Datetime.now().isoformat(),
            'meta': meta,
        }

    @api.model
    def _sv_values_line(self, line_id, name, labels, values, level, currency,
                        parent_id=None, kind=None, extra_meta=None):
        """Línea con varias columnas de monto (en el orden de `labels`).
        Un 0 se muestra vacío, como en los Excel SV."""
        meta = {'kind': kind} if kind else {}
        meta.update(extra_meta or {})
        return {
            'id': line_id,
            'name': name,
            'level': level,
            'parent_id': parent_id,
            'columns': [
                {'expression_label': label,
                 'value': self._eh_round_monetary(v, currency=currency) if v else ''}
                for label, v in zip(labels, values)
            ],
            'unfoldable': False,
            'meta': meta,
        }

    @api.model
    def _sv_meta(self, options, params):
        return {
            'report_code': self.REPORT_CODE,
            'date_from': params.get('date_from') or '',
            'date_to': params.get('date_to') or '',
            'company_ids': sorted(int(c) for c in (options.get('company_ids') or [])),
            'posted_only': params.get('move_status') == 'posted',
            'unsupported_option_keys': sorted(self._UNSUPPORTED_OPTION_KEYS),
            # Parámetros exactos con los que se calculó: el Excel SV se
            # genera con estos mismos valores (también desde caché).
            'sv_params': {k: (fields.Date.to_string(v) if hasattr(v, 'isoformat') else v)
                          for k, v in params.items()},
        }

    # ------------------------------------------------------------------
    # Carga bajo demanda (pantalla del visor)
    # ------------------------------------------------------------------
    # En pantalla el visor pide options['lazy_expand']: los reportes con
    # movimientos (Libro Diario, Libro Mayor, Mayor Auxiliar, Consulta de
    # cuenta) devuelven solo los encabezados con sus totales, plegados, y el
    # detalle se trae por páginas con expand_line al desplegar cada uno. La
    # exportación (eager_expand) sigue armando el reporte completo.
    @api.model
    def _sv_lazy(self, options):
        options = options or {}
        return bool(options.get('lazy_expand')) and not options.get('eager_expand')

    @api.model
    def _sv_lazy_leaf(self, line):
        """Marca una línea como plegada y con detalle bajo demanda."""
        line.update({'unfoldable': True, 'unfolded': False, 'lazy': True, 'has_more': False})
        line.setdefault('meta', {})['expandable'] = True
        return line

    @api.model
    def _sv_expand_page(self, options, line_id, offset, limit):
        """Página de detalle de una línea plegada: (líneas, total de filas).
        None si la línea no es de este reporte (sigue el desglose estándar)."""
        return None

    @api.model
    def _sv_page_window(self, offset, limit, fila_inicial):
        """Reparte una página entre una fila fija opcional al inicio (p. ej.
        SALDO INICIAL) y las filas de la consulta.
        Devuelve (incluir_fila_inicial, offset_sql, limit_sql)."""
        if not fila_inicial:
            return False, offset, limit
        if offset == 0:
            return True, 0, max(limit - 1, 0)
        return False, offset - 1, limit

    @api.model
    @api.private
    def expand_account_line(self, options, line_id, offset=0, limit=None):
        try:
            offset = max(0, int(offset or 0))
        except (TypeError, ValueError, OverflowError):
            offset = 0
        try:
            limit = int(limit) if limit is not None else self._resolve_expand_page_size(options)
        except (TypeError, ValueError, OverflowError):
            limit = self._resolve_expand_page_size(options)
        limit = max(1, min(limit, self._MAX_EXPAND_PAGE_SIZE))
        page = self._sv_expand_page(options or {}, line_id, offset, limit)
        if page is None:
            return super().expand_account_line(options, line_id, offset=offset, limit=limit)
        child_lines, total = page
        next_offset = offset + len(child_lines)
        return {
            'child_lines': child_lines,
            'has_more': next_offset < total,
            'next_offset': next_offset,
            'total_count': total,
        }

    # ------------------------------------------------------------------
    # Excel con el formato de sv_reportes_pandas
    # ------------------------------------------------------------------
    @api.model
    def _sv_build_xlsx(self, payload):
        """Genera el Excel SV con los parámetros guardados en el payload."""
        params = dict(((payload or {}).get('meta') or {}).get('sv_params') or {})
        report = self.SV_REPORT_CLASS(self.env)
        if hasattr(report, 'execute_query_with_params'):
            data = report.execute_query_with_params(params)
        else:
            data = report.execute_query(params)
        if hasattr(report, 'generate_excel_with_params'):
            return report.generate_excel_with_params(data or [])
        return report.generate_excel(data or [], params)

    @api.model
    def _sv_build_pdf(self, payload):
        """PDF con el mismo formato del Excel SV: se genera el Excel y se
        imprime su hoja tal cual (celdas, combinaciones, estilos, anchos)."""
        content = self._sv_build_xlsx(payload)
        # Tamaño del reporte antes de convertirlo. En modo lectura se usan las
        # dimensiones guardadas; un Excel escrito en streaming (write_only) no
        # las trae, así que se cuentan las filas sin cargarlas en memoria y se
        # corta apenas se pasa del límite.
        libro = load_workbook(BytesIO(content), read_only=True)
        try:
            filas = 0
            for hoja in libro.worksheets:
                if hoja.max_row is not None:
                    filas += hoja.max_row
                    continue
                for _fila in hoja.iter_rows(values_only=True):
                    filas += 1
                    if filas > SV_PDF_MAX_FILAS:
                        break
                if filas > SV_PDF_MAX_FILAS:
                    break
        finally:
            libro.close()
        if filas > SV_PDF_MAX_FILAS:
            raise UserError(_(
                "El reporte tiene %(filas)s filas y el PDF admite hasta %(maximo)s "
                "(unas 100 páginas). Expórtelo a Excel o elija un período más corto.",
                filas=filas, maximo=SV_PDF_MAX_FILAS))
        html = xlsx_to_html(content, title=self.REPORT_NAME)
        return self.env['ir.actions.report']._run_wkhtmltopdf(
            [html],
            landscape=self.SV_PDF_LANDSCAPE,
            specific_paperformat_args={
                'data-report-margin-top': 10,
                'data-report-header-spacing': 0,
                'data-report-dpi': 96,
            },
        )

    # ------------------------------------------------------------------
    # Desglose: clic en el saldo de un grupo -> apuntes contables
    # ------------------------------------------------------------------
    @api.model
    def _sv_group_account_ids(self, company_id, group_id):
        """Cuentas del grupo y de sus subgrupos (mismo criterio que el reporte SV:
        el grupo calculado de cada cuenta). account.account.group_id no se
        guarda en la base de datos, así que no se puede usar en un dominio de
        apuntes: Odoo ignoraría la condición y mostraría todas las cuentas."""
        Group = self.env['account.group'].with_company(company_id)
        groups = Group.search([('id', 'child_of', group_id)])
        accounts = self.env['account.account'].with_company(company_id).search(
            [('code', '!=', False)])
        return accounts.filtered(lambda a: a.group_id in groups).ids

    @api.model
    def _sv_group_domain(self, options, group_id):
        params = self._sv_params(options)
        domain = [
            ('account_id', 'in', self._sv_group_account_ids(params['sv_company_id'], group_id)),
            ('company_id', 'in', params['company_id']),
            ('date', '<=', params['date_to']),
        ]
        if params['date_from'] and not params['acumulativo']:
            domain.append(('date', '>=', params['date_from']))
        if params['move_status'] == 'posted':
            domain.append(('move_id.state', '=', 'posted'))
        return domain

    def get_drilldown_action(self, options, line_id):
        if isinstance(line_id, str) and line_id.startswith('sv_group-'):
            try:
                group_id = int(line_id.split('-', 1)[1])
            except ValueError:
                return None
            group = self.env['account.group'].browse(group_id).exists()
            if not group:
                return None
            return {
                'type': 'ir.actions.act_window',
                'name': _("Apuntes: %s %s") % (group.code_prefix_start or '', group.name or ''),
                'res_model': 'account.move.line',
                'view_mode': 'list,form',
                'views': [(False, 'list'), (False, 'form')],
                'domain': self._sv_group_domain(options, group_id),
                'context': {'search_default_group_by_account': 1},
            }
        # Líneas 'account-<id>': desglose estándar de eh (apuntes de la cuenta en el período)
        return super().get_drilldown_action(options, line_id)
