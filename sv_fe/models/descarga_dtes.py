import zipfile
import base64
import logging
from odoo import models, fields, api, _
from odoo.exceptions import UserError
# from odoo.addons.queue_job.api import job
import os
_logger = logging.getLogger(__name__)
import tempfile

class Dtedownloadhistory(models.Model):
    _name = 'dte.download.history'
    _description = 'Historial de Descarga de DTEs'
    
    name = fields.Char(string='Referencia', readonly=True, default='Nueva Descarga')
    fecha_inicio = fields.Date(string='Fecha Inicio', required=True)
    fecha_termino = fields.Date(string='Fecha Término', required=True)
    tipo_doc = fields.Selection([
        ('pdf', 'PDF'),
        ('json', 'JSON')
    ], string='Tipo de Documento', required=True, default='pdf')
    
    state = fields.Selection([
        ('draft', 'Borrador'),
        ('pending', 'Pendiente'),
        ('processing', 'Procesando'),
        ('done', 'Completado'),
        ('error', 'Error')
    ], string="Estado", default='draft', copy=False, required=True)

    temp_zip_path = fields.Char(
        "Ruta del ZIP Temporal", 
        readonly=True, 
        copy=False
    )
    
    dte_ids_a_procesar = fields.Many2many(
        'account.move',
        string="DTEs Pendientes",
        copy=False
    )
    
    attachment_id = fields.Many2one(
        'ir.attachment', 
        string="Archivo ZIP", 
        readonly=True, 
        copy=False
    )
    
    attachment_id = fields.Many2one('ir.attachment', string='Archivo Descargable', readonly=True)
    attachment_name = fields.Char(related='attachment_id.name', string='Nombre del Archivo')
    progress_message = fields.Char(string='Progreso', readonly=True)
    total_dtes = fields.Integer(string='Total DTEs', readonly=True)
    processed_dtes = fields.Integer(string='DTEs Procesados', readonly=True)
    en_progreso = fields.Boolean(string='En Progreso')
    failed_dtes = fields.Text('DTEs Fallidos', readonly=True, help="Información de DTEs que no se pudieron procesar")
    se_notifico=fields.Boolean(string='Se notificó al usuario', default=False)
   

    
    
    def descargar_masiva_dtes(self):
        self.ensure_one()
        hay_otros=self.env['dte.download.history'].search_count([
            ('state','in',['pending','processing']),
            ('id','!=',self.id)
        ])
        if hay_otros:
            raise UserError("Ya hay otro proceso de descarga en curso. Por favor, espere a que termine antes de iniciar uno nuevo o elimine el otro")
        
        if self.state != 'draft':
            raise UserError("Solo se pueden procesar registros en Borrador.")

        fecha_inicio = self.fecha_inicio.strftime('%Y-%m-%d')
        fecha_termino = self.fecha_termino.strftime('%Y-%m-%d')
        
        dte_ids = self.env['account.move'].search([
            ('invoice_date', '>=', fecha_inicio),
            ('invoice_date', '<=', fecha_termino),
            ('state', '=', 'posted'),
            ('dte_estado', '=', 'PROCESADO'),
            ('pdf_report', '!=', None),
            
            
        ])

        if not dte_ids:
            raise UserError("No se encontraron DTEs en el rango indicado.")

        self.write({
            'state': 'pending',
            'name': f"Descarga DTE {self.fecha_inicio.strftime('%Y/%m/%d')}-HASTA-{self.fecha_termino.strftime('%Y/%m/%d')}",
            'dte_ids_a_procesar': [(6, 0, dte_ids.ids)], 
            'total_dtes': len(dte_ids),
            'processed_dtes': 0,
            'progress_message': f'Pendiente: {len(dte_ids)} documentos en cola.'
        })
        
        return


    
    @api.model
    def _procesar_lotes_zip(self, batch_size=50):
        
        record = self.sudo().search(
            [('state', 'in', ['processing', 'pending'])],
            order='state asc', 
            limit=1
        )
        
        if not record:
            _logger.info("CRON: No hay trabajos de ZIP. Terminando.")
            return

        if record.state == 'pending':
            temp_path = os.path.join(
                tempfile.gettempdir(), 
                f"odoo_zip_{record.fecha_inicio.strftime('%Y-%m-%d')}_{record.fecha_termino.strftime('%Y-%m-%d')}.zip"
            )
            record.write({
                'state': 'processing',
                'temp_zip_path': temp_path,
                'progress_message': 'Iniciando proceso por lotes...'
            })
            self.env.cr.commit()

        zip_path = record.temp_zip_path
        dte_ids_a_procesar = record.dte_ids_a_procesar[:batch_size].ids
        
        if not dte_ids_a_procesar:
            return record._finalizar_proceso_zip()

        zip_mode = 'a' if os.path.exists(zip_path) else 'w'
        dtes_procesados = []
        dtes_fallidos = []
        
        with zipfile.ZipFile(zip_path, zip_mode, zipfile.ZIP_DEFLATED) as zip_file:
            for dte_id in dte_ids_a_procesar:
                try:
                    dte = self.env['account.move'].sudo().browse(dte_id)
                    
                    if not dte.exists():
                        _logger.warning(f"DTE {dte_id} no existe, saltando")
                        dtes_fallidos.append(dte_id)
                        continue
                    
                    if record.tipo_doc == 'pdf':
                        if not dte.pdf_report:
                            _logger.warning(f"DTE {dte_id} no tiene PDF generado, saltando")
                            dtes_fallidos.append(dte_id)
                            continue
                        
                        pdf_content = base64.b64decode(dte.pdf_report)
                        filename = dte.pdf_filename or f"{dte.control or dte_id}.pdf"
                        zip_file.writestr(filename, pdf_content)
                        
                    else:  
                        if not dte.json_report:
                            _logger.warning(f"DTE {dte_id} no tiene JSON generado, saltando")
                            dtes_fallidos.append(dte_id)
                            continue
                        
                        json_content = base64.b64decode(dte.json_report)
                        filename = dte.json_filename or f"{dte.control or dte_id}.json"
                        zip_file.writestr(filename, json_content)
                    
                    dtes_procesados.append(dte_id)
                    
                except Exception as e:
                    import traceback
                    error_completo = traceback.format_exc()
                    _logger.error(f"Error procesando DTE {dte_id}: {error_completo}")
                    dtes_fallidos.append(dte_id)
                    continue
                    

        # Actualizar registro
        total_procesados = record.processed_dtes + len(dtes_procesados)
        
        mensaje = f'Procesados {total_procesados} de {record.total_dtes}'
        if dtes_fallidos:
            mensaje += f' ({len(dtes_fallidos)} errores)'
        
        record.write({
            'processed_dtes': total_procesados,
            'dte_ids_a_procesar': [(3, dte_id) for dte_id in (dtes_procesados + dtes_fallidos)],
            'progress_message': mensaje
        })
        self.env.cr.commit()

        if not record.dte_ids_a_procesar:
            record._finalizar_proceso_zip()
        record._enviar_notificacion_progreso()




    def _finalizar_proceso_zip(self):
    
        self.ensure_one()
        zip_path = self.temp_zip_path
        
        if not zip_path or not os.path.exists(zip_path):
            self.write({'state': 'error', 'progress_message': 'Error: No se encontró el ZIP temporal.'})
            return

        with open(zip_path, 'rb') as f:
            zip_data = f.read()
        
        data = base64.b64encode(zip_data)
        attachment = self.env['ir.attachment'].create({
            'name': f"DTEs_{self.fecha_inicio.strftime('%Y%m%d')}|HASTA|{self.fecha_termino.strftime('%Y%m%d')}.zip",
            'type': 'binary',
            'datas': data,
            'res_model': self._name,
            'res_id': self.id,
            'mimetype': 'application/zip',
        })
        
        self.write({
            'attachment_id': attachment.id,
            'state': 'done',
            'progress_message': f'¡Completado! {self.total_dtes} documentos descargados.'
        })

        os.remove(zip_path)
        
        self.env.cr.commit()
        _logger.info(f"CRON: Trabajo {self.id} finalizado. ZIP creado: {attachment.name}")
        self._enviar_notificacion_finalizado(attachment.name)

        
    def _enviar_notificacion_progreso(self):
        """Envía notificación de progreso a usuarios del grupo"""
        self.ensure_one()
        
        group = self.env.ref('sv_fe.admin_descargar_doc_dte', raise_if_not_found=False)
        if not group or not group.user_ids:
            return
        
        # Calcular progreso
        porcentaje = int((self.processed_dtes / self.total_dtes * 100)) if self.total_dtes > 0 else 0
        
        notification_info = {
            'type': 'info',
            'title': f"📦 Generando ZIP - {porcentaje}%",
            'message': f"Procesando {self.processed_dtes} de {self.total_dtes} documentos {self.tipo_doc.upper()}",
            'sticky': False,  # Desaparece automáticamente después de 5s
        }

        for user in group.user_ids:
            if user.partner_id:
                self.env['bus.bus']._sendone(user.partner_id, 'simple_notification', notification_info)


    def _enviar_notificacion_finalizado(self, filename):
        """Envía notificación cuando el proceso termina"""
        self.ensure_one()
        
        group = self.env.ref('sv_fe.admin_descargar_doc_dte', raise_if_not_found=False)
        if not group or not group.user_ids:
            return
        
        notification_info = {
            'type': 'success',
            'title': "✅ Descarga Completada",
            'message': f"Archivo listo: {filename} | {self.processed_dtes} documentos procesados",
            'sticky': True,  
            'className': 'bg-success',
        }

        for user in group.user_ids:
            if user.partner_id:
                self.env['bus.bus']._sendone(user.partner_id, 'simple_notification', notification_info)
        
        _logger.info(f"Notificaciones de finalización enviadas a {len(group.user_ids)} usuarios")


    def action_notification(self):
        """Método de prueba para notificaciones"""
        group = self.env.ref('sv_fe.admin_descargar_doc_dte', raise_if_not_found=False)
        if not group:
            raise ValueError("Grupo no encontrado. Verifica el xml_id 'sv_fe.admin_descargar_doc_dte'.")

        users = group.user_ids
        if not users:
            raise ValueError("No hay usuarios en el grupo especificado.")

        notification_info = {
            'type': 'info',
            'title': "🔔 Notificación de prueba",
            'message': "Esta es una notificación de prueba enviada al grupo sv_fe.admin_descargar_doc_dte.",
            'sticky': False,
        }

        for user in users:
            if user.partner_id:
                self.env['bus.bus']._sendone(user.partner_id, 'simple_notification', notification_info)     
            
    # # def action_notification(self):
    # #     group = self.env.ref('sv_fe.admin_descargar_doc_dte', raise_if_not_found=False)
    # #     if not group:
    # #         raise ValueError("Grupo no encontrado. Verifica el xml_id 'sv_fe.admin_descargar_doc_dte'.")

    # #     users = group.user_ids
    # #     if not users:
    # #         raise ValueError("No hay usuarios en el grupo especificado.")

    # #     notification_info = {
    # #         'type': 'info',
    # #         'title': "Notificación de prueba",
    # #         'message': "Esta es una notificación de prueba enviada al grupo sv_fe.admin_descargar_doc_dte.",
    # #         'sticky': False,
    # #     }

    #     for user in users:
    #         if user.partner_id:
    #             self.env['bus.bus']._sendone(user.partner_id, 'simple_notification', notification_info)

    
    
  

    
    
    
            
    def action_reset_to_draft(self):
        """Permite reiniciar el registro a borrador"""
        self.write({
            'state': 'draft',
            'progress_message': False,
            'attachment_id': False,
            'total_dtes': 0,
            'processed_dtes': 0
        })
    
    
    progress_percent = fields.Float(string="Progreso (%)", compute="_compute_progress_percent")

    processed_dtes = fields.Integer(string='Procesados', default=0)
    total_dtes = fields.Integer(string='Total', default=0)
    progress_percent = fields.Float(string='Progreso (%)', compute='_compute_progress_percent', store=False)

    @api.depends('processed_dtes', 'total_dtes')
    def _compute_progress_percent(self):
        for rec in self:
            if rec.total_dtes > 0:
                rec.progress_percent = (rec.processed_dtes / rec.total_dtes) * 100
            else:
                rec.progress_percent = 0
    def action_download_file(self):
        """Descargar el archivo generado"""
        self.ensure_one()
        if not self.attachment_id:
            raise UserError("No hay archivo disponible para descargar.")
        if not self.attachment_id.datas:
            raise UserError("El archivo está vacío o no se generó correctamente.")

        return {
            'type': 'ir.actions.act_url',
            'url': f'/web/content/{self.attachment_id.id}?download=true',
            'target': 'self',
        }
   

