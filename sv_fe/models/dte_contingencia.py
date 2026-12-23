import json
import logging
import uuid
from datetime import datetime,timedelta
from odoo import api, fields, models,_
from odoo.exceptions import UserError

from .mh_client import MHError
_logger = logging.getLogger(__name__)


class sv_fe_contingencia(models.Model):
    _name='sv_fe.contingencia_ocurrencia'
    name=fields.Char("Nombre",default='Nuevo', store=True)
    doc_json=fields.Text("Doc JSON",copy=False)
    doc_firmado=fields.Text("Doc. Firmado",copy=False)
    doc_sellado=fields.Text("Doc. Sellado",copy=False)
    doc_respuesta=fields.Text("Respuesta",copy=False)
    company_id=fields.Many2one(comodel_name='res.company',string="Empresa")
    uuid=fields.Char("Codigo de Generacion",copy=False)
    sello=fields.Char("Sello",copy=False)
    control=fields.Char("Numero de control",copy=False)
    partner_id=fields.Many2one(comodel_name='res.partner',string="Cliente")
    invoice_date=fields.Datetime("Fecha de la factura")
    responsable=fields.Char("Responsable")
    responsable_doc=fields.Char("Numero de documento")
    responsable_tel=fields.Char("Numero de telefono")
    fecha=fields.Datetime("Fecha")

    state = fields.Selection([
        ('draft', 'Borrador'),
        ('published', 'Publicado'),
    ], string='Estado', default='draft', tracking=True)

    
    #Motivo
    fecha1=fields.Datetime("Inicio")
    fecha2=fields.Datetime("Finalizacion")
    motivo=fields.Char("Motivo")
    name=fields.Char("NUMERO", default='Nuevo', store=True)
    name_doc=fields.Char("NUMERO", default='Nuevo', store=True)
    dte_estado=fields.Char("Estado del DTE")
    dte_error=fields.Char("Estado del DTE")


    fe_contingencia_id=fields.Many2one(comodel_name='sv_fe.contingencia',string='Tipo de contingencia')
    
    #documentos
    dte_ids=fields.Many2many(comodel_name="account.move",string="DTEs")
    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', 'Nuevo') == 'Nuevo':
                vals['name'] = self.env['ir.sequence'].next_by_code('contingencia_secuencia') or '/'
        return super().create(vals_list)
    def copy(self, default=None):
        default = dict(default or {})
        default['name'] = self.env['ir.sequence'].next_by_code('contingencia_secuencia') or '/'
        return super().copy(default)

    def action_publicar(self):
        for record in self:
            record.state = 'published'
        

    def action_borrador(self):
        for record in self:
            record.state = 'draft'
        
            
    def get_name(self):
        for r in self:
            if r.control:
                r.name=r.control
            else:
                r.name='-'
    
    def send_dtes(self):
        """Encola la transmisión (modelo contingencia) de los DTE sin sello."""
        self.ensure_one()
        pendientes = self.dte_ids.filtered(lambda d: not d.sello)
        errores = []
        for dte in pendientes:
            try:
                with self.env.cr.savepoint():
                    dte._fe_encolar_transmision(contingencia=self)
            except UserError as e:
                errores.append('%s: %s' % (dte.name or _('Factura sin nombre'), e))
        return pendientes._fe_notificacion_encolado(_('Transmisión de DTE en contingencia'), errores)


    def contingencia_fe(self):
        self.ensure_one()
        f=self
        company=f.company_id or f.dte_ids[:1].company_id
        ambiente=company.fe_ambiente_id
        firma={}
        firma['nit']=(company._fe_partner_emisor().nit or '').replace('-','')
        firma['passwordPri']=ambiente.llave_privada
        firma['dteJson']=f.get_contigencia()
        f.doc_json=json.dumps(firma['dteJson'])
        cliente=ambiente._fe_cliente_mh()
        try:
            f.doc_firmado=cliente.firmar(json.dumps(firma))
            dic={}
            dic['ambiente']=ambiente.codigo
            dic['idEnvio']=f.id+100000
            dic['version']=f._fe_esquema()._version_transmision()
            dic['documento']=f.doc_firmado
            dic['codigoGeneracion']=f.uuid
            texto, respuesta = cliente.contingencia(dic)
        except MHError as e:
            raise UserError(_('No se pudo transmitir el evento de contingencia: %s', e)) from e
        f.doc_respuesta=texto
        f.dte_estado=respuesta.get('estado')
        if f.dte_estado=='RECIBIDO':
            f.sello=respuesta.get('selloRecibido')
        else:
            f.dte_estado='RECHAZADO'
            f.dte_error=str(respuesta.get('observaciones'))


