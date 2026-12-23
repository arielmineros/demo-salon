# -*- coding: utf-8 -*-
"""Cliente HTTP del firmador y de la API del Ministerio de Hacienda (MH).

Librería pura, no define modelos de Odoo. Centraliza encabezados, timeouts y la clasificación
de errores para que quien llama decida qué hacer:

- MHErrorTemporal: red caída, timeout, HTTP 5xx, token rechazado, respuesta que no es JSON.
  Reintentar más tarde puede funcionar.
- MHErrorDefinitivo: el firmador o MH rechazan la solicitud. Reintentar sin cambiar datos
  o configuración no sirve.

Las respuestas de negocio de MH (PROCESADO, RECHAZADO, RECIBIDO) no son errores: se devuelven
como diccionario.
"""
import json
import logging

import requests

_logger = logging.getLogger(__name__)

FIRMADOR_TIMEOUT = 30
MH_TIMEOUT = 60
USER_AGENT = 'Odoo/16'

RUTA_AUTH = '/seguridad/auth'
RUTA_RECEPCION = '/fesv/recepciondte'
RUTA_INVALIDACION = '/fesv/anulardte'
RUTA_CONTINGENCIA = '/fesv/contingencia'
RUTA_CONSULTA = '/fesv/recepcion/consultadte/'

# códigos HTTP que indican un problema pasajero del lado de MH o del token
_HTTP_TEMPORALES = {401, 403, 408, 425, 429}


class MHError(Exception):
    """Error al comunicarse con el firmador o con MH."""


class MHErrorTemporal(MHError):
    """Vale la pena reintentar más tarde."""


class MHErrorDefinitivo(MHError):
    """Reintentar sin cambios no va a funcionar."""


class MHTokenRechazado(MHErrorTemporal):
    """MH rechazó el token (HTTP 401/403): hay que pedir uno nuevo y reintentar."""


def _json_o_none(respuesta):
    try:
        return respuesta.json()
    except ValueError:
        return None


class MHClient:
    """Cliente para un ambiente de FE.

    :param url: URL base de la API de MH del ambiente.
    :param firmador: URL del servicio firmador.
    :param obtener_token: función sin argumentos que devuelve un token vigente.
    :param descartar_token: función sin argumentos que invalida el token guardado; se llama
        cuando MH lo rechaza, antes de pedir uno nuevo y reintentar una vez.
    """

    def __init__(self, url, firmador, obtener_token=None, descartar_token=None):
        self.url = (url or '').rstrip('/')
        self.firmador = firmador
        self.obtener_token = obtener_token
        self.descartar_token = descartar_token

    # ------------------------------------------------------------------ firmador
    def firmar(self, firma_json):
        """Envía al firmador el JSON {nit, passwordPri, dteJson} ya serializado.
        Devuelve el documento firmado (JWS)."""
        if not self.firmador:
            raise MHErrorDefinitivo('El ambiente no tiene configurada la URL del firmador.')
        try:
            resp = requests.post(self.firmador, data=firma_json, timeout=FIRMADOR_TIMEOUT,
                                 headers={'content-type': 'application/JSON', 'User-Agent': USER_AGENT})
        except requests.RequestException as e:
            raise MHErrorTemporal(f'El firmador no responde: {e}') from e
        datos = _json_o_none(resp)
        if resp.status_code >= 500 or datos is None:
            raise MHErrorTemporal(f'El firmador respondió HTTP {resp.status_code} sin una respuesta válida.')
        if datos.get('status') != 'OK':
            raise MHErrorDefinitivo(f"El firmador rechazó el documento: {datos.get('body') or datos.get('status')}")
        return datos['body']

    # ------------------------------------------------------------------ token
    def solicitar_token(self, usuario, password):
        """Pide un token nuevo a MH. Devuelve (token, body de la respuesta)."""
        try:
            resp = requests.post(self.url + RUTA_AUTH, data={'user': usuario, 'pwd': password}, timeout=30,
                                 headers={'content-type': 'application/x-www-form-urlencoded',
                                          'User-Agent': USER_AGENT})
        except requests.RequestException as e:
            raise MHErrorTemporal(f'EL SITIO DEL MH NO ESTÁ EN LÍNEA: {e}') from e
        datos = _json_o_none(resp)
        if resp.status_code >= 500 or datos is None:
            raise MHErrorTemporal(f'MH respondió HTTP {resp.status_code} al autenticar.')
        body = datos.get('body') if isinstance(datos, dict) else None
        token = body.get('token') if isinstance(body, dict) else None
        if not resp.ok or not token:
            raise MHErrorDefinitivo('MH no entregó un token: revise el usuario y la contraseña del ambiente.')
        return token, body

    # ------------------------------------------------------------------ MH
    def _post_mh(self, ruta, payload):
        try:
            return self._post_mh_una_vez(ruta, payload)
        except MHTokenRechazado:
            if not self.descartar_token:
                raise
            _logger.info('MH rechazó el token; se pide uno nuevo y se reintenta %s', ruta)
            self.descartar_token()
            return self._post_mh_una_vez(ruta, payload)

    def _post_mh_una_vez(self, ruta, payload):
        token = self.obtener_token() if self.obtener_token else None
        headers = {'content-type': 'application/JSON', 'User-Agent': USER_AGENT}
        if token:
            headers['Authorization'] = token
        try:
            resp = requests.post(self.url + ruta, data=json.dumps(payload), headers=headers, timeout=MH_TIMEOUT)
        except requests.RequestException as e:
            raise MHErrorTemporal(f'EL SITIO DEL MH NO ESTA EN LINEA: {e}') from e
        if resp.status_code in (401, 403):
            raise MHTokenRechazado(f'MH rechazó el token (HTTP {resp.status_code}).')
        datos = _json_o_none(resp)
        if resp.status_code >= 500 or resp.status_code in _HTTP_TEMPORALES or not isinstance(datos, dict):
            raise MHErrorTemporal(f'MH respondió HTTP {resp.status_code} sin una respuesta válida.')
        return resp.text, datos

    def recepcion_dte(self, payload):
        """Transmite un DTE firmado. Devuelve (texto, dict) con 'estado' PROCESADO o RECHAZADO."""
        return self._post_mh(RUTA_RECEPCION, payload)

    def invalidar_dte(self, payload):
        return self._post_mh(RUTA_INVALIDACION, payload)

    def contingencia(self, payload):
        return self._post_mh(RUTA_CONTINGENCIA, payload)

    def consultar_dte(self, nit_emisor, tipo_dte, codigo_generacion):
        """Consulta si MH ya recibió un DTE. Devuelve el dict de MH, o None si no se pudo consultar.

        Se usa antes de reintentar un envío cuyo resultado se desconoce (p. ej. un timeout),
        para no transmitir dos veces el mismo código de generación."""
        try:
            _texto, datos = self._post_mh(RUTA_CONSULTA, {
                'nitEmisor': nit_emisor, 'tdte': tipo_dte, 'codigoGeneracion': codigo_generacion})
        except MHError as e:
            _logger.warning('No se pudo consultar el DTE %s en MH: %s', codigo_generacion, e)
            return None
        return datos
