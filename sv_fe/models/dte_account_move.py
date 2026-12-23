# -*- coding: utf-8 -*-
##############################################################################
#
#    Odoo
#
##############################################################################
import json
import logging
import re
import traceback
import unicodedata
import uuid
from datetime import datetime, timedelta

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError, UserError
from odoo.tools.safe_eval import safe_eval

from .dte_json import dumps_dte
from .numletras import numero_to_letras

_logger = logging.getLogger(__name__)


# código de tipo de documento DTE -> método que arma su JSON
DTE_BUILDERS = {
    '01': 'get_factura',
    '03': 'get_ccf',
    '05': 'get_nc',
    '06': 'get_nd',
    '07': 'get_cr',
    '11': 'get_exp',
    '14': 'get_se',
    '15': 'get_donacion',
}

# Catálogos de los anexos de Hacienda; los comparten la factura y el contacto
# (res.partner), que los propone al elegirlo en la factura.
TIPO_OPERACIONDTE = [
    ('1', 'Gravada'),
    ('2', 'No Gravada'),
    ('3', 'Excluido o no constituye renta'),
    ('4', 'Mixta'),
    ('12', 'Ingresos que ya fueron sujetos en F910'),
    ('13', 'Sujetos pasivos excluidos'),
]

TIPO_OPERACIONDTE_COMPRAS = [
    ('1', 'Gravada'),
    ('2', 'No Gravada o exenta'),
    ('3', 'Excluido o no constituye renta'),
    ('4', 'Mixta (Contribuyentes que gozan de Regímenes Especiales con incentivos fiscales)'),
    ('8', 'Operaciones informadas en más de un anexo'),
    ('9', 'Excepciones (Instituciones públicas, no inscritos a IVA, operaciones no deducibles para renta, entre otros.)'),
    ('0','Cuando se trate de periodos tributarios  anteriores a febrero de 2024')
]

CLASIFICACION = [
    ('1','Costo'),
    ('2','Gasto'),
    ('8','Operaciones informadas en más de un anexo'),
    ('9','Excepciones (Instituciones públicas, no inscritos a IVA, operaciones no deducibles para renta, entre otros)'),
    ('0','Cuando se trate de períodos tributarios anteriores a febrero de 2024')
]

TIPO_COSTO_GASTO = [
    ('1','Gasto de Venta sin Donación'),
    ('2','Gasto de Administración sin Donación'),
    ('3','Gastos Financieros sin Donación'),
    ('4','Costo Artículos Producidos/Comprados Importaciones/Internaciones'),
    ('5','Costo Artículos Producidos/Comprados Interno'),
    ('6',' Costo Indirectos de Fabricación'),
    ('7','Mano de obra'),
    ('8','Operaciones informadas en más de un anexo'),
    ('9','Excepciones (Instituciones públicas, no inscritos a IVA, operaciones no deducibles para renta, entre otros.)'),
    ('0','Cuando se trate de períodos tributarios anteriores a febrero de 2024')
]

SECTOR = [
    ('1','Industria'),
    ('2','Comercio'),
    ('3','Agropecuraria'),
    ('4','Servicios, Profesiones, Artes y Oficios'),
    ('8','Operaciones informadas en más de un anexo'),
    ('9','Excepciones (Instituciones públicas, no inscritos a IVA, operaciones no deducibles para renta, entre otros.)'),
    ('0','Cuando se trate de períodos tributarios anteriores a febrero de 2024')
]

TIPO_INGRESODTE = [
    ('1', 'Profesiones, Artes y oficios'),
    ('2', 'Actividades de Servicios'),
    ('3', 'Actividades Comerciales'),
    ('4', 'Actividades Industriales'),
    ('5', 'Actividades Agropecuarios'),
    ('6', 'Utilidad y dividendos'),
    ('7', 'Exportación de bienes'),
    ('8', 'Servicios Realizados en el Exterior y Utilidades en El Salvador'),
    ('9', 'Exportación de Servicios'),
    ('10', 'Otras Rentas Gravables'),
    ('12', 'Ingreso que ya fueron sujetos de retencion F910'),
    ('13', 'Sujetos pasivos excluidos (Art.6 LISR e ingresos que no constituyen hecho generador del ISR)'),
]

# Campos que se copian del contacto a la factura al elegir el partner
CAMPOS_ANEXOS_PARTNER = (
    'tipo_ingresodte',
    'tipo_operaciondte',
    'tipo_operaciondte_compras',
    'clasificacion',
    'tipo_costo_gasto',
    'sector',
)


def _grupo_impuesto(tax):
    """Código del grupo del impuesto normalizado (minúsculas; 'percepcion' -> 'persepcion')."""
    codigo = (tax.tax_group_id.code or '').strip().lower()
    return 'persepcion' if codigo == 'percepcion' else codigo


class sv_fe_move(models.Model):
    _inherit='account.move'
    _fe_correo_automatico = True

    def _fe_build_dte(self, codigo, excluir=()):
        """Arma el JSON del DTE según el código de tipo de documento."""
        self.ensure_one()
        metodo = DTE_BUILDERS.get(codigo)
        if not metodo or codigo in excluir:
            raise UserError('No ha configurado el tipo de documento para que pueda emitir una factura electrónica.')
        dte = getattr(self, metodo)()
        self._fe_validar_receptor_json(dte)
        return dte

      # Campo de selección para tipo_operaciondte
    tipo_operaciondte = fields.Selection(
        selection=TIPO_OPERACIONDTE,
        string='Tipo de Operación DTE',
    )

    tipo_operaciondte_compras = fields.Selection(
        selection=TIPO_OPERACIONDTE_COMPRAS,
        string='Tipo de Operación DTE',
    )

    clasificacion = fields.Selection(
        selection=CLASIFICACION,
        string = 'Clasificación'
    )

    tipo_costo_gasto = fields.Selection(
        selection=TIPO_COSTO_GASTO,
        string = 'Tipo de costo/gasto'
    )

    sector = fields.Selection(
        selection=SECTOR,
        string = 'Sector'
    )

    # Campo de selección para tipo_ingresodte
    tipo_ingresodte = fields.Selection(
        selection=TIPO_INGRESODTE,
        string='Tipo de Ingreso DTE',
    )

    @api.model
    def _valores_anexos_partner(self, partner):
        """Campos de anexos configurados en el contacto. Si el contacto no
        tiene un valor, se busca en la empresa a la que pertenece; los que
        no tengan valor en ninguno de los dos no se devuelven."""
        valores = {}
        for campo in CAMPOS_ANEXOS_PARTNER:
            valor = partner[campo] or partner.commercial_partner_id[campo]
            if valor:
                valores[campo] = valor
        return valores

    @api.onchange('partner_id')
    def _onchange_partner_anexos(self):
        """Propone los campos de anexos del contacto; lo que el contacto no
        tenga se deja como estaba en la factura."""
        for r in self:
            if r.partner_id:
                r.update(r._valores_anexos_partner(r.partner_id))

    @api.model_create_multi
    def create(self, vals_list):
        # Las facturas creadas por código (p. ej. desde el punto de venta) no
        # pasan por el onchange: se completan aquí los campos que no vengan.
        for vals in vals_list:
            if not vals.get('partner_id'):
                continue
            move_type = vals.get('move_type', self._context.get('default_move_type', 'entry'))
            if move_type == 'entry':
                continue
            partner = self.env['res.partner'].browse(vals['partner_id'])
            for campo, valor in self._valores_anexos_partner(partner).items():
                if not vals.get(campo):
                    vals[campo] = valor
        return super().create(vals_list)
    es_factura_devolucion = fields.Boolean(string="Factura por Devolución")
    facturar_empresa = fields.Boolean(string='Facturar a Nombre de laEmpresa', default=False, help="Si se marca, la factura se emitirá a nombre de la empresa emisora en lugar del cliente.") 
    fecha_retencion = fields.Date(string='Fecha de Comprobante')
    generacion_retencion = fields.Char(string="Codigo de Generacion")
    sello_retencion = fields.Char(string="Sello de recepcion")
    incluye_retencion = fields.Boolean(string="Comprobante de retencion")
   
    def action_verificar_envio_correo_dte(self):
        for move in self:
            mail = self.env['mail.mail'].sudo().search([
                ('model', '=', 'account.move'),
                ('res_id', '=', move.id)
            ], order='id desc', limit=1)

            if not mail or not any('DTE' in (att.name or '').upper() for att in mail.attachment_ids):
                move.estado_correo_dte = 'no_enviado'
                move.error_del_correo_dte = False
                continue

            if mail.state == 'sent':
                move.estado_correo_dte = 'enviado'
                move.error_del_correo_dte = False

            elif mail.state == 'exception':
                error_msg = mail.failure_reason or 'Error desconocido al enviar el correo.'
                move.estado_correo_dte = 'error'
                move.error_del_correo_dte = error_msg

                move.message_post(
                    body=f"⚠️ Error al enviar correo DTE:{error_msg}",
                    message_type='comment',
                    subtype_xmlid='mail.mt_note',  
                    mail_auto_delete=False
                )

            else:
                move.estado_correo_dte = 'no_enviado'
                move.error_del_correo_dte = False

                



    def enviar_correo_dte(self):
        if self.reversion_sello:
            self.enviarcorreoreversion()
        else:
            self.enviarcorreo()
        return 
    
    # def enviarcorreo(self):
    #     self.ensure_one()
    #     if self.sello:
    #         template = []
    #         template= self.env['mail.template'].search([('codigo','=','DTE-TMPL-01')])
    #         if len(template) >0:
    #             template.send_mail(self.id,force_send=True)
    #             print('Enviado')
        
    def enviarcorreo(self):
        self.ensure_one()
        template = []
        if self.sello:
            if self.tipo_documento_id.fe_tipo_doc_id.codigo=='15':
                template = self.env['mail.template'].search([('codigo','=','DTE-TMPL-DONACION')])
            else:
                template= self.env['mail.template'].search([('codigo','=','DTE-TMPL-01')])

            if len(template) >0:
                template.send_mail(self.id,force_send=True)
        self.action_verificar_envio_correo_dte()

        
    def enviarmultiplesCorreos(self):        
        for r in self:
            r.enviarcorreo()     
         

    def enviarcorreoreversion(self):
        self.ensure_one()
        template = []
        if self.reversion_sello:
            if self.tipo_documento_id.fe_tipo_doc_id.codigo=='15':
                template = self.env['mail.template'].search([('codigo','=','DTE_TEMPLATE_DONACION')])
            else:
                template= self.env['mail.template'].search([('codigo','=','DTE-TMPL-01')])

            if len(template) >0:
                template.send_mail(self.id,force_send=True)
        self.action_verificar_envio_correo_dte()

 
    def _fe_ordenes_pos(self):
        """Órdenes del POS de la factura; vacío si el Punto de Venta no está instalado, porque
        sv_fe no depende de él."""
        return self.pos_order_ids if 'pos_order_ids' in self._fields else []

    def _fe_id_propina(self):
        """Producto de propina del POS asociado a la factura (el de la última orden), o None."""
        propina = None
        for pos in self._fe_ordenes_pos():
            # producto_propina lo agrega sv_point_of_sale, no el POS estándar
            if 'producto_propina' in pos.config_id._fields:
                propina = pos.config_id.producto_propina.id
        return propina

    def _fe_json_vista_previa(self):
        """Antes de transmitir, arma el JSON del DTE (sin firmarlo ni enviarlo) para poder revisar
        el PDF y el JSON. Se vuelve a armar en cada impresión mientras no tenga sello, para que
        refleje los últimos cambios de la factura. Ya sellado, se usa el JSON transmitido.

        Al armarlo por primera vez se asignan el código de generación y el número de control,
        los mismos que se usarán al transmitir."""
        self.ensure_one()
        if self.sello:
            return
        if self.fe_job_activo:
            # la cola lo está transmitiendo: no se toca, se muestra lo que ya está armado
            if not self.doc_json:
                raise UserError(_('El DTE %s se está transmitiendo; intente de nuevo en unos segundos.',
                                  self.display_name))
            return
        if self.state != 'posted':
            raise UserError(_('Publique la factura para ver la vista previa del DTE.'))
        self._fe_resolver_esquema()
        self.proforma = True
        self.doc_json = dumps_dte(self._fe_build_dte(self._fe_codigo_dte()))

    def get_json_completo(self):
        self._fe_json_vista_previa()
        datosjson=json.loads(self.doc_json)
        datosjson['documento'] = self.doc_firmado
        datosjson['selloRecepcion'] = self.sello
        stringjson = json.dumps(datosjson)
        return stringjson
    

    @api.depends('date_confirm','tipo_documento_id')
    def get_allow_reversion(self):
        for r in self:
            resultado=True
            if r.tipo_documento_id:
                if r.tipo_documento_id.horas_reversion>0 and r.date_confirm:
                    data1 = r.date_confirm
                    data2 = datetime.now()
                    diff = data2 - data1
                    days, seconds = diff.days, diff.seconds
                    hours = days * 24 + seconds // 3600
                    if hours<=r.tipo_documento_id.horas_reversion:
                        resultado= True
                    else:
                        resultado= False
            r.permite_reversion=resultado

    def action_reverse(self):
        for r in self:
            if r.move_type=='out_invoice':
                if r.tipo_documento_id and not r.tipo_documento_id.permite_factura_rectificativa:
                    raise UserError('ESTE TIPO DE DOCUMENTO NO PERMITE NOTA DE CREDITO')
        
        res=super(sv_fe_move,self).action_reverse()
        return res;


    #def button_draft(self):
    #    res=super(sv_fe_move,self).button_draft()
    #    for r in self:
    #        if r.sello:
    #            if not r.reversion_sello:
    #                raise UserError("EL DTE YA FUE TRANSMITIDO Y SELLADO")

        

    def get_json(self):
        for r in self:
            return json.loads(r.doc_json)

    def get_json_pdf(self):
        """JSON del DTE para los PDF, con el resumen en los nombres que leen las plantillas.

        En la Normativa v2.0 "ivaRete1"/"ivaPerci1" pasan a "ivaRete"/"ivaPerci", y "reteRenta"
        se elimina de FE/CCF (pero se sigue restando del total a pagar), así que se toma de la
        factura. El FSE v2.0 no tiene IVA retenido en el schema: no se agrega, para que el PDF
        cuadre con el DTE (su "reteRenta" sí viene en el JSON)."""
        self.ensure_one()
        self._fe_json_vista_previa()
        data = self.get_json()
        resumen = data.get('resumen') if isinstance(data, dict) else None
        if isinstance(resumen, dict):
            if 'ivaRete1' not in resumen and 'ivaRete' in resumen:
                resumen['ivaRete1'] = resumen['ivaRete']
            if 'ivaPerci1' not in resumen and 'ivaPerci' in resumen:
                resumen['ivaPerci1'] = resumen['ivaPerci']
            if 'reteRenta' not in resumen and self.isr:
                resumen['reteRenta'] = round(abs(self.isr), 2)
        return data

    @api.depends('sello','dte_estado')
    def get_qr(self):
        for r in self:
            res=''
            if r.move_type in ('out_invoice','out_refund','in_invoice','in_refund') and r.sello!=False:
                res='https://admin.factura.gob.sv/consultaPublica%3Fambiente=01%26codGen='+r.uuid+'%26fechaEmi='+(r.date_confirm+timedelta(hours=-6)).strftime('%Y-%m-%d')
            r.dte_qr=res

    def contingencia_fes(self):
        self.env['sv_fe.contingencia_ocurrencia'].contingencia_fe()

    def generar_solo_fe(self):
        self.ensure_one()
        self.cambiar_cuentas()

        f = self
        if not self.state == "posted":
            return

        if f.sello:
            raise UserError('EL DTE YA FUE TRANSMITIDO')
        f.proforma = False

        if not f.date_confirm:
            f.date_confirm = datetime.now()

        firma = {}
        try:
            f._fe_resolver_esquema()
            firma['nit'] = f.company_id._fe_partner_emisor().nit.replace('-', '') if f.company_id._fe_partner_emisor().nit else ''
            firma['passwordPri'] = f.company_id.fe_ambiente_id.llave_privada

            tipo_doc = f.tipo_documento_id.fe_tipo_doc_id.codigo

            firma['dteJson'] = f._fe_build_dte(tipo_doc, excluir=('15',))

            encabezado = {
                "content-type": "application/JSON",
                "User-Agent": "Odoo/16"
            }

            json_datos = dumps_dte(firma)
            
            json_datos_cliente = dumps_dte(firma['dteJson'])
            f.doc_json = json_datos_cliente

        except Exception as e:
            _logger = logging.getLogger(__name__)
            _logger.error("Error generando el DTE para el documento %s: %s", f.name, str(e))
            f.doc_json = json.dumps({'error': 'Error al generar DTE', 'detalle': str(e)})
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'title': 'Error al generar DTE',
                    'message': str(e),
                    'type': 'danger',
                    'sticky': True,
                }
            }
        

    def get_factura_solo(self):
        self.ensure_one()
        try:
            self.get_identificacion_ccf()
        except Exception as e:
            pass
        

        

    def _fe_preparar_envio(self, contingencia=None):
        self.ensure_one()
        f=self
        f.doc_json = ''
        f.proforma=True
        if f.sello:
            raise UserError('EL DTE YA FUE TRANSMITIDO')
        if not contingencia:
            f.fe_transmision_id=self.env.ref('sv_fe.svfe_transmision_1').id
            f.fe_ambiente_id=f.company_id.fe_ambiente_id.id
        else:
            f.fe_transmision_id=self.env.ref('sv_fe.svfe_transmision_2').id
            f.contingencia=contingencia.id
        if not  self.state == "posted":
            return None
        f._fe_resolver_esquema()

        dic={}
        dic['move']=f
        dic['partner']=f.partner_id
        dic['ValidationError']=ValidationError
        if f.tipo_documento_id.validacion_previa:
            safe_eval(f.tipo_documento_id.validacion_previa,dic, mode='exec')
        if not f.date_confirm:
            f.date_confirm=datetime.now()
        firma={}
        firma['nit']=f._fe_nit_emisor()
        firma['passwordPri']=f.company_id.fe_ambiente_id.llave_privada
        firma['dteJson'] = f._fe_build_dte(f.tipo_documento_id.fe_tipo_doc_id.codigo)
       
        if f.tipo_documento_id.override_doc:
            f.doc_numero=f.control
        f.doc_json = dumps_dte(firma['dteJson'])
        return dumps_dte(firma, vacios_a_null=True)

    def generar_fe(self,contingencia=None):
        """Transmite el DTE a MH en esta misma petición (lo usan el POS y sus crons).
        El botón del formulario usa action_transmitir_dte, que lo hace en segundo plano."""
        self.ensure_one()
        if self._fe_transmitir_sync(contingencia) == 'PROCESADO':
            self.enviarcorreo()

    def revertir_fe(self):
        self.ensure_one()
        if self._fe_invalidar_sync() == 'PROCESADO':
            self.enviarcorreoreversion()

    def _fe_generar_reportes(self):
        self.generar_reporte_pdf_simple()

    def _fe_correo_error(self):
        if self.estado_correo_dte == 'error':
            return self.error_del_correo_dte or _('Error al enviar el correo.')
        return None

    
    def preparar_datos_reversion(self):
        for r in self:
            if r.sello:
                if not r.reversion_motivo:
                    r.reversion_motivo = "Error en los datos generados"
                
                if not r.reversion_responsable:
                    r.reversion_responsable = r.company_id._fe_partner_emisor().name
                    
                if not r.reversion_responsable_tipo_id:
                    r.reversion_responsable_tipo_id = 1  
                    
                if not r.reversion_responsable_doc:
                    r.reversion_responsable_doc = r.company_id._fe_partner_emisor().nit
                    
                if not r.reversion_solicita:
                    r.reversion_solicita = r.partner_id.name
                
                if not r.reversion_solicita_tipo_id or not r.reversion_solicita_doc:
                    p = 0
                    doc = ''
                    
                    if r.partner_id.nit:
                        p = 1  
                        doc = r.partner_id.nit.replace('-', '')
                    elif r.partner_id.dui:
                        p = 2  
                        doc = r.partner_id.dui.replace('-', '')
                    
                    
                    if not r.reversion_solicita_tipo_id:
                        r.reversion_solicita_tipo_id = p
                    
                    if not r.reversion_solicita_doc:
                        r.reversion_solicita_doc = doc

