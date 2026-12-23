# -*- coding: utf-8 -*-
from odoo import api, models


class EhAccountDynamicReport(models.Model):
    _inherit = 'eh.account.dynamic.report'

    @api.model
    def sv_analytic_choices(self):
        """Cuentas analíticas para el control "Columnas analíticas" del visor.
        Se leen con sudo para no depender del ajuste "Contabilidad analítica";
        solo las de las compañías permitidas del usuario (o compartidas)."""
        self._eh_check_access('read')
        cuentas = self.env['account.analytic.account'].sudo().search(
            [('company_id', 'in', self.env.companies.ids + [False])], order='plan_id, code, name')
        return [{'id': c.id, 'display_name': c.display_name} for c in cuentas]

    def render_xlsx(self, options, use_cache=True):
        """Para reportes SV, "Exportar a Excel" entrega el Excel con el formato
        de sv_reportes_pandas. Pasa por el mismo flujo de eh (permisos,
        bitácora de ejecución y hash), solo cambia quién escribe el archivo."""
        self.ensure_one()
        handler = self.env[self.handler_model]
        if not hasattr(handler, '_sv_build_xlsx'):
            return super().render_xlsx(options, use_cache=use_cache)
        self._eh_check_access('read')
        handler = handler.with_context(eh_report_code=self.code)
        return self._eh_render_result(
            dict(options or {}),
            result_format='xlsx',
            use_cache=use_cache,
            result_builder=handler._sv_build_xlsx,
        )

    def render_pdf(self, options, use_cache=True):
        """Para reportes SV, "Imprimir PDF" entrega el PDF con el mismo
        formato que su Excel (mismo flujo de permisos y bitácora de eh)."""
        self.ensure_one()
        handler = self.env[self.handler_model]
        if not hasattr(handler, '_sv_build_pdf'):
            return super().render_pdf(options, use_cache=use_cache)
        self._eh_check_access('read')
        handler = handler.with_context(eh_report_code=self.code)
        return self._eh_render_result(
            dict(options or {}),
            result_format='pdf',
            use_cache=use_cache,
            result_builder=handler._sv_build_pdf,
        )
