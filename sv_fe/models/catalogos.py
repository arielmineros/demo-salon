# -*- coding: utf-8 -*-
##############################################################################
#
#    Odoo
#
##############################################################################
import base64
import json
import requests
import logging
from datetime import datetime, timedelta, timezone
from odoo import api, fields, models,_
from odoo.exceptions import UserError

from .mh_client import MHClient, MHError
_logger = logging.getLogger(__name__)

# margen para renovar el token antes de que venza, y vigencia supuesta si MH no la informa
TOKEN_MARGEN = timedelta(minutes=10)
TOKEN_VIGENCIA_SUPUESTA = timedelta(hours=12)


def _vencimiento_token(body, token):
    """Fecha de vencimiento (UTC, sin zona) del token de MH, o None si no se puede determinar.

    Se busca en la respuesta de autenticación y, si no viene, en el campo `exp` del JWT."""
    expiration = None
    expiration_keys = (
        'token_vencimiento', 'tokenVencimiento', 'expires_at',
        'expiresAt', 'expiration', 'expiracion', 'fechaExpiracion',
    )
    for key in expiration_keys:
        value = body.get(key) if isinstance(body, dict) else None
        if isinstance(value, (int, float)):
            try:
                expiration = datetime.utcfromtimestamp(value)
            except (OverflowError, OSError, ValueError):
                expiration = None
        elif isinstance(value, str) and value:
            try:
                expiration = datetime.fromisoformat(value.replace('Z', '+00:00'))
                if expiration.tzinfo:
                    expiration = expiration.astimezone(timezone.utc).replace(tzinfo=None)
            except ValueError:
                expiration = None
        if expiration:
            break

    if not expiration and isinstance(token, str):
        token_parts = token.split('.')
        if len(token_parts) == 3:
            try:
                payload_part = token_parts[1]
                payload_part += '=' * (-len(payload_part) % 4)
                payload = json.loads(base64.urlsafe_b64decode(payload_part))
                if payload.get('exp'):
                    expiration = datetime.utcfromtimestamp(float(payload['exp']))
            except (ValueError, TypeError, OverflowError, OSError):
                expiration = None
    return expiration



