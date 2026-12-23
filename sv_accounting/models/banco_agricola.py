# -*- coding: utf-8 -*-
"""Archivo de pago a proveedores para la banca en línea de Banco Agrícola, generado desde los pagos.

Una línea por pago, separada por punto y coma (formato del archivo que acepta el banco):
    cuenta;NOMBRE;;monto;documento;Pago de Prov. BIGGEST;correo
    3113607227;SERVICIOS PROFESIONALES EN SEGURIDAD SAS DE CV;;2744.00;CCF0047;Pago de Prov. BIGGEST;x@y.com
"""
import base64
import re
import unicodedata

from odoo import _, models
from odoo.exceptions import UserError

_DESCRIPCION = 'Pago de Prov. BIGGEST'

# Abreviatura del tipo de documento pagado (por su nombre, sin tildes y en minúsculas).
_ABREVIATURAS = [
    ('credito fiscal', 'CCF'),
    ('sujeto excluido', 'FSE'),
    ('nota de credito', 'NC'),
    ('nota de debito', 'ND'),
    ('factura', 'FAC'),
]


def _ascii(texto):
    """Sin tildes ni caracteres especiales (Ñ -> N) y sin ';', que es el separador del archivo."""
    texto = unicodedata.normalize('NFKD', texto or '').encode('ascii', 'ignore').decode('ascii')
    return texto.replace(';', ' ').replace('\n', ' ').replace('\r', ' ').strip()


def _nombre_banco(nombre):
    """'SERVICIOS PROFESIONALES EN SEGURIDAD, S.A.S. DE C.V.' -> 'SERVICIOS PROFESIONALES EN SEGURIDAD SAS DE CV'."""
    nombre = _ascii(nombre).upper().replace('.', '').replace(',', ' ')
    return re.sub(r'\s+', ' ', nombre).strip()


class sv_accounting_pago_agricola(models.Model):
    _inherit = 'account.payment'

    def _agricola_cuenta(self):
        """Cuenta del beneficiario: la cuenta bancaria del pago o, si no tiene, la primera del contacto."""
        self.ensure_one()
        cuenta = self.partner_bank_id or self.partner_id.bank_ids[:1]
        return re.sub(r'\D', '', cuenta.acc_number or '')

    def _agricola_documento(self):
        """Documento(s) que paga: abreviatura del tipo + número a 4 dígitos (CCF0047). Sin facturas
        conciliadas, el memo del pago."""
        self.ensure_one()
        documentos = []
        for factura in (self.reconciled_bill_ids | self.reconciled_invoice_ids):
            tipo = _ascii(factura.tipo_documento_id.name).lower()
            abreviatura = next((a for clave, a in _ABREVIATURAS if clave in tipo), '')
            numero = (factura.doc_numero or factura.ref or factura.name or '').strip()
            ultimo = numero.split('-')[-1]
            if ultimo.isdigit():
                numero = str(int(ultimo)).zfill(4)
            documentos.append(_ascii(abreviatura + numero))
        return ' '.join(d for d in documentos if d) or _ascii(self._voucher_concepto() or self.name)

    def _agricola_linea(self):
        self.ensure_one()
        return ';'.join([
            self._agricola_cuenta(),
            _nombre_banco(self._voucher_a_favor_de()),
            '',
            '%.2f' % self.amount,
            self._agricola_documento(),
            _DESCRIPCION,
            _ascii(self.partner_id.email),
        ])

    def _agricola_contenido(self):
        faltan = self.filtered(lambda p: not p._agricola_cuenta())
        if faltan:
            raise UserError(_(
                "Estos pagos no tienen cuenta bancaria del beneficiario (en el pago o en el contacto): %s",
                ', '.join('%s (%s)' % (p.name, p.partner_id.name or '') for p in faltan)))
        # Como el archivo de ejemplo del banco: sin salto de línea al final.
        return '\n'.join(pago._agricola_linea() for pago in self)

    def action_archivo_agricola(self):
        """Genera el .txt de Banco Agrícola con los pagos seleccionados, lo adjunta y lo descarga."""
        if not self:
            raise UserError(_("Seleccione al menos un pago."))
        contenido = self._agricola_contenido()
        if len(self.partner_id) == 1:
            nombre = '%s_servicios.txt' % re.sub(r'[\\/:*?"<>|]', '', self.partner_id.name or 'pago')
        else:
            nombre = 'pago_agricola_%s.txt' % self[:1].date.strftime('%Y%m%d')
        adjunto = self.env['ir.attachment'].create({
            'name': nombre,
            'datas': base64.b64encode(contenido.encode('ascii', 'ignore')),
            'res_model': self._name,
            'res_id': self[:1].id if len(self) == 1 else False,
            'mimetype': 'text/plain',
        })
        if len(self) == 1:
            self.message_post(body=_("Se generó el archivo de Banco Agrícola %s.", nombre))
        return {
            'type': 'ir.actions.act_url',
            'url': '/web/content/%s?download=true' % adjunto.id,
            'target': 'download',
        }
