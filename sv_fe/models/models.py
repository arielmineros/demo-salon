# -*- coding: utf-8 -*-
##############################################################################
#
#    Odoo
#
##############################################################################
import json
import logging
from datetime import datetime
from odoo import api, fields, models,_
from odoo.exceptions import ValidationError
from odoo.exceptions import UserError
_logger = logging.getLogger(__name__)

class sv_fe_company(models.Model):
    _inherit='res.company'
    fe_ambiente_id=fields.Many2one(comodel_name='sv_fe.ambiente',string='Ambiente')
    fe_modelo_facturacion_id=fields.Many2one(comodel_name='sv_fe.modelo',string='Modelo de facturacion')
    fe_transmision_id=fields.Many2one(comodel_name='sv_fe.transmision',string='Modelo de Transmision')
    fe_contingencia_id=fields.Many2one(comodel_name='sv_fe.contingencia',string='Tipo de contingencia')
    fe_establecimiento_id=fields.Many2one(comodel_name='sv_fe.tipo_establecimiento',string='Tipo de establecimiento')
    fe_normativa_id=fields.Many2one(comodel_name='sv_fe.normativa',string='Normativa FE',
        help="Normativa de Hacienda con la que se emiten los DTE nuevos. Los DTE ya emitidos conservan su versión. "
             "Para cambiarla use el botón 'Activar normativa'.")

    fe_configurado=fields.Boolean('FE configurada', copy=False,
        help="Indica que ya se ejecutó el configurador inicial de facturación electrónica.")

    def _fe_partner_emisor(self):
        """Contacto que va como emisor en el DTE: el de la compañía principal. Si la compañía
        es una sucursal (tiene compañía padre) se usa su compañía raíz."""
        self.ensure_one()
        return (self.sudo().root_id or self.sudo()).partner_id

    @api.model_create_multi
    def create(self, vals_list):
        companies = super().create(vals_list)
        sin_normativa = companies.filtered(lambda c: not c.fe_normativa_id)
        if sin_normativa:
            sin_normativa.fe_normativa_id = self.env['sv_fe.normativa']._predeterminada()
        return companies

    @api.model
    def _fe_inicializar_normativa(self):
        """Asigna normativa a las empresas que no tienen (se llama al instalar/actualizar).
        Una empresa que ya emitió DTE venía operando con la normativa 1.0; una nueva usa la más reciente."""
        legacy = self.env.ref('sv_fe.svfe_normativa_1_0')
        for company in self.sudo().search([('fe_normativa_id', '=', False)]):
            dominio = [('company_id', '=', company.id), ('sello', '!=', False)]
            con_dte = (self.env['account.move'].sudo().search_count(dominio, limit=1)
                       or self.env['stock.picking'].sudo().search_count(dominio, limit=1))
            company.fe_normativa_id = legacy if con_dte else self.env['sv_fe.normativa']._predeterminada()

    @api.model
    def _fe_inicializar_configurado(self):
        """Las empresas que ya emitieron DTE se consideran configuradas: no se les ofrece el configurador."""
        for company in self.sudo().search([('fe_configurado', '=', False)]):
            if self.env['account.move'].sudo().search_count(
                    [('company_id', '=', company.id), ('sello', '!=', False)], limit=1):
                company.fe_configurado = True

    def action_fe_configurador(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Configurador de facturación electrónica'),
            'res_model': 'sv_fe.configurador',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_company_id': self.id},
        }

    def configurar(self):
        """El botón 'Configurar' de sv_accounting abre el configurador unificado (contabilidad + FE)."""
        self.ensure_one()
        return self.action_fe_configurador()

    def create_docs(self):
        """Los documentos fiscales los crea el configurador (por caja y solo los elegidos), no la localización base."""
        return True

    def action_fe_activar_normativa(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Activar normativa FE'),
            'res_model': 'sv_fe.activar_normativa',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_company_id': self.id},
        }
    

class sv_fe_country(models.Model):
    _inherit='res.country'
    fe_codigo=fields.Char("Codigo")
    active = fields.Boolean("Activo")

    

class sv_fe_documento(models.Model):
    _inherit='odoosv.caja'
    cod_estable_mh=fields.Char("codEstableMH")
    cod_stable=fields.Char("codEstable")
    cod_punto_venta_mh=fields.Char("codPuntoVentaMH")
    cod_punto_venta=fields.Char("codPuntoVenta")   
    fe_logo=fields.Image("Logo del PDF", max_width=1024, max_height=1024,
        help="Logo que se imprime en el PDF del DTE de las facturas de esta caja. "
             "Vacío: se usa el logo de la compañía principal.")


