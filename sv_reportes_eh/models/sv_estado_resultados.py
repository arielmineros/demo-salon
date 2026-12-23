# -*- coding: utf-8 -*-
"""Estado de Resultados (sv_reportes_pandas) en el visor interactivo eh.

Igual que el Excel: INGRESOS y COSTOS Y GASTOS por grupos de cuentas,
excedente o déficit del período y, si se eligen cuentas analíticas, una columna
por cada una (prorrateada según la distribución analítica) antes del Saldo.
"""
from odoo import _, api, models

from odoo.addons.sv_reportes_pandas.models.reports.balance_resultados import BalanceResultados
from odoo.addons.sv_reportes_pandas.models.reports.base_report import (
    dte_dominio_emitidos, dte_filtro_activo,
)


class SvEstadoResultadosHandler(models.AbstractModel):
    _name = 'eh.account.dynamic.report.handler.sv_estado_resultados'
    _inherit = 'eh.account.dynamic.report.handler.sv_base'
    _description = "Estado de Resultados (El Salvador)"

    REPORT_CODE = 'sv_estado_resultados'
    REPORT_NAME = "Estado de Resultados"
    SV_REPORT_CLASS = BalanceResultados
    SV_WIZARD_REPORT_TYPE = 'balance_resultados'
    SV_PDF_LANDSCAPE = False  # el Excel es vertical (Cuenta | [analíticas] | Saldo | Total)
    SV_CONTROLS = ('nivel', 'acumulativo', 'firmas', 'analiticas')

    @api.model
    def _sv_params(self, options):
        params = super()._sv_params(options)
        params['cuentas_analiticas'] = [int(a) for a in (options.get('sv_analitica_ids') or [])]
        return params

    @api.model
    def _sv_options_from_wizard(self, wizard):
        options = super()._sv_options_from_wizard(wizard)
        if 'cuentas_analiticas' in wizard._fields:
            options['sv_analitica_ids'] = wizard.cuentas_analiticas.ids
        return options

    def compute(self, options):
        params = self._sv_params(options)
        currency = self._sv_currency(options)
        report = BalanceResultados(self.env)
        # Mismo cálculo que el Excel de "Reportes Personalizados"
        data = report.execute_query(dict(params)) or []
        present = {r.get('group_id') for r in data}
        ingresos = [r for r in data if r.get('categoria') == 'INGRESOS']
        gastos = [r for r in data if r.get('categoria') in ('GASTOS', 'COSTOS', 'GASTOS_COSTOS')]

        ingreso_lines, total_ingresos = self._sv_section(
            "INGRESOS", 'sv_ingresos', ingresos, present, currency)
        gasto_lines, total_gastos = self._sv_section(
            "COSTOS Y GASTOS", 'sv_costos_gastos', gastos, present, currency)
        utilidad = total_ingresos - total_gastos
        resultado = self._sv_line(
            'sv_utilidad_periodo',
            _("EXCEDENTE DEL PERÍODO") if utilidad >= 0 else _("DÉFICIT DEL PERÍODO"),
            utilidad, 0, kind='net_profit', currency=currency)
        lines = ingreso_lines + gasto_lines + [resultado]
        columns = self._sv_columns()

        # Columnas por cuenta analítica (mismo criterio que el Excel SV)
        # sudo: solo se leen nombres para los encabezados de columna
        analiticas = self.env['account.analytic.account'].sudo().browse(
            report._get_analytic_ids(params)).exists()
        if analiticas:
            ids = analiticas.ids
            fila = {r.get('group_id'): r for r in data}
            tot_ing = report._totales_analiticos(ingresos, ids)
            tot_gas = report._totales_analiticos(gastos, ids)
            por_linea = {
                'section-sv_ingresos-total': tot_ing,
                'section-sv_costos_gastos-total': tot_gas,
                'sv_utilidad_periodo': {a: tot_ing.get(a, 0.0) - tot_gas.get(a, 0.0) for a in ids},
            }
            for line in lines:
                if line['id'].startswith('sv_group-'):
                    row = fila.get((line.get('meta') or {}).get('group_id')) or {}
                    valores = row.get('analiticas_sumatoria') or {}
                else:
                    valores = por_linea.get(line['id'], {})
                extra = [{'expression_label': 'an_%s' % a,
                          'value': self._eh_round_monetary(valores[a], currency=currency) if valores.get(a) else ''}
                         for a in ids]
                line['columns'] = extra + line['columns']
            columns = columns[:1] + [
                {'expression_label': 'an_%s' % a.id, 'name': a.display_name, 'figure_type': 'monetary'}
                for a in analiticas] + columns[1:]

        r = lambda v: self._eh_round_monetary(v, currency=currency)
        return self._sv_payload(options, params, lines, {
            'amount': r(utilidad), 'ingresos': r(total_ingresos),
            'costos_gastos': r(total_gastos), 'utilidad': r(utilidad),
        }, columns=columns)

    @api.model
    def _sv_build_xlsx(self, payload):
        # El Excel SV lee los nombres de las cuentas analíticas con el usuario;
        # sin "Contabilidad analítica" no tendría permiso: solo entonces se usa sudo
        # (el reporte ya filtra por la compañía permitida del usuario).
        params = ((payload or {}).get('meta') or {}).get('sv_params') or {}
        if params.get('cuentas_analiticas') and not self.env.user.has_group('analytic.group_analytic_accounting'):
            return super(SvEstadoResultadosHandler, self.sudo())._sv_build_xlsx(payload)
        return super()._sv_build_xlsx(payload)

    @api.model
    def _sv_group_domain(self, options, group_id):
        # Mismo filtro que el reporte SV: en producción, DTE procesado solo para
        # lo que la empresa emite (ventas y sujeto excluido)
        domain = super()._sv_group_domain(options, group_id)
        if dte_filtro_activo(self.env, self._sv_params(options)['company_id']):
            domain += dte_dominio_emitidos()
        return domain
