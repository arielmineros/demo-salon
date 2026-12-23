# Reporte de vacaciones, permisos e incapacidades: cada tipo de ausencia se
# clasifica en una categoría (hr.leave.type.sv_categoria) y el reporte agrupa por ella.
from odoo import api, fields, models

from .hr_leave import CATEGORIAS


class ReporteAusenciasEmpleado(models.AbstractModel):
    _name = 'report.sv_rrhh.report_ausencias_empleado'
    _description = 'Reporte de vacaciones, permisos e incapacidades'

    @api.model
    def _get_report_values(self, docids, data=None):
        # Con `data` (wizard) Odoo no envía docids en la URL: los ids viajan en data['ids'].
        ids = (data or {}).get('ids') or docids
        ausencias = self.env['hr.leave'].browse(ids).sorted(
            lambda a: (a.employee_id.name or '', a.request_date_from or fields.Date.today()))
        etiquetas = dict(CATEGORIAS)
        empleados = []
        for empleado in ausencias.employee_id.sorted('name'):
            propias = ausencias.filtered(lambda a: a.employee_id == empleado)
            totales = []
            for clave, nombre in CATEGORIAS:
                dias = sum(propias.filtered(lambda a: a.sv_categoria == clave).mapped('number_of_days'))
                if dias:
                    totales.append((nombre, dias))
            sin_categoria = sum(propias.filtered(lambda a: not a.sv_categoria).mapped('number_of_days'))
            if sin_categoria:
                totales.append(('Otras', sin_categoria))
            empleados.append({'empleado': empleado, 'ausencias': propias, 'totales': totales})
        fechas = [f for f in ausencias.mapped('request_date_from') if f] + \
                 [f for f in ausencias.mapped('request_date_to') if f]
        return {
            'doc_ids': ausencias.ids,
            'doc_model': 'hr.leave',
            'docs': ausencias,
            'empleados': empleados,
            'etiquetas': etiquetas,
            'nominas': (data or {}).get('nominas'),
            'desde': min(fechas) if fechas else False,
            'hasta': max(fechas) if fechas else False,
            'company': self.env.company,
        }