class sv_fe_documento(models.Model):
    _inherit='odoosv.fiscal.document'
    fe_tipo_doc_id=fields.Many2one(comodel_name='sv_fe.tipo_doc',string="Tipo de documento")
    fe_generacion_id=fields.Many2one(comodel_name='sv_fe.generacion',string="Tipo de Generación del Documento")
    fe_doc_asociado_id=fields.Many2one(comodel_name='sv_fe.docasociado',string="Documento Asociado")
    fe_contingencia_id=fields.Many2one(comodel_name='sv_fe.doc_contingencia',string="Documento en contingencia")
    sequencia_id=fields.Many2one(comodel_name='ir.sequence',string="Numeracion")
    fe_tipo_doc_codigo=fields.Char(related='fe_tipo_doc_id.codigo')
    fe_esquema_id=fields.Many2one(comodel_name='sv_fe.esquema_dte',string="Esquema fijado",
        domain="[('codigo', '=', fe_tipo_doc_codigo), ('implementado', '=', True)]",
        help="Vacío: se usa la versión vigente de la normativa de la empresa. "
             "Úselo solo para adoptar una versión puntual del documento antes que el resto de la normativa.")
    version=fields.Integer("Version", compute='_compute_version',
        help="Versión de esquema con la que se emiten los DTE nuevos de este tipo.")
    fill_reversion=fields.Boolean("Llenar datos de reversion automaticamente")
    override_doc=fields.Boolean("Sobreescribir numero de documento")
    validacion_previa=fields.Text("Validaciones previa transmision")
    horas_reversion=fields.Integer("Horas para permitir la reversion")
    permite_factura_rectificativa=fields.Boolean("Permite factura rectivficativa")
    fe_tipo_posicion_fiscal_id=fields.Many2one(comodel_name='account.fiscal.position',string="Tipo de posicion fiscal")



    @api.depends('fe_tipo_doc_id', 'fe_esquema_id', 'company_id.fe_normativa_id')
    def _compute_version(self):
        for r in self:
            try:
                r.version = r._fe_esquema_emision(r.company_id or self.env.company).version
            except UserError:
                r.version = 0

    @api.constrains('fe_esquema_id', 'fe_tipo_doc_id')
    def _check_fe_esquema_id(self):
        for r in self:
            if r.fe_esquema_id and r.fe_esquema_id.codigo != r.fe_tipo_doc_id.codigo:
                raise ValidationError(_("El esquema fijado no corresponde al tipo de documento %s.", r.fe_tipo_doc_id.codigo))

    def _fe_esquema_emision(self, company):
        """Esquema con el que se emite hoy un DTE nuevo de este tipo de documento."""
        self.ensure_one()
        codigo = self.fe_tipo_doc_id.codigo
        if not codigo:
            raise UserError(_("El tipo de documento %s no tiene configurado el tipo de DTE.", self.name))
        if self.fe_esquema_id:
            if not self.fe_esquema_id.implementado:
                raise UserError(_("El esquema fijado en %(doc)s (%(esquema)s) no está implementado.",
                                  doc=self.name, esquema=self.fe_esquema_id.display_name))
            return self.fe_esquema_id
        if not company.fe_normativa_id:
            raise UserError(_("La empresa %s no tiene configurada la normativa FE.", company.name))
        return self.env['sv_fe.esquema_dte']._vigente(codigo, company.fe_normativa_id)


class sv_fe_tax(models.Model):
    _inherit='account.tax'
    fe_retencion_id=fields.Many2one(comodel_name='sv_fe.retencion',string="Retención IVA MH")
    fe_tributo_id=fields.Many2one(comodel_name='sv_fe.tributo',string="Tributo")

class sv_fe_producto(models.Model):
    _inherit='product.template'
    fe_tipo_item_id=fields.Many2one(comodel_name='sv_fe.tipo_item',string="Tipo de ítem")



