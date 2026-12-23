# -*- coding: utf-8 -*-
"""Transmisión de DTE a Hacienda, síncrona o en segundo plano con queue_job.

El núcleo (_fe_transmitir, _fe_invalidar) es el mismo en los dos modos:

- Síncrono: generar_fe() / revertir_fe(), que siguen usando el POS y los crons existentes.
- En cola: action_transmitir_dte() / action_invalidar_dte(). El botón valida y arma el JSON en
  la misma petición (los errores de datos se ven de inmediato) y deja el envío a un trabajo.
  Cuando MH procesa el DTE, un segundo trabajo genera el PDF/JSON y luego otro envía el correo,
  cada uno en su transacción: si falla el correo, el sello ya quedó guardado.

Los errores temporales (red, timeout, MH caído) se reintentan según el patrón de reintentos de
la función de trabajo (data/queue_job.xml). En el último intento el DTE queda POR TRANSMITIR y se
avisa al usuario con una actividad.
"""
import json
import logging
import threading
from datetime import timedelta
from types import SimpleNamespace

import psycopg2

from odoo import _, fields, models
from odoo.exceptions import UserError
from odoo.tools import SQL, mute_logger

from odoo.addons.queue_job.exception import RetryableJobError
from odoo.addons.queue_job.job import identity_exact

from .mh_client import MHErrorDefinitivo, MHErrorTemporal

_logger = logging.getLogger(__name__)

ESTADO_EN_COLA = 'EN COLA'
ESTADO_POR_TRANSMITIR = 'POR TRANSMITIR'
ESTADO_ERROR = 'ERROR'
# intentos antes de dejar el DTE POR TRANSMITIR; con el patrón de reintentos son unas 2 horas
MAX_INTENTOS_TRANSMISION = 10
MAX_INTENTOS_POSTERIORES = 5
JOB_ESTADOS_ACTIVOS = ('wait_dependencies', 'pending', 'enqueued', 'started')


def _es_codigo_generacion_duplicado(respuesta):
    """MH rechazó el DTE porque ya tiene un documento con ese código de generación."""
    return (respuesta.get('estado') == 'RECHAZADO' and respuesta.get('codigoMsg') == '004'
            and 'codigoGeneracion' in (respuesta.get('descripcionMsg') or ''))