class AccountMove(models.Model):
    _inherit = 'account.move'
    pdf_report=fields.Binary(string="Reporte PDF", readonly=True, copy=False)
    json_report=fields.Binary(string="Reporte JSON", readonly=True, copy=False)
    json_filename = fields.Char(string="Nombre del JSON", readonly=True, copy=False)
    pdf_filename = fields.Char(string="Nombre del PDF" ,readonly=True, copy=False)
    
    @api.model
    def _procesar_pdf_and_json(self):
        facturas=self.env['account.move'].search([
            ('state','=','posted'),
            ('dte_estado','=','PROCESADO'),
            ('pdf_report','=',False),
            ('json_report','=',False),
            ('sello','!=',False),
            ],limit=50)
        # respaldo: la generación normal la encola la transmisión al quedar PROCESADO.
        # identity_key evita duplicar trabajos que sigan pendientes de una corrida anterior.
        for r in facturas:
            r._fe_encolar_reportes(enviar_correo=False)

    
    def enviarcorreo(self):
        res = super(AccountMove, self).enviarcorreo()
        for record in self:
            record.generar_reporte_pdf_simple()
        return res
        
   
    def generar_reporte_pdf_simple(self):
        for r in self:
            if not r.control and not r.sello:
                continue
            if r.pdf_report and r.json_report:
                continue

            try:
                report_service = self.env['ir.actions.report']

                if r._fe_codigo_dte() == '15':
                    pdf_ref = 'sv_fe.dte_report_general_dte_donacion'
                else:
                    pdf_ref = 'sv_fe.dte_report_general_dte_ipcomla'
                pdf_content, _formato = report_service._render_qweb_pdf(pdf_ref, [r.id])

                nombre_pdf = f"{r.control or r.name or 'reporte_dte'}.pdf"
                pdf_b64 = base64.b64encode(pdf_content)

                r.pdf_report = pdf_b64
                r.pdf_filename = nombre_pdf

                json_ref = 'sv_fe.dte_report_json_dte'
                json_content, _formato = report_service._render_qweb_text(json_ref, [r.id])
                nombre_json = f"{r.control or r.name or 'reporte_dte'}.json"

                if isinstance(json_content, str):
                    json_content = json_content.encode('utf-8')

                r.json_report = base64.b64encode(json_content)
                r.json_filename = nombre_json


        
            
            

            except Exception as e:
                raise UserError(f"Error al generar reportes: {e}")
        


                

    def abrir_wizard_dte_decarga(self):
       
 
        return {
        'name': 'Agregar Donación',
        'type': 'ir.actions.act_window',
        'res_model': 'dte.download.wizard',  
        'view_mode': 'form',
        'target': 'new',
        'context': {
            'default_move_id': self.id,
        }
    }
    def print_dte_hoja(self): 
        self.ensure_one()  
        return self.env.ref('sv_fe.dte_report_general_dte').report_action(self)   
    
    
    