class sv_fe_partner(models.Model):
    _inherit='res.partner'
    fe_municipio_id=fields.Many2one(comodel_name='sv_fe.municipio',string="Municipio", tracking=True)
    fe_departamento_mh_id=fields.Many2one(related='fe_municipio_id.departamento_id', string="Departamento MH")
    fe_distrito_id=fields.Many2one(comodel_name='sv_fe.distrito',string="Distrito", tracking=True,
        domain="[('municipio_id', '=', fe_municipio_id)]")
    fe_actividad_id=fields.Many2one(comodel_name='sv_fe.actividad',string="Actividad",  tracking=True)
    fe_identificacion_id=fields.Many2one(comodel_name='sv_fe.doc_identificacion',string="Documento de identificacion",  tracking=True)
    fe_tipo_persona_id=fields.Many2one(comodel_name='sv_fe.tipo_persona',string="Tipo de Persona",  tracking=True)
    fe_domicilio_id=fields.Many2one(comodel_name='sv_fe.domicilio',string="Domicilio",  tracking=True)
    comercial=fields.Char("Nombre Comercial")
    documento_pais_id=fields.Many2one(comodel_name='sv_fe.documento_pais',string="Nombre Doc. ID",  tracking=True)

    @api.onchange('fe_municipio_id')
    def _onchange_fe_municipio_id(self):
        for p in self:
            if p.fe_distrito_id and p.fe_distrito_id.municipio_id != p.fe_municipio_id:
                p.fe_distrito_id = False


class sv_fe_tipodoc(models.Model):
    _name='sv_fe.documento_pais'
    name=fields.Char("Nombre del documento")

class sv_fe_uom(models.Model):
    _inherit='uom.uom'
    fe_unidad_id=fields.Many2one(comodel_name='sv_fe.unidad',string="Unidad")


class sv_fe_condicion(models.Model):
    _inherit='account.payment.term'
    fe_condicion_id=fields.Many2one(comodel_name='sv_fe.condicion',string="Condicion")

class sv_fe_journal(models.Model):
    _inherit='account.journal'
    fe_formapago_ids=fields.Many2one(comodel_name='sv_fe.formapago',string="Formas de pago")


class sv_ve_incoterms(models.Model):
    _inherit='account.incoterms'
    fe_incoterm_id=fields.Many2one(comodel_name='sv_fe.incoterms',string="Incoterms")

class sv_groups_cod(models.Model):
    _inherit='account.tax.group'
    code=fields.Char("Codigo")
class sv_fe_donacion_doc(models.Model):
    _name='sv_fe.donacion_doc'
    name=fields.Char("Identificacion",  default='Nuevo')
    descripcion=fields.Char("Detalle")
    fe_doc_asociado_id=fields.Many2one(comodel_name='sv_fe.docasociado',string="Documento Asociado")
    move_id=fields.Many2one(comodel_name='account.move',string='Factura')
       
class sv_fe_moveline(models.Model):
    _inherit='account.move.line'
    depreciacion=fields.Float("Depreciacion")
    tipo_donacion=fields.Many2one(comodel_name='sv_fe.donacion',string='Tipo de Donacion')
    codigo_documento_fe=fields.Char(related='move_id.tipo_documento_id.fe_tipo_doc_id.codigo', string="Codigo de documento")