##-----------------------------------------------------------------------------------------------------------------------------------------------------------
##   Reversion
##-----------------------------------------------------------------------------------------------------------------------------------------------------------
    def get_reversion(self):
        self.ensure_one()
        f=self
        dic={}
        dic['identificacion']=f.get_identificacion_reve()
        dic['emisor']=f.get_emisor_reve()
        dic['documento']=f.get_documento_reve()
        dic['motivo']=f.get_motivo_reve()
        return dic



    def get_emisor_reve(self):
        self.ensure_one()
        f=self
        emisor={}

        emisor['nit']=f.company_id._fe_partner_emisor().nit.replace('-','')
        emisor['nombre']=f.company_id._fe_partner_emisor().name
        if not f._fe_esquema_invalidacion()._desde('2.0'):
            # "Tipo de establecimiento (Emisor)" y su nombre se eliminan en la Normativa v2.0 (Anexo VI).
            emisor['tipoEstablecimiento']=f.company_id.fe_establecimiento_id.codigo
            emisor['nomEstablecimiento']=f.company_id.name
        emisor['telefono']=f.company_id._fe_partner_emisor().phone
        emisor['correo']=f.company_id._fe_partner_emisor().email
        emisor['codEstableMH']=f.caja_id.cod_estable_mh if f.caja_id.cod_estable_mh else None
        emisor['codEstable']=f.caja_id.cod_stable if f.caja_id.cod_stable else None
        emisor['codPuntoVentaMH']=f.caja_id.cod_punto_venta_mh if f.caja_id.cod_punto_venta_mh else None
        emisor['codPuntoVenta']=f.caja_id.cod_punto_venta if f.caja_id.cod_punto_venta else None
        return emisor

    def get_identificacion_reve(self):        
        self.ensure_one()
        f=self
        if not f.reversion_uuid:
            f.reversion_uuid=str(uuid.uuid4()).upper()
        esquema=f._fe_esquema_invalidacion()
        identificacion={}
        identificacion['version']=esquema.version
        identificacion['ambiente']=f.company_id.fe_ambiente_id.codigo
        identificacion['codigoGeneracion']=f.reversion_uuid
        fecha=datetime.now()+timedelta(hours=-6)
        if esquema._desde('2.0'):
            # "fecEmi"/"horEmi" (antes "fecAnula"/"horAnula") y se agrega "fusion" (Anexo VI).
            # MH exige que fecEmi del evento coincida con el fecEmi del DTE original (documento.fecEmi)
            identificacion['fecEmi']=f._fe_fecha_emision_original()
            identificacion['horEmi']=fecha.strftime('%H:%M:%S')
            identificacion['fusion']=None
        else:
            identificacion['fecAnula']=fecha.strftime('%Y-%m-%d')
            identificacion['horAnula']=fecha.strftime('%H:%M:%S')
        return identificacion

    def get_receptor_reve(self):
        self.ensure_one()
        f=self
        if f.partner_id.nit!="NA":
            receptor={}
            if f.partner_id.nrc and f.partner_id.nrc=='NA':
                receptor['tipoDocumento']='37'
                receptor['numDocumento']=f.partner_id.nit.replace('-','')
                receptor['nrc']=None
            else:
                es_sujeto_excluido = f.tipo_documento_id.fe_tipo_doc_id.codigo == '14'
                if f.partner_id.nit and not (es_sujeto_excluido and f.partner_id.dui):
                    receptor['tipoDocumento']='36'
                    receptor['numDocumento']=f.partner_id.nit.replace('-','')
                elif f.partner_id.dui:
                    receptor['tipoDocumento']='13'
                    receptor['numDocumento']=f.partner_id.dui.replace('-','')
                if f.partner_id.nrc:
                    receptor['nrc']=f.partner_id.nrc
            receptor['nombre']=f.partner_id.name
            receptor['codActividad']=f.partner_id.fe_actividad_id.codigo
            receptor['descActividad']=f.partner_id.fe_actividad_id.name
            receptor['direccion']=f.get_direccion(f.partner_id)
            receptor['telefono']=f.partner_id.phone
            receptor['correo']=f.partner_id.email
            return receptor
        else:
            return None

    def get_documento_reve(self):
        self.ensure_one()
        f=self
        dic={}
        dic['tipoDte']=f.tipo_documento_id.fe_tipo_doc_id.codigo
        dic['codigoGeneracion']=f.uuid
        dic['selloRecibido']=f.sello
        dic['numeroControl']=f.control
        dic['fecEmi']=f._fe_fecha_emision_original()
        if not f._fe_esquema_invalidacion()._desde('2.0'):
            # "montoIva" no es parte del evento en la Normativa v2.0.
            dic['montoIva']=round(f.iva,2)
        dic['codigoGeneracionR']=None
        if f.partner_id.nrc and f.partner_id.nrc=='NA' or f.tipo_documento_id.fe_tipo_doc_id.codigo == '11':
                if  f.tipo_documento_id.fe_tipo_doc_id.codigo == '11':
                    dic['tipoDocumento']='37'
                    dic['numDocumento']=f.partner_id.nrc.replace('-','')
                else:
                    # NRC 'NA': mismo criterio que get_receptor_reve (tipo 37 con el NIT); las claves
                    # no pueden faltar en el documento del evento.
                    dic['tipoDocumento']='37' if f.partner_id.nit else None
                    dic['numDocumento']=f.partner_id.nit.replace('-','') if f.partner_id.nit else None
        else:
            if f.partner_id.nit:
                dic['tipoDocumento']='36'
                dic['numDocumento']=f.partner_id.nit.replace('-','')
            elif f.partner_id.dui:
                dic['tipoDocumento']='13'
                dic['numDocumento']=f.partner_id.dui.replace('-','')
            else:
                dic['tipoDocumento']=None
                dic['numDocumento']=None
        dic['nombre']=f.partner_id.name
        dic['telefono']=f.partner_id.phone
        dic['correo']=f.partner_id.email
        
        return dic
    

    def get_motivo_reve(self):
        self.ensure_one()
        f=self
        dic={}
        if f.tipo_documento_id.fill_reversion:
            if not f.reversion_responsable:
                f.reversion_responsable=self.env.user.partner_id.name
            if not f.reversion_responsable_doc:
                if self.env.user.partner_id.dui:
                    f.reversion_responsable_tipo_id=self.env.ref('sv_fe.svfe_doc_identificacion_2').id
                    f.reversion_responsable_doc=self.env.user.partner_id.dui
                elif self.env.user.partner_id.nit:
                    f.reversion_responsable_tipo_id=self.env.ref('sv_fe.svfe_doc_identificacion_1').id
                    f.reversion_responsable_doc=self.env.user.partner_id.nit
            if not f.reversion_solicita:
                f.reversion_solicita=f.partner_id.name
            if not f.reversion_solicita_doc:
                if f.partner_id.dui:
                    f.reversion_solicita_tipo_id=self.env.ref('sv_fe.svfe_doc_identificacion_2').id
                    f.reversion_solicita_doc=f.partner_id.dui
                elif f.partner_id.nit:
                    f.reversion_solicita_tipo_id=self.env.ref('sv_fe.svfe_doc_identificacion_1').id
                    f.reversion_solicita_doc=f.partner_id.nit


        dic['tipoAnulacion']=2
        dic['motivoAnulacion']=f.reversion_motivo
        dic['nombreResponsable']=f.reversion_responsable 
        dic['tipDocResponsable']=f.reversion_responsable_tipo_id.codigo 
        dic['numDocResponsable']=f.reversion_responsable_doc.replace('-','') if f.reversion_responsable_doc != False else None 
        dic['nombreSolicita']=f.reversion_solicita
        dic['tipDocSolicita']=f.reversion_solicita_tipo_id.codigo
        dic['numDocSolicita']=f.reversion_solicita_doc.replace('-','') if f.reversion_solicita_doc != False else None
        return dic

    def get_resumen_reve(self):
        self.ensure_one()
        f=self
        resumen={}
        resumen['totalNoSuj']=round(f.nosujetas,2)
        resumen['totalExenta']=round(f.exentas,2)
        resumen['totalGravada']=round(f.gravadas,2)
        resumen['subTotalVentas']=round(f.nosujetas+f.exentas+f.gravadas,2)
        resumen['descuNoSuj']=round(f.nosujetas_des,2)
        resumen['descuExenta']=round(f.exentas_des,2)
        resumen['descuGravada']=round(f.gravadas_des,2)
        resumen['totalDescu']=round(f.nosujetas_des+f.exentas_des+f.gravadas_des,2)
        resumen['porcentajeDescuento']=round((resumen['totalDescu']/resumen['subTotalVentas'])*100,2)
        tributos=[]
        for l in f.invoice_line_ids:
            for t in l.tax_ids:
                if t.fe_tributo_id:
                    if  t.fe_tributo_id.codigo!='20':
                        if not t.fe_tributo_id.codigo in tributos:
                            tributos.append(t.fe_tributo_id.codigo)

        resumen['tributos']=tributos
        resumen['subTotal']=round(resumen['subTotalVentas']-resumen['totalDescu'],2)

        resumen['ivaRete1']=round(f.retencion*-1,2)
        resumen['reteRenta']=round(f.isr,2)
        resumen['montoTotalOperacion']=round(resumen['subTotal'],2)
        resumen['totalNoGravado']=0
        resumen['totalPagar']=round(resumen['montoTotalOperacion']-resumen['ivaRete1']-resumen['reteRenta'],2)
        resumen['totalLetras']=numero_to_letras(round(resumen['totalPagar'],2))
        resumen['totalIva']=round(f.iva,2)
        resumen['saldoFavor']=0
        if f.invoice_payment_term_id.fe_condicion_id:
            resumen['condicionOperacion']=int(f.invoice_payment_term_id.fe_condicion_id.codigo)
        else:
            resumen['condicionOperacion']=2
        resumen['pagos']=f.get_pagos()
        resumen['numPagoElectronico']=None
        return resumen        








##-----------------------------------------------------------------------------------------------------------------------------------------------------------
##   FACTURA
##-----------------------------------------------------------------------------------------------------------------------------------------------------------
    # def get_factura(self):
    #     self.ensure_one()
    #     f = self
    #     dic = {}  
    #     try:
    #         dic['identificacion'] = f.get_identificacion_fac()
    #     except Exception as e:
    #         dic['identificacion'] = {''}
       
    #     dic['documentoRelacionado'] = None
    #     dic['emisor'] = f.get_emisor()
    #     dic['receptor'] = f.get_receptor_fact()
    #     dic['otrosDocumentos'] = f.get_otros()
    #     dic['ventaTercero'] = f.get_terceros()
    #     dic['cuerpoDocumento'] = f.get_cuerpo_fac()
    #     dic['resumen'] = f.get_resumen_fac()
    #     dic['extension'] = f.get_extension()
    #     dic['apendice'] = None
    #     return dic
    # def get_factura(self):
    #     self.ensure_one()
    #     f = self
    #     dic = {}
    #     errores = []
    #     errores_traceback = []

    #     def registrar_error(nombre, funcion, valor_por_defecto):
    #         try:
    #             return funcion()
    #         except Exception as e:
    #             errores.append(f"{nombre}: {str(e)}")
    #             errores_traceback.append(f"{nombre}:\n{traceback.format_exc()}")
    #             return valor_por_defecto

    #     dic['identificacion'] = registrar_error("Identificación", f.get_identificacion_fac, {})
    #     dic['documentoRelacionado'] = None
    #     dic['emisor'] = registrar_error("Emisor", f.get_emisor, {})
    #     dic['receptor'] = registrar_error("Receptor", f.get_receptor_fact, {})
    #     dic['otrosDocumentos'] = registrar_error("Otros Documentos", f.get_otros, [])
    #     dic['ventaTercero'] = registrar_error("Venta a Terceros", f.get_terceros, {})
    #     dic['cuerpoDocumento'] = registrar_error("Cuerpo del Documento", f.get_cuerpo_fac, [])
    #     dic['resumen'] = registrar_error("Resumen", f.get_resumen_fac, {})
    #     dic['extension'] = registrar_error("Extensión", f.get_extension, {})
    #     dic['apendice'] = None

    #     if errores:
    #         mensaje = "⚠️ Errores al generar el DTE:\n"
    #         for error in errores:
    #             mensaje += f"- {error}\n"
    #         mensaje += "\n📋 Tracebacks:\n"
    #         for t in errores_traceback:
    #             mensaje += f"{t}\n"
    #         self.dte_gene_error = mensaje
    #     else:
    #         self.dte_gene_error = False
    #     return dic
    def get_factura(self):
        self.ensure_one()
        f=self
        dic={}
        dic['identificacion']=f.get_identificacion_fac()
        dic['documentoRelacionado']=None
        dic['emisor']=f.get_emisor()
        dic['receptor']=f.get_receptor_fact()
        dic['otrosDocumentos']=f.get_otros()
        dic['ventaTercero']=f.get_terceros()
        dic['cuerpoDocumento']=f.get_cuerpo_fac()
        dic['resumen']=f.get_resumen_fac()
        if not f._fe_esquema()._desde('2.0'):
            # La sección "Extensión" se elimina de la Factura en la Normativa v2.0 (Anexo VI).
            dic['extension']=f.get_extension()
        dic['apendice']=None
        return dic

    def ensure_identificacion_data(self):
        self.ensure_one()
        updated = {}
        if  self.state == "posted":
            if not self.uuid:
                updated['uuid'] = str(uuid.uuid4()).upper()
            
            if not self.control:
                secuencia = self.tipo_documento_id.sequencia_id or self.tipo_documento_id.fe_tipo_doc_id.sequencia_id
                if not secuencia:
                    if self.move_type in ('in_invoice', 'in_refund') and self.fe_codigo in ('01', '03', '05', '06'):
                        raise UserError(_("'%(doc)s' es un documento del proveedor: lo transmitió él, la empresa no "
                                          "lo transmite.", doc=self.tipo_documento_id.name or self.fe_codigo))
                    raise UserError(_("El tipo de documento '%(doc)s' no tiene numeración de DTE (número de control). "
                                      "Configúrela en el tipo de documento.", doc=self.tipo_documento_id.name or '-'))
                updated['control'] = secuencia.next_by_id()
            
        if updated:
            self.write(updated)
            # fija el número de control aunque falle la transmisión; dentro de un trabajo de la
            # cola no se puede hacer commit (queue_job lo prohíbe) y lo hace el propio trabajo
            if not self.env.context.get('job_uuid'):
                self.env.cr.commit()
                # el commit soltó el bloqueo de _fe_bloquear_envio
                if not self._fe_bloquear_envio():
                    raise UserError(_('El DTE %s se está transmitiendo en otra petición.', self.display_name))

    def get_identificacion_fac(self):        
        self.ensure_one()
        f=self
        f.ensure_identificacion_data()
        identificacion={}
        identificacion['version']=f._fe_esquema().version
        identificacion['ambiente']=f.company_id.fe_ambiente_id.codigo
        identificacion['tipoDte']=f.tipo_documento_id.fe_tipo_doc_id.codigo
        identificacion['numeroControl']=f.control
        identificacion['codigoGeneracion']=f.uuid
        identificacion['tipoModelo']=1
        identificacion['tipoOperacion']=1
        identificacion['tipoContingencia']=None if not f.contingencia else int(f.contingencia.fe_contingencia_id.codigo)
        identificacion['motivoContin']=None if not f.contingencia else int(f.contingencia.motivo)
        if not f.proforma:
            identificacion['fecEmi']=(f.date_confirm+timedelta(hours=-6)).strftime('%Y-%m-%d')
            identificacion['horEmi']=(f.date_confirm+timedelta(hours=-6)).strftime('%H:%M:%S')
        else:
            identificacion['fecEmi']=(datetime.now()+timedelta(hours=-6)).strftime('%Y-%m-%d')
            identificacion['horEmi']=(datetime.now()+timedelta(hours=-6)).strftime('%H:%M:%S')
        identificacion['tipoMoneda']='USD'        
        return identificacion

    def get_receptor_fact(self):
        self.ensure_one()
        f=self
        if f.partner_id.nit!="NA":
            receptor={}
            if f.partner_id.nrc and f.partner_id.nrc=='NA':
                receptor['tipoDocumento']='37'
                receptor['numDocumento']=f.partner_id.nit.replace('-','')
                receptor['nrc']=None
            else:
                if f.partner_id.nit:
                    receptor['tipoDocumento']='36'
                    receptor['numDocumento']=f.partner_id.nit.replace('-','')
                    receptor['nrc']=None
                elif f.partner_id.dui:
                    receptor['tipoDocumento']='13'
                    receptor['numDocumento']=f.partner_id.dui
                    receptor['nrc']=None
                    if f.partner_id.nrc:
                        receptor['nrc']=f.partner_id.nrc
                else:
                    receptor['tipoDocumento']=None
                    receptor['numDocumento']=None
                    receptor['nrc']=None
            
                
            receptor['nombre']=f.partner_id.name
            if f.partner_id.fe_actividad_id:
                receptor['codActividad']=f.partner_id.fe_actividad_id.codigo
                receptor['descActividad']=f.partner_id.fe_actividad_id.name
            else:
                receptor['codActividad']=None
                receptor['descActividad']=None
            receptor['direccion']=f.get_direccion_fact(f.partner_id)
            if f.partner_id.phone:
                receptor['telefono']=f.partner_id.phone
            else:
                receptor['telefono']=None
            if f.partner_id.email:
                receptor['correo']=f.partner_id.email
            else:
                receptor['correo']=None
            return receptor
        else:
            return None
    
    def get_direccion_fact(self,partner):
        self.ensure_one()
        f=self
        direccion={}
        if partner.state_id:
            direccion['departamento']=partner.fe_municipio_id.departamento_id.code
        else:
           return None
        if partner.fe_municipio_id:
            direccion['municipio']=partner.fe_municipio_id.codigo
        else:
            return None
        if f._fe_esquema()._desde('2.0'):
            direccion['distrito']=partner.fe_distrito_id.codigo
        if partner.street:
            direccion['complemento']=partner.street
        else:
            return None
        return direccion
    
   

    def get_cuerpo_fac(self):
        self.ensure_one()
        f=self
        f.gravadas=0
        f.exentas=0
        f.nosujetas=0
        f.gravadas_des=f.extra_discount
        f.exentas_des=0
        f.nosujetas_des=0
        f.gravadas_linea_des=0
        f.exentas_linea_des=0
        f.nosujetas_linea_des=0
        f.retencion=0
        f.percepcion=0
        f.isr=0
        f.iva=0
        f.iva_des=0
        f.nogravada=0

        lista=[]
        iva = False
        retencion = False
        persepcion = False

        i=1
        incluido=False
        descuento_global=0.0
        
        id_propina = self._fe_id_propina()
        for l in f.invoice_line_ids:
            if l.price_total>0:
                dic={}
                dic['numItem']=i
                if l.product_id and l.product_id.fe_tipo_item_id:
                    dic['tipoItem']=int(l.product_id.fe_tipo_item_id.codigo)
                else:
                    dic['tipoItem']=1
                dic['numeroDocumento']=None
                dic['cantidad']=l.quantity
                dic['codigo']=l.product_id.default_code
                dic['codTributo']=None
                if l.product_uom_id.fe_unidad_id:
                    dic['uniMedida']=int(l.product_uom_id.fe_unidad_id.codigo)
                else:
                    dic['uniMedida']=59
                #dic['descripcion'] = re.sub(r'[\n\r\t]+', ' ', l.name).strip()
                dic['descripcion'] = re.sub(r'\s+', ' ', re.sub(r'[áéíóúÁÉÍÓÚ"\'`´]', '', l.name)).strip()

                #dic['precioUni']=round(l.price_unit,6)
                if l.product_id.id == id_propina:
                
                    dic['precioUni']=0
                    
                else:
                    dic['precioUni']=round(l.price_unit,6)
                
                descuento=l.discount/100
                valor_con_descuento=1-descuento
                
                dic['montoDescu']=0
                iva=False
                ivap=0
                ivaitem=0
                price_unit_notax=0
                exento=True
                nosujeto=False
                retencion=False
                persepcion=False
                isr=False
                nogravada=False

                tributos=[]
                price_unit=l.price_unit
                for t in l.tax_ids:
                    iva=True if t.tax_group_id.code=='iva' else False
                    ivap=t.amount/100 if t.tax_group_id.code=='iva' else ivap
                    if iva==True:
                        incluido=t.price_include
                        price_unit=price_unit/(1+ivap)
                    if incluido:
                        price_unit=l.price_unit
                        price_unit_notax=l.price_unit/(1+ivap)
                        ivaitem=(l.price_unit*valor_con_descuento)-((l.price_unit*valor_con_descuento)/(1+ivap))
                        #raise UserError(str(ivaitem)+" price_unit:"+str(l.price_unit)+" valor descuento:"+str(valor_con_descuento)+"  ivap:"+str(ivap))
                    else:
                        price_unit=l.price_unit*(1+ivap)
                        price_unit_notax=l.price_unit
                        ivaitem=(l.price_unit*valor_con_descuento)*ivap
                    ivaitem=round(ivaitem,4)
                    exento=True if t.tax_group_id.code=='exento' else False
                    nosujeto=True if t.tax_group_id.code=='nosujeto' else False
                    retencion=True if t.tax_group_id.code=='retencion' else False
                    persepcion=True if t.tax_group_id.code=='persepcion' else False
                    nogravada=True if t.tax_group_id.code=='nogravada' else False

                    isr=True if t.tax_group_id.code=='isr' else False

                    f.retencion+=((price_unit_notax*l.quantity*valor_con_descuento)*(t.amount/100)) if t.tax_group_id.code=='retencion' else 0
                    f.percepcion+=((price_unit_notax*l.quantity*valor_con_descuento)*(t.amount/100)) if t.tax_group_id.code=='persepcion' else 0
                    f.isr+=((price_unit_notax*l.quantity*valor_con_descuento)*(t.amount/100)) if t.tax_group_id.code=='isr' else 0
                    if t.fe_tributo_id:
                        if  t.fe_tributo_id.codigo!='20':
                            tributos.append(t.fe_tributo_id.codigo)
                if l.product_id.id == id_propina:
                    dic['precioUni']=0
                    
                else:
                    dic['precioUni']=round(price_unit,4)
                #dic['precioUni']=round(price_unit,4)
                # noGravado es obligatorio por ítem en el schema; default 0 (la rama nogravada lo sobrescribe)
                dic['noGravado']=0
                if iva or retencion or persepcion:
                    dic['ventaNoSuj']=0
                    dic['ventaExenta']=0
                    dic['ventaGravada']=round((price_unit*l.quantity*valor_con_descuento),4)
                    dic['montoDescu']= round(price_unit*l.quantity*descuento,4)
                    f.gravadas_linea_des+=dic['montoDescu']

                elif exento:
                    dic['ventaNoSuj']=0
                    dic['ventaExenta']=round((price_unit*l.quantity*valor_con_descuento),4)
                    dic['ventaGravada']=0
                    dic['montoDescu']=  round(price_unit*l.quantity*descuento,4)
                    f.exentas_linea_des+=dic['montoDescu']
                elif nosujeto:
                    dic['ventaNoSuj']=round((price_unit*l.quantity*valor_con_descuento),4)
                    dic['ventaExenta']=0
                    dic['ventaGravada']=0
                    dic['montoDescu']=  round(price_unit*l.quantity*descuento,4)
                    f.nosujetas_linea_des+=dic['montoDescu']
                elif nogravada:
                    dic['ventaNoSuj']=0
                    dic['ventaExenta']=0
                    dic['ventaGravada']=0
                    dic['montoDescu']= 0
                    dic['noGravado']=round((price_unit*l.quantity*valor_con_descuento),4)               
                    f.nogravada+=dic['noGravado']
                else:
                    dic['ventaNoSuj']=0
                    dic['ventaExenta']=0
                    dic['ventaGravada']=0
                f.gravadas+=dic['ventaGravada']
                f.exentas+=dic['ventaExenta']
                f.nosujetas+=dic['ventaNoSuj']
                if len(tributos)>0:
                    dic['tributos']=tributos
                else:
                    dic['tributos']=None
               
                dic['psv']=0
                # if f.nogravada==0:
                #     dic['noGravado']=0
                dic['ivaItem']=round(ivaitem*l.quantity,4)
                f.iva+=dic['ivaItem']
                #f.iva+=round(ivaitem*l.quantity,2)
                lista.append(dic)
                i+=1
            else:
                descuento_global+=(l.price_total*-1)
                iva=False
                exento=True
                nosujeto=False
                incluido=False
                retencion=False
                persepcion=False
                for t in l.tax_ids:
                    iva=True if t.tax_group_id.code=='iva' else False
                    exento=True if t.tax_group_id.code=='exento' else False
                    nosujeto=True if t.tax_group_id.code=='nosujeto' else False
                    retencion=retencion or t.tax_group_id.code=='retencion'
                    persepcion=persepcion or t.tax_group_id.code=='persepcion'
                    if iva:
                        incluido=t.price_include
                if iva or retencion or persepcion:
                    f.gravadas_des+=(l.price_total*-1)
                elif exento:
                    f.exentas_des+=(l.price_total*-1)
                elif nosujeto:
                    f.nosujetas_des+=(l.price_total*-1)
                iva=False
                ivap=0
                exento=True
                nosujeto=False
                retencion=False
                persepcion=False
                isr=False
                tributos=[]
                for t in l.tax_ids:
                    iva=True if t.tax_group_id.code=='iva' else False
                    ivap=t.amount/100 if t.tax_group_id.code=='iva' else ivap
                price_unit=l.price_unit
                if incluido:
                    price_unit=price_unit/(1+ivap)
                f.iva+=(round((price_unit*l.quantity)*(ivap),4))
                f.iva_des+=(round((price_unit*l.quantity*-1)*(ivap),4))            
        return lista

    def get_resumen_fac(self):
        self.ensure_one()
        f=self
        resumen={}
        resumen['totalNoSuj']=round(f.nosujetas,2)
        resumen['totalExenta']=round(f.exentas,2)
        resumen['totalGravada']=round(f.gravadas,2)
        resumen['subTotalVentas']=round(f.nosujetas+f.exentas+f.gravadas,2)
        resumen['descuNoSuj']=round(f.nosujetas_des,2)
        resumen['descuExenta']=round(f.exentas_des,2)
        resumen['descuGravada']=round(f.gravadas_des,2)
        resumen['totalDescu']=round(f.nosujetas_des+f.exentas_des+f.gravadas_des+f.exentas_linea_des+f.nosujetas_linea_des+f.gravadas_linea_des,2)
        resumen['porcentajeDescuento']=round((resumen['totalDescu']/resumen['subTotalVentas'])*100,2)
        tributos=[]
        for l in f.invoice_line_ids:
            for t in l.tax_ids:
                if t.fe_tributo_id:
                    if  t.fe_tributo_id.codigo!='20':
                        if not t.id in tributos:
                            tributos.append(t.id)
        if len(tributos)>0:
            tributosmh=[]
            for t in tributos:
                tmh={}
                tax=self.env['account.tax'].browse(t)
                tmh['codigo']=tax.fe_tributo_id.codigo
                tmh['descripcion']=tax.fe_tributo_id.name
                valor=0
                for l in f.line_ids:
                   if l.tax_line_id and l.tax_line_id.id==t:
                      valor=l.credit-l.debit if l.credit>l.debit else l.debit-l.credit
                tmh['valor']=round(valor,2)
                tributosmh.append(tmh)
            resumen['tributos']=tributosmh
        else:
            resumen['tributos']=None
        resumen['subTotal']=round(resumen['subTotalVentas']-resumen['descuNoSuj']-resumen['descuExenta']-resumen['descuGravada'],2)
        #resumen['subTotal']=round(resumen['subTotalVentas'],2)
        es_2_0=f._fe_esquema()._desde('2.0')
        ivaRete=round(f.retencion*-1,2)
        reteRenta=round(f.isr,2)
        if es_2_0:
            # "ivaRete" (antes "ivaRete1") se mantiene; "reteRenta" se elimina de FE en la Normativa v2.0 (Anexo VI).
            resumen['ivaRete']=ivaRete
        else:
            resumen['ivaRete1']=ivaRete
            resumen['reteRenta']=reteRenta
        resumen['montoTotalOperacion']=round(resumen['subTotal'],2)
        resumen['totalNoGravado']=f.nogravada
        resumen['totalPagar']=round((resumen['montoTotalOperacion']-ivaRete-reteRenta)+resumen['totalNoGravado'],2)
        resumen['totalLetras']=numero_to_letras(round(resumen['totalPagar'],2))
        resumen['totalIva']=round(f.iva,2)
        resumen['saldoFavor']=0
        if f.invoice_payment_term_id.fe_condicion_id:
            resumen['condicionOperacion']=int(f.invoice_payment_term_id.fe_condicion_id.codigo)
        else:
            resumen['condicionOperacion']=2
        resumen['pagos']=f.get_pagos(resumen['totalPagar'])
        resumen['numPagoElectronico']=None
        if es_2_0:
            resumen['observaciones']=None
        return resumen        

