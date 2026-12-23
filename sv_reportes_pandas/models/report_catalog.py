# models/report_catalog.py
from odoo import models, fields, api

class ReportCatalog(models.Model):
    _name = 'custom.report.catalog'
    _description = 'Catálogo de Reportes Personalizados'
    
    name = fields.Char('Nombre', required=True)
    report_type = fields.Char('Tipo de Reporte', required=True)
    description = fields.Text('Descripción')
    parameters = fields.Text('Parámetros necesarios', readonly=True)
    color = fields.Integer('Color')
    sequence = fields.Integer('Secuencia', default=10)
    image = fields.Binary("Imagen", attachment=True)
    
    @api.model
    def init(self):
        """Inicializa el catálogo de reportes disponibles"""
        from .reports.report_manager import ReportManager
        
        # Solo inicializamos si la tabla está vacía
        if not self.search_count([]):
            report_mgr = ReportManager()
            report_mgr.set_env(self.env)
            
            # Crear registro para cada reporte disponible
            for name, report_class in report_mgr._reports.items():
                report = report_class(self.env)
                params_text = ", ".join(report.parameters.keys())
                
                self.create({
                    'name': report.report_title,
                    'report_type': report.report_name,
                    'description': f"Reporte {report.report_title} con datos en formato tabular.",
                    'parameters': params_text,
                    'color': len(self) % 10,  # Color aleatorio
                    'sequence': len(self) * 10  # Secuencia basada en el orden
                })
    
    def action_open_wizard(self):
        """Abre el wizard con el reporte preseleccionado"""
        return {
            'name': f'Generar {self.name}',
            'type': 'ir.actions.act_window',
            'res_model': 'custom.report.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_report_type': self.report_type
            }
        }