class sv_fe_ambiente(models.Model):
    _name='sv_fe.ambiente'
    _description='Ambientes de facturacion electronica'
    name=fields.Char("Ambiente")
    codigo=fields.Char("Codigo")
    url=fields.Char("URL")

    token=fields.Text("token")
    token_vencimiento=fields.Datetime("Vencimiento")
    user=fields.Char("Usuario")
    password=fields.Char("Password")
    firmador=fields.Char("Firmador")
    llave_privada=fields.Char("Llave privada")

    def action_test_hacienda_connection(self):
        self.ensure_one()

        def notification(message, notification_type, reload_form=False):
            params = {
                'title': 'Prueba de conexión con Hacienda',
                'message': message,
                'type': notification_type,
                'sticky': notification_type != 'success',
            }
            if reload_form:
                params['next'] = {'type': 'ir.actions.client', 'tag': 'reload'}
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': params,
            }

        if not self.url or not self.user or not self.password:
            return notification(
                'Completa la URL, el usuario y la contraseña del ambiente.',
                'warning',
            )

        url_auth = self.url.rstrip('/') + '/seguridad/auth'
        headers = {
            'Content-Type': 'application/x-www-form-urlencoded',
            'User-Agent': 'Odoo/16',
        }
        try:
            result = requests.post(
                url_auth,
                data={'user': self.user, 'pwd': self.password},
                headers=headers,
                timeout=15,
            )
        except requests.RequestException:
            _logger.exception('Error probando autenticación de Hacienda para ambiente %s', self.display_name)
            return notification(
                'No fue posible conectar con Hacienda. Revisa la URL y la conectividad del servidor.',
                'danger',
            )

        try:
            respuesta = result.json()
        except ValueError:
            return notification(
                'Hacienda respondió HTTP %s, pero la respuesta no es JSON.' % result.status_code,
                'warning',
            )

        body = respuesta.get('body') if isinstance(respuesta, dict) else None
        token = body.get('token') if isinstance(body, dict) else None
        message_keys = (
            'status', 'estado', 'codigo', 'codigoMsg', 'clasificacionMsg',
            'message', 'mensaje', 'error', 'detail', 'detalle', 'description',
            'descripcion', 'descripcionMsg', 'observaciones',
        )
        messages = []
        for source in (respuesta, body):
            if isinstance(source, dict):
                messages.extend(
                    str(source[key])
                    for key in message_keys
                    if source.get(key) not in (None, '')
                )

        message = ' | '.join(dict.fromkeys(messages))
        for secret in (self.user, self.password, token):
            if secret:
                message = message.replace(secret, '[REDACTED]')

        if result.ok and token:
            self.token = token
            expiration = _vencimiento_token(body, token)
            self.token_vencimiento = expiration or False
            if not expiration:
                message = (message + ' | ' if message else '') + (
                    'No se pudo determinar la fecha de vencimiento del token.'
                )
            return notification(
                message or 'Autenticación exitosa; Hacienda devolvió un token.',
                'success' if expiration else 'warning',
                reload_form=True,
            )

        if not message:
            message = 'La respuesta no incluye body.token.'
        return notification(
            'HTTP %s: %s' % (result.status_code, message),
            'warning' if result.ok else 'danger',
        )

    def _fe_token_vigente(self):
        self.ensure_one()
        return bool(self.token and self.token_vencimiento
                    and self.token_vencimiento > fields.Datetime.now() + TOKEN_MARGEN)

    def _fe_token(self):
        """Token vigente de MH. Lanza MHError si no se puede obtener.

        La renovación se hace en un cursor aparte, con el registro del ambiente bloqueado: así el
        token nuevo queda guardado aunque la transacción que lo pidió falle, y dos procesos en
        paralelo (por ejemplo dos trabajos de la cola) no piden token a la vez ni chocan al
        guardarlo."""
        self.ensure_one()
        if self._fe_token_vigente():
            return self.token
        with self.env.registry.cursor() as cr:
            cr.execute('SELECT id FROM sv_fe_ambiente WHERE id = %s FOR UPDATE', [self.id])
            ambiente = self.with_env(self.env(cr=cr))
            if not ambiente._fe_token_vigente():
                cliente = MHClient(ambiente.url, ambiente.firmador)
                token, body = cliente.solicitar_token(ambiente.user, ambiente.password)
                vencimiento = _vencimiento_token(body, token) or (fields.Datetime.now() + TOKEN_VIGENCIA_SUPUESTA)
                ambiente.write({'token': token, 'token_vencimiento': vencimiento})
                ambiente.env.flush_all()
            token = ambiente.token
        self.invalidate_recordset(['token', 'token_vencimiento'])
        return token

    def _fe_descartar_token(self):
        """Marca el token como vencido (MH lo rechazó) para que el próximo envío pida uno nuevo."""
        self.ensure_one()
        with self.env.registry.cursor() as cr:
            cr.execute('UPDATE sv_fe_ambiente SET token_vencimiento = NULL WHERE id = %s', [self.id])
        self.invalidate_recordset(['token_vencimiento'])

    def _fe_cliente_mh(self):
        self.ensure_one()
        return MHClient(self.url, self.firmador, obtener_token=self._fe_token,
                        descartar_token=self._fe_descartar_token)

    def get_token(self):
        self.ensure_one()
        try:
            return self._fe_token()
        except MHError as e:
            _logger.warning("No se pudo obtener el token de MH para el ambiente %s: %s", self.display_name, e)
            raise UserError(str(e)) from e




class sv_fe_tipodoc(models.Model):
    _name='sv_fe.tipo_doc'
    _description='Tipo de documento'
    name=fields.Char("Tipo documento")
    codigo=fields.Char("Codigo")
    sequencia_id=fields.Many2one(comodel_name='ir.sequence',string="Numeracion")
    version=fields.Integer("Version")

class sv_fe_modelo(models.Model):
    _name='sv_fe.modelo'
    _description='Modelo de facturacion'
    name=fields.Char("Modelo de facturacion")
    codigo=fields.Char("Codigo")


class sv_fe_transmision(models.Model):
    _name='sv_fe.transmision'
    _description='Tipo de transmision'
    name=fields.Char("Tipo de transmision")
    codigo=fields.Char("Codigo")


class sv_fe_contingencia(models.Model):
    _name='sv_fe.contingencia'
    _description='Tipo de contingencia'
    name=fields.Char("Tipo de contingencia")
    codigo=fields.Char("Codigo")


class sv_fe_retencion(models.Model):
    _name='sv_fe.retencion'
    _description='Retención IVA MH'
    name=fields.Char("Retención IVA MH")
    codigo=fields.Char("Codigo")


class sv_fe_generacion(models.Model):
    _name='sv_fe.generacion'
    _description='Tipo de Generación del Documento'
    name=fields.Char("Tipo de Generación del Documento")
    codigo=fields.Char("Codigo")


class sv_fe_establecimiento(models.Model):
    _name='sv_fe.tipo_establecimiento'
    _description='Tipo de establecimiento'
    name=fields.Char("Tipo de establecimiento")
    codigo=fields.Char("Codigo")

class sv_fe_serviciomedico(models.Model):
    _name='sv_fe.servicio_medico'
    _description='Código tipo de Servicio (Médico)'
    name=fields.Char("Código tipo de Servicio (Médico)")
    codigo=fields.Char("Codigo")