##-----------------------------------------------------------------------------------------------------------------------------------------------------------
##   CCF
##-----------------------------------------------------------------------------------------------------------------------------------------------------------
    # def get_ccf(self):
    #     self.ensure_one()
    #     f=self
    #     dic={}
    #     # if not self.partner_id.nit:
    #     #     raise UserError("El cliente necesita tener Nit para tramitarse la factura")
    #     # if not self.partner_id.nrc:
    #     #     raise UserError("El cliente necesita tener nrc para tramitarse la factura")  
    #     try:
    #         dic['identificacion']=f.get_identificacion_ccf()
    #     except Exception as e:
    #         print('Error en identificacion',e)
    #         dic['identificacion']={''}
    
    #     dic['documentoRelacionado']=None
    #     dic['emisor']=f.get_emisor()
    #     dic['receptor']=f.get_receptor_ccf()
    #     dic['otrosDocumentos']=f.get_otros()
    #     dic['ventaTercero']=f.get_terceros()
    #     dic['cuerpoDocumento']=f.get_cuerpo_ccf()
    #     dic['resumen']=f.get_resumen_ccf()
    #     dic['extension']=f.get_extension()
    #     dic['apendice']=None
    #     return dic
    dte_gene_error=fields.Char(string="erro al generar fe")
    def get_ccf(self):
        self.ensure_one()
        f=self
        dic={}
        dic['identificacion']=f.get_identificacion_ccf()
        dic['documentoRelacionado']=None
        dic['emisor']=f.get_emisor()
        dic['receptor']=f.get_receptor_ccf()
        dic['otrosDocumentos']=f.get_otros()
        dic['ventaTercero']=f.get_terceros()
        dic['cuerpoDocumento']=f.get_cuerpo_ccf()
        dic['resumen']=f.get_resumen_ccf()
        f._validar_retencion_percepcion_ccf(dic['resumen'])
        if not f._fe_esquema()._desde('2.0'):
            # La sección "Extensión" se elimina de el CCF en la Normativa v2.0 (Anexo VI).
            dic['extension']=f.get_extension()
        dic['apendice']=None
        return dic


    
   
   
  

    def _validar_retencion_percepcion_ccf(self, resumen):
        """Verifica que el IVA retenido / percibido de la factura viaje en el resumen del CCF.

        Compara los apuntes de impuesto (grupo 'retencion' / 'persepcion') contra
        ivaRete / ivaPerci (v2.0) o ivaRete1 / ivaPerci1 (v1) del resumen."""
        self.ensure_one()
        f = self
        v2 = f._fe_esquema()._desde('2.0')
        campos = {
            'retencion': ('ivaRete' if v2 else 'ivaRete1', 'IVA retenido'),
            'persepcion': ('ivaPerci' if v2 else 'ivaPerci1', 'IVA percibido'),
        }
        for grupo, (campo, nombre) in campos.items():
            esperado = round(sum(
                abs(l.balance) for l in f.line_ids
                if l.tax_line_id and _grupo_impuesto(l.tax_line_id) == grupo), 2)
            if campo not in resumen:
                raise UserError(_("El DTE no incluye '%s' (%s) en el resumen.") % (campo, nombre))
            enviado = round(abs(resumen[campo] or 0.0), 2)
            if abs(enviado - esperado) > 0.01:
                raise UserError(_(
                    "%(nombre)s no cuadra: la factura tiene %(esp).2f en impuestos y el DTE "
                    "envía %(env).2f en '%(campo)s'. Revise la configuración del impuesto."
                ) % {'nombre': nombre, 'esp': esperado, 'env': enviado, 'campo': campo})

    def get_identificacion_ccf(self):        
        self.ensure_one()
        f=self
        f.ensure_identificacion_data()
        identificacion={}
        identificacion['version']=f._fe_esquema().version
        identificacion['ambiente']=f.company_id.fe_ambiente_id.codigo
        identificacion['tipoDte']=f.tipo_documento_id.fe_tipo_doc_id.codigo
        identificacion['numeroControl']=f.control
        identificacion['codigoGeneracion']=f.uuid
        identificacion['tipoModelo']=1
        identificacion['tipoOperacion']=1
        identificacion['tipoContingencia'] = None if not f.contingencia else f.contingencia.fe_contingencia_id.codigo
        identificacion['motivoContin']=None if not f.contingencia else f.contingencia.motivo
        if not f.proforma:
            identificacion['fecEmi']=(f.date_confirm+timedelta(hours=-6)).strftime('%Y-%m-%d')
            identificacion['horEmi']=(f.date_confirm+timedelta(hours=-6)).strftime('%H:%M:%S')
        else:
            identificacion['fecEmi']=(datetime.now()+timedelta(hours=-6)).strftime('%Y-%m-%d')
            identificacion['horEmi']=(datetime.now()+timedelta(hours=-6)).strftime('%H:%M:%S')
        identificacion['tipoMoneda']='USD'        
        return identificacion

    def get_receptor_ccf(self):
        self.ensure_one()
        f=self
        if f.partner_id.nit!="NA":
            receptor={}
            # El CCF conserva "nit" en la v2.0 (solo NC/ND pasan a tipoDocumento/numDocumento).
            receptor['nit'] = f.partner_id.nit.replace('-', '') if f.partner_id.nit else ''
            receptor['nrc']=f.partner_id.nrc.replace('-','')if f.partner_id.nrc else ''

            receptor['nombre']=f.partner_id.name
            receptor['codActividad']=f.partner_id.fe_actividad_id.codigo
            receptor['descActividad']=f.partner_id.fe_actividad_id.name
            receptor['nombreComercial']=f.partner_id.name
            receptor['direccion']=f.get_direccion(f.partner_id)
            receptor['telefono']=f.partner_id.phone
            receptor['correo']=f.partner_id.email
            return receptor
        else:
            return None

    def get_cuerpo_ccf(self):
        self.ensure_one()
        f=self
        f.gravadas=0
        f.exentas=0
        f.nosujetas=0
        f.gravadas_des=f.extra_discount
        f.exentas_des=0
        f.nosujetas_des=0
        f.gravadas_linea_des=0
        f.exentas_linea_des=0
        f.nosujetas_linea_des=0
        f.nogravada=0

        f.retencion=0
        f.percepcion=0
        f.isr=0
        f.iva=0
        f.iva_des=0
        lista=[]
        i=1
        descuento_global=0
        incluido = False

        for l in f.invoice_line_ids:
            if l.price_total>0:
                dic={}
                dic['numItem']=i
                if l.product_id and l.product_id.fe_tipo_item_id:
                    dic['tipoItem']=int(l.product_id.fe_tipo_item_id.codigo)
                else:
                    dic['tipoItem']=1
                dic['numeroDocumento']=None
                dic['cantidad']=l.quantity
                dic['codigo']=l.product_id.default_code
                dic['codTributo']=None
                if l.product_uom_id.fe_unidad_id:
                    dic['uniMedida']=int(l.product_uom_id.fe_unidad_id.codigo)
                else:
                    dic['uniMedida']=59
                dic['descripcion'] = re.sub(r'\s+', ' ', re.sub(r'[áéíóúÁÉÍÓÚ"\'`´]', '', l.name)).strip()
                

                descuento=l.discount/100
                valor_con_descuento=1-descuento
                
                dic['montoDescu']=0
                iva=False
                ivap=0
                exento=True
                nosujeto=False
                retencion=False
                persepcion=False
                isr=False
                nogravada=False
                id_propina = self._fe_id_propina()
                tributos=[]
                price_unit = l.price_unit
                price_unit_notax = l.price_unit
                incluido = False
                exento_tax=False
                for t in l.tax_ids:
                    iva=iva or _grupo_impuesto(t)=='iva'
                    ivap=t.amount/100 if _grupo_impuesto(t)=='iva' else ivap
                    if _grupo_impuesto(t)=='iva':
                        incluido=t.price_include
                        price_unit=l.price_unit/(1+ivap)
                    else:
                        price_unit=l.price_unit

                    if incluido:
                        price_unit=l.price_unit
                        price_unit_notax=l.price_unit/(1+ivap)
                        ivaitem=(l.price_unit*valor_con_descuento)-(l.price_unit/(1+ivap))
                    else:
                        price_unit=l.price_unit*(1+ivap)
                        price_unit_notax=l.price_unit
                        ivaitem=(l.price_unit*valor_con_descuento)*ivap
                    exento=exento_tax=(exento_tax or _grupo_impuesto(t)=='exento')
                    nosujeto=nosujeto or _grupo_impuesto(t)=='nosujeto'
                    retencion=retencion or _grupo_impuesto(t)=='retencion'
                    persepcion=persepcion or _grupo_impuesto(t)=='persepcion'
                    nogravada=nogravada or _grupo_impuesto(t)=='nogravada'

                    isr=isr or _grupo_impuesto(t)=='isr'

                    f.retencion+=((price_unit_notax*l.quantity*valor_con_descuento)*(t.amount/100)) if _grupo_impuesto(t)=='retencion' else 0
                    f.percepcion+=((price_unit_notax*l.quantity*valor_con_descuento)*(t.amount/100)) if _grupo_impuesto(t)=='persepcion' else 0
                    f.isr+=((price_unit_notax*l.quantity*valor_con_descuento)*(t.amount/100)) if _grupo_impuesto(t)=='isr' else 0
                    if t.fe_tributo_id:
                        tributos.append(t.fe_tributo_id.codigo)
                exento = exento_tax or not l.tax_ids
                #dic['precioUni']=round(price_unit_notax,4)
                if l.product_id.id == id_propina:
                    dic['precioUni']=0
                else:
                    dic['precioUni']=round(price_unit_notax,4)
                if iva or retencion or persepcion:
                    dic['ventaNoSuj']=0
                    dic['ventaExenta']=0
                    dic['ventaGravada']=round((price_unit_notax*l.quantity*valor_con_descuento),4)
                    dic['montoDescu']= round(price_unit_notax*l.quantity*descuento,4)
                    f.gravadas_linea_des+=dic['montoDescu']
                elif exento:
                    dic['precioUni']=round(price_unit_notax/1.13,4)
                    dic['ventaNoSuj']=0
                    dic['ventaExenta']=round((price_unit_notax*l.quantity*valor_con_descuento)/1.13,4)
                    dic['ventaGravada']=0
                    dic['montoDescu']= round(price_unit_notax*l.quantity*descuento,4)
                    f.exentas_linea_des+=dic['montoDescu']
                elif nosujeto:
                    dic['ventaNoSuj']=round((price_unit_notax*l.quantity*valor_con_descuento),4)
                    dic['ventaExenta']=0
                    dic['ventaGravada']=0
                    dic['montoDescu']= round(price_unit_notax*l.quantity*descuento,4)
                    f.nosujetas_linea_des+=dic['montoDescu']
                elif nogravada:
                    dic['ventaNoSuj']=0
                    dic['ventaExenta']=0
                    dic['ventaGravada']=0
                    dic['montoDescu']= 0
                    dic['noGravado']=round((price_unit*l.quantity*valor_con_descuento),4)               
                    f.nogravada+=dic['noGravado']
                else:
                    dic['ventaNoSuj']=0
                    dic['ventaExenta']=0
                    dic['ventaGravada']=0
                f.gravadas+=dic['ventaGravada']
                f.exentas+=dic['ventaExenta']
                f.nosujetas+=dic['ventaNoSuj']
                if len(tributos)>0:
                    dic['tributos']=tributos
                else:
                    dic['tributos']=None
                dic['psv']=0
                if f.nogravada==0:
                    dic['noGravado']=0
                dic['noGravado']=0
                f.iva+=(round((price_unit_notax*l.quantity*valor_con_descuento)*(ivap),4))
                lista.append(dic)
                i+=1
            else:
                descuento_global+=(l.price_total*-1)
                iva=False
                exento=True
                nosujeto=False
                retencion=False
                persepcion=False
                for t in l.tax_ids:
                    iva=True if _grupo_impuesto(t)=='iva' else False
                    exento=True if _grupo_impuesto(t)=='exento' else False
                    nosujeto=True if _grupo_impuesto(t)=='nosujeto' else False
                    retencion=retencion or _grupo_impuesto(t)=='retencion'
                    persepcion=persepcion or _grupo_impuesto(t)=='persepcion'
                if iva or retencion or persepcion:
                    f.gravadas_des+=(l.price_subtotal*-1)
                elif exento:
                    f.exentas_des+=(l.price_subtotal*-1)
                elif nosujeto:
                    f.nosujetas_des+=(l.price_subtotal*-1)
                iva=False
                ivap=0
                exento=True
                nosujeto=False
                retencion=False
                persepcion=False
                isr=False
                tributos=[]
                price_unit=l.price_unit
                price_unit_notax=l.price_unit
                for t in l.tax_ids:
                    iva=True if _grupo_impuesto(t)=='iva' else False
                    ivap=t.amount/100 if _grupo_impuesto(t)=='iva' else ivap
                    if iva==True:
                        incluido=t.price_include
                        price_unit=price_unit/(1+ivap)
                    if incluido:
                        price_unit=l.price_unit
                        price_unit_notax=l.price_unit/(1+ivap)
                    else:
                        price_unit=l.price_unit*(1+ivap)
                        price_unit_notax=l.price_unit
                f.iva+=(round((price_unit_notax*l.quantity)*(ivap),4))
                f.iva_des+=(round((price_unit_notax*l.quantity*-1)*(ivap),4))
            
        return lista

    def get_resumen_ccf(self):
        self.ensure_one()
        f=self
        resumen={}
        resumen['totalNoSuj']=round(f.nosujetas,2)
        resumen['totalExenta']=round(f.exentas,2)
        resumen['totalGravada']=round(f.gravadas,2)
        resumen['subTotalVentas']=round(f.nosujetas+f.exentas+f.gravadas,2)
        total=resumen['subTotalVentas']+f.iva
        resumen['descuNoSuj']=round(f.nosujetas_des,2)
        resumen['descuExenta']=round(f.exentas_des,2)
        resumen['descuGravada']=round(f.gravadas_des,2)
        resumen['totalDescu']=round(f.nosujetas_des+f.exentas_des+f.gravadas_des+f.exentas_linea_des+f.nosujetas_linea_des+f.gravadas_linea_des,2)
        resumen['porcentajeDescuento']=round((resumen['totalDescu']/resumen['subTotalVentas'])*100,2) if resumen['subTotalVentas'] else 0
        tributos=[]
        for l in f.invoice_line_ids:
            if l.price_total>0:
                for t in l.tax_ids:
                    if t.fe_tributo_id:
                        if  t.fe_tributo_id.codigo!='0':
                            if not t.id in tributos:                            
                                tributos.append(t.id)
        if len(tributos)>0:
            tributosmh=[]
            for t in tributos:
                tmh={}
                tax=self.env['account.tax'].browse(t)
                tmh['codigo']=tax.fe_tributo_id.codigo
                tmh['descripcion']=tax.fe_tributo_id.name
                valor=0
                for l in f.line_ids:
                   if l.tax_line_id and l.tax_line_id.id==t:
                      valor=l.credit-l.debit if l.credit>l.debit else l.debit-l.credit
                tmh['valor']=round(valor,2)
                tributosmh.append(tmh)
            resumen['tributos']=tributosmh
        else:
            resumen['tributos']=None
        resumen['subTotal']=round(resumen['subTotalVentas']-resumen['descuNoSuj']-resumen['descuExenta']-resumen['descuGravada'],2)
        es_2_0=f._fe_esquema()._desde('2.0')
        ivaPerci=round(f.percepcion,2)
        ivaRete=round(f.retencion*-1,2)
        reteRenta=round(f.isr,2)
        if es_2_0:
            # "ivaPerci"/"ivaRete" (antes "...1") se mantienen; "reteRenta" se elimina de CCF en la Normativa v2.0.
            resumen['ivaPerci']=ivaPerci
            resumen['ivaRete']=ivaRete
        else:
            resumen['ivaPerci1']=ivaPerci
            resumen['ivaRete1']=ivaRete
            resumen['reteRenta']=reteRenta
        resumen['montoTotalOperacion']=round(resumen['subTotal']+f.iva,2)
        resumen['totalNoGravado']=f.nogravada
        resumen['totalPagar']=round(resumen['montoTotalOperacion']+ivaPerci-ivaRete-reteRenta,2)
        resumen['totalLetras']=numero_to_letras(round(resumen['totalPagar'],2))
        resumen['saldoFavor']=0
        if f.invoice_payment_term_id.fe_condicion_id:
            resumen['condicionOperacion']=int(f.invoice_payment_term_id.fe_condicion_id.codigo)
        else:
            resumen['condicionOperacion']=2
        resumen['pagos']=f.get_pagos(resumen['totalPagar'])
        resumen['numPagoElectronico']=None
        if es_2_0:
            resumen['observaciones']=None
        return resumen



