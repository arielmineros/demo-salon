# -*- coding: utf-8 -*-
"""Comprobante de Retención Electrónico (CRE, DTE 07), Normativa de Cumplimiento v2.0.

El CRE lo emite la empresa como agente de retención (gran contribuyente) a su proveedor (sujeto de
retención) por el IVA que le retiene en una compra.

En Odoo el comprobante es la misma compra: la factura del proveedor se registra con un tipo de
documento de compras (p. ej. "Comprobante de crédito fiscal") cuyo tipo FE es 07, y en sus líneas va,
además del IVA, el impuesto de retención (negativo, -1 %). Ese impuesto hace el asiento (rebaja la
cuenta por pagar y abona el IVA retenido por pagar) y lo toman el libro de compras y los anexos.

Al generar el DTE, la compra se reporta como documento relacionado: tipo 03 si el tipo de documento es
de contribuyente (01 si no), con el código de generación o el correlativo del proveedor. Porcentaje,
código de retención (CAT-006) y cuenta salen del impuesto; nada de eso va fijo en el código.
"""
import re
from datetime import datetime, timedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError

from .numletras import numero_to_letras

_UUID = re.compile(r'^[A-F0-9]{8}-[A-F0-9]{4}-[A-F0-9]{4}-[A-F0-9]{4}-[A-F0-9]{12}$')
# Art. 162 del Código Tributario: se retiene en operaciones de $100.00 o más (sin IVA).
_MONTO_MINIMO_RETENCION = 100.0
# Regla 7.3 de la Normativa: ± una centésima.
_HOLGURA = 0.01


def _limpio(valor):
    """Documento sin guiones; None si está vacío o es el comodín 'NA'."""
    valor = (valor or '').replace('-', '').strip()
    return valor if valor and valor.upper() != 'NA' else None