class sv_fe_tipo_item(models.Model):
    _name='sv_fe.tipo_item'
    _description='Tipo de ítem'
    name=fields.Char("Tipo de ítem")
    codigo=fields.Char("Codigo")

class sv_fe_municipio(models.Model):
    _name='sv_fe.municipio'
    _description='Municipio'
    name=fields.Char("Municipio")
    codigo=fields.Char("Codigo")
    departamento_id=fields.Many2one(comodel_name='res.country.state',string='Departamento')
    active = fields.Boolean("Acttivo")


class sv_fe_unidad(models.Model):
    _name='sv_fe.unidad'
    _description='Unidad'
    name=fields.Char("Unidad")
    codigo=fields.Char("Codigo")
    active = fields.Boolean("Acttivo")

class sv_fe_tributo(models.Model):
    _name='sv_fe.tributo'
    _description='Tributo'
    name=fields.Char("Tributo")
    codigo=fields.Char("Codigo")
    active = fields.Boolean("Acttivo")

class sv_fe_condicion(models.Model):
    _name='sv_fe.condicion'
    _description='condicion'
    name=fields.Char("condicion")
    codigo=fields.Char("Codigo")
    active = fields.Boolean("Acttivo")

class sv_fe_formapago(models.Model):
    _name='sv_fe.formapago'
    _description='Forma pago'
    name=fields.Char("Forma de pago")
    codigo=fields.Char("Codigo")
    active = fields.Boolean("Acttivo")


class sv_fe_plazo(models.Model):
    _name='sv_fe.plazo'
    _description='Plazo'
    name=fields.Char("Plazo")
    codigo=fields.Char("Codigo")
    active = fields.Boolean("Acttivo")



class sv_fe_actividadeconomica(models.Model):
    _name='sv_fe.actividad'
    _description='Actividad economica'
    name=fields.Char("Actividad")
    codigo=fields.Char("Codigo")


class sv_fe_docasociado(models.Model):
    _name='sv_fe.docasociado'
    _description='Documento Asociado'
    name=fields.Char("Documento Asociado")
    codigo=fields.Char("Codigo")



class sv_fe_doc_identificacion(models.Model):
    _name='sv_fe.doc_identificacion'
    _description='Documento de identificacion'
    name=fields.Char("Documento indentificacion")
    codigo=fields.Char("Codigo")


class sv_fe_doc_contingencia(models.Model):
    _name='sv_fe.doc_contingencia'
    _description='Documento en contingencia'
    name=fields.Char("Documento en contingencia")
    codigo=fields.Char("Codigo")


class sv_fe_validacion(models.Model):
    _name='sv_fe.validacion'
    _description='Tipo de validacion'
    name=fields.Char("Tipo de validacion")
    codigo=fields.Char("Codigo")


class sv_fe_remision(models.Model):
    _name='sv_fe.remision'
    _description='Título a que se remiten los bienes'
    name=fields.Char("Título a que se remiten los bienes")
    codigo=fields.Char("Codigo")    

class sv_fe_donacion(models.Model):
    _name='sv_fe.donacion'
    _description='Tipo de Donación'
    name=fields.Char("Tipo de Donación")
    codigo=fields.Char("Codigo")   


class sv_fe_resinto(models.Model):
    _name='sv_fe.resinto'
    _description='Recinto fiscal'
    name=fields.Char("Recinto fiscal")
    codigo=fields.Char("Codigo")    



class sv_fe_regiment(models.Model):
    _name='sv_fe.regimen'
    _description='Regimen'
    name=fields.Char("Recinto fiscal")
    codigo=fields.Char("Codigo")    


class sv_fe_persona(models.Model):
    _name='sv_fe.tipo_persona'
    _description='Persona'
    name=fields.Char("Tipo de Persona")
    codigo=fields.Char("Codigo")    


class sv_fe_transporte(models.Model):
    _name='sv_fe.transporte'
    _description='Transporte'
    name=fields.Char("Ttransporte")
    codigo=fields.Char("Codigo")    


class sv_fe_incoterms(models.Model):
    _name='sv_fe.incoterms'
    _description='Incoterms'
    name=fields.Char("Incoterms")
    codigo=fields.Char("Codigo")    


class sv_fe_domicilio(models.Model):
    _name='sv_fe.domicilio'
    _description='Domicilio'
    name=fields.Char("Domicilio")
    codigo=fields.Char("Codigo")  

class sv_fe_account_tax_group(models.Model):
    _inherit="account.tax.group"
    code = fields.Char("Codigo")
class sv_emai_template(models.Model):
    _inherit="mail.template"
    codigo=fields.Char("Codigo")
    