##-----------------------------------------------------------------------------------------------------------------------------------------------------------
##   COMPROBANDE DE RETENCION
##-----------------------------------------------------------------------------------------------------------------------------------------------------------
    
    def get_cr(self):
        self.ensure_one()
        f=self
        if f._fe_esquema()._desde('2.0'):
            # Normativa v2.0: estructura nueva en dte_retencion.py. Lo de abajo queda para la v1.
            return f._get_cr_v2()
        dic={}
        dic['identificacion']=f.get_identificacion_cr()
        dic['emisor']=f.get_emisor_cr()
        dic['receptor']=f.get_receptor_cr()

        dic['cuerpoDocumento']=f.get_cuerpo_cr()
        dic['resumen']=f.get_resumen_cr()
        dic['extension']=f.get_extension()
        dic['apendice']=None
        return dic

    def get_emisor_cr(self):
        self.ensure_one()
        f=self
        emisor={}
        emisor['nit']=f.company_id._fe_partner_emisor().nit.replace('-','')
        emisor['nrc']=f.company_id._fe_partner_emisor().nrc.replace('-','')
        emisor['nombre']=f.company_id._fe_partner_emisor().name
        emisor['codActividad']=f.company_id._fe_partner_emisor().fe_actividad_id.codigo
        emisor['descActividad']=f.company_id._fe_partner_emisor().fe_actividad_id.name
        emisor['nombreComercial']=None
        emisor['tipoEstablecimiento']=f.company_id.fe_establecimiento_id.codigo
        emisor['direccion']=f.get_direccion(f.company_id._fe_partner_emisor())
        emisor['telefono']=f.company_id._fe_partner_emisor().phone
        emisor['correo']=f.company_id._fe_partner_emisor().email
        emisor['codigoMH']=f.caja_id.cod_estable_mh if f.caja_id.cod_estable_mh else None
        emisor['codigo']=f.caja_id.cod_stable if f.caja_id.cod_stable else None
        emisor['puntoVentaMH']=f.caja_id.cod_punto_venta_mh if f.caja_id.cod_punto_venta_mh else None
        emisor['puntoVenta']=f.caja_id.cod_punto_venta if f.caja_id.cod_punto_venta else None
        return emisor
    
    def get_relacionado_cr(self):
        self.ensure_one()
        f=self
        if f.doc_relacionado:
            docs=[]
            doc={}
            doc['tipoDocumento']=f.doc_relacionado.tipo_documento_id.fe_tipo_doc_id.codigo
            doc['tipoGeneracion']=2 if f.doc_relacionado.uuid else 1
            doc['numeroDocumento']=f.doc_relacionado.uuid if f.doc_relacionado.uuid else f.doc_relacionado.doc_numero
            #doc['fechaEmision']=(f.doc_relacionado.date_confirm+timedelta(hours=-6)).strftime('%Y-%m-%d')
            doc['fechaEmision'] = ((f.doc_relacionado.date_confirm if f.doc_relacionado.date_confirm else f.doc_relacionado.invoice_date) + timedelta(hours=-6)).strftime('%Y-%m-%d')

            docs.append(doc)
            return docs
        else:
            return None
       

    def get_identificacion_cr(self):        
        self.ensure_one()
        f=self
        f.ensure_identificacion_data()
        identificacion={}
        identificacion['version']=f._fe_esquema().version
        identificacion['ambiente']=f.company_id.fe_ambiente_id.codigo
        identificacion['tipoDte']=f.tipo_documento_id.fe_tipo_doc_id.codigo
        identificacion['numeroControl']=f.control
        #f.control=identificacion['numeroControl']
        identificacion['codigoGeneracion']=f.uuid
        identificacion['tipoModelo']=1
        identificacion['tipoOperacion']=1
        identificacion['tipoContingencia']=None if not f.contingencia else int(f.contingencia.fe_contingencia_id.codigo)
        identificacion['motivoContin']=None if not f.contingencia else (f.contingencia.motivo or None)  # texto en el esquema
        if not f.proforma:
            identificacion['fecEmi']=(f.date_confirm+timedelta(hours=-6)).strftime('%Y-%m-%d')
            identificacion['horEmi']=(f.date_confirm+timedelta(hours=-6)).strftime('%H:%M:%S')
        else:
            identificacion['fecEmi']=(datetime.now()+timedelta(hours=-6)).strftime('%Y-%m-%d')
            identificacion['horEmi']=(datetime.now()+timedelta(hours=-6)).strftime('%H:%M:%S')
        identificacion['tipoMoneda']='USD'
        if f._fe_esquema()._desde('2.0'):
            # "Fusiones y otros", nuevo en la Normativa v2.0 (Anexo VI). Sin uso de fusión hoy: siempre null.
            identificacion['fusion']=None
        return identificacion

    def get_receptor_cr(self):
        self.ensure_one()
        f=self
        if f.partner_id.nit!="NA":
            receptor={}
            if f.partner_id.nit:
                receptor['tipoDocumento']='36'
                receptor['numDocumento']=f.partner_id.nit.replace('-','')
            else:
                receptor['tipoDocumento']='37'
                receptor['numDocumento']=f.partner_id.nrc.replace('-','') if f.partner_id.nrc else None
            #receptor['nit']=f.partner_id.nit.replace('-','')
            receptor['nrc']=f.partner_id.nrc.replace('-','') if f.partner_id.nrc else None
            receptor['nombre']=f.partner_id.name
            receptor['codActividad']=f.partner_id.fe_actividad_id.codigo
            receptor['descActividad']=f.partner_id.fe_actividad_id.name
            receptor['nombreComercial']=f.partner_id.comercial
            #receptor['tipoEstablecimiento']=f.fe_establecimiento_id.codigo
            receptor['direccion']=f.get_direccion(f.partner_id)
            receptor['telefono']=f.partner_id.phone
            receptor['correo']=f.partner_id.email
            #receptor['codEstableMH']=None
            #receptor['codEstable']=None
            #receptor['codPuntoVentaMH']=None
            #receptor['codPuntoVenta']=None
            return receptor
        else:
            return None

    def get_cuerpo_cr(self):
        self.ensure_one()
        f=self
        f.gravadas=0
        f.exentas=0
        f.nosujetas=0
        f.gravadas_des=f.extra_discount
        f.exentas_des=0
        f.nosujetas_des=0
        f.retencion=0
        f.percepcion=0
        f.isr=0
        f.iva=0
        lista=[]
        dic={}
        i=1
        for l in f.invoice_line_ids:            
            iva=False
            ivap=0
            exento=True
            nosujeto=False
            retencion=False
            persepcion=False
            isr=False

            descuento=l.discount/100
            valor_con_descuento=1-descuento
            
            tributos=[]
            for t in l.tax_ids:
                iva=True if t.tax_group_id.code=='iva' else False
                ivap=t.amount/100 if t.tax_group_id.code=='iva' else ivap
                exento=True if t.tax_group_id.code=='exento' else False
                nosujeto=True if t.tax_group_id.code=='nosujeto' else False
                retencion=True if t.tax_group_id.code=='retencion' else False
                persepcion=True if t.tax_group_id.code=='persepcion' else False
                isr=True if t.tax_group_id.code=='isr' else False

                f.retencion+=((l.price_unit*l.quantity*valor_con_descuento)*(t.amount/100)) if t.tax_group_id.code=='retencion' else 0
                f.percepcion+=((l.price_unit*l.quantity*valor_con_descuento)*(t.amount/100)) if t.tax_group_id.code=='persepcion' else 0
                f.isr+=((l.price_unit*l.quantity*valor_con_descuento)*(t.amount/100)) if t.tax_group_id.code=='isr' else 0
                if t.fe_tributo_id:
                    tributos.append(t.fe_tributo_id.codigo)            
            #dic['compra']=l.price_subtotal
            f.nosujetas+=l.price_subtotal
            if iva or retencion or persepcion:
                f.gravadas+=round((l.price_unit*l.quantity*valor_con_descuento),2)
                f.gravadas_des+=(l.price_unit*l.quantity*descuento)
            elif exento:
                f.exentas+=round((l.price_unit*l.quantity*valor_con_descuento),2)
                f.exentas_des+=(l.price_unit*l.quantity*descuento)
            elif nosujeto:
                f.nosujetas+=round((l.price_unit*l.quantity*valor_con_descuento),2)
                f.nosujetas_des+=(l.price_unit*l.quantity*descuento)    
            i+=1
        if len(f.doc_numero)>30:
            dic['numItem']=1
            dic['tipoDte']='03'
            dic['tipoDoc']=2
            dic['numDocumento']=f.doc_numero
            dic['fechaEmision']=f.invoice_date.strftime('%Y-%m-%d')
            dic['montoSujetoGrav']=round(f.gravadas,2)
            dic['codigoRetencionMH']='22'
            dic['ivaRetenido']=round(f.retencion,2)
            dic['descripcion']=f.observaciones
            ##dic['descripcion']=
        else:
            dic['numItem']=1
            dic['tipoDoc']=1
            dic['tipoDte']='03'
            dic['numDocumento']=f.doc_numero
            dic['fechaEmision']=f.invoice_date.strftime('%Y-%m-%d')
            dic['montoSujetoGrav']=round(f.gravadas,2)
            dic['codigoRetencionMH']='22'
            dic['ivaRetenido']=round(f.retencion*1,2)
            dic['descripcion']=f.observaciones
        lista.append(dic)
        return lista

    def get_resumen_cr(self):
        self.ensure_one()
        f=self
        resumen={}

        resumen['totalSujetoRetencion']=round(f.gravadas,2)
        resumen['totalIVAretenido']=round(f.retencion*1,2)
        resumen['totalIVAretenidoLetras']=numero_to_letras(round(f.retencion,2))

        return resumen








