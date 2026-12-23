# models/report_wizard.py

from odoo import models, fields, api
from odoo.exceptions import UserError
import base64
from datetime import datetime
from .reports.report_manager import ReportManager
from .reports.ad_valorem import AdValoremReport
from .reports.base_report import ids_companias

class ReportWizard(models.TransientModel):
    _name = 'custom.report.wizard'
    _description = 'Custom Report Wizard'
    
    def _get_current_year(self):
        return datetime.now().year

    def _get_current_month(self):
        return str(datetime.now().month)

    def _get_report_types(self):
        report_mgr = ReportManager()
        report_mgr.set_env(self.env)
        return [(report.report_name, report.report_title) 
                for report in report_mgr._reports.values()]

    report_type = fields.Selection(
        selection='_get_report_types',
        string='Report Type',
        required=True
    )
    
    # Campos para Anexo 1, 2, 3, 7, 8
    year = fields.Integer('Año', default=_get_current_year)
    month = fields.Selection([
        ('1', 'Enero'), ('2', 'Febrero'), ('3', 'Marzo'),
        ('4', 'Abril'), ('5', 'Mayo'), ('6', 'Junio'),
        ('7', 'Julio'), ('8', 'Agosto'), ('9', 'Septiembre'),
        ('10', 'Octubre'), ('11', 'Noviembre'), ('12', 'Diciembre')
    ], string='Mes', default=_get_current_month)
    company_id = fields.Many2one('res.company', string='Compañía')
    # Compañías del reporte: una o varias (solo las permitidas al usuario). Si no se elige ninguna,
    # se usa la compañía activa. company_id ya no se muestra; se deja por compatibilidad.
    company_ids = fields.Many2many(
        'res.company', 'custom_report_wizard_company_rel', 'wizard_id', 'company_id',
        string='Compañías', domain=lambda self: [('id', 'in', self.env.user.company_ids.ids)])
    caja = fields.Integer('Caja', default=1)
    
    # Campos para Balance General
    date_from = fields.Date('Fecha Inicio')
    date_to = fields.Date('Fecha Fin')
    acumulativo = fields.Boolean('Incluir Saldos Previos', default=False)
    move_status = fields.Selection([
        ('posted', 'Solo Confirmados'),
        ('all', 'Todos los Estados')
    ], string='Estado de Asientos', default='posted')

    # Campo de nivel de detalle
    nivel_detalle = fields.Selection([
        ('1', 'Nivel 1 (1 dígito)'),
        ('2', 'Nivel 2 (2 dígitos)'),
        ('4', 'Nivel 3 (4 dígitos)'),
        ('6', 'Nivel 4 (6 dígitos)'),
        ('8', 'Nivel 5 (8 dígitos)'),
        ('10', 'Nivel 6 (10 dígitos)'),
        ('12', 'Nivel 7 (12 dígitos)')   
    ], string = 'Nivel de cuentas', default='4')
    
    # Campos para firmas del Balance General
    representante = fields.Char('Nombre Representante', default='Representante legal')
    contador = fields.Char('Nombre Contador', default='Contador')
    auditor = fields.Char('Nombre Auditor', default='Auditor')
    
    # Campos para Sales Report (si se necesitan en el futuro)
    partner_id = fields.Many2one('res.partner', string='Customer', domain=[('customer_rank', '>', 0)])

    # Campos específicos para Libro Diario y Libro Auxiliar
    cuenta = fields.Many2many('account.account', string='Cuentas')
    cuentas_analiticas = fields.Many2many('account.analytic.account', string='Cuentas Analíticas')
    cuenta_desde = fields.Char('Cuenta Desde', default='1')
    cuenta_hasta = fields.Char('Cuenta Hasta', default='9')
    nivel = fields.Selection([
        ('1', '1 - Primer nivel'), ('2', '2 - Segundo nivel'), ('3', '3 - Tercer nivel'),
        ('4', '4 - Cuarto nivel'), ('5', '5 - Quinto nivel'), ('6', '6 - Sexto nivel'),
        ('7', '7 - Séptimo nivel'), ('8', '8 - Octavo nivel'), ('9', '9 - Noveno nivel'),
        ('10', '10 - Décimo nivel'), ('11', '11 - Undécimo nivel'), ('12', '12 - Duodécimo nivel')
    ], string='Nivel de Cuentas', default='6')
    mostrar_detalle = fields.Boolean('Mostrar Detalle de Movimientos', default=True)
    
    @api.onchange('report_type')
    def _onchange_report_type(self):
        """Actualiza dinámicamente la vista basada en el tipo de reporte seleccionado"""
        if not self.report_type:
            return
            
        report_mgr = ReportManager()
        report_mgr.set_env(self.env)
        report = report_mgr.get_report(self.report_type)
        
        res = {
            'domain': {},
            'value': {}
        }
        
        # Ocultar todos los campos primero
        for field in self._fields:
            if field not in ['report_type']:
                res['value'][field] = False
        
        # Mostrar y configurar solo los campos necesarios
        for field, params in report.parameters.items():
            if field in self._fields:
                if params.get('domain'):
                    res['domain'][field] = params['domain']
                
        return res
        
    def _get_report_parameters(self):
        """Obtiene los valores de los parámetros para el reporte"""
        report_mgr = ReportManager()
        report_mgr.set_env(self.env)
        report = report_mgr.get_report(self.report_type)
        
        params = {}
        for field in report.parameters:
            if hasattr(self, field):
                value = getattr(self, field)
                # Para campos many2many - retornar lista de IDs
                if hasattr(value, 'ids') and len(value) > 1:  # Es un recordset con múltiples registros
                    params[field] = value.ids
                # Para campos many2one - retornar el ID
                elif hasattr(value, 'id') and len(value) == 1:  # Es un recordset con un solo registro
                    params[field] = value.id
                elif field == 'month' and value:  # Convertir el mes a entero
                    try:
                        params[field] = int(value)
                    except (ValueError, TypeError) as e:
                        raise UserError(f"Error al convertir el mes '{value}' a número")
                else:
                    params[field] = value
        if 'company_id' in report.parameters:
            # Varias compañías: los reportes filtran con `IN %(company_id)s`
            params['company_id'] = ids_companias(self.company_ids or self.env.company)
        return params
        
    def _generate_file(self, report, params, file_type='excel'):
        """Método auxiliar para generar archivos Excel o CSV"""
        try:
            # Para Balance General, usar método especial que guarda parámetros
            if hasattr(report, 'execute_query_with_params'):
                data = report.execute_query_with_params(params)
            else:
                data = report.execute_query(params)
            
            if not data:
                # Mostrar mensaje de advertencia pero continuar con la generación del archivo
                message = f'No se encontraron datos para los parámetros seleccionados.'
                if 'year' in params and 'month' in params:
                    message += f'\nAño: {params.get("year")}\nMes: {params.get("month")}'
                elif 'date_from' in params and 'date_to' in params:
                    message += f'\nDesde: {params.get("date_from")}\nHasta: {params.get("date_to")}'
                    
                self.env['bus.bus']._sendone(
                    self.env.user.partner_id,
                    'simple_notification',
                    {
                        'title': 'Sin datos',
                        'message': message,
                        'type': 'warning',
                        'sticky': False
                    }
                )
                # Crear una lista vacía con las columnas esperadas
                data = []
            
            if file_type == 'excel':
                # Para Balance General, usar método que incluye parámetros
                if hasattr(report, 'generate_excel_with_params'):
                    content = report.generate_excel_with_params(data)
                else:
                    content = report.generate_excel(data, params)
                mimetype = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
                ext = 'xlsx'
            else:
                content = report.generate_csv(data)
                mimetype = 'text/csv'
                ext = 'csv'
                
            attachment = self.env['ir.attachment'].create({
                'name': f"{report.report_title}_{fields.Date.today()}.{ext}",
                'datas': base64.b64encode(content),
                'mimetype': mimetype,
            })
            
            return {
                'type': 'ir.actions.act_url',
                'url': f'/web/content/{attachment.id}?download=true',
                'target': 'self',
            }
            
        except Exception as e:
            raise UserError(f'Error al generar el reporte: {str(e)}')
            
    # def action_generate_excel(self):
    #     """Genera el reporte en formato Excel"""
    #     self.ensure_one()
    #     report_mgr = ReportManager()
    #     report_mgr.set_env(self.env)
    #     report = report_mgr.get_report(self.report_type)
    #     params = self._get_report_parameters()
    #     return self._generate_file(report, params, 'excel')
    def action_generate_excel(self):
        self.ensure_one()
        if self.report_type == 'ad_valorem_report':
            return self.action_generate_ad_valorem()
        else:
            report_mgr = ReportManager()
            report_mgr.set_env(self.env)
            report = report_mgr.get_report(self.report_type)
            params = self._get_report_parameters()
            return self._generate_file(report, params, 'excel')
            
    def action_generate_pdf(self):
        """Reportes que se imprimen en PDF (Resumen de Compras y Reporte de Retención)."""
        self.ensure_one()
        acciones = {
            'resumen_compras': 'sv_reportes_pandas.action_resumen_compras',
            'reporte_retencion': 'sv_reportes_pandas.action_reporte_retencion',
        }
        if self.report_type not in acciones:
            raise UserError("Este reporte no tiene formato PDF.")
        if not self.date_from or not self.date_to:
            raise UserError("Indique las fechas Desde y Hasta.")
        if self.date_from > self.date_to:
            raise UserError("La fecha Desde no puede ser posterior a la fecha Hasta.")
        return self.env.ref(acciones[self.report_type]).report_action(self)

    def action_generate_csv(self):
        """Genera el reporte en formato CSV"""
        self.ensure_one()
        report_mgr = ReportManager()
        report_mgr.set_env(self.env)
        report = report_mgr.get_report(self.report_type)
        params = self._get_report_parameters()
        return self._generate_file(report, params, 'csv')
    
    #=============================================reporte ad valorem======================================
    categoria_productos = fields.Many2many(
        'product.category', 
        string='Categoría de Productos',
    )    
    #=====================================================================================================
    def action_generate_ad_valorem(self):
        """Genera el reporte Ad Valorem"""
        self.ensure_one()
        report_instance = AdValoremReport(self.env)
        params = {
            'date_from': self.date_from,
            'date_to': self.date_to,
            'categoria_productos': self.categoria_productos,
        }
        data = report_instance.get_query(params)
        return report_instance.generate_excel_ad(data)
    
    @api.onchange('report_type')
    def onchange_report_type(self):
        if self.report_type == 'ad_valorem_report':
            self.categoria_productos = [(6, 0, [365, 369, 372, 373])]