# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class ReportWizard(models.TransientModel):
    _inherit = 'custom.report.wizard'

    # report_type de "Reportes Personalizados" -> código del reporte en el visor eh.
    # Para agregar un reporte: crear su handler, su registro eh y añadirlo aquí
    # (y en la condición del botón en views/report_wizard_views.xml).
    SV_EH_REPORTS = {
        'balance_general': 'sv_balance_general',
        'balance_resultados': 'sv_estado_resultados',
        'anexos_estados_financieros': 'sv_anexos_estados_financieros',
        'balance_comprobacion': 'sv_balance_comprobacion',
        'libro_diario_general': 'sv_libro_diario',
        'libro_mayor': 'sv_libro_mayor',
        'consulta_cuenta': 'sv_consulta_cuenta',
        'mayor_auxiliar': 'sv_mayor_auxiliar',
    }

    def action_open_eh_viewer(self):
        """Abre el reporte SV en el visor interactivo con los parámetros del asistente."""
        self.ensure_one()
        code = self.SV_EH_REPORTS.get(self.report_type)
        if not code:
            raise UserError(_("Este reporte todavía no está disponible en pantalla."))
        report = self.env['eh.account.dynamic.report'].search([('code', '=', code)], limit=1)
        if not report:
            raise UserError(_("No está registrado el reporte %s en el visor. "
                              "Actualice el módulo sv_reportes_eh.") % code)
        handler = self.env[report.handler_model]
        return {
            'type': 'ir.actions.client',
            'tag': 'eh_account_dynamic_report',
            'name': report.name,
            'target': 'current',
            'context': {
                'report_code': code,
                'sv_options': handler._sv_options_from_wizard(self),
            },
        }