##-----------------------------------------------------------------------------------------------------------------------------------------------------------
##   NOTA CREDITO
##-----------------------------------------------------------------------------------------------------------------------------------------------------------        
    # def get_nc(self):
    #     self.ensure_one()
    #     f=self
    #     dic={}
    #     dic['identificacion']=f.get_identificacion_nc()
    #     dic['documentoRelacionado']=f.get_relacionado_nc()
    #     dic['emisor']=f.get_emisor_nc()
    #     dic['receptor']=f.get_receptor_nc()
    #     #dic['otrosDocumentos']=f.get_otros()
    #     dic['ventaTercero']=f.get_terceros()
    #     dic['cuerpoDocumento']=f.get_cuerpo_nc()
    #     dic['resumen']=f.get_resumen_nc()
    #     dic['extension']=f.get_extension()
    #     dic['apendice']=None
    #     return dic
    def get_nc(self):
        self.ensure_one()
        f = self
        dic = {}
        errores = []
        errores_traceback = []

        def registrar_error(nombre, funcion, valor_por_defecto):
            try:
                return funcion()
            except Exception as e:
                errores.append(f"{nombre}: {str(e)}")
                errores_traceback.append(f"{nombre}:\n{traceback.format_exc()}")
                return valor_por_defecto

        dic['identificacion'] = registrar_error("Identificación", f.get_identificacion_nc, {})
        dic['documentoRelacionado'] = registrar_error("Documento Relacionado", f.get_relacionado_nc, {})
        dic['emisor'] = registrar_error("Emisor", f.get_emisor_nc, {})
        dic['receptor'] = registrar_error("Receptor", f.get_receptor_nc, {})
        # dic['otrosDocumentos'] = registrar_error("Otros Documentos", f.get_otros, [])  # Comentado como en original
        dic['ventaTercero'] = registrar_error("Venta a Terceros", f.get_terceros, {})
        dic['cuerpoDocumento'] = registrar_error("Cuerpo del Documento", f.get_cuerpo_nc, [])
        dic['resumen'] = registrar_error("Resumen", f.get_resumen_nc, {})
        if not f._fe_esquema()._desde('2.0'):
            # La sección "Extensión" se elimina de la NC en la Normativa v2.0 (Anexo VI).
            dic['extension'] = registrar_error("Extensión", f.get_extension, {})
        dic['apendice'] = None

        if errores:
            mensaje = "⚠️ Errores al generar el DTE:\n"
            for error in errores:
                mensaje += f"- {error}\n"

            mensaje += "\n📋 Tracebacks:\n"
            for t in errores_traceback:
                mensaje += f"{t}\n"

            self.dte_gene_error = mensaje
        else:
            self.dte_gene_error = False

        return dic

    def get_emisor_nc(self):
        self.ensure_one()
        f=self
        emisor={}
        emisor['nit']=f.company_id._fe_partner_emisor().nit.replace('-','')
        emisor['nrc']=f.company_id._fe_partner_emisor().nrc.replace('-','')
        emisor['nombre']=f.company_id._fe_partner_emisor().name
        emisor['codActividad']=f.company_id._fe_partner_emisor().fe_actividad_id.codigo
        emisor['descActividad']=f.company_id._fe_partner_emisor().fe_actividad_id.name
        emisor['nombreComercial']=None
        if not f._fe_esquema()._desde('2.0'):
            # "Tipo de establecimiento (Emisor)" se elimina en la Normativa v2.0 (Anexo VI).
            emisor['tipoEstablecimiento']=f.company_id.fe_establecimiento_id.codigo
        emisor['direccion']=f.get_direccion(f.company_id._fe_partner_emisor())
        emisor['telefono']=f.company_id._fe_partner_emisor().phone
        emisor['correo']=f.company_id._fe_partner_emisor().email

        return emisor
    
    def get_relacionado_nc(self):
        self.ensure_one()
        f=self
        if f.doc_relacionado:
            docs=[]
            doc={}
            doc['tipoDocumento']=f.doc_relacionado.tipo_documento_id.fe_tipo_doc_id.codigo
            doc['tipoGeneracion']=2 if f.doc_relacionado.uuid else 1
            doc['numeroDocumento']=f.doc_relacionado.uuid if f.doc_relacionado.uuid else f.doc_relacionado.doc_numero
            #doc['fechaEmision']=(f.doc_relacionado.date_confirm+timedelta(hours=-6)).strftime('%Y-%m-%d')
            doc['fechaEmision'] = ((f.doc_relacionado.date_confirm if f.doc_relacionado.date_confirm else f.doc_relacionado.invoice_date) + timedelta(hours=-6)).strftime('%Y-%m-%d')

            docs.append(doc)
            return docs
        else:
            return None

    def get_identificacion_nc(self):        
        self.ensure_one()
        f=self
        f.ensure_identificacion_data()
        identificacion={}
        identificacion['version']=f._fe_esquema().version
        identificacion['ambiente']=f.company_id.fe_ambiente_id.codigo
        identificacion['tipoDte']=f.tipo_documento_id.fe_tipo_doc_id.codigo
        #identificacion['numeroControl']='DTE-'+f.tipo_documento_id.fe_tipo_doc_id.codigo.zfill(2)+'-00000000-'+str(f.id).rjust(15,'0')
        identificacion['numeroControl']=f.control
        #f.control=identificacion['numeroControl']
        identificacion['codigoGeneracion']=f.uuid
        identificacion['tipoModelo']=1
        identificacion['tipoOperacion']=1
        identificacion['tipoContingencia']=None if not f.contingencia else int(f.contingencia.fe_contingencia_id.codigo)
        identificacion['motivoContin']=None if not f.contingencia else int(f.contingencia.motivo)
        if not f.proforma:
            identificacion['fecEmi']=(f.date_confirm+timedelta(hours=-6)).strftime('%Y-%m-%d')
            identificacion['horEmi']=(f.date_confirm+timedelta(hours=-6)).strftime('%H:%M:%S')
        else:
            identificacion['fecEmi']=(datetime.now()+timedelta(hours=-6)).strftime('%Y-%m-%d')
            identificacion['horEmi']=(datetime.now()+timedelta(hours=-6)).strftime('%H:%M:%S')
        identificacion['tipoMoneda']='USD'
        if f._fe_esquema()._desde('2.0'):
            # "Fusiones y otros", nuevo en la Normativa v2.0 (Anexo VI). Sin uso de fusión hoy: siempre null.
            identificacion['fusion']=None
        return identificacion

    def _fe_receptor_documento(self, receptor):
        """Normativa v2.0: el "NIT (Receptor)" de NC/ND se reemplaza por tipoDocumento/numDocumento."""
        p=self.partner_id
        if p.nrc and p.nrc=='NA':
            receptor['tipoDocumento']='37'
            receptor['numDocumento']=p.nit.replace('-','') if p.nit else None
            receptor['nrc']=None
        else:
            if p.nit:
                receptor['tipoDocumento']='36'
                receptor['numDocumento']=p.nit.replace('-','')
            elif p.dui:
                receptor['tipoDocumento']='13'
                receptor['numDocumento']=p.dui.replace('-','')
            receptor['nrc']=p.nrc.replace('-','') if p.nrc else None
        return receptor

    def get_receptor_nc(self):
        self.ensure_one()
        f=self
        if f.partner_id.nit!="NA":
            receptor={}
            if f._fe_esquema()._desde('2.0'):
                f._fe_receptor_documento(receptor)
            else:
                receptor['nit']=f.partner_id.nit.replace('-','') if f.partner_id.nit else None
                receptor['nrc']=f.partner_id.nrc.replace('-','') if f.partner_id.nrc else None
            receptor['nombre']=f.partner_id.name
            receptor['codActividad']=f.partner_id.fe_actividad_id.codigo
            receptor['descActividad']=f.partner_id.fe_actividad_id.name
            
            receptor['nombreComercial']=f.partner_id.comercial if f.partner_id.comercial else f.partner_id.name
            #receptor['tipoEstablecimiento']=f.fe_establecimiento_id.codigo
            receptor['direccion']=f.get_direccion(f.partner_id)
            receptor['telefono']=f.partner_id.phone
            receptor['correo']=f.partner_id.email
            #receptor['codEstableMH']=None
            #receptor['codEstable']=None
            #receptor['codPuntoVentaMH']=None
            #receptor['codPuntoVenta']=None
            return receptor
        else:
            return None

    def get_cuerpo_nc(self):
        self.ensure_one()
        f=self
        f.gravadas=0
        f.exentas=0
        f.nosujetas=0
        f.gravadas_des=f.extra_discount
        f.exentas_des=0
        f.nosujetas_des=0
        f.gravadas_linea_des=0
        f.exentas_linea_des=0
        f.nosujetas_linea_des=0
        f.retencion=0
        f.percepcion=0
        f.isr=0
        f.iva=0
        lista=[]
        i=1
        descuento_global=0
        for l in f.invoice_line_ids:
            if l.price_total>0:
                dic={}
                dic['numItem']=i
                if l.product_id and l.product_id.fe_tipo_item_id:
                    dic['tipoItem']=int(l.product_id.fe_tipo_item_id.codigo)
                else:
                    dic['tipoItem']=1
                dic['numeroDocumento']=f.doc_relacionado.uuid if f.doc_relacionado.uuid else f.doc_relacionado.doc_numero
                dic['cantidad']=l.quantity
                dic['codigo']=l.product_id.default_code
                dic['codTributo']=None
                if l.product_uom_id.fe_unidad_id:
                    dic['uniMedida']=int(l.product_uom_id.fe_unidad_id.codigo)
                else:
                    dic['uniMedida']=59
                #dic['descripcion']=l.name
                dic['descripcion'] = re.sub(r'\s+', ' ', re.sub(r'[áéíóúÁÉÍÓÚ"\'`´]', '', l.name)).strip()

                dic['precioUni']=round(l.price_unit,4)

                descuento=l.discount/100
                valor_con_descuento=1-descuento

                dic['montoDescu']=(l.price_unit*l.quantity*descuento)
                iva=False
                ivap=0
                exento=True
                nosujeto=False
                retencion=False
                persepcion=False
                isr=False
                tributos=[]
                ivaperci_linea=0
                ivarete_linea=0
                for t in l.tax_ids:
                    iva=True if t.tax_group_id.code=='iva' else False
                    ivap=t.amount/100 if t.tax_group_id.code=='iva' else ivap
                    if iva==True:
                        incluido=t.price_include
                        price_unit=l.price_unit/(1+ivap)
                    if incluido:
                        price_unit=l.price_unit
                        price_unit_notax=l.price_unit/(1+ivap)
                        ivaitem=(l.price_unit*valor_con_descuento)-(l.price_unit/(1+ivap))
                    else:
                        price_unit=l.price_unit*(1+ivap)
                        price_unit_notax=l.price_unit
                        ivaitem=(l.price_unit*valor_con_descuento)*ivap
                    exento=True if t.tax_group_id.code=='exento' else False
                    nosujeto=True if t.tax_group_id.code=='nosujeto' else False
                    retencion=True if t.tax_group_id.code=='retencion' else False
                    persepcion=True if t.tax_group_id.code=='persepcion' else False
                    isr=True if t.tax_group_id.code=='isr' else False

                    f.retencion+=((price_unit_notax*l.quantity*valor_con_descuento)*(t.amount/100)) if t.tax_group_id.code=='retencion' else 0
                    f.percepcion+=((price_unit_notax*l.quantity*valor_con_descuento)*(t.amount/100)) if t.tax_group_id.code=='persepcion' else 0
                    f.isr+=((price_unit_notax*l.quantity*valor_con_descuento)*(t.amount/100)) if t.tax_group_id.code=='isr' else 0
                    ivaperci_linea+=((price_unit_notax*l.quantity*valor_con_descuento)*(t.amount/100)) if t.tax_group_id.code=='persepcion' else 0
                    ivarete_linea+=((price_unit_notax*l.quantity*valor_con_descuento)*(t.amount/100)) if t.tax_group_id.code=='retencion' else 0
                    if t.fe_tributo_id:
                        tributos.append(t.fe_tributo_id.codigo)
                dic['precioUni']=round(price_unit_notax,6)
                if f._fe_esquema()._desde('2.0'):
                    # Campos por ítem que exige el schema v4 de NC/ND (antes no existían en el cuerpo).
                    dic['noGravado']=0
                    dic['ivaPerci']=round(ivaperci_linea,4)
                    # Con el IVA (tributo 20) detallado en "tributos", Hacienda exige totalIva = 0
                    # (probado contra apitest: de lo contrario rechaza con "CALCULO INCORRECTO").
                    dic['totalIva']=0 if '20' in tributos else round(ivaitem,4)
                    dic['ivaRete']=round(ivarete_linea,4)
                if iva or retencion or persepcion:
                    dic['ventaNoSuj']=0
                    dic['ventaExenta']=0
                    dic['ventaGravada']=round((price_unit_notax*l.quantity*valor_con_descuento),4)
                    dic['montoDescu']= round(price_unit_notax*l.quantity*descuento,4)
                    f.gravadas_linea_des+=dic['montoDescu']
                elif exento:
                    dic['ventaNoSuj']=0
                    dic['ventaExenta']=round((price_unit_notax*l.quantity*valor_con_descuento),4)
                    dic['ventaGravada']=0
                    dic['montoDescu']= round(price_unit_notax*l.quantity*descuento,4)
                    f.exentas_linea_des+=dic['montoDescu']
                elif nosujeto:
                    dic['ventaNoSuj']=round((price_unit_notax*l.quantity*valor_con_descuento),4)
                    dic['ventaExenta']=0
                    dic['ventaGravada']=0
                    dic['montoDescu']= round(price_unit_notax*l.quantity*descuento,4)
                    f.nosujetas_linea_des+=dic['montoDescu']
                else:
                    dic['ventaNoSuj']=0
                    dic['ventaExenta']=0
                    dic['ventaGravada']=0
                f.gravadas+=dic['ventaGravada']
                f.exentas+=dic['ventaExenta']
                f.nosujetas+=dic['ventaNoSuj']
                if len(tributos)>0:
                    dic['tributos']=tributos
                else:
                    dic['tributos']=None
                f.iva+=(round((price_unit_notax*l.quantity*valor_con_descuento)*(ivap),4))
                lista.append(dic)
                i+=1
            else:
                descuento_global+=(l.price_total*-1)
                iva=False
                exento=True
                nosujeto=False
                retencion=False
                persepcion=False
                for t in l.tax_ids:
                    iva=True if t.tax_group_id.code=='iva' else False
                    exento=True if t.tax_group_id.code=='exento' else False
                    nosujeto=True if t.tax_group_id.code=='nosujeto' else False
                    retencion=retencion or t.tax_group_id.code=='retencion'
                    persepcion=persepcion or t.tax_group_id.code=='persepcion'
                if iva or retencion or persepcion:
                    f.gravadas_des+=(l.price_subtotal*-1)
                elif exento:
                    f.exentas_des+=(l.price_subtotal*-1)
                elif nosujeto:
                    f.nosujetas_des+=(l.price_subtotal*-1)
                iva=False
                ivap=0
                exento=True
                nosujeto=False
                retencion=False
                persepcion=False
                isr=False
                tributos=[]
                price_unit=l.price_unit
                price_unit_notax=l.price_unit
                for t in l.tax_ids:
                    iva=True if t.tax_group_id.code=='iva' else False
                    ivap=t.amount/100 if t.tax_group_id.code=='iva' else ivap
                    if iva==True:
                        incluido=t.price_include
                        price_unit=price_unit/(1+ivap)
                    if incluido:
                        price_unit=l.price_unit
                        price_unit_notax=l.price_unit/(1+ivap)
                    else:
                        price_unit=l.price_unit*(1+ivap)
                        price_unit_notax=l.price_unit
                f.iva+=(round((price_unit_notax*l.quantity)*(ivap),4))
                f.iva_des+=(round((price_unit_notax*l.quantity*-1)*(ivap),4))

        return lista

    def _fe_resumen_nota_2_0(self, resumen):
        """Resumen de NC/ND en la Normativa v2.0 (NC v4 / ND v4, Anexo VI).

        Ya no existen "descuNoSuj"/"descuExenta"/"descuGravada"/"subTotal"/"reteRenta";
        "ivaPerci1"/"ivaRete1" pasan a "ivaPerci"/"ivaRete" y se agregan "totalIva",
        "totalNoGravado", "totalPagar", "observaciones" y "codigoRetencionMH"."""
        for clave in ('descuNoSuj', 'descuExenta', 'descuGravada', 'subTotal', 'reteRenta'):
            resumen.pop(clave, None)
        resumen['ivaPerci']=resumen.pop('ivaPerci1', 0)
        # Igual que en el cuerpo: con el tributo 20 en "tributos", totalIva debe ir en 0.
        tiene_iva_tributo=any(t.get('codigo')=='20' for t in (resumen.get('tributos') or []))
        resumen['totalIva']=0 if tiene_iva_tributo else round(self.iva,2)
        resumen['ivaRete']=resumen.pop('ivaRete1', 0)
        resumen['totalNoGravado']=0
        resumen['totalPagar']=resumen['montoTotalOperacion']
        resumen['observaciones']=None
        resumen['codigoRetencionMH']=None
        return resumen

    def get_resumen_nc(self):
        self.ensure_one()
        f=self
        resumen={}
        resumen['totalNoSuj']=round(f.nosujetas,2)
        resumen['totalExenta']=round(f.exentas,2)
        resumen['totalGravada']=round(f.gravadas,2)
        resumen['subTotalVentas']=round(f.nosujetas+f.exentas+f.gravadas,2)
        total=resumen['subTotalVentas']+f.iva
        resumen['descuNoSuj']=round(f.nosujetas_des,2)
        resumen['descuExenta']=round(f.exentas_des,2)
        resumen['descuGravada']=round(f.gravadas_des,2)
        resumen['totalDescu']=round(f.nosujetas_des+f.exentas_des+f.gravadas_des+f.exentas_linea_des+f.nosujetas_linea_des+f.gravadas_linea_des,2)
        #resumen['porcentajeDescuento']=round((resumen['totalDescu']/resumen['subTotalVentas'])*100,2)
        tributos=[]
        for l in f.invoice_line_ids:
            for t in l.tax_ids:
                if t.fe_tributo_id:
                    if  t.fe_tributo_id.codigo!='0':
                        if not t.id in tributos:                            
                            tributos.append(t.id)
        if len(tributos)>0:
            tributosmh=[]
            for t in tributos:
                tmh={}
                tax=self.env['account.tax'].browse(t)
                tmh['codigo']=tax.fe_tributo_id.codigo
                tmh['descripcion']=tax.fe_tributo_id.name
                valor=0
                for l in f.line_ids:
                   if l.tax_line_id and l.tax_line_id.id==t:
                      valor=l.credit-l.debit if l.credit>l.debit else l.debit-l.credit
                tmh['valor']=round(valor,2)
                tributosmh.append(tmh)
            resumen['tributos']=tributosmh
        else:
            resumen['tributos']=None
        resumen['subTotal']=round(resumen['subTotalVentas']-resumen['descuNoSuj']-resumen['descuExenta']-resumen['descuGravada'],2)
        resumen['ivaPerci1']=round(f.percepcion,2)
        resumen['ivaRete1'] = round(abs(f.retencion *-1), 2)
        resumen['reteRenta']=round(f.isr,2)
        resumen['montoTotalOperacion']=round(resumen['subTotal']+f.iva-abs(f.retencion),2)
        #resumen['totalNoGravado']=0
        #resumen['totalPagar']=round(resumen['montoTotalOperacion'],2)
        resumen['totalLetras']=numero_to_letras(round(resumen['montoTotalOperacion'],2))
        ##resumen['totalIva']=round(f.iva,2)
        #resumen['saldoFavor']=0
        if f.invoice_payment_term_id.fe_condicion_id:
            resumen['condicionOperacion']=int(f.invoice_payment_term_id.fe_condicion_id.codigo)
        else:
            resumen['condicionOperacion']=2
        if f._fe_esquema()._desde('2.0'):
            f._fe_resumen_nota_2_0(resumen)
        return resumen
##-----------------------------------------------------------------------------------------------------------------------------------------------------------
##   SUJETO EXCLUIDO
##-----------------------------------------------------------------------------------------------------------------------------------------------------------        
    # def get_se(self):
    #     self.ensure_one()
    #     f=self
    #     dic={}
    #     dic['identificacion']=f.get_identificacion_se()
    #     #dic['documentoRelacionado']=f.get_relacionado_se()
    #     dic['emisor']=f.get_emisor_se()
    #     dic['sujetoExcluido']=f.get_receptor_se()
    #     #dic['otrosDocumentos']=f.get_otros()
    #     #dic['ventaTercero']=f.get_terceros()
    #     dic['cuerpoDocumento']=f.get_cuerpo_se()
    #     dic['resumen']=f.get_resumen_se()
    #     #dic['extension']=f.get_extension()
    #     dic['apendice']=None
    #     return dic
    def get_se(self):
        self.ensure_one()
        f = self
        dic = {}
        errores = []
        errores_traceback = []

        def registrar_error(nombre, funcion, valor_por_defecto):
            try:
                return funcion()
            except Exception as e:
                errores.append(f"{nombre}: {str(e)}")
                errores_traceback.append(f"{nombre}:\n{traceback.format_exc()}")
                return valor_por_defecto

        dic['identificacion'] = registrar_error("Identificación", f.get_identificacion_se, {})
        # dic['documentoRelacionado'] = registrar_error("Documento Relacionado", f.get_relacionado_se, {})  # 
        dic['emisor'] = registrar_error("Emisor", f.get_emisor_se, {})
        # La sección se llama "receptor" en el schema desde la Normativa v2.0; antes se llamaba "sujetoExcluido".
        clave_receptor = 'receptor' if f._fe_esquema()._desde('2.0') else 'sujetoExcluido'
        dic[clave_receptor] = registrar_error("Sujeto Excluido", f.get_receptor_se, {})
        # dic['otrosDocumentos'] = registrar_error("Otros Documentos", f.get_otros, []) 
        # dic['ventaTercero'] = registrar_error("Venta a Terceros", f.get_terceros, {})  
        dic['cuerpoDocumento'] = registrar_error("Cuerpo del Documento", f.get_cuerpo_se, [])
        dic['resumen'] = registrar_error("Resumen", f.get_resumen_se, {})
        # dic['extension'] = registrar_error("Extensión", f.get_extension, {})
        dic['apendice'] = None

        if errores:
            mensaje = "⚠️ Errores al generar el DTE:\n"
            for error in errores:
                mensaje += f"- {error}\n"

            mensaje += "\n📋 Tracebacks:\n"
            for t in errores_traceback:
                mensaje += f"{t}\n"

            self.dte_gene_error = mensaje
        else:
            self.dte_gene_error = False

        return dic


    def get_emisor_se(self):
        self.ensure_one()
        f=self
        emisor={}
        emisor['nit']=f.company_id._fe_partner_emisor().nit.replace('-','')
        emisor['nrc']=f.company_id._fe_partner_emisor().nrc.replace('-','')
        emisor['nombre']=f.company_id._fe_partner_emisor().name
        emisor['codActividad']=f.company_id._fe_partner_emisor().fe_actividad_id.codigo
        emisor['descActividad']=f.company_id._fe_partner_emisor().fe_actividad_id.name
        #emisor['nombreComercial']=None
        #emisor['tipoEstablecimiento']=f.company_id.fe_establecimiento_id.codigo
        emisor['direccion']=f.get_direccion(f.company_id._fe_partner_emisor())
        emisor['telefono']=f.company_id._fe_partner_emisor().phone
        emisor['correo']=f.company_id._fe_partner_emisor().email
        if not f._fe_esquema()._desde('2.0'):
            # Los códigos "...MH" se eliminan del emisor en la Normativa v2.0 (Anexo VI).
            emisor['codEstableMH']=f.caja_id.cod_estable_mh if f.caja_id.cod_estable_mh else None
            emisor['codPuntoVentaMH']=f.caja_id.cod_punto_venta_mh if f.caja_id.cod_punto_venta_mh else None
        emisor['codEstable']=f.caja_id.cod_stable if f.caja_id.cod_stable else None
        emisor['codPuntoVenta']=f.caja_id.cod_punto_venta if f.caja_id.cod_punto_venta else None
        return emisor
    
    def get_relacionado_se(self):
        self.ensure_one()
        f=self
        if f.doc_relacionado:
            docs=[]
            doc={}
            doc['tipoDocumento']=f.doc_relacionado.tipo_documento_id.fe_tipo_doc_id.codigo
            doc['tipoGeneracion']=2 if f.doc_relacionado.uuid else 1
            doc['numeroDocumento']=f.doc_relacionado.uuid if f.doc_relacionado.uuid else f.doc_relacionado.doc_numero
            doc['fechaEmision']=(f.doc_relacionado.date_confirm+timedelta(hours=-6)).strftime('%Y-%m-%d')
            docs.append(doc)
            return docs
        else:
            return None
       

    def get_identificacion_se(self):        
        self.ensure_one()
        f=self
        f.ensure_identificacion_data()
        identificacion={}
        identificacion['version']=f._fe_esquema().version
        identificacion['ambiente']=f.company_id.fe_ambiente_id.codigo
        identificacion['tipoDte']=f.tipo_documento_id.fe_tipo_doc_id.codigo
        #identificacion['numeroControl']='DTE-'+f.tipo_documento_id.fe_tipo_doc_id.codigo.zfill(2)+'-00000000-'+str(f.id).rjust(15,'0')
        identificacion['numeroControl']=f.control
        #f.control=identificacion['numeroControl']
        identificacion['codigoGeneracion']=f.uuid
        identificacion['tipoModelo']=1
        identificacion['tipoOperacion']=1
        identificacion['tipoContingencia']=None if not f.contingencia else int(f.contingencia.fe_contingencia_id.codigo)
        identificacion['motivoContin']=None if not f.contingencia else int(f.contingencia.motivo)
        if not f.proforma:
            identificacion['fecEmi']=(f.date_confirm+timedelta(hours=-6)).strftime('%Y-%m-%d')
            identificacion['horEmi']=(f.date_confirm+timedelta(hours=-6)).strftime('%H:%M:%S')
        else:
            identificacion['fecEmi']=(datetime.now()+timedelta(hours=-6)).strftime('%Y-%m-%d')
            identificacion['horEmi']=(datetime.now()+timedelta(hours=-6)).strftime('%H:%M:%S')
        identificacion['tipoMoneda']='USD'        
        return identificacion

    def get_receptor_se(self):
        self.ensure_one()
        f=self
        if f.partner_id.nit!="NA":
            receptor={}
            if f.partner_id.dui:
                receptor['tipoDocumento']='13'
                receptor['numDocumento']=f.partner_id.dui.replace('-','')
            else:
                receptor['tipoDocumento']='37'
                receptor['numDocumento']=f.partner_id.nit.replace('-','') if f.partner_id.nit else None
            #receptor['nit']=f.partner_id.nit.replace('-','')
            #receptor['nrc']=f.partner_id.nrc.replace('-','')
            receptor['nombre']=f.partner_id.name
            receptor['codActividad']=f.partner_id.fe_actividad_id.codigo
            receptor['descActividad']=f.partner_id.fe_actividad_id.name
            #receptor['nombreComercial']=f.partner_id.comercial
            #receptor['tipoEstablecimiento']=f.fe_establecimiento_id.codigo
            receptor['direccion']=f.get_direccion(f.partner_id)
            receptor['telefono']=f.partner_id.phone
            receptor['correo']=f.partner_id.email
            #receptor['codEstableMH']=None
            #receptor['codEstable']=None
            #receptor['codPuntoVentaMH']=None
            #receptor['codPuntoVenta']=None
            return receptor
        else:
            return None

    def get_cuerpo_se(self):
        self.ensure_one()
        f=self
        f.gravadas=0
        f.exentas=0
        f.nosujetas=0
        f.gravadas_des=f.extra_discount
        f.exentas_des=0
        f.nosujetas_des=0
        f.retencion=0
        f.percepcion=0
        f.isr=0
        f.iva=0
        f.nogravada=0

        lista=[]
        i=1
        for l in f.invoice_line_ids:
            dic={}
            dic['numItem']=i
            if l.product_id and l.product_id.fe_tipo_item_id:
                dic['tipoItem']=int(l.product_id.fe_tipo_item_id.codigo)
            else:
                dic['tipoItem']=1
            dic['cantidad']=l.quantity
            dic['codigo']=l.product_id.default_code if l.product_id.default_code else 'NA'
            if l.product_uom_id.fe_unidad_id:
                dic['uniMedida']=int(l.product_uom_id.fe_unidad_id.codigo)
            else:
                dic['uniMedida']=59
            #dic['descripcion']=l.name
            dic['descripcion'] = re.sub(r'\s+', ' ', re.sub(r'[^A-Za-z0-9\s]', '', unicodedata.normalize('NFD', l.name).encode('ascii','ignore').decode('utf-8'))).strip()

            dic['precioUni']=l.price_unit


            descuento=l.discount/100
            valor_con_descuento=1-descuento
            
            dic['montoDescu']=(l.price_unit*l.quantity*descuento)
            iva=False
            ivap=0
            exento=True
            nosujeto=False
            retencion=False
            persepcion=False
            isr=False
            tributos=[]
            for t in l.tax_ids:
                iva=True if t.tax_group_id.code=='iva' else False
                ivap=t.amount/100 if t.tax_group_id.code=='iva' else ivap
                exento=True if t.tax_group_id.code=='exento' else False
                nosujeto=True if t.tax_group_id.code=='nosujeto' else False
                retencion=True if t.tax_group_id.code=='retencion' else False
                persepcion=True if t.tax_group_id.code=='persepcion' else False
                isr=True if t.tax_group_id.code=='isr' else False

                f.retencion+=((l.price_unit*l.quantity*valor_con_descuento)*(t.amount/100)) if t.tax_group_id.code=='retencion' else 0
                f.percepcion+=((l.price_unit*l.quantity*valor_con_descuento)*(t.amount/100)) if t.tax_group_id.code=='persepcion' else 0
                f.isr+=((l.price_unit*l.quantity*valor_con_descuento)*(t.amount/100)) if t.tax_group_id.code=='isr' else 0
                if t.fe_tributo_id:
                    tributos.append(t.fe_tributo_id.codigo)
            dic['compra']=l.price_subtotal
            f.nosujetas+=l.price_subtotal
            lista.append(dic)
            i+=1
        return lista

    def get_resumen_se(self):
        self.ensure_one()
        f=self
        resumen={}
        #resumen['totalNoSuj']=round(f.nosujetas,2)
        #resumen['totalExenta']=round(f.exentas,2)g
        #resumen['totalGravada']=round(f.gravadas,2)
        #resumen['subTotalVentas']=round(f.nosujetas+f.exentas+f.gravadas,2)
        #total=resumen['subTotalVentas']+f.iva
        #resumen['descuNoSuj']=round(f.nosujetas_des,2)
        #resumen['descuExenta']=round(f.exentas_des,2)
        #resumen['descuGravada']=round(f.gravadas_des,2)
        resumen['descu']=0
        resumen['totalDescu']=round(f.nosujetas_des+f.exentas_des+f.gravadas_des,2)
        #resumen['porcentajeDescuento']=round((resumen['totalDescu']/resumen['subTotalVentas'])*100,2)
        
        resumen['subTotal']=round(f.nosujetas,2)
        #resumen['ivaPerci1']=round(f.percepcion,2)
        if not f._fe_esquema()._desde('2.0'):
            # "ivaRete1" no es un campo válido del schema de FSE en la Normativa v2.0.
            resumen['ivaRete1']=round(f.retencion*-1,2)
        resumen['reteRenta']=round(abs(f.isr),2)
        #resumen['montoTotalOperacion']=round(resumen['subTotal']-resumen['reteRenta']+f.iva,2)
        resumen['totalCompra']=round(f.nosujetas,2)
        resumen['totalPagar']=round(resumen['totalCompra']-resumen['reteRenta'],2)
        resumen['totalLetras']=numero_to_letras(round(resumen['totalPagar'],2))
        ##resumen['totalIva']=round(f.iva,2)
        resumen['pagos']=f.get_pagos(resumen['totalPagar'])
        resumen['observaciones']=f.observaciones
        if f.invoice_payment_term_id.fe_condicion_id:
            resumen['condicionOperacion']=int(f.invoice_payment_term_id.fe_condicion_id.codigo)
        else:
            resumen['condicionOperacion']=2
        return resumen





