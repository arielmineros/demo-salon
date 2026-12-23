import json
import logging
import uuid
from datetime import datetime,timedelta
from odoo import api, models, _
from odoo.exceptions import UserError
_logger = logging.getLogger(__name__)
from .dte_json import dumps_dte
from .numletras import numero_to_letras



class sv_fe_move_picking(models.Model):
    _inherit='stock.picking'


    def get_json(self):
        for r in self:
            return json.loads(r.doc_json)

    @api.depends('sello','dte_estado')
    def get_qr(self):
        for r in self:
            res=''
            #if r.move_type in ('out_invoice','out_refund','in_invoice','in_refound',''):
            ambiente='00'
            if r.fe_ambiente_id:
                ambiente=r.fe_ambiente_id.codigo
            else:
                ambiente=r.company_id.fe_ambiente_id.codigo
            res='https://admin.factura.gob.sv/consultaPublica%3Fambiente='+ambiente+'%26codGen='+r.uuid+'%26fechaEmi='+(r.date_confirm+timedelta(hours=-6)).strftime('%Y-%m-%d')
            #res='https://admin.factura.gob.sv/consultaPublica?ambiente=01&codGen='+r.uuid+'&echaEmi='+(r.date_confirm).strftime('%Y-%m-%d')
            r.dte_qr=res

    
    def solo_imprimir(self):
        self.ensure_one()
        self.generar_solo_fe()
        return self.env.ref('sv_fe.dte_report_picking').report_action(self)

    def generar_solo_fe(self):
        self.ensure_one()
        f=self
        f._fe_resolver_esquema()
        if not f.date_confirm:
            f.date_confirm=datetime.now()
        firma={}
        firma['nit']=f.company_id._fe_partner_emisor().nit.replace('-','')
        firma['passwordPri']=f.company_id.fe_ambiente_id.llave_privada
        firma['dteJson']=f.get_nr()
        #f.doc_numero=f.control
        encabezado = {"content-type": "application/JSON","User-Agent":"Odoo/16"}
        json_datos = dumps_dte(firma)
        json_datos_cliente = dumps_dte(firma['dteJson'])
        f.doc_json=json_datos_cliente
        
    def _fe_preparar_envio(self, contingencia=None):
        self.ensure_one()
        f=self
        f._fe_resolver_esquema()

        if not contingencia:
            f.fe_transmision_id=self.env.ref('sv_fe.svfe_transmision_1').id
            f.fe_ambiente_id=f.company_id.fe_ambiente_id.id
        else:
            f.fe_transmision_id=self.env.ref('sv_fe.svfe_transmision_2').id
        f.date_confirm=datetime.now()
        if not f.partner_id:
            f.partner_id=f.company_id.partner_id.id
        if not f.partner_id.nit:
            raise UserError(_('El cliente no tiene NIT'))
        if not f.partner_id.nrc:
            raise UserError(_('El cliente no tiene NRC'))

        firma={}
        firma['nit']=f._fe_nit_emisor()
        firma['passwordPri']=f.company_id.fe_ambiente_id.llave_privada
        firma['dteJson']=f.get_nr()
        f.doc_json = dumps_dte(firma['dteJson'])
        return dumps_dte(firma)

    def generar_fe(self,contingencia=False):
        self.ensure_one()
        self._fe_transmitir_sync(contingencia or None)

    def revertir_fe(self):
        self.ensure_one()
        self._fe_invalidar_sync()

    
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
        emisor['codEstableMH']=None
        emisor['codEstable']=None
        emisor['codPuntoVentaMH']=None
        emisor['codPuntoVenta']=None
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
            dic['montoIva']=0
        dic['codigoGeneracionR']=None
        if f.partner_id.nrc and f.partner_id.nrc=='NA' or f.tipo_documento_id.fe_tipo_doc_id.codigo == '11':
                if  f.tipo_documento_id.fe_tipo_doc_id.codigo == '11':
                    dic['tipoDocumento']='37'
                    dic['numDocumento']=f.partner_id.nrc.replace('-','')
        else:
            if f.partner_id.nit:
                dic['tipoDocumento']='36'
                dic['numDocumento']=f.partner_id.nit.replace('-','')
            elif f.partner_id.dui:
                dic['tipoDocumento']='13'
                dic['numDocumento']=f.partner_id.dui.replace('-','')
            else:
                dic['tipoDocumento']=''
                dic['numDocumento']=''
        dic['nombre']=f.partner_id.name
        dic['telefono']=f.partner_id.phone
        dic['correo']=f.partner_id.email
        
        return dic
    

    def get_motivo_reve(self):
        self.ensure_one()
        f=self
        dic={}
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
        #resumen['totalNoSuj']=round(f.nosujetas,2)
        #resumen['totalExenta']=round(f.exentas,2)
        #resumen['totalGravada']=round(f.gravadas,2)
        #resumen['subTotalVentas']=round(f.nosujetas+f.exentas+f.gravadas,2)
        #resumen['descuNoSuj']=round(f.nosujetas_des,2)
        #resumen['descuExenta']=round(f.exentas_des,2)
        #resumen['descuGravada']=round(f.gravadas_des,2)
        #resumen['totalDescu']=round(f.nosujetas_des+f.exentas_des+f.gravadas_des,2)
        #resumen['porcentajeDescuento']=round((resumen['totalDescu']/resumen['subTotalVentas'])*100,2)
        tributos=[]
        #resumen['tributos']=tributos
        #resumen['subTotal']=round(resumen['subTotalVentas']-resumen['totalDescu'],2)
        #resumen['ivaRete1']=round(f.retencion,2)
        #resumen['reteRenta']=round(f.isr,2)
        #resumen['montoTotalOperacion']=round(resumen['subTotal'],2)
        #resumen['totalNoGravado']=0
        #resumen['totalPagar']=round(resumen['montoTotalOperacion']-resumen['ivaRete1']-resumen['reteRenta'],2)
        #resumen['totalLetras']=numero_to_letras(round(resumen['totalPagar'],2))
        #resumen['totalIva']=round(f.iva,2)
        #resumen['saldoFavor']=0
        #if f.invoice_payment_term_id.fe_condicion_id:
        #    resumen['condicionOperacion']=int(f.invoice_payment_term_id.fe_condicion_id.codigo)
        #else:
        #    resumen['condicionOperacion']=2
        #resumen['pagos']=f.get_pagos()
        #resumen['numPagoElectronico']=None
        return resumen        