class sv_fe_retencion_move(models.Model):
    _inherit = 'account.move'

    cr_impuesto_id = fields.Many2one('account.tax', string="Impuesto de retención",
                                     compute='_compute_cr_montos')
    cr_monto_sujeto = fields.Monetary("Monto sujeto a retención", compute='_compute_cr_montos')
    cr_iva = fields.Monetary("IVA 13% (informativo)", compute='_compute_cr_montos')
    cr_iva_retenido = fields.Monetary("IVA retenido", compute='_compute_cr_montos')
    cr_aviso = fields.Char("Aviso de retención", compute='_compute_cr_montos')

    def _cr_es_comprobante(self):
        return self.move_type == 'in_invoice' and self.fe_codigo == '07'

    @api.depends('move_type', 'fe_codigo', 'invoice_line_ids.tax_ids', 'invoice_line_ids.price_subtotal',
                 'line_ids.balance')
    def _compute_cr_montos(self):
        for move in self:
            move.cr_impuesto_id = False
            move.cr_monto_sujeto = move.cr_iva = move.cr_iva_retenido = 0.0
            move.cr_aviso = False
            if not move._cr_es_comprobante():
                continue
            calculo = move._cr_calculo()
            move.cr_impuesto_id = calculo['impuesto']
            move.cr_monto_sujeto = calculo['base']
            move.cr_iva = calculo['iva']
            move.cr_iva_retenido = calculo['retenido']
            if not calculo['impuesto']:
                move.cr_aviso = _("Agregue en las líneas el impuesto de retención (además del IVA).")
            elif 0 < calculo['base'] < _MONTO_MINIMO_RETENCION:
                move.cr_aviso = _(
                    "El monto sujeto es menor de $%.2f: según el art. 162 del Código Tributario "
                    "normalmente no se retiene.", _MONTO_MINIMO_RETENCION)

    # ------------------------------------------------------------------
    # Impuesto de retención automático
    # ------------------------------------------------------------------
    def _cr_impuesto_defecto(self):
        """Impuesto de retención de compras con código MH; si hay varios, el del código 22 (1 %)."""
        impuestos = self.env['account.tax'].search([
            ('tax_group_id.code', '=', 'retencion'), ('fe_retencion_id', '!=', False),
            ('type_tax_use', '=', 'purchase'), ('company_id', '=', self.company_id.id)], order='sequence, id')
        return impuestos.filtered(lambda t: t.fe_retencion_id.codigo == '22')[:1] or impuestos[:1]

    @api.onchange('tipo_documento_id', 'invoice_line_ids')
    def _onchange_cr_impuesto_retencion(self):
        """Compra con tipo de documento FE 07: pone el impuesto de retención en las líneas con IVA cuando la
        compra sin IVA es de $100.00 o más (art. 162 CT) y lo quita si baja de ese monto. Si el tipo de
        documento deja de ser 07, lo quita: la retención de IVA en compras va siempre con su comprobante.
        Cada línea recuerda (cr_retencion_auto) que ya se le puso: si el usuario la quita a mano, no se
        vuelve a poner."""
        for move in self:
            if move.move_type != 'in_invoice' or move.state != 'draft':
                continue
            es_comprobante = move.tipo_documento_id.fe_tipo_doc_id.codigo == '07'
            con_iva = move.invoice_line_ids.filtered(
                lambda l: l.display_type == 'product' and l.tax_ids.filtered(lambda t: t.tax_group_id.code == 'iva'))
            base = sum(con_iva.mapped('price_subtotal')) - (move.extra_discount or 0.0)
            if es_comprobante and base >= _MONTO_MINIMO_RETENCION:
                impuesto = move._cr_impuesto_defecto()
                if not impuesto:
                    continue
                for linea in con_iva:
                    if linea.cr_retencion_auto:
                        continue  # ya se puso una vez; si ahora no la tiene, el usuario la quitó
                    if not linea.tax_ids.filtered(lambda t: t.tax_group_id.code == 'retencion'):
                        guardada = linea._origin.tax_ids.filtered(lambda t: t.tax_group_id.code == 'retencion')
                        if not guardada:  # si estaba guardada con retención, el usuario la acaba de quitar
                            linea.tax_ids = linea.tax_ids | impuesto
                    linea.cr_retencion_auto = True
            else:
                # Solo se quita la retención que se puso sola; la que el usuario agregó a mano
                # (p. ej. retención 1 % en un CCF) se respeta.
                for linea in move.invoice_line_ids.filtered('cr_retencion_auto'):
                    retenciones = linea.tax_ids.filtered(lambda t: t.tax_group_id.code == 'retencion')
                    if retenciones:
                        linea.tax_ids = linea.tax_ids - retenciones
                    linea.cr_retencion_auto = False

    # ------------------------------------------------------------------
    # Cálculo
    # ------------------------------------------------------------------
    def _cr_calculo(self):
        """Montos del comprobante a partir de las líneas de la compra.

        Monto sujeto (Anexo IV, campo 103): valor sin IVA de las líneas que llevan el impuesto de
        retención, menos el descuento global. Odoo guarda price_subtotal sin IVA, también con precios
        con IVA incluido (el "/1.13" que pide la Normativa para la Factura).
        IVA retenido: el que quedó en el asiento (líneas de impuesto de retención), para que el JSON
        cuadre con la contabilidad y el libro de compras; si aún no hay asiento, base × %.
        """
        self.ensure_one()
        lineas = self.invoice_line_ids.filtered(
            lambda l: l.tax_ids.filtered(lambda t: t.tax_group_id.code == 'retencion'))
        impuesto = lineas.tax_ids.filtered(lambda t: t.tax_group_id.code == 'retencion')[:1]
        base = round(sum(lineas.mapped('price_subtotal')) - (self.extra_discount or 0.0), 2) if lineas else 0.0

        porcentaje = abs(impuesto.amount) if impuesto and impuesto.amount_type == 'percent' else 0.0
        codigo = impuesto.fe_retencion_id.codigo or ''
        asiento = self.line_ids.filtered(lambda l: l.tax_line_id.tax_group_id.code == 'retencion')
        retenido = round(abs(sum(asiento.mapped('balance'))), 2) if asiento else round(base * porcentaje / 100.0, 2)
        # Campo 157 "IVA 13%" (totalIva). Regla 4: con C4 es monto sujeto × 13 %. En los demás códigos va en
        # $0.00 ("cuando no se haga uso de este campo"): Hacienda (pruebas, 18/11/2026) rechazó el 22 con
        # monto × 13 % ("CALCULO INCORRECTO") y lo procesó con $0.00.
        iva = round(base * porcentaje / 100.0, 2) if codigo == 'C4' else 0.0
        return {'impuesto': impuesto, 'base': base, 'iva': iva, 'retenido': retenido,
                'porcentaje': porcentaje, 'codigo': codigo}

    def _cr_tipo_relacionado(self):
        """Tipo del documento del proveedor (Anexo II campo 80): CCF (03) si el tipo de documento de la
        compra es de contribuyente, Factura (01) si no."""
        return '03' if self.tipo_documento_id.contribuyente else '01'

    def _cr_documento_relacionado(self):
        """(tipoGeneracion, numeroDocumento) del documento del proveedor (CAT-007).

        Electrónico (2): su código de generación, que sv_compras_dte guarda en codigoGen al cargar el
        JSON del proveedor, o que se digitó como número de documento. Físico (1): su correlativo."""
        codigo_gen = self['codigoGen'] if 'codigoGen' in self._fields else ''
        for candidato in (codigo_gen, self.doc_numero):
            candidato = (candidato or '').strip().upper()
            if _UUID.match(candidato):
                return 2, candidato
        return 1, (self.doc_numero or '').strip()

    def _cr_fecha_emision(self):
        """Fecha que llevará fecEmi (misma regla que get_identificacion_cr)."""
        momento = self.date_confirm if (self.date_confirm and not self.proforma) else datetime.now()
        return (momento + timedelta(hours=-6)).date()

    def _cr_resumen_pdf(self, dte):
        """Totales de la compra para el PDF del comprobante, como los mostraba el sistema anterior.

        El JSON del CRE solo trae monto sujeto y retenido; el IVA, el subtotal y el total de la operación
        salen de la misma compra. Son informativos: el monto sujeto y el retenido son los del JSON."""
        self.ensure_one()
        resumen = (dte or {}).get('resumen') or {}
        cuerpo = (dte or {}).get('cuerpoDocumento') or [{}]
        sumas = resumen.get('totalSujetoRetencion') or 0.0
        retenido = resumen.get('totalIvaRetenido') or 0.0
        iva = round(abs(sum(self.line_ids.filtered(
            lambda l: l.tax_line_id.tax_group_id.code == 'iva').mapped('balance'))), 2)
        if not iva:
            # Compra sin IVA (p. ej. C4): el "IVA 13%" informativo del JSON.
            iva = resumen.get('totalIva') or 0.0
        porcentajes = {'22': 1, 'C4': 13}
        codigo = cuerpo[0].get('codigoRetencionMH')
        return {
            'sumas': sumas,
            'iva': iva,
            'subtotal': round(sumas + iva, 2),
            'retenido': retenido,
            'etiqueta_retenido': _("(-%s%%) IVA Retenido", porcentajes[codigo]) if codigo in porcentajes
                                 else _("IVA Retenido"),
            'total': round(sumas + iva - retenido, 2),
        }

    # ------------------------------------------------------------------
    # Validaciones (Normativa v2.0, Anexo IV)
    # ------------------------------------------------------------------
    def _cr_validar(self):
        self.ensure_one()
        errores = []
        if not self._cr_es_comprobante():
            raise UserError(_("El comprobante de retención se genera desde una compra cuyo tipo de documento "
                              "tiene tipo FE 07."))
        if self.state != 'posted':
            errores.append(_("Publique la compra antes de generar el comprobante."))
        if self.tipo_documento_id.override_doc:
            errores.append(_("Desactive 'override_doc' en el tipo de documento '%s': borraría el número del "
                             "documento del proveedor.", self.tipo_documento_id.name))
        if not self.invoice_date:
            errores.append(_("La compra no tiene fecha de factura."))
        elif self._cr_fecha_emision().strftime('%Y-%m') != self.invoice_date.strftime('%Y-%m'):
            errores.append(_("El comprobante debe generarse en el mismo período tributario (mes) que el documento "
                             "del proveedor (%s). Anexo IV, campo 81.", self.invoice_date.strftime('%m/%Y')))
        generacion, numero = self._cr_documento_relacionado()
        if not numero:
            errores.append(_("Digite en 'Número de documento' el código de generación o el correlativo del "
                             "documento del proveedor."))
        if generacion == 2 and 'selloRecep' in self._fields and self['codigoGen'] and not self['selloRecep']:
            errores.append(_("El documento del proveedor es electrónico y no tiene sello de recepción."))
        # Anexo II, sección Receptor: para el CRE la actividad y la dirección del proveedor son requeridas.
        proveedor = self.partner_id
        faltan = [nombre for nombre, valor in (
            (_("actividad económica"), proveedor.fe_actividad_id),
            (_("municipio"), proveedor.fe_municipio_id),
            (_("distrito"), proveedor.fe_distrito_id),
            (_("dirección (calle)"), proveedor.street),
        ) if not valor]
        if faltan:
            errores.append(_("Complete en el proveedor %(p)s (pestaña Factura Electrónica): %(f)s.",
                             p=proveedor.name, f=", ".join(faltan)))
        calculo = self._cr_calculo()
        impuesto = calculo['impuesto']
        if not impuesto:
            errores.append(_("Agregue en las líneas de la compra el impuesto de retención."))
        else:
            if impuesto.amount_type != 'percent' or not impuesto.amount:
                errores.append(_("El impuesto '%s' debe ser de tipo porcentaje.", impuesto.name))
            if not impuesto.fe_retencion_id.codigo:
                errores.append(_("Configure 'Retención IVA MH' (22, C4 o C9) en el impuesto '%s'.", impuesto.name))
            if calculo['base'] <= 0 or calculo['retenido'] <= 0:
                errores.append(_("La compra no tiene monto sujeto a retención."))
            elif calculo['codigo'] in ('22', 'C4') and \
                    abs(calculo['retenido'] - round(calculo['base'] * calculo['porcentaje'] / 100.0, 2)) > _HOLGURA + 1e-9:
                errores.append(_("El IVA retenido del asiento (%(r).2f) no es el %(p)s %% del monto sujeto (%(b).2f).",
                                 r=calculo['retenido'], p=calculo['porcentaje'], b=calculo['base']))
        if errores:
            raise UserError(_("No se puede generar el comprobante de retención:\n- %s", "\n- ".join(errores)))

    # ------------------------------------------------------------------
    # JSON v2 (fe-cr-v2.json)
    # ------------------------------------------------------------------
    def _get_cr_v2(self):
        self.ensure_one()
        self._cr_validar()
        calculo = self._cr_calculo()
        generacion, numero = self._cr_documento_relacionado()
        return {
            'identificacion': self.get_identificacion_cr(),
            'emisor': self._cr_emisor_v2(),
            'receptor': self._cr_receptor_v2(),
            'cuerpoDocumento': [{
                'numItem': 1,
                'tipoDte': self._cr_tipo_relacionado(),
                'tipoGeneracion': generacion,
                'numeroDocumento': numero,
                'fechaEmision': self.invoice_date.strftime('%Y-%m-%d'),
                'montoSujetoGrav': calculo['base'],
                'codigoRetencionMH': calculo['codigo'],
                'ivaRetenido': calculo['retenido'],
                'descripcion': calculo['impuesto'].fe_retencion_id.name or None,
            }],
            'resumen': {
                'totalSujetoRetencion': calculo['base'],
                'totalIva': calculo['iva'],
                'totalIvaRetenido': calculo['retenido'],
                'totalLetras': numero_to_letras(calculo['retenido']),
                'observaciones': self.observaciones or None,
            },
            'apendice': None,
        }

    def _cr_emisor_v2(self):
        """Agente de retención: la empresa."""
        empresa = self.company_id._fe_partner_emisor()
        return {
            'nit': _limpio(empresa.nit),
            'nrc': _limpio(empresa.nrc),
            'nombre': empresa.name,
            'codActividad': empresa.fe_actividad_id.codigo,
            'descActividad': empresa.fe_actividad_id.name,
            'nombreComercial': empresa.comercial or None,
            'direccion': self.get_direccion(empresa),
            'codEstable': self.caja_id.cod_stable or None,
            'codPuntoVenta': self.caja_id.cod_punto_venta or None,
            'telefono': empresa.phone or None,
            'correo': empresa.email,
        }

    def _cr_receptor_v2(self):
        """Sujeto de retención: el proveedor. CAT-022: 36 NIT; 13 DUI (persona natural sin NRC)."""
        proveedor = self.partner_id
        nit, dui, nrc = _limpio(proveedor.nit), _limpio(proveedor.dui), _limpio(proveedor.nrc)
        if dui and not nrc:
            tipo, numero = '13', dui
        elif nit:
            tipo, numero = '36', nit
        elif dui:
            tipo, numero = '13', dui
        else:
            raise UserError(_("El proveedor %s no tiene NIT ni DUI.", proveedor.name))
        return {
            'tipoDocumento': tipo,
            'numDocumento': numero,
            'nrc': nrc,
            'nombre': proveedor.name,
            'codActividad': proveedor.fe_actividad_id.codigo,
            'descActividad': proveedor.fe_actividad_id.name,
            'nombreComercial': proveedor.comercial or None,
            'direccion': self.get_direccion(proveedor),
            'telefono': proveedor.phone or None,
            'correo': proveedor.email or None,
        }

    # ------------------------------------------------------------------
    # Compatibilidad: la primera versión del comprobante era un asiento aparte con estos botones. La vista
    # vieja sigue en la base hasta que termina la actualización del módulo y Odoo la valida antes; sin
    # estos métodos la actualización falla ("no es una acción válida").
    # ------------------------------------------------------------------
    def action_crear_comprobante_retencion(self):
        raise UserError(_("El comprobante de retención ahora es la misma compra: use un tipo de documento con "
                          "tipo FE 07 y agregue en las líneas el impuesto de retención."))

    def action_cr_calcular(self):
        return self.action_crear_comprobante_retencion()


class sv_fe_retencion_move_line(models.Model):
    _inherit = 'account.move.line'

    # Marca que el impuesto de retención ya se puso solo en esta línea (ver
    # account.move._onchange_cr_impuesto_retencion), para no volver a ponerlo si el usuario lo quita.
    cr_retencion_auto = fields.Boolean("Retención puesta automáticamente", copy=False)
