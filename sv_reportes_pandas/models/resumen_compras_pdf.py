# -*- coding: utf-8 -*-
from odoo import api, models

from .reports.report_manager import ReportManager


class ResumenComprasPdf(models.AbstractModel):
    """Datos del PDF 'Resumen de Compras' (acción sv_reportes_pandas.action_resumen_compras),
    que se imprime desde el asistente de reportes (custom.report.wizard)."""
    _name = 'report.sv_reportes_pandas.resumen_compras_template'
    _description = 'Resumen de Compras (PDF)'

    @api.model
    def _get_report_values(self, docids, data=None):
        wizard = self.env['custom.report.wizard'].browse(docids)[:1]
        report_mgr = ReportManager()
        report_mgr.set_env(self.env)
        report = report_mgr.get_report('resumen_compras')
        params = {
            'date_from': wizard.date_from,
            'date_to': wizard.date_to,
            'company_ids': wizard.company_ids.ids,
        }
        valores = report.get_pdf_values(params)
        valores.update({'doc_ids': docids, 'doc_model': 'custom.report.wizard', 'docs': wizard})
        return valores