##-----------------------------------------------------------------------------------------------------------------------------------------------------------
##   NOTA DE REMISION
##-----------------------------------------------------------------------------------------------------------------------------------------------------------        
    def get_nr(self):
        self.ensure_one()
        f=self
        dic={}
        try:
            dic['identificacion']=f.get_identificacion_nr()
        except Exception as e:
            raise UserError(_('Error al obtener la identificacion del documento: %s') % (str(e)))
        try:
            dic['emisor']=f.get_emisor_nr()
            dic['receptor']=f.get_receptor_nr()
            dic['cuerpoDocumento']=f.get_cuerpo_nr()
            dic['documentoRelacionado']=None
            dic['extension']=None
            dic['resumen']=f.get_resumen_nr()
            dic['apendice']=None
            dic['ventaTercero']=None
        except Exception as e:
            raise UserError(_('Error al obtener el emisor, receptor, cuerpo o resumen del documento: %s') % (str(e)))
        f._fe_validar_receptor_json(dic)
        return dic

    def get_emisor_nr(self):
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
        emisor['codEstableMH']=None
        emisor['codEstable']=None
        emisor['codPuntoVentaMH']=None
        emisor['codPuntoVenta']=None
        return emisor
    
    def get_identificacion_nr(self):        
        self.ensure_one()
        f=self
        if not f.uuid:
            f.uuid=str(uuid.uuid4()).upper()
            if f.tipo_documento_id.sequencia_id:
                f.control=f.tipo_documento_id.sequencia_id.next_by_id()
            else:
                f.control=f.tipo_documento_id.fe_tipo_doc_id.sequencia_id.next_by_id()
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
        identificacion['tipoContingencia']=None
        identificacion['motivoContin']=None
        identificacion['fecEmi']=(f.date_confirm+timedelta(hours=-6)).strftime('%Y-%m-%d')
        identificacion['horEmi']=(f.date_confirm+timedelta(hours=-6)).strftime('%H:%M:%S')
        identificacion['tipoMoneda']='USD'        
        return identificacion

    def get_receptor_nr(self):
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
            receptor['nombreComercial']=f.partner_id.name
            receptor['direccion']=f.get_direccion(f.partner_id)
            receptor['telefono']=f.partner_id.phone
            receptor['correo']=f.partner_id.email
            receptor['bienTitulo']=f.fe_remision_id.codigo
            return receptor
        else:
            return None

    def get_cuerpo_nr(self):
        self.ensure_one()
        f=self
        lista=[]
        i=1
        f.monto_total=0
        for l in f.move_ids:
            dic={}
            dic['numItem']=i
            if l.product_id and l.product_id.fe_tipo_item_id:
                dic['tipoItem']=int(l.product_id.fe_tipo_item_id.codigo)
            else:
                dic['tipoItem']=1
            dic['cantidad']=l.quantity
            dic['codigo']=l.product_id.default_code if l.product_id.default_code else 'NA'
            if l.product_uom.fe_unidad_id:
                dic['uniMedida']=int(l.product_uom.fe_unidad_id.codigo)
            else:
                dic['uniMedida']=59
            dic['numeroDocumento']=None
            dic['descripcion']=l.name
            dic['precioUni']=round(l.price_unit,6)
            dic['tributos']=None
            dic['ventaNoSuj']=0
            dic['ventaExenta']=0
            dic['ventaGravada']=0
            dic['codTributo']=None
            dic['montoDescu']= 0
            f.monto_total+=round(l.price_unit*l.quantity,6)

            #descuento=l.discount/100
            #valor_con_descuento=1-descuento
            
            #dic['montoDescu']=(l.price_unit*l.quantity*descuento)
            iva=False
            ivap=0
            exento=True
            nosujeto=False
            retencion=False
            persepcion=False
            isr=False
            tributos=[]
            
            
            lista.append(dic)
            i+=1
        return lista

    def get_resumen_nr(self):
        self.ensure_one()
        f=self
        resumen={}
        resumen['totalNoSuj']=0
        resumen['totalExenta']=0
        resumen['totalGravada']=0
        resumen['subTotalVentas']=0
        #total=resumen['subTotalVentas']+f.iva
        resumen['descuNoSuj']=0
        resumen['descuExenta']=0
        resumen['descuGravada']=0
        #resumen['descu']=0
        resumen['totalDescu']=0
        resumen['porcentajeDescuento']=0
        
        resumen['subTotal']=round(f.monto_total,2)
        #resumen['ivaPerci1']=round(f.percepcion,2)
        #resumen['ivaRete1']=round(f.retencion,2)
        #resumen['reteRenta']=round(abs(f.isr),2)
        resumen['montoTotalOperacion']=round(f.monto_total,2)
        #resumen['totalCompra']=round(f.nosujetas,2)
        #resumen['totalPagar']=round(resumen['totalCompra']-resumen['reteRenta'],2)
        resumen['totalLetras']=numero_to_letras(round(f.monto_total,2))
        ##resumen['totalIva']=round(f.iva,2)
        resumen['tributos']=None
        #resumen['observaciones']=f.observaciones
        #if f.invoice_payment_term_id.fe_condicion_id:
        #    resumen['condicionOperacion']=int(f.invoice_payment_term_id.fe_condicion_id.codigo)
        #else:
        #    resumen['condicionOperacion']=2
        return resumen