class sv_fe_dte_mixin_cola(models.AbstractModel):
    _inherit = 'sv_fe.dte.mixin'

    # el modelo envía el correo al cliente cuando MH procesa o invalida el DTE
    _fe_correo_automatico = False

    fe_job_uuid = fields.Char('Trabajo FE', copy=False, readonly=True)
    fe_job_activo = fields.Boolean('Transmisión en cola', compute='_compute_fe_job_activo')

    def _compute_fe_job_activo(self):
        uuids = [u for u in self.mapped('fe_job_uuid') if u]
        activos = set()
        if uuids:
            activos = set(self.env['queue.job'].sudo().search(
                [('uuid', 'in', uuids), ('state', 'in', JOB_ESTADOS_ACTIVOS)]).mapped('uuid'))
        for r in self:
            r.fe_job_activo = r.fe_job_uuid in activos

    # ------------------------------------------------------------------ ganchos por modelo
    def _fe_preparar_envio(self, contingencia=None):
        """Valida y arma el DTE (deja doc_json). Devuelve el JSON para el firmador, o None si
        el documento no está en un estado que permita transmitirlo."""
        raise NotImplementedError

    def _fe_generar_reportes(self):
        """Genera el PDF/JSON del DTE procesado. Por defecto no hace nada."""

    def _fe_correo_error(self):
        """Mensaje de error del último envío de correo, o None si se envió bien."""
        return None

    # ------------------------------------------------------------------ núcleo
    def _fe_nit_emisor(self):
        return (self.company_id._fe_partner_emisor().nit or '').replace('-', '')

    def _fe_preparar_invalidacion(self):
        """Arma el evento de invalidación (deja reversion_json). Devuelve el JSON para el firmador."""
        self.ensure_one()
        self.preparar_datos_reversion()
        self._fe_resolver_esquema_invalidacion()
        firma = {
            'nit': self._fe_nit_emisor(),
            'passwordPri': self.company_id.fe_ambiente_id.llave_privada,
            'dteJson': self.get_reversion(),
        }
        self.reversion_json = json.dumps(firma['dteJson'])
        return json.dumps(firma)

    def _fe_transmitir(self, contingencia=None, consultar=False):
        """Arma, firma y transmite el DTE.

        Devuelve el estado de MH ('PROCESADO', 'RECHAZADO'...) o None si el documento no se puede
        transmitir. Lanza MHErrorTemporal o MHErrorDefinitivo.

        Con `consultar`, antes de transmitir pregunta a MH si ya recibió el documento: se usa
        cuando un intento anterior pudo llegar a MH sin que se guardara la respuesta."""
        self.ensure_one()
        firma_json = self._fe_preparar_envio(contingencia)
        if firma_json is None:
            return None
        ambiente = self.company_id.fe_ambiente_id
        cliente = ambiente._fe_cliente_mh()
        self.doc_firmado = cliente.firmar(firma_json)
        if consultar:
            previo = cliente.consultar_dte(self._fe_nit_emisor(), self._fe_codigo_dte(), self.uuid)
            if isinstance(previo, dict) and previo.get('estado') == 'PROCESADO' and previo.get('selloRecibido'):
                _logger.info("El DTE %s %s ya estaba procesado en MH; se guarda su sello", self._name, self.id)
                return self._fe_registrar_respuesta(json.dumps(previo), previo)
        texto, respuesta = cliente.recepcion_dte({
            'ambiente': ambiente.codigo,
            'idEnvio': self.id,
            'version': self._fe_esquema()._version_transmision(),
            'tipoDte': self._fe_codigo_dte(),
            'documento': self.doc_firmado,
            'codigoGeneracion': self.uuid,
        })
        if _es_codigo_generacion_duplicado(respuesta):
            # MH ya tiene este código de generación: un envío anterior se procesó pero su
            # respuesta no se guardó. Se recupera el sello en vez de dejarlo como rechazado.
            previo = cliente.consultar_dte(self._fe_nit_emisor(), self._fe_codigo_dte(), self.uuid)
            if isinstance(previo, dict) and previo.get('estado') == 'PROCESADO' and previo.get('selloRecibido'):
                _logger.warning("El DTE %s %s ya estaba procesado en MH (código de generación duplicado); "
                                "se guarda su sello", self._name, self.id)
                return self._fe_registrar_respuesta(json.dumps(previo), previo)
            # sin la consulta no se sabe si es el mismo documento: se reintenta, y el reintento consulta
            raise MHErrorTemporal(_('MH ya tiene el código de generación %s y no se pudo consultar su sello: %s',
                                    self.uuid, respuesta.get('descripcionMsg')))
        return self._fe_registrar_respuesta(texto, respuesta)

    def _fe_fecha_emision_original(self):
        """Fecha (YYYY-MM-DD) de emisión con la que se envió el DTE: 'identificacion.fecEmi' de doc_json.
        date_confirm no sirve de fuente única (se puede regenerar o, en una retención en proforma, no
        es la fecha que se usó); si doc_json no está disponible se calcula desde date_confirm."""
        self.ensure_one()
        try:
            fec = ((json.loads(self.doc_json or '{}') or {}).get('identificacion') or {}).get('fecEmi')
        except (ValueError, TypeError, AttributeError):
            fec = None
        if fec:
            return fec
        return (self.date_confirm + timedelta(hours=-6)).strftime('%Y-%m-%d')

    def _fe_registrar_respuesta(self, texto, respuesta):
        estado = respuesta.get('estado')
        if not estado:
            raise MHErrorTemporal(_('MH respondió sin estado: %s', texto))
        self.doc_respuesta = texto
        self.dte_estado = estado
        if estado == 'PROCESADO':
            self.sello = respuesta.get('selloRecibido')
            self.dte_error = False
        else:
            self.dte_error = '%s-%s' % (respuesta.get('observaciones'), respuesta.get('descripcionMsg'))
        return estado

    def _fe_invalidar(self):
        """Arma, firma y transmite el evento de invalidación. Devuelve el estado de MH.
        Lanza MHErrorTemporal o MHErrorDefinitivo."""
        self.ensure_one()
        firma_json = self._fe_preparar_invalidacion()
        ambiente = self.company_id.fe_ambiente_id
        cliente = ambiente._fe_cliente_mh()
        self.reversion_firmado = cliente.firmar(firma_json)
        texto, respuesta = cliente.invalidar_dte({
            'ambiente': ambiente.codigo,
            'idEnvio': self.id + 100000,
            'version': self._fe_esquema_invalidacion()._version_transmision(),
            'documento': self.reversion_firmado,
            'codigoGeneracion': self.uuid,
        })
        estado = respuesta.get('estado')
        if not estado:
            raise MHErrorTemporal(_('MH respondió sin estado: %s', texto))
        self.reversion_respuesta = texto
        if estado == 'PROCESADO':
            self.dte_estado = 'INVALIDADO'
            self.dte_estado_reversion = 'INVALIDADO'
            self.reversion_sello = respuesta.get('selloRecibido')
            self.dte_error_reversion = False
        else:
            self.dte_error_reversion = '%s-%s' % (respuesta.get('observaciones'), respuesta.get('descripcionMsg'))
            self.dte_estado_reversion = 'EN PROCESO DE INVALIDACION'
        return estado

    def _fe_bloquear_envio(self):
        """Bloquea la fila del documento para que otra petición no lo transmita a la vez.

        Devuelve False si otra transacción lo tiene bloqueado (lo está transmitiendo) o lo
        modificó después de que empezó esta (ya lo transmitió): esta petición no debe enviarlo."""
        self.ensure_one()
        try:
            with mute_logger('odoo.sql_db'), self.env.cr.savepoint(flush=False):
                self.env.cr.execute(SQL('SELECT id FROM %s WHERE id = %s FOR UPDATE NOWAIT',
                                        SQL.identifier(self._table), self.id))
        except (psycopg2.errors.LockNotAvailable, psycopg2.errors.SerializationFailure):
            _logger.info("El DTE %s %s se está transmitiendo en otra petición; no se envía de nuevo",
                         self._name, self.id)
            return False
        return True

    def _fe_transmitir_sync(self, contingencia=None):
        """Transmisión síncrona: los errores de comunicación quedan en el documento, sin excepción."""
        self.ensure_one()
        if not self._fe_bloquear_envio():
            return None
        estado = None
        try:
            estado = self._fe_transmitir(contingencia, consultar=self.dte_estado == ESTADO_POR_TRANSMITIR)
        except MHErrorTemporal as e:
            _logger.warning("No se pudo transmitir el DTE %s %s: %s", self._name, self.id, e)
            self.dte_error = 'EL SITIO DEL MH NO ESTA EN LINEA: %s' % e
            self.dte_estado = ESTADO_POR_TRANSMITIR
        except MHErrorDefinitivo as e:
            _logger.warning("No se pudo transmitir el DTE %s %s: %s", self._name, self.id, e)
            self.dte_error = str(e)
        self._fe_fijar_resultado()
        return estado

    def _fe_fijar_resultado(self):
        """Confirma ya el resultado del envío: si quien llamó (POS, cron) falla después y revierte la
        transacción, se perdería el sello y el reintento sería rechazado por código de generación
        duplicado. Dentro de un trabajo de la cola no se puede hacer commit; lo hace el trabajo."""
        if self.env.context.get('job_uuid') or getattr(threading.current_thread(), 'testing', False):
            return
        self.env.cr.commit()

    def _fe_invalidar_sync(self):
        """Invalidación síncrona: los errores se muestran al usuario."""
        self.ensure_one()
        try:
            return self._fe_invalidar()
        except MHErrorTemporal as e:
            raise UserError(_('EL SITIO DEL MH NO ESTA EN LINEA: %s', e)) from e
        except MHErrorDefinitivo as e:
            raise UserError(str(e)) from e

    # ------------------------------------------------------------------ acciones (botones)
    def action_transmitir_dte(self):
        """Valida, arma el JSON y deja la transmisión a Hacienda en segundo plano."""
        errores = self._fe_para_cada(lambda r: r._fe_encolar_transmision())
        return self._fe_notificacion_encolado(_('Transmisión a Hacienda en cola'), errores)

    def action_invalidar_dte(self):
        errores = self._fe_para_cada(lambda r: r._fe_encolar_invalidacion())
        return self._fe_notificacion_encolado(_('Invalidación en cola'), errores)

    def action_enviar_correo_dte_cola(self):
        errores = self._fe_para_cada(lambda r: r._fe_encolar_correo())
        return self._fe_notificacion_encolado(_('Envío de correo en cola'), errores)

    def action_generar_reportes_dte_cola(self):
        errores = self._fe_para_cada(lambda r: r._fe_encolar_reportes(enviar_correo=False))
        return self._fe_notificacion_encolado(_('Generación de PDF y JSON en cola'), errores)

    def action_ver_trabajo_fe(self):
        self.ensure_one()
        job = self.env['queue.job'].search([('uuid', '=', self.fe_job_uuid)], limit=1)
        if not job:
            raise UserError(_('El trabajo ya no existe.'))
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'queue.job',
            'res_id': job.id,
            'view_mode': 'form',
        }

    def _fe_para_cada(self, funcion):
        """Aplica `funcion` a cada registro. Con uno solo, los errores se muestran tal cual;
        con varios, se omiten los que fallan y se devuelven sus mensajes."""
        if len(self) == 1:
            funcion(self)
            return []
        errores = []
        for r in self:
            try:
                with self.env.cr.savepoint():
                    funcion(r)
            except UserError as e:
                errores.append('%s: %s' % (r.display_name, e))
        return errores

    def _fe_notificacion_encolado(self, titulo, errores):
        mensaje = _('%s documento(s) en cola. Se le avisará al terminar.', len(self) - len(errores))
        if errores:
            mensaje += '\n' + '\n'.join(errores)
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': titulo,
                'message': mensaje,
                'type': 'warning' if errores else 'info',
                'sticky': bool(errores),
                'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'},
            },
        }

    # ------------------------------------------------------------------ encolar
    def _fe_encolar(self, metodo, descripcion, max_intentos, **kwargs):
        self.ensure_one()
        # misma clave que identity_exact calcularía para este trabajo
        identity_key = identity_exact(SimpleNamespace(
            model_name=self._name, method_name=metodo, recordset=self, args=(), kwargs=kwargs))
        # queue_job solo descarta duplicados de trabajos que aún no arrancan
        # (wait_dependencies/pending/enqueued); si el mismo trabajo ya se está ejecutando
        # (started), crearía otro. Se revisa también ese estado.
        existente = self.env['queue.job'].sudo().search(
            [('identity_key', '=', identity_key), ('state', 'in', JOB_ESTADOS_ACTIVOS)], limit=1)
        if existente:
            return existente
        delayable = self.with_delay(description=descripcion, max_retries=max_intentos,
                                    identity_key=identity_key)
        return getattr(delayable, metodo)(**kwargs)

    def _fe_encolar_transmision(self, contingencia=None):
        self.ensure_one()
        if self.sello:
            raise UserError(_('EL DTE YA FUE TRANSMITIDO'))
        if self.fe_job_activo:
            raise UserError(_('El DTE ya está en cola de transmisión.'))
        # un intento anterior pudo llegar a MH sin que se guardara la respuesta
        consultar = self.dte_estado in (ESTADO_POR_TRANSMITIR, ESTADO_ERROR, ESTADO_EN_COLA)
        # validar y armar ahora: los errores de datos se muestran en el momento
        if self._fe_preparar_envio(contingencia) is None:
            raise UserError(_('El documento %s no está en un estado que permita transmitirlo.', self.display_name))
        self.write({'dte_estado': ESTADO_EN_COLA, 'dte_error': False})
        job = self._fe_encolar('_job_transmitir_dte', _('Transmitir DTE %s', self.display_name),
                               MAX_INTENTOS_TRANSMISION,
                               contingencia_id=contingencia.id if contingencia else False, consultar=consultar)
        self._fe_guardar_job(job)
        return job

    def _fe_encolar_invalidacion(self):
        self.ensure_one()
        if not self.sello:
            raise UserError(_('El DTE %s no tiene sello de MH; no se puede invalidar.', self.display_name))
        if self.reversion_sello:
            raise UserError(_('El DTE %s ya fue invalidado.', self.display_name))
        if self.fe_job_activo:
            raise UserError(_('El DTE %s ya tiene un trabajo en cola.', self.display_name))
        self._fe_preparar_invalidacion()
        self.write({'dte_estado_reversion': ESTADO_EN_COLA, 'dte_error_reversion': False})
        job = self._fe_encolar('_job_invalidar_dte', _('Invalidar DTE %s', self.display_name),
                               MAX_INTENTOS_TRANSMISION)
        self._fe_guardar_job(job)
        return job

    def _fe_guardar_job(self, job):
        # con QUEUE_JOB__NO_DELAY el trabajo ya se ejecutó y `job` es su resultado, no un Job
        if getattr(job, 'uuid', None):
            self.fe_job_uuid = job.uuid

    def _fe_encolar_reportes(self, enviar_correo=True):
        self.ensure_one()
        if not self.sello:
            raise UserError(_('El DTE %s no tiene sello de MH.', self.display_name))
        return self._fe_encolar('_job_generar_reportes_dte', _('PDF y JSON del DTE %s', self.display_name),
                                MAX_INTENTOS_POSTERIORES, enviar_correo=enviar_correo)

    def _fe_encolar_correo(self):
        self.ensure_one()
        if not self.sello:
            raise UserError(_('El DTE %s no tiene sello de MH.', self.display_name))
        return self._fe_encolar('_job_enviar_correo_dte', _('Correo del DTE %s', self.display_name),
                                MAX_INTENTOS_POSTERIORES)

    # ------------------------------------------------------------------ trabajos
    def _fe_job_intento(self):
        """(intento en curso, máximo de intentos) del trabajo que se está ejecutando."""
        job_uuid = self.env.context.get('job_uuid')
        job = job_uuid and self.env['queue.job'].sudo().search([('uuid', '=', job_uuid)], limit=1)
        if not job:
            return 1, 1
        # queue.job guarda los intentos ya terminados; el actual es el siguiente
        return job.retry + 1, job.max_retries

    def _fe_ultimo_intento(self):
        intento, maximo = self._fe_job_intento()
        return bool(maximo) and intento >= maximo

    def _fe_ejecutar(self, funcion):
        """Ejecuta `funcion` en un savepoint. Devuelve (resultado, None) o (None, excepción) si
        falló con un error que no es de concurrencia; los de concurrencia los reintenta queue_job."""
        try:
            with self.env.cr.savepoint():
                return funcion(), None
        except psycopg2.Error:
            raise
        except Exception as e:  # noqa: BLE001 - el error queda registrado en el documento
            return None, e

    def _job_transmitir_dte(self, contingencia_id=False, consultar=False):
        self.ensure_one()
        if self.sello:
            return _('El DTE ya tenía sello; no se transmitió de nuevo.')
        contingencia = contingencia_id and self.env['sv_fe.contingencia_ocurrencia'].browse(contingencia_id)
        intento, _maximo = self._fe_job_intento()
        estado, error = self._fe_ejecutar(
            lambda: self._fe_transmitir(contingencia or None, consultar=consultar or intento > 1))
        if isinstance(error, MHErrorTemporal):
            if not self._fe_ultimo_intento():
                raise RetryableJobError(str(error))
            self.write({'dte_estado': ESTADO_POR_TRANSMITIR, 'dte_error': str(error)})
            self._fe_avisar(_('No se pudo transmitir el DTE %s después de %s intentos: %s',
                              self.display_name, intento, error), 'danger', actividad=True)
            return str(error)
        if error or estado is None:
            if error:
                _logger.warning("Error transmitiendo el DTE %s %s", self._name, self.id, exc_info=error)
            mensaje = str(error) if error else _('El documento ya no está en un estado que permita transmitirlo.')
            self.write({'dte_estado': ESTADO_ERROR, 'dte_error': mensaje})
            self._fe_avisar(_('No se pudo transmitir el DTE %s: %s', self.display_name, mensaje),
                            'danger', actividad=True)
            return mensaje
        if estado == 'PROCESADO':
            self._fe_avisar(_('DTE %s procesado por Hacienda.', self.display_name), 'success')
            if self._fe_correo_automatico:
                self._fe_encolar_reportes(enviar_correo=True)
        else:
            self._fe_avisar(_('Hacienda rechazó el DTE %s: %s', self.display_name, self.dte_error),
                            'danger', actividad=True)
        return estado

    def _job_invalidar_dte(self):
        self.ensure_one()
        if self.reversion_sello:
            return _('El DTE ya estaba invalidado.')
        intento, _maximo = self._fe_job_intento()
        estado, error = self._fe_ejecutar(self._fe_invalidar)
        if isinstance(error, MHErrorTemporal):
            if not self._fe_ultimo_intento():
                raise RetryableJobError(str(error))
            self.write({'dte_estado_reversion': ESTADO_POR_TRANSMITIR, 'dte_error_reversion': str(error)})
            self._fe_avisar(_('No se pudo invalidar el DTE %s después de %s intentos: %s',
                              self.display_name, intento, error), 'danger', actividad=True)
            return str(error)
        if error:
            _logger.warning("Error invalidando el DTE %s %s", self._name, self.id, exc_info=error)
            self.write({'dte_estado_reversion': ESTADO_ERROR, 'dte_error_reversion': str(error)})
            self._fe_avisar(_('No se pudo invalidar el DTE %s: %s', self.display_name, error),
                            'danger', actividad=True)
            return str(error)
        if estado == 'PROCESADO':
            self._fe_avisar(_('DTE %s invalidado en Hacienda.', self.display_name), 'success')
            if self._fe_correo_automatico:
                self._fe_encolar_correo()
        else:
            self._fe_avisar(_('Hacienda no aceptó la invalidación del DTE %s: %s',
                              self.display_name, self.dte_error_reversion), 'danger', actividad=True)
        return estado

    def _job_generar_reportes_dte(self, enviar_correo=True):
        self.ensure_one()
        _resultado, error = self._fe_ejecutar(self._fe_generar_reportes)
        if error:
            if not self._fe_ultimo_intento():
                raise RetryableJobError(str(error))
            # sin PDF propio el correo igual sale con el reporte de la plantilla
            self._fe_avisar(_('No se pudo generar el PDF/JSON del DTE %s: %s', self.display_name, error), 'warning')
        if enviar_correo:
            self._fe_encolar_correo()
        self._fe_refrescar_vista()
        return _('Reportes generados') if not error else str(error)

    def _job_enviar_correo_dte(self):
        self.ensure_one()
        _resultado, error = self._fe_ejecutar(self.enviar_correo_dte)
        error = error or self._fe_correo_error()
        if error:
            if not self._fe_ultimo_intento():
                raise RetryableJobError(str(error))
            self._fe_avisar(_('No se pudo enviar el correo del DTE %s: %s', self.display_name, error),
                            'warning', actividad=True)
            return str(error)
        self._fe_refrescar_vista()
        return _('Correo enviado')

    # ------------------------------------------------------------------ avisos
    def _fe_refrescar_vista(self):
        """Pide a los formularios abiertos del usuario que recarguen el registro (ver fe_refresh.js)."""
        self.env.user._bus_send('sv_fe_refresh', {'model': self._name, 'ids': self.ids})

    def _fe_avisar(self, mensaje, tipo, actividad=False):
        """Deja el mensaje en el chatter y avisa al usuario que encoló el trabajo."""
        self.message_post(body=mensaje)
        self._fe_refrescar_vista()
        if actividad:
            self.activity_schedule('mail.mail_activity_data_todo', user_id=self.env.user.id,
                                   summary=_('Factura electrónica'), note=mensaje)
        try:
            self.env.user._bus_send('simple_notification', {
                'title': _('Factura electrónica'),
                'message': mensaje,
                'type': tipo,
                'sticky': tipo != 'success',
            })
        except Exception:  # noqa: BLE001 - la notificación en pantalla es opcional
            _logger.debug("No se pudo enviar la notificación en pantalla", exc_info=True)
