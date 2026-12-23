# -*- coding: utf-8 -*-
"""Balance General (sv_reportes_pandas) en el visor interactivo eh."""
from odoo import _, models

from odoo.addons.sv_reportes_pandas.models.reports.balance_general import BalanceGeneral


class SvBalanceGeneralHandler(models.AbstractModel):
    _name = 'eh.account.dynamic.report.handler.sv_balance_general'
    _inherit = 'eh.account.dynamic.report.handler.sv_base'
    _description = "Balance General (El Salvador)"

    REPORT_CODE = 'sv_balance_general'
    REPORT_NAME = "Balance General"
    SV_REPORT_CLASS = BalanceGeneral
    SV_WIZARD_REPORT_TYPE = 'balance_general'

    def compute(self, options):
        params = self._sv_params(options)
        currency = self._sv_currency(options)
        report = BalanceGeneral(self.env)
        # Mismo cálculo que el Excel de "Reportes Personalizados"
        data = report.execute_query(dict(params)) or []
        utilidad = report._calculate_utilidad_perdida(dict(params)) or 0.0
        present = {r.get('group_id') for r in data}

        activo_lines, total_activo = self._sv_section(
            "ACTIVOS", 'sv_activo',
            [r for r in data if r.get('categoria') == 'ACTIVO'], present, currency)
        pasivo_lines, total_pasivo = self._sv_section(
            "PASIVOS Y CAPITAL", 'sv_pasivo_capital',
            [r for r in data if r.get('categoria') == 'PASIVO_CAPITAL'], present, currency,
            extra_lines=[('sv_utilidad_ejercicio', _("EXCEDENTE (DÉFICIT) DEL EJERCICIO"), utilidad)])
        check = self._sv_line(
            'sv_balance_check', _("Diferencia (Activos - Pasivos y Capital)"),
            total_activo - total_pasivo, 0, kind='balance_check', currency=currency)

        r = lambda v: self._eh_round_monetary(v, currency=currency)
        return self._sv_payload(options, params, activo_lines + pasivo_lines + [check], {
            'amount': r(total_activo), 'activos': r(total_activo),
            'pasivos_capital': r(total_pasivo), 'utilidad': r(utilidad),
        })