class sv_fe_move(models.Model):
    _name='account.move'
    _inherit=['account.move','sv_fe.dte.mixin']
    uuid=fields.Char("Codigo de Generacion",copy=False, tracking=True)
    sello=fields.Char("Sello",copy=False, tracking=True)
    control=fields.Char("Numero de control",copy=False, tracking=True)

    reversion_sello=fields.Char("Sello",copy=False)
    reversion_uuid=fields.Char("UUID",copy=False)

    date_confirm=fields.Datetime('Fecha de confirmacion',copy=False)

    gravadas=fields.Float("Ventas Gravadas",copy=False)
    exentas=fields.Float("Ventas Exentas",copy=False)
    nosujetas=fields.Float("Ventas No Sujetas",copy=False)
    
    gravadas_des=fields.Float("Descuento Gravado ",copy=False)
    exentas_des=fields.Float("Descuento Exento",copy=False)
    nosujetas_des=fields.Float("Descuento Exento",copy=False)

    gravadas_linea_des=fields.Float("Descuento lineas Gravado ",copy=False)
    exentas_linea_des=fields.Float("Descuento lineas Exento",copy=False)
    nosujetas_linea_des=fields.Float("Descuento lineas Exento",copy=False)
    
    retencion=fields.Float("Retencion",copy=False)
    percepcion=fields.Float("Percepcion",copy=False)
    isr=fields.Float("ISR",copy=False)
    iva=fields.Float("IVA",copy=False)
    iva_des=fields.Float("IVA Desc.",copy=False)

    entrega=fields.Char(string="Entrega",copy=False)
    doc_entrega=fields.Char("Doc. Entrega",copy=False)
    recibe=fields.Char("Recibe",copy=False)
    doc_recibe=fields.Char("Doc. Recibe",copy=False)
    observaciones=fields.Char("Observaciones",copy=False)
    placa=fields.Char("Placa Vehiculo",copy=False)

    doc_json=fields.Text("Doc JSON",copy=False)
    doc_firmado=fields.Text("Doc. Firmado",copy=False)
    doc_sellado=fields.Text("Doc. Sellado",copy=False)
    doc_respuesta=fields.Text("Respuesta",copy=False)

    reversion_json=fields.Text("Doc JSON",copy=False)
    reversion_firmado=fields.Text("Doc. Firmado",copy=False)
    reversion_sellado=fields.Text("Doc. Sellado",copy=False)
    reversion_respuesta=fields.Text("Reversión respuesta",copy=False)
    reversion_motivo=fields.Char("Motivo",copy=False)
    reversion_responsable=fields.Char("Responsable",copy=False)
   
    reversion_responsable_tipo=fields.Char('Tipo de documento Responsable',copy=False)
    reversion_responsable_doc=fields.Char("Doc del Responsable",copy=False)
    reversion_solicita=fields.Char("Nombre solicitante",copy=False)
    reversion_solicita_tipo=fields.Char("Tipo Doc solicitante",copy=False)
    
    reversion_solicita_doc=fields.Char("Doc solicitante",copy=False)
    sv_fe_tipo_itemexpor_id=fields.Many2one(comodel_name='sv_fe.tipo_item', string='Tipo item Exportacion')
    sv_fe_resinto_id=fields.Many2one(comodel_name='sv_fe.resinto',string='Recinto fiscal')
    flete=fields.Float('Flete')
    sv_fe_regimen_id=fields.Many2one(comodel_name='sv_fe.regimen', string='Regimen')
    sv_fe_seguro=fields.Float('Costo del seguro')
    reversion_responsable_tipo_id=fields.Many2one(comodel_name='sv_fe.doc_identificacion',string='Tipo documento')
    reversion_solicita_tipo_id=fields.Many2one(comodel_name='sv_fe.doc_identificacion',string='Tipo documento')
    doc_relacionado=fields.Many2one(comodel_name='account.move',string='Documento relacionado',copy=False, tracking=True)
    dte_estado=fields.Char("Estado del DTE",copy=False,  tracking=True)
    dte_error=fields.Char("Error del DTE",copy=False)
    dte_qr=fields.Char(string='QR',compute='get_qr',store=False)
    fe_tipo_doc_id=fields.Many2one(comodel_name='sv_fe.tipo_doc',related='tipo_documento_id.fe_tipo_doc_id',store=True,string="Tipo de documento")
    fe_codigo=fields.Char(string='Codigo tipo doc',related='fe_tipo_doc_id.codigo',store=True)
    fe_transmision_id=fields.Many2one(comodel_name='sv_fe.transmision',string='Modelo de Transmision')
    fe_ambiente_id=fields.Many2one(comodel_name='sv_fe.ambiente',string='Ambiente')
    proforma=fields.Boolean("Proforma")
    contingencia=fields.Many2one(comodel_name='sv_fe.contingencia_ocurrencia',string='Contingencia')
    sv_fe_transpoerte_id=fields.Many2one(comodel_name='sv_fe.transporte',string='Transporte')
    doc_asociados=fields.One2many(comodel_name='sv_fe.donacion_doc',string='Documentos asociados',inverse_name='move_id')

    extra_discount=fields.Monetary("Descuento extra")
    permite_factura_rectificativa=fields.Boolean(string='Permite facturac rectificativa',related='tipo_documento_id.permite_factura_rectificativa',store=True)
    permite_reversion=fields.Boolean(string="Permite Reversion",compute="get_allow_reversion",store=False)
    dte_estado_reversion=fields.Char("Estado del DTE",copy=False)
    dte_error_reversion=fields.Char("Error del DTE",copy=False)
    datos_json = fields.Json(string='Datos JSON')
    sv_fe_transporte_id=fields.Many2one(comodel_name='sv_fe.transporte',string='Transporte')
    nogravada= fields.Float(string='No Gravada', help="Monto de la venta no gravada")
    estado_correo_dte=fields.Selection([
        ('no_enviado', 'Correo No enviado'),
        ('enviado', 'Correo Enviado'),
        ('error', 'Error al enviar'),
        ], string='Estado envio correo DTE' , default='no_enviado', tracking=True)
    error_del_correo_dte=fields.Text("Error al enviar correo DTE",copy=False)

    fecha_invalidacion=fields.Datetime("Fecha de invalidacion",copy=False, compute='get_fecha_invalidacion', store=True)
    @api.depends('reversion_json')
    def get_fecha_invalidacion(self):
        for rec in self:
            rec.fecha_invalidacion = False
            if rec.reversion_json:
                try:
                    doc = json.loads(rec.reversion_json)

                    ident = doc.get('identificacion', {})
                    # Desde la Normativa v2.0 son fecEmi/horEmi; antes fecAnula/horAnula
                    fec = ident.get('fecEmi') or ident.get('fecAnula')
                    hor = ident.get('horEmi') or ident.get('horAnula')

                    if fec and hor:
                        rec.fecha_invalidacion = datetime.strptime(f"{fec} {hor}", "%Y-%m-%d %H:%M:%S")
                    elif fec:
                        rec.fecha_invalidacion = datetime.strptime(fec, "%Y-%m-%d")
                except Exception as e:
                    rec.fecha_invalidacion = False