class sv_fe_distrito(models.Model):
    _name='sv_fe.distrito'
    _description='Distrito (CAT-008)'
    _order='departamento_id, codigo'
    name=fields.Char("Distrito", required=True)
    codigo=fields.Char("Codigo", required=True)
    departamento_id=fields.Many2one(comodel_name='res.country.state',string='Departamento', required=True)
    municipio_id=fields.Many2one(comodel_name='sv_fe.municipio',string='Municipio', index=True,
        help="Municipio (CAT-013) al que pertenece el distrito. Hacienda rechaza el DTE si no coinciden.")
    active=fields.Boolean("Activo", default=True)


class sv_fe_normativa(models.Model):
    _name='sv_fe.normativa'
    _description='Normativa de cumplimiento FE (Hacienda)'
    _order='sequence, id'
    name=fields.Char("Normativa", required=True)
    codigo=fields.Char("Codigo", required=True)
    sequence=fields.Integer("Orden", default=10,
        help="Orden cronológico. Una normativa posterior hereda el comportamiento de las anteriores "
             "salvo donde el código indique lo contrario.")
    active=fields.Boolean("Activo", default=True)
    politica_invalidacion=fields.Selection(
        [('vigente', 'Con el evento de esta normativa'),
         ('original', 'Con el evento de la normativa en que se emitió el DTE')],
        string="Invalidación de DTE de normativas anteriores", default='vigente', required=True,
        help="Con qué versión del evento de invalidación se anula un DTE emitido bajo una normativa "
             "anterior mientras la empresa opera con esta.")
    esquema_ids=fields.One2many(comodel_name='sv_fe.esquema_dte', inverse_name='normativa_id', string="Esquemas")

    _sql_constraints = [
        ('codigo_uniq', 'unique(codigo)', 'Ya existe una normativa con ese código.'),
    ]

    @api.model
    def _por_codigo(self, codigo):
        normativa = self.with_context(active_test=False).search([('codigo', '=', codigo)], limit=1)
        if not normativa:
            raise UserError(_("No existe la normativa FE %s.", codigo))
        return normativa

    @api.model
    def _predeterminada(self):
        """Normativa más reciente con al menos un esquema implementado."""
        esquemas = self.env['sv_fe.esquema_dte'].search([('implementado', '=', True)])
        return esquemas.normativa_id.sorted('sequence')[-1:]

    def _desde(self, codigo):
        """True si esta normativa es la indicada o una posterior."""
        self.ensure_one()
        return self.sequence >= self._por_codigo(codigo).sequence


class sv_fe_esquema_dte(models.Model):
    _name='sv_fe.esquema_dte'
    _description='Versión de esquema JSON de DTE o evento'
    _order='codigo, version'
    name=fields.Char("Documento", required=True)
    codigo=fields.Char("Codigo", required=True,
        help="Código del tipo de DTE (01, 03, ...) o del evento (invalidacion, contingencia).")
    version=fields.Integer("Versión", required=True)
    version_envio=fields.Integer("Versión del envío",
        help="Versión que se declara en el sobre de transmisión. Vacío: igual a la versión del esquema.")
    normativa_id=fields.Many2one(comodel_name='sv_fe.normativa', string="Normativa", required=True, ondelete='restrict')
    implementado=fields.Boolean("Implementado",
        help="El módulo sabe construir este esquema. Solo los implementados se usan en emisiones nuevas; "
             "los demás existen para identificar documentos históricos.")
    active=fields.Boolean("Activo", default=True)

    _sql_constraints = [
        ('codigo_version_uniq', 'unique(codigo, version)', 'El esquema ya existe para ese documento y versión.'),
    ]

    @api.depends('name', 'version', 'normativa_id.name')
    def _compute_display_name(self):
        for r in self:
            r.display_name = "%s v%s (%s)" % (r.name or r.codigo, r.version, r.normativa_id.name or '')

    def _version_transmision(self):
        self.ensure_one()
        return self.version_envio or self.version

    def _desde(self, codigo_normativa):
        """True si el esquema pertenece a la normativa indicada o a una posterior."""
        self.ensure_one()
        return self.normativa_id._desde(codigo_normativa)

    @api.model
    def _buscar(self, codigo, version):
        """Busca un esquema (también inactivo o no implementado). Nunca falla: es para históricos."""
        if not codigo or not version:
            return self.browse()
        return self.with_context(active_test=False).search(
            [('codigo', '=', codigo), ('version', '=', int(version))], limit=1)

    @api.model
    def _vigente(self, codigo, normativa):
        """Esquema implementado de mayor versión para el documento dentro de la normativa."""
        esquema = self.search([
            ('codigo', '=', codigo),
            ('normativa_id', '=', normativa.id),
            ('implementado', '=', True),
        ], order='version desc', limit=1)
        if not esquema:
            raise UserError(_(
                "El documento %(codigo)s no tiene un esquema implementado para la normativa %(normativa)s.",
                codigo=codigo or "?", normativa=normativa.name or "sin definir"))
        return esquema