##-----------------------------------------------------------------------------------------------------------------------------------------------------------
##   COMUNES
##-----------------------------------------------------------------------------------------------------------------------------------------------------------        
    

    def get_emisor(self):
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
        emisor['codEstableMH']=None
        emisor['codEstable']=None
        emisor['codPuntoVentaMH']=None
        emisor['codPuntoVenta']=None
        
        return emisor
    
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




    
    

    def get_pagos(self):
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
    

    def enviarcorreo(self):
        self.ensure_one()
        if self.sello:
            template = []
            template= self.env['mail.template'].search([('codigo','=','DTE-TMPL-NOTA-REMISION')])
          
            if len(template) >0:
                template.send_mail(self.id,force_send=True)

    def enviarcorreoreversion(self):
        self.ensure_one()
        if self.reversion_sello:
            template = []
            template= self.env['mail.template'].search([('codigo','=','DTE-TMPL-NOTA-REMISION-RETENCION')])
            if len(template) >0:
                template.send_mail(self.id,force_send=True)
    def enviar_correo_dte(self):
        if self.reversion_sello:
            self.enviarcorreoreversion()
        else:
            self.enviarcorreo()
        return 
    def get_json_completo(self):
        datosjson=json.loads(self.doc_json)
        datosjson['documento'] = self.doc_firmado
        datosjson['selloRecepcion'] = self.sello
        stringjson = json.dumps(datosjson)
        return stringjson