##-----------------------------------------------------------------------------------------------------------------------------------------------------------
##   DONACION
##-----------------------------------------------------------------------------------------------------------------------------------------------------------        
    # def get_donacion(self):
    #     self.ensure_one()
    #     f=self
    #     dic={}
    #     dic['identificacion']=f.get_identificacion_donacion()
    #     dic['donatario']=f.get_emisor_donacion()
    #     dic['donante']=f.get_receptor_donacion()
    #     dic['cuerpoDocumento']=f.get_cuerpo_donacion()
    #     dic['resumen']=f.get_resumen_donacion()
    #     dic['otrosDocumentos']=f.get_doc_asociados_donacion()
    #     dic['apendice']=None
    #     return dic
    # def get_donacion(self):
    #     self.ensure_one()
    #     f = self
    #     dic = {}
    #     errores = []
    #     errores_traceback = []

    #     def registrar_error(nombre, funcion, valor_por_defecto):
    #         try:
    #             return funcion()
    #         except Exception as e:
    #             errores.append(f"{nombre}: {str(e)}")
    #             errores_traceback.append(f"{nombre}:\n{traceback.format_exc()}")
    #             return valor_por_defecto

    #     dic['identificacion'] = registrar_error("Identificación", f.get_identificacion_donacion, {})
    #     dic['donatario'] = registrar_error("Donatario", f.get_emisor_donacion, {})
    #     dic['donante'] = registrar_error("Donante", f.get_receptor_donacion, {})
    #     dic['cuerpoDocumento'] = registrar_error("Cuerpo del Documento", f.get_cuerpo_donacion, [])
    #     dic['resumen'] = registrar_error("Resumen", f.get_resumen_donacion, {})
    #     dic['otrosDocumentos'] = registrar_error("Otros Documentos", f.get_doc_asociados_donacion, [])
    #     dic['apendice'] = None

    #     if errores:
    #         mensaje = "⚠️ Errores al generar el DTE de donación:\n"
    #         for error in errores:
    #             mensaje += f"- {error}\n"

    #         mensaje += "\n📋 Tracebacks:\n"
    #         for t in errores_traceback:
    #             mensaje += f"{t}\n"

    #         self.dte_gene_error = mensaje
    #     else:
    #         self.dte_gene_error = False

    #     return dic
    def get_donacion(self):
        self.ensure_one()
        f=self
        dic={}
        dic['identificacion']=f.get_identificacion_donacion()
        dic['donatario']=f.get_emisor_donacion()
        dic['donante']=f.get_receptor_donacion()
        dic['cuerpoDocumento']=f.get_cuerpo_donacion()
        dic['resumen']=f.get_resumen_donacion()
        dic['otrosDocumentos']=f.get_doc_asociados_donacion()
        dic['apendice']=None
        return dic


    def get_emisor_donacion(self):
        self.ensure_one()
        f=self
        emisor={}
        #emisor['nit']=f.company_id._fe_partner_emisor().nit.replace('-','')
        emisor['nrc']=f.company_id._fe_partner_emisor().nrc.replace('-','')
        emisor['nombre']=f.company_id._fe_partner_emisor().name
        emisor['codActividad']=f.company_id._fe_partner_emisor().fe_actividad_id.codigo
        emisor['descActividad']=f.company_id._fe_partner_emisor().fe_actividad_id.name
        emisor['nombreComercial']=None
        emisor['tipoEstablecimiento']=f.company_id.fe_establecimiento_id.codigo
        emisor['direccion']=f.get_direccion(f.company_id._fe_partner_emisor())
        emisor['telefono']=f.company_id._fe_partner_emisor().phone
        emisor['correo']=f.company_id._fe_partner_emisor().email
        emisor['codEstableMH']=f.caja_id.cod_estable_mh if f.caja_id.cod_estable_mh else None
        emisor['codEstable']=f.caja_id.cod_stable if f.caja_id.cod_stable else None
        emisor['codPuntoVentaMH']=f.caja_id.cod_punto_venta_mh if f.caja_id.cod_punto_venta_mh else None
        emisor['codPuntoVenta']=f.caja_id.cod_punto_venta if f.caja_id.cod_punto_venta else None
        emisor['tipoDocumento']='36'
        emisor['numDocumento']=f.company_id._fe_partner_emisor().nit.replace('-','')
        return emisor
    
    
    def get_identificacion_donacion(self):        
        self.ensure_one()
        f=self
        f.ensure_identificacion_data()
        identificacion={}
        identificacion['version']=f._fe_esquema().version
        identificacion['ambiente']=f.company_id.fe_ambiente_id.codigo
        identificacion['tipoDte']=f.tipo_documento_id.fe_tipo_doc_id.codigo
        identificacion['numeroControl']=f.control
        identificacion['codigoGeneracion']=f.uuid
        identificacion['tipoModelo']=1
        identificacion['tipoOperacion']=1
        fecha=f.date_confirm
        identificacion['fecEmi']=fecha.strftime('%Y-%m-%d')
        identificacion['horEmi']=fecha.strftime('%H:%M:%S')
        identificacion['tipoMoneda']='USD'        
        return identificacion

    def get_receptor_donacion(self):
        self.ensure_one()
        f=self
        if f.partner_id.nit!="NA":
            receptor={}
            if f.partner_id.dui:
                receptor['tipoDocumento']='13'
                receptor['numDocumento']=f.partner_id.dui.replace('-','')
            else:
                receptor['tipoDocumento']='36'
                receptor['numDocumento']=f.partner_id.nit.replace('-','') if f.partner_id.nit else None
            receptor['nombre']=f.partner_id.name
            receptor['codActividad']=f.partner_id.fe_actividad_id.codigo
            receptor['descActividad']=f.partner_id.fe_actividad_id.name
            receptor['direccion']=f.get_direccion(f.partner_id)
            receptor['telefono']=f.partner_id.phone
            receptor['codPais'] = f.partner_id.country_id.fe_codigo
            receptor['correo']=f.partner_id.email
            receptor['nrc']=f.partner_id.nrc.replace('-','') if f.partner_id.nrc else None
            receptor['codDomiciliado']=int(f.partner_id.fe_domicilio_id.codigo)
            #receptor['nombreComercial']=None
            #receptor['tipoEstablecimiento']=f.partner_id.fe_establecimiento_id.codigo
            return receptor
        else:
            return None
    
   
   
   
    def get_doc_asociados_donacion(self):
        self.ensure_one()
        lista=[]
        for l in self.doc_asociados:
            dic={}
            dic['codDocAsociado']=int(l.fe_doc_asociado_id.codigo)
            dic['descDocumento']=l.name
            dic['detalleDocumento']=l.descripcion
            lista.append(dic)
        return lista if lista else None



    def get_cuerpo_donacion(self):
        self.ensure_one()
        f=self
        f.gravadas=0
        f.exentas=0
        f.nosujetas=0
        f.gravadas_des=f.extra_discount
        f.exentas_des=0
        f.nosujetas_des=0
        f.retencion=0
        f.percepcion=0
        f.isr=0
        f.iva=0
        lista=[]
        i=1
        for l in f.invoice_line_ids:
            dic={}
            dic['numItem']=i
            #if l.product_id and l.product_id.fe_tipo_item_id:
            #    dic['tipoItem']=int(l.product_id.fe_tipo_item_id.codigo)
            #else:
            #    dic['tipoItem']=1
            dic['cantidad']=l.quantity
            dic['codigo']=l.product_id.default_code if l.product_id.default_code else 'NA'
            # if l.uom_id.fe_unidad_id:
            #     dic['uniMedida']=int(l.uom_id.fe_unidad_id.codigo)
            # else:
            dic['uniMedida']=59
            if l.tipo_donacion.codigo=='1':
                dic['uniMedida']=99
            #dic['descripcion']=l.name
            dic['descripcion'] = re.sub(r'\s+', ' ', re.sub(r'[^A-Za-z0-9\s]', '', unicodedata.normalize('NFD', l.name).encode('ascii','ignore').decode('utf-8'))).strip()

            dic['valorUni']=l.price_unit
            dic['depreciacion']=int(l.depreciacion)
            dic['tipoDonacion']=int(l.tipo_donacion.codigo)

            descuento=l.discount/100
            valor_con_descuento=1-descuento
            
            #dic['montoDescu']=(l.price_unit*l.quantity*descuento)
            iva=False
            ivap=0
            exento=True
            nosujeto=False
            retencion=False
            persepcion=False
            isr=False
            tributos=[]
            for t in l.tax_ids:
                iva=True if t.tax_group_id.name=='iva' else False
                ivap=t.amount/100 if t.tax_group_id.name=='iva' else ivap
                exento=True if t.tax_group_id.name=='exento' else False
                nosujeto=True if t.tax_group_id.name=='nosujeto' else False
                retencion=True if t.tax_group_id.name=='retencion' else False
                persepcion=True if t.tax_group_id.name=='persepcion' else False
                isr=True if t.tax_group_id.name=='isr' else False

                f.retencion+=((l.price_unit*l.quantity*valor_con_descuento)*(t.amount/100)) if t.tax_group_id.name=='retencion' else 0
                f.percepcion+=((l.price_unit*l.quantity*valor_con_descuento)*(t.amount/100)) if t.tax_group_id.name=='persepcion' else 0
                f.isr+=((l.price_unit*l.quantity*valor_con_descuento)*(t.amount/100)) if t.tax_group_id.name=='isr' else 0
                if t.fe_tributo_id:
                    tributos.append(t.fe_tributo_id.codigo)
            dic['valor']=l.price_subtotal
            f.nosujetas+=l.price_subtotal
            lista.append(dic)
            i+=1
        return lista

    def get_resumen_donacion(self):
        self.ensure_one()
        f=self
        resumen={}
        #resumen['descu']=0
        #resumen['totalDescu']=round(f.nosujetas_des+f.exentas_des+f.gravadas_des,2)
        resumen['valorTotal']=f.nosujetas
        #resumen['ivaRete1']=round(f.retencion,2)
        #resumen['reteRenta']=round(abs(f.isr),2)
        #resumen['totalCompra']=f.nosujetas
        #resumen['totalPagar']=round(resumen['totalCompra']-resumen['reteRenta'],2)
        resumen['totalLetras']=numero_to_letras(round(resumen['valorTotal'],2))
        resumen['pagos']=f.get_pagos_donacion()
        #resumen['observaciones']=f.observaciones
        #if f.payment_term_id.fe_condicion_id:
        #    resumen['condicionOperacion']=int(f.payment_term_id.fe_condicion_id.codigo)
        #else:
        #    resumen['condicionOperacion']=2
        return resumen
    def get_pagos_donacion(self):
        self.ensure_one()  
        f=self
        if f.payment_state=='paid':
            lista=[]
            pagos=f.sudo().invoice_payments_widget and f.sudo().invoice_payments_widget['content'] or []
            for p in pagos:
                payment=self.env['account.payment'].browse(p['account_payment_id'])
                if payment:
                    l={}
                    if payment.journal_id.fe_formapago_ids.codigo:
                        l['codigo']=payment.journal_id.fe_formapago_ids.codigo
                    else:
                        l['codigo']=99
                    l['montoPago']=round(p['amount'],2)
                    l['referencia']=p['ref'][:40]
                    lista.append(l)
            return lista if lista else None
        else:
            return None
        