class sv_fe_move_picking(models.Model):
    _name='stock.picking'
    _inherit=['stock.picking','sv_fe.dte.mixin']
    uuid=fields.Char("Codigo de Generacion",copy=False,tracking=True)
    sello=fields.Char("Sello",copy=False,tracking=True)
    control=fields.Char("Numero de control",copy=False ,tracking=True)
    reversion_sello=fields.Char("Sello",copy=False,tracking=True)
    reversion_uuid=fields.Char("UUID",copy=False)
    date_confirm=fields.Datetime('Fecha de confirmacion',copy=False)
    dte_error_reversion=fields.Char("Error del DTE",copy=False)
    entrega=fields.Char("Entrega",copy=False)
    doc_entrega=fields.Char("Doc. Entrega",copy=False)
    recibe=fields.Char("Recibe",copy=False)
    doc_recibe=fields.Char("Doc. Recibe",copy=False)
    observaciones=fields.Char("Observaciones",copy=False)
    dte_estado_reversion=fields.Char("Estado del DTE",copy=False)

    doc_json=fields.Text("Doc JSON",copy=False)
    doc_firmado=fields.Text("Doc. Firmado",copy=False)
    doc_sellado=fields.Text("Doc. Sellado",copy=False)
    doc_respuesta=fields.Text("Respuesta",copy=False)

    reversion_json=fields.Text("Doc JSON",copy=False)
    reversion_firmado=fields.Text("Doc. Firmado",copy=False)
    reversion_sellado=fields.Text("Doc. Sellado",copy=False)
    reversion_respuesta=fields.Text("Reversión respuesta",copy=False)
    reversion_motivo=fields.Char("Motivo",copy=False)
    reversion_responsable=fields.Char("Responsable",copy=False)
   
    reversion_responsable_tipo=fields.Char('Tipo de documento Responsable',copy=False)
    reversion_responsable_doc=fields.Char("Doc del Responsable",copy=False)
    reversion_solicita=fields.Char("Nombre solicitante",copy=False)
    reversion_solicita_tipo=fields.Char("Tipo Doc solicitante",copy=False)    
    reversion_solicita_doc=fields.Char("Doc solicitante",copy=False)
    reversion_responsable_tipo_id=fields.Many2one(comodel_name='sv_fe.doc_identificacion',string='Tipo documento')
    reversion_solicita_tipo_id=fields.Many2one(comodel_name='sv_fe.doc_identificacion',string='Tipo documento')
    
    dte_estado=fields.Char("Estado del DTE",copy=False)
    dte_error=fields.Char("Error del DTE",copy=False)
    dte_qr=fields.Char(string='QR',compute='get_qr',store=False)
    tipo_documento_id=fields.Many2one(comodel_name='odoosv.fiscal.document',store=True,string="Tipo de documento")
    fe_tipo_doc_id=fields.Many2one(comodel_name='sv_fe.tipo_doc',related='tipo_documento_id.fe_tipo_doc_id',store=True,string="Tipo de documento")
    fe_codigo=fields.Char(string='Codigo tipo doc',related='fe_tipo_doc_id.codigo',store=True)
    fe_transmision_id=fields.Many2one(comodel_name='sv_fe.transmision',string='Modelo de Transmision')
    fe_ambiente_id=fields.Many2one(comodel_name='sv_fe.ambiente',string='Ambiente')
    fe_remision_id=fields.Many2one(comodel_name='sv_fe.remision',string="Remision por")
    monto_total=fields.Float("Monto total")
    currency_id=fields.Many2one(comodel_name='res.currency',related='company_id.currency_id',string="Moneda")