##-----------------------------------------------------------------------------------------------------------------------------------------------------------
##   Contingencia
##-----------------------------------------------------------------------------------------------------------------------------------------------------------
    def _fe_esquema(self):
        self.ensure_one()
        company=self.company_id or self.dte_ids[:1].company_id
        if not company.fe_normativa_id:
            raise UserError(_("La empresa %s no tiene configurada la normativa FE.", company.name))
        return self.env['sv_fe.esquema_dte']._vigente('contingencia', company.fe_normativa_id)

    def get_contigencia(self):
        self.ensure_one()
        f=self
        dic={}
        dic['identificacion']=f.get_identificacion_ct()
        dic['emisor']=f.get_emisor_ct()
        dic['detalleDTE']=f.get_documento_ct()
        dic['motivo']=f.get_motivo_ct()

       
        return dic



    def get_emisor_ct(self):
        self.ensure_one()
        f=self
        emisor={}
        emisor['nit']=f.company_id._fe_partner_emisor().nit.replace('-','')
        emisor['nombre']=f.company_id._fe_partner_emisor().name
        emisor['nombreResponsable']=f.responsable
        emisor['tipoDocResponsable']='13'
        emisor['numeroDocResponsable']=f.responsable_doc
        emisor['tipoEstablecimiento']=f.company_id.fe_establecimiento_id.codigo
        emisor['telefono']=f.company_id._fe_partner_emisor().phone
        emisor['correo']=f.company_id._fe_partner_emisor().email
        if f._fe_esquema()._desde('2.0'):
            caja=f.dte_ids[:1].caja_id
            emisor['codEstableMH']=caja.cod_estable_mh or None
            emisor['codPuntoVentaMH']=caja.cod_punto_venta_mh or None
        else:
            emisor['codEstableMH']=None
            #emisor['codEstable']=None
            #emisor['codPuntoVentaMH']=None
            emisor['codPuntoVenta']=None
        return emisor

    def get_identificacion_ct(self):        
        self.ensure_one()
        f=self
        #if not f.dte_ids.reversion_uuid:
        #    f.dte_ids.reversion_uuid=str(uuid.uuid4()).upper()
        identificacion={}
        identificacion['version']=f._fe_esquema().version
        identificacion['ambiente']=f.company_id.fe_ambiente_id.codigo
        if not f.uuid:
            f.uuid=str(uuid.uuid4()).upper()
            
        identificacion['codigoGeneracion']=f.uuid
        fecha=datetime.now()+timedelta(hours=-6)
        identificacion['fTransmision']=fecha.strftime('%Y-%m-%d')
        identificacion['hTransmision']=fecha.strftime('%H:%M:%S')
        return identificacion

    
    def get_documento_ct(self):
        self.ensure_one()
        f=self
        dic={}
        lista=[]
        i=0
        for d in f.dte_ids:
            dic={}
            i+=1
            dic['noItem']=i
            dic['codigoGeneracion']=d.uuid
            dic['tipoDoc']=d.tipo_documento_id.fe_tipo_doc_id.codigo
            lista.append(dic)
        
        return lista
    

    def get_motivo_ct(self):
        self.ensure_one()
        f=self
        dic={}
        dic['fInicio']=f.fecha1.strftime('%Y-%m-%d')
        dic['fFin']=f.fecha2.strftime('%Y-%m-%d')
        dic['hInicio']=f.fecha1.strftime('%H:%M:%S')
        dic['hFin']=f.fecha2.strftime('%H:%M:%S')
        dic['tipoContingencia']=int(f.fe_contingencia_id.codigo)
        dic['motivoContingencia']=f.fe_contingencia_id.name
     
        
        return dic