##-----------------------------------------------------------------------------------------------------------------------------------------------------------
##   NOTA DEBITO
##-----------------------------------------------------------------------------------------------------------------------------------------------------------        
    # def get_nd(self):
    #     self.ensure_one()
    #     f=self
    #     dic={}
    #     dic['identificacion']=f.get_identificacion_nd()
    #     dic['documentoRelacionado']=f.get_relacionado_nd()
    #     dic['emisor']=f.get_emisor_nd()
    #     dic['receptor']=f.get_receptor_nd()
    #     #dic['otrosDocumentos']=f.get_otros()
    #     dic['ventaTercero']=f.get_terceros()
    #     dic['cuerpoDocumento']=f.get_cuerpo_nd()
    #     dic['resumen']=f.get_resumen_nd()
    #     dic['extension']=f.get_extension()
    #     dic['apendice']=None
    #     return dic
    def get_nd(self):
        self.ensure_one()
        f = self
        dic = {}
        errores = []
        errores_traceback = []

        def registrar_error(nombre, funcion, valor_por_defecto):
            try:
                return funcion()
            except Exception as e:
                errores.append(f"{nombre}: {str(e)}")
                errores_traceback.append(f"{nombre}:\n{traceback.format_exc()}")
                return valor_por_defecto

        dic['identificacion'] = registrar_error("Identificación", f.get_identificacion_nd, {})
        dic['documentoRelacionado'] = registrar_error("Documento Relacionado", f.get_relacionado_nd, {})
        dic['emisor'] = registrar_error("Emisor", f.get_emisor_nd, {})
        dic['receptor'] = registrar_error("Receptor", f.get_receptor_nd, {})
        # dic['otrosDocumentos'] = registrar_error("Otros Documentos", f.get_otros, [])  
        dic['ventaTercero'] = registrar_error("Venta a Terceros", f.get_terceros, {})
        dic['cuerpoDocumento'] = registrar_error("Cuerpo del Documento", f.get_cuerpo_nd, [])
        dic['resumen'] = registrar_error("Resumen", f.get_resumen_nd, {})
        if not f._fe_esquema()._desde('2.0'):
            # La sección "Extensión" se elimina de la ND en la Normativa v2.0 (Anexo VI).
            dic['extension'] = registrar_error("Extensión", f.get_extension, {})
        dic['apendice'] = None

        if errores:
            mensaje = "⚠️ Errores al generar el DTE:\n"
            for error in errores:
                mensaje += f"- {error}\n"

            mensaje += "\n📋 Tracebacks:\n"
            for t in errores_traceback:
                mensaje += f"{t}\n"

            self.dte_gene_error = mensaje
        else:
            self.dte_gene_error = False

        return dic


    def get_emisor_nd(self):
        self.ensure_one()
        f=self
        emisor={}
        emisor['nit']=f.company_id._fe_partner_emisor().nit.replace('-','')
        emisor['nrc']=f.company_id._fe_partner_emisor().nrc.replace('-','')
        emisor['nombre']=f.company_id._fe_partner_emisor().name
        emisor['codActividad']=f.company_id._fe_partner_emisor().fe_actividad_id.codigo
        emisor['descActividad']=f.company_id._fe_partner_emisor().fe_actividad_id.name
        emisor['nombreComercial']=None
        if not f._fe_esquema()._desde('2.0'):
            # "Tipo de establecimiento (Emisor)" se elimina en la Normativa v2.0 (Anexo VI).
            emisor['tipoEstablecimiento']=f.company_id.fe_establecimiento_id.codigo
        emisor['direccion']=f.get_direccion(f.company_id._fe_partner_emisor())
        emisor['telefono']=f.company_id._fe_partner_emisor().phone
        emisor['correo']=f.company_id._fe_partner_emisor().email
        #emisor['codEstableMH']=None
        #emisor['codEstable']=None
        #emisor['codPuntoVentaMH']=None
        #emisor['codPuntoVenta']=None
        return emisor
    
    def get_relacionado_nd(self):
        self.ensure_one()
        f=self
        if f.doc_relacionado:
            docs=[]
            doc={}
            doc['tipoDocumento']=f.doc_relacionado.tipo_documento_id.fe_tipo_doc_id.codigo
            doc['tipoGeneracion']=2 if f.doc_relacionado.uuid else 1
            doc['numeroDocumento']=f.doc_relacionado.uuid if f.doc_relacionado.uuid else f.doc_relacionado.doc_numero
            doc['fechaEmision']=(f.doc_relacionado.date_confirm+timedelta(hours=-6)).strftime('%Y-%m-%d')
            docs.append(doc)
            return docs
        else:
            return None

    def get_identificacion_nd(self):        
        self.ensure_one()
        f=self
        f.ensure_identificacion_data()
        identificacion={}
        identificacion['version']=f._fe_esquema().version
        identificacion['ambiente']=f.company_id.fe_ambiente_id.codigo
        identificacion['tipoDte']=f.tipo_documento_id.fe_tipo_doc_id.codigo
        #identificacion['numeroControl']='DTE-'+f.tipo_documento_id.fe_tipo_doc_id.codigo.zfill(2)+'-00000000-'+str(f.id).rjust(15,'0')
        identificacion['numeroControl']=f.control
        #f.control=identificacion['numeroControl']
        identificacion['codigoGeneracion']=f.uuid
        identificacion['tipoModelo']=1
        identificacion['tipoOperacion']=1
        identificacion['tipoContingencia']=None if not f.contingencia else int(f.contingencia.fe_contingencia_id.codigo)
        identificacion['motivoContin']=None if not f.contingencia else int(f.contingencia.motivo)
        if not f.proforma:
            identificacion['fecEmi']=(f.date_confirm+timedelta(hours=-6)).strftime('%Y-%m-%d')
            identificacion['horEmi']=(f.date_confirm+timedelta(hours=-6)).strftime('%H:%M:%S')
        else:
            identificacion['fecEmi']=(datetime.now()+timedelta(hours=-6)).strftime('%Y-%m-%d')
            identificacion['horEmi']=(datetime.now()+timedelta(hours=-6)).strftime('%H:%M:%S')
        identificacion['tipoMoneda']='USD'
        if f._fe_esquema()._desde('2.0'):
            # "Fusiones y otros", nuevo en la Normativa v2.0 (Anexo VI). Sin uso de fusión hoy: siempre null.
            identificacion['fusion']=None
        return identificacion

    def get_receptor_nd(self):
        self.ensure_one()
        f=self
        if f.partner_id.nit!="NA":
            receptor={}
           
            if f._fe_esquema()._desde('2.0'):
                f._fe_receptor_documento(receptor)
            else:
                receptor['nit']=f.partner_id.nit.replace('-','') if f.partner_id.nit else None
                receptor['nrc']=f.partner_id.nrc.replace('-','') if f.partner_id.nrc else None
            receptor['nombre']=f.partner_id.name
            receptor['codActividad']=f.partner_id.fe_actividad_id.codigo
            receptor['descActividad']=f.partner_id.fe_actividad_id.name
            receptor['nombreComercial']=f.partner_id.comercial
            receptor['direccion']=f.get_direccion(f.partner_id)
            receptor['telefono']=f.partner_id.phone
            receptor['correo']=f.partner_id.email
            return receptor
        else:
            return None

    def get_cuerpo_nd(self):
        self.ensure_one()
        f=self
        f.gravadas=0
        f.exentas=0
        f.nosujetas=0
        f.gravadas_des=f.extra_discount
        f.exentas_des=0
        f.nosujetas_des=0
        f.retencion=0
        f.percepcion=0
        f.isr=0
        f.iva=0
        lista=[]
        descuento_global=0.0
        i=1
        for l in f.invoice_line_ids:
            if l.price_total>0:
                dic={}
                dic['numItem']=i
                if l.product_id and l.product_id.fe_tipo_item_id:
                    dic['tipoItem']=int(l.product_id.fe_tipo_item_id.codigo)
                else:
                    dic['tipoItem']=1
                dic['numeroDocumento']=f.doc_relacionado.uuid if f.doc_relacionado.uuid else f.doc_relacionado.doc_numero
                dic['cantidad']=l.quantity
                dic['codigo']=l.product_id.default_code
                dic['codTributo']=None
                if l.product_uom_id.fe_unidad_id:
                    dic['uniMedida']=int(l.product_uom_id.fe_unidad_id.codigo)
                else:
                    dic['uniMedida']=59
                #dic['descripcion']=l.name
                dic['descripcion'] = re.sub(r'\s+', ' ', re.sub(r'[áéíóúÁÉÍÓÚ"\'`´]', '', l.name)).strip()

                

                descuento=l.discount/100
                valor_con_descuento=1-descuento
                
                dic['montoDescu']=0
                iva=False
                ivap=0
                exento=True
                nosujeto=False
                retencion=False
                persepcion=False
                isr=False
                tributos=[]
                ivaperci_linea=0
                ivarete_linea=0
                for t in l.tax_ids:
                    iva=True if t.tax_group_id.code=='iva' else False
                    ivap=t.amount/100 if t.tax_group_id.code=='iva' else ivap
                    if iva==True:
                        incluido=t.price_include
                        price_unit=l.price_unit/(1+ivap)
                    if incluido:
                        price_unit=l.price_unit
                        price_unit_notax=l.price_unit/(1+ivap)
                        ivaitem=(l.price_unit*valor_con_descuento)-(l.price_unit/(1+ivap))
                    else:
                        price_unit=l.price_unit*(1+ivap)
                        price_unit_notax=l.price_unit
                        ivaitem=(l.price_unit*valor_con_descuento)*ivap
                    exento=True if t.tax_group_id.code=='exento' else False
                    nosujeto=True if t.tax_group_id.code=='nosujeto' else False
                    retencion=True if t.tax_group_id.code=='retencion' else False
                    persepcion=True if t.tax_group_id.code=='persepcion' else False
                    isr=True if t.tax_group_id.code=='isr' else False

                    f.retencion+=((price_unit_notax*l.quantity*valor_con_descuento)*(t.amount/100)) if t.tax_group_id.code=='retencion' else 0
                    f.percepcion+=((price_unit_notax*l.quantity*valor_con_descuento)*(t.amount/100)) if t.tax_group_id.code=='persepcion' else 0
                    f.isr+=((price_unit_notax*l.quantity*valor_con_descuento)*(t.amount/100)) if t.tax_group_id.code=='isr' else 0
                    ivaperci_linea+=((price_unit_notax*l.quantity*valor_con_descuento)*(t.amount/100)) if t.tax_group_id.code=='persepcion' else 0
                    ivarete_linea+=((price_unit_notax*l.quantity*valor_con_descuento)*(t.amount/100)) if t.tax_group_id.code=='retencion' else 0
                    if t.fe_tributo_id:
                        tributos.append(t.fe_tributo_id.codigo)
                dic['precioUni']=round(price_unit_notax,4)
                if f._fe_esquema()._desde('2.0'):
                    # Campos por ítem que exige el schema v4 de NC/ND (antes no existían en el cuerpo).
                    dic['noGravado']=0
                    dic['ivaPerci']=round(ivaperci_linea,4)
                    # Con el IVA (tributo 20) detallado en "tributos", Hacienda exige totalIva = 0
                    # (probado contra apitest: de lo contrario rechaza con "CALCULO INCORRECTO").
                    dic['totalIva']=0 if '20' in tributos else round(ivaitem,4)
                    dic['ivaRete']=round(ivarete_linea,4)
                if iva or retencion or persepcion:
                    dic['ventaNoSuj']=0
                    dic['ventaExenta']=0
                    dic['ventaGravada']=round((price_unit_notax*l.quantity*valor_con_descuento),4)
                    dic['montoDescu']= round(price_unit_notax*l.quantity*descuento,4)
                    f.gravadas_linea_des+=dic['montoDescu']
                elif exento:
                    dic['ventaNoSuj']=0
                    dic['ventaExenta']=round((price_unit_notax*l.quantity*valor_con_descuento),4)
                    dic['ventaGravada']=0
                    dic['montoDescu']= round(price_unit_notax*l.quantity*descuento,4)
                    f.exentas_linea_des+=dic['montoDescu']
                elif nosujeto:
                    dic['ventaNoSuj']=round((price_unit_notax*l.quantity*valor_con_descuento),4)
                    dic['ventaExenta']=0
                    dic['ventaGravada']=0
                    dic['montoDescu']= round(price_unit_notax*l.quantity*descuento,4)
                    f.nosujetas_linea_des+=dic['montoDescu']
                else:
                    dic['ventaNoSuj']=0
                    dic['ventaExenta']=0
                    dic['ventaGravada']=0
                f.gravadas+=dic['ventaGravada']
                f.exentas+=dic['ventaExenta']
                f.nosujetas+=dic['ventaNoSuj']
                if len(tributos)>0:
                    dic['tributos']=tributos
                else:
                    dic['tributos']=None
                #dic['psv']=0
                #dic['noGravado']=0
                f.iva+=(round((price_unit_notax*l.quantity*valor_con_descuento)*(ivap),4))
                lista.append(dic)
                i+=1
            else:
                descuento_global+=(l.price_total*-1)
                iva=False
                exento=True
                nosujeto=False
                retencion=False
                persepcion=False
                for t in l.tax_ids:
                    iva=True if t.tax_group_id.code=='iva' else False
                    exento=True if t.tax_group_id.code=='exento' else False
                    nosujeto=True if t.tax_group_id.code=='nosujeto' else False
                    retencion=retencion or t.tax_group_id.code=='retencion'
                    persepcion=persepcion or t.tax_group_id.code=='persepcion'
                if iva or retencion or persepcion:
                    f.gravadas_des+=(l.price_subtotal*-1)
                elif exento:
                    f.exentas_des+=(l.price_subtotal*-1)
                elif nosujeto:
                    f.nosujetas_des+=(l.price_subtotal*-1)
                iva=False
                ivap=0
                exento=True
                nosujeto=False
                retencion=False
                persepcion=False
                isr=False
                tributos=[]
                price_unit=l.price_unit
                price_unit_notax=l.price_unit
                for t in l.tax_ids:
                    iva=True if t.tax_group_id.code=='iva' else False
                    ivap=t.amount/100 if t.tax_group_id.code=='iva' else ivap
                    if iva==True:
                        incluido=t.price_include
                        price_unit=price_unit/(1+ivap)
                    if incluido:
                        price_unit=l.price_unit
                        price_unit_notax=l.price_unit/(1+ivap)
                    else:
                        price_unit=l.price_unit*(1+ivap)
                        price_unit_notax=l.price_unit
                f.iva+=(round((price_unit_notax*l.quantity)*(ivap),4))
                f.iva_des+=(round((price_unit_notax*l.quantity*-1)*(ivap),4))
            
        return lista

    def get_resumen_nd(self):
        self.ensure_one()
        f=self
        resumen={}
        resumen['totalNoSuj']=round(f.nosujetas,2)
        resumen['totalExenta']=round(f.exentas,2)
        resumen['totalGravada']=round(f.gravadas,2)
        resumen['subTotalVentas']=round(f.nosujetas+f.exentas+f.gravadas,2)
        total=resumen['subTotalVentas']+f.iva
        resumen['descuNoSuj']=round(f.nosujetas_des,2)
        resumen['descuExenta']=round(f.exentas_des,2)
        resumen['descuGravada']=round(f.gravadas_des,2)
        resumen['totalDescu']=round(f.nosujetas_des+f.exentas_des+f.gravadas_des+f.exentas_linea_des+f.nosujetas_linea_des+f.gravadas_linea_des,2)
        #resumen['porcentajeDescuento']=round((resumen['totalDescu']/resumen['subTotalVentas'])*100,2)
        resumen['numPagoElectronico']=None
        tributos=[]
        for l in f.invoice_line_ids:
            for t in l.tax_ids:
                if t.fe_tributo_id:
                    if  t.fe_tributo_id.codigo!='0':
                            if not t.id in tributos:                            
                                tributos.append(t.id)
        if len(tributos)>0:
            tributosmh=[]
            for t in tributos:
                tmh={}
                tax=self.env['account.tax'].browse(t)
                tmh['codigo']=tax.fe_tributo_id.codigo
                tmh['descripcion']=tax.fe_tributo_id.name
                valor=0
                for l in f.line_ids:
                   if l.tax_line_id and l.tax_line_id.id==t:
                      valor=l.credit-l.debit if l.credit>l.debit else l.debit-l.credit
                tmh['valor']=round(valor,2)
                tributosmh.append(tmh)
            resumen['tributos']=tributosmh
        else:
            resumen['tributos']=None
        resumen['subTotal']=round(resumen['subTotalVentas']-resumen['descuNoSuj']-resumen['descuExenta']-resumen['descuGravada'],2)
        resumen['ivaPerci1']=round(f.percepcion,2)
        resumen['ivaRete1']=round(f.retencion*-1,2)
        resumen['reteRenta']=round(f.isr,2)
        resumen['montoTotalOperacion'] = round(resumen['subTotal'] + f.iva - abs(f.retencion or 0), 2)
        #resumen['totalNoGravado']=0
        #resumen['totalPagar']=round(resumen['montoTotalOperacion'],2)
        resumen['totalLetras']=numero_to_letras(round(resumen['montoTotalOperacion'],2))
        ##resumen['totalIva']=round(f.iva,2)
        #resumen['saldoFavor']=0
        if f.invoice_payment_term_id.fe_condicion_id:
            resumen['condicionOperacion']=int(f.invoice_payment_term_id.fe_condicion_id.codigo)
        else:
            resumen['condicionOperacion']=2
        if f._fe_esquema()._desde('2.0'):
            f._fe_resumen_nota_2_0(resumen)
        return resumen






##-----------------------------------------------------------------------------------------------------------------------------------------------------------
##   COMUNES
##-----------------------------------------------------------------------------------------------------------------------------------------------------------        
    

    
    def get_documento_relacionado(self):
        return None

    # def get_emisor(self):
    #     self.ensure_one()
    #     f=self
    #     emisor = {}
    #     emisor['nit'] = (f.company_id._fe_partner_emisor().nit or '').replace('-', '')
    #     emisor['nrc'] = (f.company_id._fe_partner_emisor().nrc or '').replace('-', '')
    #     emisor['nombre'] = f.company_id._fe_partner_emisor().name or ''
    #     emisor['codActividad'] = f.company_id._fe_partner_emisor().fe_actividad_id.codigo or ''
    #     emisor['descActividad'] = f.company_id._fe_partner_emisor().fe_actividad_id.name or ''
    #     emisor['nombreComercial'] = ''
    #     emisor['tipoEstablecimiento'] = f.company_id.fe_establecimiento_id.codigo or ''
    #     emisor['direccion'] = f.get_direccion(f.company_id._fe_partner_emisor()) or ''
    #     emisor['telefono'] = f.company_id._fe_partner_emisor().phone or ''
    #     emisor['correo'] = f.company_id._fe_partner_emisor().email or ''
    #     emisor['codEstableMH'] = f.caja_id.cod_estable_mh or ''
    #     emisor['codEstable'] = f.caja_id.cod_stable or ''
    #     emisor['codPuntoVentaMH'] = f.caja_id.cod_punto_venta_mh or ''
    #     emisor['codPuntoVenta'] = f.caja_id.cod_punto_venta or ''
    #     return emisor if emisor else None
    def get_emisor(self):
        self.ensure_one()
        f = self
        emisor = {}
        emisor['nit'] = (f.company_id._fe_partner_emisor().nit or '').replace('-', '')
        emisor['nrc'] = (f.company_id._fe_partner_emisor().nrc or '').replace('-', '')
        emisor['nombre'] = f.company_id._fe_partner_emisor().name or ''
        emisor['codActividad'] = f.company_id._fe_partner_emisor().fe_actividad_id.codigo or ''
        emisor['descActividad'] = f.company_id._fe_partner_emisor().fe_actividad_id.name or ''
        emisor['nombreComercial'] = ''
        es_2_0 = f._fe_esquema()._desde('2.0')
        if not es_2_0:
            # "Tipo de establecimiento (Emisor)" y los códigos "...MH" se eliminan en la Normativa v2.0 (Anexo VI).
            emisor['tipoEstablecimiento'] = f.company_id.fe_establecimiento_id.codigo or ''
        emisor['direccion'] = f.get_direccion(f.company_id._fe_partner_emisor()) or ''
        emisor['telefono'] = f.company_id._fe_partner_emisor().phone or ''
        emisor['correo'] = f.company_id._fe_partner_emisor().email or ''
        if not es_2_0:
            emisor['codEstableMH'] = f.caja_id.cod_estable_mh or ''
            emisor['codPuntoVentaMH'] = f.caja_id.cod_punto_venta_mh or ''
        emisor['codEstable'] = f.caja_id.cod_stable or ''
        emisor['codPuntoVenta'] = f.caja_id.cod_punto_venta or ''

        # convertir todos los valores vacíos '' en None
        emisor = {k: (v if v not in ['', None] else None) for k, v in emisor.items()}

        return emisor if any(emisor.values()) else None

    
    def get_direccion(self,partner):
        self.ensure_one()
        f=self
        direccion={}
        direccion['departamento']=partner.fe_municipio_id.departamento_id.code
        direccion['municipio']=partner.fe_municipio_id.codigo
        if f._fe_esquema()._desde('2.0'):
            direccion['distrito']=partner.fe_distrito_id.codigo
        direccion['complemento']=partner.street
        return direccion


        

    def get_otros(self):
        return None
    
    def get_terceros(self):
        return None

    def get_cuerpo(self):
        self.ensure_one()
        f=self
        if f.tipo_documento_id.codigo=='Factura':
            return f.get_cuerpo_fac()
        elif f.tipo_documento_id.codigo=='CCF':
            return f.get_cuerpo_ccf()
        else:
            return None


    


    def get_resumen(self):
        self.ensure_one()
        f=self
        if f.tipo_documento_id.codigo=='Factura':
            return f.get_resumen_fac()
        elif f.tipo_documento_id.codigo=='CCF':
            return f.get_resumen_ccf()
        else:
            return None


    def get_pagos(self, total_pagar=None):
            self.ensure_one()
            f=self
            lista=[]
            if f.payment_state=='paid':
                pagos=f.sudo().invoice_payments_widget and f.sudo().invoice_payments_widget['content'] or []
                for p in pagos:
                    payment=self.env['account.payment'].browse(p['account_payment_id'])
                    if payment:
                        l={}
                        l['codigo']=payment.journal_id.fe_formapago_ids.codigo
                        l['montoPago']=round(p['amount'],2)
                        l['referencia']=p['ref'][:40]
                        if l['codigo']!='01':
                            l['periodo']=1
                            l['plazo']='01'
                        else:
                            if f.move_type=='out_invoice':
                                l['periodo']=1
                                l['plazo']='01'
                        lista.append(l)
                #raise UserError(str(pagos))
            if f._fe_esquema()._desde('2.0'):
                # Normativa v2.0: "pagos" es obligatorio, también a crédito, y cada pago lleva los 5 campos
                # (codigo, montoPago, referencia, plazo, periodo). Con "pagos": null Hacienda rechaza el documento.
                if not lista:
                    condicion=f.invoice_payment_term_id.fe_condicion_id.codigo
                    dias=max([t.nb_days for t in f.invoice_payment_term_id.line_ids] or [0])
                    monto=total_pagar if total_pagar is not None else f.amount_total
                    a_credito=condicion!='1'
                    lista=[{
                        'codigo':'01',
                        'montoPago':round(monto,2),
                        'referencia':None,
                        'plazo':'01' if a_credito else None,
                        'periodo':(dias or 1) if a_credito else None,
                    }]
                for l in lista:
                    for k in ('referencia','plazo','periodo'):
                        l.setdefault(k,None)
            return lista if lista else None
        
    
    def get_pagos2(self):
            self.ensure_one()
            f=self
            if f.payment_state=='paid':
                lista=[]
                pagos=f.sudo().invoice_payments_widget and f.sudo().invoice_payments_widget['content'] or []
                for p in pagos:
                    payment=self.env['account.payment'].browse(p['account_payment_id'])
                    if payment:
                        l={}
                        l['codigo']=payment.journal_id.fe_formapago_ids.codigo
                        l['montoPago']=round(p['amount'],2)
                        l['referencia']=p['ref'][:40]
                        if l['codigo']!='01':
                            l['periodo']=1
                            l['plazo']='01'
                        else:
                            if f.move_type=='out_invoice':
                                l['periodo']=1
                                l['plazo']='01'
                        lista.append(l)
                raise UserError(str(lista))
                return lista
            else:
                return None
        
  

    def get_extension(self):
        self.ensure_one()
        f=self
        extension={}
        if f.entrega:
            extension['nombEntrega']=f.entrega
        if f.doc_entrega:
            extension['docuEntrega']=f.doc_entrega
        if f.recibe:
            extension['nombRecibe']=f.recibe
        if f.doc_recibe:
            extension['docuRecibe']=f.doc_recibe
        if f.observaciones:
            extension['observaciones']=f.observaciones
        if f.placa:
            extension['placaVehiculo']=f.placa
        if len(extension)==0:
            return None
        else:
            return extension
    

