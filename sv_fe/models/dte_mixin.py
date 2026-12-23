# -*- coding: utf-8 -*-
import json
from odoo import fields, models, _
from odoo.exceptions import UserError


class sv_fe_dte_mixin(models.AbstractModel):
    """Versión de esquema de un DTE (account.move, stock.picking).

    La versión se resuelve al emitir y queda congelada una vez que MH sella el documento,
    de modo que los históricos conservan la normativa con la que se emitieron.
    """
    _name='sv_fe.dte.mixin'
    _description='Versión de esquema de los DTE'

    fe_esquema_id=fields.Many2one(comodel_name='sv_fe.esquema_dte',string="Esquema DTE emitido",copy=False,readonly=True)
    dte_schema_version=fields.Integer(related='fe_esquema_id.version',string="Versión DTE emitido")
    reversion_esquema_id=fields.Many2one(comodel_name='sv_fe.esquema_dte',string="Esquema de invalidación",copy=False,readonly=True)

    def _fe_codigo_dte(self):
        self.ensure_one()
        return self.tipo_documento_id.fe_tipo_doc_id.codigo

    def _fe_resolver_esquema(self):
        """Fija el esquema con el que se va a emitir. Llamar una vez antes de construir el JSON."""
        self.ensure_one()
        if self.sello:
            return self._fe_esquema()
        if not self.tipo_documento_id:
            raise UserError(_('Debe configurar el tipo de documento fiscal.'))
        esquema = self.tipo_documento_id._fe_esquema_emision(self.company_id)
        if self.fe_esquema_id != esquema:
            self.fe_esquema_id = esquema
        self._fe_validar_distrito()
        return esquema

    def _fe_esquema(self):
        """Esquema del documento, sin escribir nada.

        Orden: el guardado al emitir; el declarado en el JSON ya generado (históricos sin migrar);
        el vigente para emisiones nuevas."""
        self.ensure_one()
        if self.fe_esquema_id:
            return self.fe_esquema_id
        Esquema = self.env['sv_fe.esquema_dte']
        if self.doc_json:
            try:
                identificacion = json.loads(self.doc_json).get('identificacion') or {}
                esquema = Esquema._buscar(identificacion.get('tipoDte') or self._fe_codigo_dte(),
                                          identificacion.get('version'))
            except (AttributeError, TypeError, ValueError):
                esquema = Esquema
            if esquema:
                return esquema
        if not self.tipo_documento_id:
            raise UserError(_('Debe configurar el tipo de documento fiscal.'))
        return self.tipo_documento_id._fe_esquema_emision(self.company_id)

    def _fe_resolver_esquema_invalidacion(self):
        """Fija el esquema del evento de invalidación. Llamar una vez antes de construir el evento."""
        self.ensure_one()
        if self.reversion_sello and self.reversion_esquema_id:
            return self.reversion_esquema_id
        esquema = self._fe_calcular_esquema_invalidacion()
        if self.reversion_esquema_id != esquema:
            self.reversion_esquema_id = esquema
        return esquema

    def _fe_esquema_invalidacion(self):
        """Esquema del evento de invalidación, sin escribir nada."""
        self.ensure_one()
        return self.reversion_esquema_id or self._fe_calcular_esquema_invalidacion()

    def _fe_calcular_esquema_invalidacion(self):
        """Depende de la normativa vigente de la empresa (no de la del DTE), salvo que esa normativa
        indique invalidar con el evento de la normativa en que se emitió el DTE."""
        normativa = self.company_id.fe_normativa_id
        if not normativa:
            raise UserError(_("La empresa %s no tiene configurada la normativa FE.", self.company_id.name))
        if normativa.politica_invalidacion == 'original':
            normativa = self._fe_esquema().normativa_id
        return self.env['sv_fe.esquema_dte']._vigente('invalidacion', normativa)

    def _fe_validar_receptor_json(self, dte):
        """Impide emitir un DTE cuyo receptor no lleve documento de identificación (nunca null ni vacío).

        Revisa el JSON ya armado, así cubre todos los tipos de documento y esquemas: la sección es
        "receptor" ("sujetoExcluido" antes de la 2.0 y "donante" en donación) y el documento va como
        tipoDocumento + numDocumento, o como "nit" en los esquemas anteriores de CCF/NC/ND.
        La factura (01) a un cliente con NIT "NA" (consumidor final sin identificar) no lleva receptor."""
        self.ensure_one()
        codigo = self._fe_codigo_dte()
        receptor = next((dte[k] for k in ('receptor', 'sujetoExcluido', 'donante') if k in dte), None)
        if not receptor:
            if codigo == '01' and self.partner_id.nit == 'NA':
                return
            raise UserError(_(
                "El cliente %s no tiene datos de receptor: el documento del receptor no puede ir vacío.",
                self.partner_id.name))
        campos = ('nit',) if 'nit' in receptor else ('tipoDocumento', 'numDocumento')
        vacios = [c for c in campos if not str(receptor.get(c) or '').strip()]
        if vacios:
            raise UserError(_(
                "El cliente %(cliente)s no tiene documento de identificación válido para este DTE "
                "(%(campos)s vacío). Complete el NIT, DUI u otro documento en el contacto antes de emitir.",
                cliente=self.partner_id.name, campos=", ".join(vacios)))

    def _fe_validar_distrito(self):
        """Desde la Normativa 2.0 el Distrito (CAT-008) es obligatorio en la dirección."""
        self.ensure_one()
        if not self._fe_esquema()._desde('2.0'):
            return
        emisor = self.company_id._fe_partner_emisor()
        receptor = self.partner_id
        faltan = []
        if not emisor.fe_distrito_id:
            faltan.append(_("la empresa emisora (%s)", emisor.name))
        receptor_con_direccion = self._fe_codigo_dte() != '11' and receptor.fe_municipio_id
        if receptor_con_direccion and not receptor.fe_distrito_id:
            faltan.append(_("el cliente (%s)", receptor.name))
        if faltan:
            raise UserError(_(
                "Falta el Distrito en %s. Desde la Normativa de Cumplimiento v2.0 de Hacienda "
                "el Distrito es obligatorio en la dirección. Complételo en el contacto, "
                "pestaña 'Factura Electronica'.", " y en ".join(faltan)))
