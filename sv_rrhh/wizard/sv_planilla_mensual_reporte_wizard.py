# Asistente: elegir el formato (PDF, Excel o CSV) de un reporte de la Planilla Mensual.
from odoo import api, fields, models
from odoo.exceptions import ValidationError

from ..models.sv_planilla_mensual_reportes import REPORTES


class SvPlanillaMensualReporteWizard(models.TransientModel):
    _name = 'sv.planilla.mensual.reporte.wizard'
    _description = 'Asistente de reportes de la Planilla Mensual'

    planilla_id = fields.Many2one('sv.planilla.mensual', string="Planilla Mensual", required=True,
                                  ondelete='cascade')
    reporte = fields.Selection(
        [('renta', "Reporte de Renta"), ('mensual', "Planilla Mensual"), ('patronal', "Planilla Patronal"),
         ('unica', "Planilla Única")], string="Reporte", required=True)
    formato = fields.Selection(
        [('pdf', "PDF"), ('xlsx', "Excel"), ('csv', "CSV")], string="Formato", required=True,
        default=lambda self: 'csv' if self.env.context.get('default_reporte') == 'unica' else 'pdf')

    @api.constrains('reporte', 'formato')
    def _check_formato(self):
        for wizard in self:
            if wizard.formato == 'csv' and wizard.reporte != 'unica':
                raise ValidationError(self.env._("El formato CSV solo existe para la Planilla Única."))

    def action_generar(self):
        self.ensure_one()
        planilla = self.planilla_id
        planilla._sv_reporte_check()
        if self.formato == 'pdf':
            return self.env.ref(REPORTES[self.reporte][2]).report_action(planilla, config=False)
        return planilla._sv_reporte_download(self.reporte, self.formato)