##-----------------------------------------------------------------------------------------------------------------------------------------------------------
##   FACTURA EXPORTACION
##-----------------------------------------------------------------------------------------------------------------------------------------------------------
    # def get_exp(self):
    #     self.ensure_one()
    #     f=self
    #     dic={}
    #     dic['identificacion']=f.get_identificacion_export()
    #     #dic['documentoRelacionado']=None
    #     dic['emisor']=f.get_emisor_export()
    #     dic['receptor']=f.get_receptor_export()
    #     dic['otrosDocumentos']=f.get_otros()
    #     dic['ventaTercero']=f.get_terceros()
    #     dic['cuerpoDocumento']=f.get_cuerpo_exp()
    #     dic['resumen']=f.get_resumen_exp()
    #     #dic['extension']=f.get_extension_exp()
    #     #dic['extension']=f.get_extension()
    #     dic['apendice']=None
    #     return dic
    def get_exp(self):
        self.ensure_one()
        f = self
        dic = {}
        errores = []
        errores_traceback = []

        def registrar_error(nombre, funcion, valor_por_defecto):
            try:
                return funcion()
            except Exception as e:
                errores.append(f"{nombre}: {str(e)}")
                errores_traceback.append(f"{nombre}:\n{traceback.format_exc()}")
                return valor_por_defecto

        dic['identificacion'] = registrar_error("Identificación", f.get_identificacion_export, {})
        # dic['documentoRelacionado'] = None  
        dic['emisor'] = registrar_error("Emisor", f.get_emisor_export, {})
        dic['receptor'] = registrar_error("Receptor", f.get_receptor_export, {})
        dic['otrosDocumentos'] = registrar_error("Otros Documentos", f.get_otros, [])
        dic['ventaTercero'] = registrar_error("Venta a Terceros", f.get_terceros, {})
        dic['cuerpoDocumento'] = registrar_error("Cuerpo del Documento", f.get_cuerpo_exp, [])
        dic['resumen'] = registrar_error("Resumen", f.get_resumen_exp, {})
        # dic['extension'] = registrar_error("Extensión", f.get_extension_exp, {})  # Comentado
        # dic['extension'] = registrar_error("Extensión", f.get_extension, {})  # Comentado
        dic['apendice'] = None

        if errores:
            mensaje = "⚠️ Errores al generar el DTE:\n"
            for error in errores:
                mensaje += f"- {error}\n"

            mensaje += "\n📋 Tracebacks:\n"
            for t in errores_traceback:
                mensaje += f"{t}\n"

            self.dte_gene_error = mensaje
        else:
            self.dte_gene_error = False

        return dic

    def get_emisor_export(self):
        self.ensure_one()
        f=self
        emisor={}
        emisor['nit']=f.company_id._fe_partner_emisor().nit.replace('-','')
        emisor['nrc']=f.company_id._fe_partner_emisor().nrc.replace('-','')
        emisor['nombre']=f.company_id._fe_partner_emisor().name
        emisor['codActividad']=f.company_id._fe_partner_emisor().fe_actividad_id.codigo
        emisor['descActividad']=f.company_id._fe_partner_emisor().fe_actividad_id.name
        emisor['nombreComercial']=None
        emisor['tipoEstablecimiento']=f.company_id.fe_establecimiento_id.codigo
        emisor['direccion']=f.get_direccion(f.company_id._fe_partner_emisor())
        emisor['telefono']=f.company_id._fe_partner_emisor().phone
        emisor['correo']=f.company_id._fe_partner_emisor().email
        emisor['codEstableMH']=f.caja_id.cod_estable_mh if f.caja_id.cod_estable_mh else None
        emisor['codEstable']=f.caja_id.cod_stable if f.caja_id.cod_stable else None
        emisor['codPuntoVentaMH']=f.caja_id.cod_punto_venta_mh if f.caja_id.cod_punto_venta_mh else None
        emisor['codPuntoVenta']=f.caja_id.cod_punto_venta if f.caja_id.cod_punto_venta else None
        if f.tipo_documento_id.fe_tipo_doc_id.codigo=='11':
            if f.sv_fe_tipo_itemexpor_id:
                emisor['tipoItemExpor']= int(f.sv_fe_tipo_itemexpor_id.codigo)
            if f.sv_fe_tipo_itemexpor_id:
                emisor['recintoFiscal'] = f.sv_fe_resinto_id.codigo
            else:
                emisor['recintoFiscal'] = None
            if f.sv_fe_regimen_id:
                emisor['regimen'] = f.sv_fe_regimen_id.codigo
            else:
                emisor['regimen'] = None
        #raise UserError(str(emisor))
        return emisor

    def get_identificacion_export(self):        
        self.ensure_one()
        f=self
        f.ensure_identificacion_data()
        identificacion={}
        identificacion['version']=f._fe_esquema().version
        identificacion['ambiente']=f.company_id.fe_ambiente_id.codigo
        identificacion['tipoDte']=f.tipo_documento_id.fe_tipo_doc_id.codigo
        identificacion['numeroControl']=f.control
        #identificacion['numeroControl']
        identificacion['codigoGeneracion']=f.uuid
        identificacion['tipoModelo']=1
        identificacion['tipoOperacion']=1
        
        identificacion['tipoContingencia']=None if not f.contingencia else int(f.contingencia.fe_contingencia_id.codigo)
        #identificacion['motivoContin']=None if not f.contingencia else int(f.contingencia.motivo)
        #identificacion['motivoContin']=None
        if not f.proforma:
            identificacion['fecEmi']=(f.date_confirm+timedelta(hours=-6)).strftime('%Y-%m-%d')
            identificacion['horEmi']=(f.date_confirm+timedelta(hours=-6)).strftime('%H:%M:%S')
        else:
            identificacion['fecEmi']=(datetime.now()+timedelta(hours=-6)).strftime('%Y-%m-%d')
            identificacion['horEmi']=(datetime.now()+timedelta(hours=-6)).strftime('%H:%M:%S')
        identificacion['tipoMoneda']='USD'      
        identificacion['motivoContigencia'] = None  
        return identificacion

    def get_receptor_export(self):
        self.ensure_one()
        f=self
        receptor={}
        if f.partner_id.nit and f.partner_id.nit != "NA":
            receptor['tipoDocumento'] = '36'
            receptor['numDocumento'] = f.partner_id.nit
        elif f.partner_id.dui and f.partner_id.dui != "NA":
            receptor['tipoDocumento'] = '13'
            receptor['numDocumento'] = f.partner_id.dui
        elif f.partner_id.otrodoc and f.partner_id.otrodoc != "NA":
            receptor['tipoDocumento'] = '37'
            receptor['numDocumento'] = f.partner_id.otrodoc
        elif f.partner_id.pasaporte and f.partner_id.pasaporte != "NA":
            receptor['tipoDocumento'] = '03'
            receptor['numDocumento'] = f.partner_id.pasaporte
        elif f.partner_id.carnet_residente and f.partner_id.carnet_residente != "NA":
            receptor['tipoDocumento'] = '02'
            receptor['numDocumento'] = f.partner_id.carnet_residente
        else:
            receptor['tipoDocumento'] = None
            receptor['numDocumento'] = None

        if f.partner_id.comercial:
            receptor['nombreComercial']=f.partner_id.comercial
        else:
            receptor['nombreComercial'] = None
                
        receptor['nombrePais'] = f.partner_id.country_id.name
        receptor['codPais'] = f.partner_id.country_id.fe_codigo
        receptor['tipoPersona'] = int(f.partner_id.fe_tipo_persona_id.codigo )  
        receptor['complemento']= f.partner_id.street
        receptor['nombre']=f.partner_id.name
        receptor['descActividad']=f.partner_id.fe_actividad_id.name
    
        receptor['telefono']=f.partner_id.phone
        receptor['correo']=f.partner_id.email
        return receptor

          
    def get_cuerpo_exp(self):
        self.ensure_one()
        f=self
        f.gravadas=0
        f.exentas=0
        f.nosujetas=0
        f.gravadas_des=f.extra_discount
        f.exentas_des=0
        f.nosujetas_des=0
        f.gravadas_linea_des=0
        f.exentas_linea_des=0
        f.nosujetas_linea_des=0
        f.retencion=0
        f.percepcion=0
        f.isr=0
        f.iva=0
        lista=[]
        exportacion = 0
        i=1
        incluido=False
        descuento_global=0.0
        for l in f.invoice_line_ids:
            if l.price_total>0:
                dic={}
                dic['numItem']=i
                #if l.product_id and l.product_id.fe_tipo_item_id:
                    #dic['tipoItem']=int(l.product_id.fe_tipo_item_id.codigo)
                #else:
                    #dic['tipoItem']=1
                #dic['numeroDocumento']=None
                dic['cantidad']=l.quantity
                dic['codigo']=l.product_id.default_code
                #dic['codTributo']=None
                if l.product_uom_id.fe_unidad_id:
                    dic['uniMedida']=int(l.product_uom_id.fe_unidad_id.codigo)
                else:
                    dic['uniMedida']=59
                dic['descripcion']=l.name
                dic['precioUni']=round(l.price_unit,6)

                descuento=l.discount/100
                valor_con_descuento=1-descuento
                
                dic['montoDescu']=(l.price_unit*l.quantity*descuento)
                iva=False
                ivap=0
                ivaitem=0
                price_unit_notax=0
                exento=True
                nosujeto=False
                retencion=False
                persepcion=False
                isr=False
                tributos=[]
                price_unit=l.price_unit
                
                for t in l.tax_ids:
                    iva=True if t.tax_group_id.code=='iva' else False
                    ivap=t.amount/100 if t.tax_group_id.code=='iva' else ivap
                    if iva==True:
                        incluido=t.price_include
                        price_unit=price_unit/(1+ivap)
                    if incluido:
                        price_unit=l.price_unit
                        price_unit_notax=l.price_unit/(1+ivap)
                        ivaitem=(l.price_unit*valor_con_descuento)-(l.price_unit/(1+ivap))
                    else:
                        price_unit=l.price_unit*(1+ivap)
                        price_unit_notax=l.price_unit
                        ivaitem=(l.price_unit*valor_con_descuento)*ivap
                    exento=True if t.tax_group_id.code=='exento' else False
                    nosujeto=True if t.tax_group_id.code=='nosujeto' else False
                    retencion=True if t.tax_group_id.code=='retencion' else False
                    persepcion=True if t.tax_group_id.code=='persepcion' else False
                    isr=True if t.tax_group_id.code=='isr' else False

                    f.retencion+=((price_unit_notax*l.quantity*valor_con_descuento)*(t.amount/100)) if t.tax_group_id.code=='retencion' else 0
                    f.percepcion+=((price_unit_notax*l.quantity*valor_con_descuento)*(t.amount/100)) if t.tax_group_id.code=='persepcion' else 0
                    f.isr+=((price_unit_notax*l.quantity*valor_con_descuento)*(t.amount/100)) if t.tax_group_id.code=='isr' else 0
                    if t.fe_tributo_id:
                        if  t.fe_tributo_id.codigo!='20':
                            tributos.append(t.fe_tributo_id.codigo)
        
                    #dic['ventaNoSuj']=0
                    #dic['ventaExenta']=0
                    dic['ventaGravada']=round((price_unit*l.quantity*valor_con_descuento)*(1),6)
                    dic['precioUni']=round(price_unit,6)
                    f.gravadas_linea_des+=dic['montoDescu']
                    f.gravadas+=dic['ventaGravada']
                
            
                #f.nosujetas+=dic['ventaNoSuj']
                if len(tributos)>0:
                    dic['tributos']=tributos
                else:
                    dic['tributos']=None
                #dic['psv']=0
                dic['noGravado']=0

                lista.append(dic)
                i+=1
            else:
                descuento_global+=l.price_subtotal
                iva=False
                exento=True
                nosujeto=False
                retencion=False
                persepcion=False
                for t in l.tax_ids:
                    iva=True if t.tax_group_id.code=='iva' else False
                    exento=True if t.tax_group_id.code=='exento' else False
                    nosujeto=True if t.tax_group_id.code=='nosujeto' else False
                    retencion=retencion or t.tax_group_id.code=='retencion'
                    persepcion=persepcion or t.tax_group_id.code=='persepcion'
                if iva or retencion or persepcion:
                    f.gravadas_des+=(l.price_total*-1)
                elif exento:
                    f.gravadas_des+=(l.price_total*-1)
                elif nosujeto:
                    f.gravadas_des+=(l.price_total*-1)
                else:
                    f.gravadas_des+=(l.price_total*-1)
            
        return lista
    
    def get_extension_exp(self):
        self.ensure_one()
        f=self
        extension={}
        if f.entrega:
            extension['nombEntrega']=f.entrega
        if f.doc_entrega:
            extension['docuEntrega']=f.doc_entrega
        if f.recibe:
            extension['nombRecibe']=f.recibe
        if f.doc_recibe:
            extension['docuRecibe']=f.doc_recibe
        if f.observaciones:
            extension['observaciones']=f.observaciones
        if f.placa:
            extension['placaVehiculo']=f.placa
        if len(extension)==0:
            return None
        else:
            return extension

    def get_resumen_exp(self):
        self.ensure_one()
        f=self
        resumen={}
        #resumen['totalNoSuj']=round(f.nosujetas,2)
        #resumen['totalExenta']=round(f.exentas,2)
        resumen['totalGravada']=round(f.gravadas,2)
        #resumen['subTotalVentas']=round(f.nosujetas+f.exentas+f.gravadas,2)
        #resumen['descuNoSuj']=round(f.nosujetas_des,2)
        #resumen['descuExenta']=round(f.exentas_des,2)
        #resumen['descuGravada']=round(f.gravadas_des,2)
        resumen['porcentajeDescuento'] = 0
        resumen['totalDescu']=round(f.gravadas_des+f.gravadas_linea_des,2)
        #resumen['totalDescu']=round(f.nosujetas_des+f.exentas_des+f.gravadas_des,2)
        resumen['porcentajeDescuento']=round((resumen['totalDescu']/resumen['totalGravada'])*100,2)
        tributos=[]
        for l in f.invoice_line_ids:
            for t in l.tax_ids:
                if t.fe_tributo_id:
                    if  t.fe_tributo_id.codigo!='20':
                        if not t.fe_tributo_id.codigo in tributos:
                            tributos.append(t.fe_tributo_id.codigo)

        #resumen['tributos']=tributos
        #resumen['subTotal']=round(resumen['subTotalVentas']-resumen['totalDescu'],2)

        #resumen['ivaRete1']=round(f.retencion,2)
        #resumen['reteRenta']=round(f.isr,2)
        resumen['observaciones']=f.observaciones
        
        resumen['totalNoGravado']=0
       
       
        #resumen['porcentajeDescuento'] = 
        if f.invoice_incoterm_id:
            resumen['codIncoterms'] = f.invoice_incoterm_id.fe_incoterm_id.codigo
        else:
            resumen['codIncoterms'] = None
        #resumen['totalIva']=round(f.iva,2)
        #resumen['saldoFavor']=0
        if f.invoice_payment_term_id.fe_condicion_id:
            resumen['condicionOperacion']=int(f.invoice_payment_term_id.fe_condicion_id.codigo)
        else:
            resumen['condicionOperacion']=2
        resumen['pagos']=f.get_pagos(resumen.get('totalPagar'))
        resumen['numPagoElectronico']=None
        resumen['flete']= f.flete
        resumen['descuento']=f.gravadas_des
        resumen['seguro']= f.sv_fe_seguro
        resumen['montoTotalOperacion']=round(resumen['totalGravada']-resumen['descuento'],2)
        resumen['descIncoterms'] = f.invoice_incoterm_id.name
        resumen['totalPagar']=round(resumen['montoTotalOperacion']+f.flete+f.sv_fe_seguro,2)
        resumen['totalLetras']=numero_to_letras(round(resumen['totalPagar'],2))
        #resumen['codIncoterms']= f.
        #raise UserError(str(f.gravadas_des))
        return resumen        

    doc_json_formateado = fields.Char(string="Vista JSON", compute="compute_json_format", store=False)

    @api.depends('doc_json')
    def compute_json_format(self):
        for rec in self:
            try:
                json_obj = json.loads(rec.doc_json or "{}")
                rec.doc_json_formateado = json.dumps(json_obj, indent=4, ensure_ascii=False)
            except Exception:
                rec.doc_json_formateado = "Contenido JSON inválido"
    


    # Ligado a la posición fiscal de la factura (no a la del cliente): es la que
    # usa line._get_computed_taxes() para mapear impuestos, y así asignarlo desde
    # el tipo de documento no sobrescribe la posición fiscal del cliente.
    fiscal_positios_copy = fields.Many2one('account.fiscal.position', related='fiscal_position_id', readonly=False, string='Posición Fiscal', help="La posición fiscal se utiliza para adaptar los impuestos y cuentas fiscales según las características del cliente (por ejemplo, exento de IVA).")
    


   
    def _sv_actualizar_impuestos_fpos(self):
        """Recalcula precios, impuestos y cuentas de las líneas según la
        posición fiscal, para usar dentro de un onchange.

        En Odoo 19 action_update_fpos_values() abre _sync_dynamic_lines, que
        crea en base de datos las líneas de impuesto/plazo de pago. En un
        onchange la factura aún no existe (NewId), así que esas líneas se
        insertaban sin move_id ("Missing required value ... move_id").
        Aquí se hace lo mismo que hacía la versión 18: solo recalcular."""
        for move in self:
            lines_to_recompute = self.env['account.move.line']
            for line in move.invoice_line_ids:
                if line.display_type in ('line_section', 'line_note'):
                    continue
                if not line.price_unit:
                    lines_to_recompute |= line
                    continue
                new_taxes = line._get_computed_taxes()
                if line.tax_ids.filtered('price_include') != new_taxes.filtered('price_include'):
                    line.price_unit = line.product_id._get_tax_included_unit_price_from_price(
                        line.price_unit,
                        line.tax_ids,
                        fiscal_position=move.fiscal_position_id,
                        product_taxes_after_fp=new_taxes,
                    )
            lines_to_recompute._compute_price_unit()
            move.invoice_line_ids._compute_tax_ids()
            move.line_ids._compute_account_id()

    @api.onchange('tipo_documento_id', 'partner_id', 'caja_id', 'invoice_line_ids.product_id')
    def cambiar_impuesto(self):
        # Se asigna fiscal_position_id directamente: en un onchange asignar el
        # related (fiscal_positios_copy) solo cambia su caché y no llega a
        # fiscal_position_id hasta guardar, y los impuestos se mapean con este.
        for r in self:
            if r.tipo_documento_id.fe_tipo_posicion_fiscal_id and not r._fe_ordenes_pos():
                r.fiscal_position_id = r.tipo_documento_id.fe_tipo_posicion_fiscal_id
                r._sv_actualizar_impuestos_fpos()
                r.camabiar_doc(trigger='fiscal')
            elif r.partner_id.property_account_position_id.id and not r._fe_ordenes_pos():
                r.fiscal_position_id = r.partner_id.property_account_position_id
                r._sv_actualizar_impuestos_fpos()
                r.camabiar_doc(trigger='partner')
            else:
                r.fiscal_position_id = False


    @api.onchange('invoice_line_ids.product_id', 'fiscal_positios_copy')
    def actulizar_impuesto(self):
        for r in self:
            if r.fiscal_positios_copy and not r._fe_ordenes_pos():
                r._sv_actualizar_impuestos_fpos()


    @api.depends('fiscal_positios_copy', 'caja_id')
    @api.onchange('fiscal_positios_copy', 'caja_id', 'partner_id')
    def camabiar_doc(self, trigger=None):
       
        FiscalDoc = self.env["odoosv.fiscal.document"]

        for r in self:
            if not r.tipo_documento_id:
                if trigger in ('fiscal', 'partner'):
                    doc = FiscalDoc.browse()
                    if r.fiscal_positios_copy and r.caja_id and not r._fe_ordenes_pos():
                        doc = FiscalDoc.search([
                            ("fe_tipo_posicion_fiscal_id", "=", r.fiscal_positios_copy.id),
                            ("caja_id", "=", r.caja_id.id)
                        ], limit=1)

                    if doc:
                        r.tipo_documento_id = doc.id
                    elif not r.tipo_documento_id:
                        r.tipo_documento_id = False
                    else:
                        pass
                else:
                    continue

    @api.onchange('uuid')
    def monitorizar_uuid(self):
        for r in self:
            if r.uuid:
                r.message_notify(body=f"El UUID ha sido establecido a: {r.uuid}")
    @api.onchange('sello')
    def monitorizar_sello(self):
        for r in self:
            if r.sello:
                r.message_notify(body=f"El Sello ha sido establecido.")
    @api.onchange('control')
    def monitorizar_control(self):
        for r in self:
            if r.control:
                r.message_notify(body=f"El Numero de Control ha sido establecido a: {r.control}")
