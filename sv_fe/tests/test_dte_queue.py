# -*- coding: utf-8 -*-
"""Pruebas de la transmisión de DTE en segundo plano (queue_job).

No se conecta a Hacienda: el firmador y MH se simulan parcheando MHClient.
Uso: odoo -d <bd> -i sv_fe --test-enable --test-tags /sv_fe --stop-after-init
"""
import json
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.tests import TransactionCase, tagged

from odoo.addons.queue_job.exception import RetryableJobError
from odoo.addons.queue_job.tests.common import trap_jobs

from ..models.mh_client import MHClient, MHErrorDefinitivo, MHErrorTemporal

MIXIN = 'odoo.addons.sv_fe.models.dte_queue.sv_fe_dte_mixin_cola'
CLIENTE = 'odoo.addons.sv_fe.models.mh_client.MHClient'


class _Esquema:
    def _version_transmision(self):
        return 3


@tagged('post_install', '-at_install')
class TestDteQueue(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ambiente = cls.env['sv_fe.ambiente'].create({
            'name': 'Pruebas', 'codigo': '00', 'url': 'https://mh.invalid',
            'firmador': 'https://firmador.invalid', 'user': 'u', 'password': 'p',
            'token': 'Bearer vigente',
            'token_vencimiento': fields.Datetime.now() + timedelta(hours=5),
        })
        cls.env.company.fe_ambiente_id = cls.ambiente
        cls.move = cls.env['account.move'].create({'move_type': 'entry'})
        cls.move.uuid = 'ABC-123'
        cls.Move = type(cls.move)

    def _parches(self, preparar='{"dteJson": {}}'):
        """Simula el armado del DTE (que depende de toda la configuración FE)."""
        return [
            patch.object(self.Move, '_fe_preparar_envio', return_value=preparar),
            patch.object(self.Move, '_fe_esquema', return_value=_Esquema()),
            patch.object(self.Move, '_fe_codigo_dte', return_value='01'),
        ]

    def _con(self, parches):
        for p in parches:
            p.start()
            self.addCleanup(p.stop)

    # ------------------------------------------------------------------ núcleo
    def test_transmitir_procesado(self):
        self._con(self._parches())
        respuesta = {'estado': 'PROCESADO', 'selloRecibido': 'SELLO-1'}
        with patch(CLIENTE + '.firmar', return_value='JWS') as firmar, \
                patch(CLIENTE + '.recepcion_dte', return_value=(json.dumps(respuesta), respuesta)) as recepcion:
            estado = self.move._fe_transmitir()
        self.assertEqual(estado, 'PROCESADO')
        self.assertEqual(self.move.sello, 'SELLO-1')
        self.assertEqual(self.move.doc_firmado, 'JWS')
        firmar.assert_called_once_with('{"dteJson": {}}')
        payload = recepcion.call_args.args[0]
        self.assertEqual(payload['codigoGeneracion'], 'ABC-123')
        self.assertEqual(payload['version'], 3)

    def test_transmitir_rechazado(self):
        self._con(self._parches())
        respuesta = {'estado': 'RECHAZADO', 'observaciones': ['x'], 'descripcionMsg': 'malo'}
        with patch(CLIENTE + '.firmar', return_value='JWS'), \
                patch(CLIENTE + '.recepcion_dte', return_value=('{}', respuesta)):
            self.assertEqual(self.move._fe_transmitir(), 'RECHAZADO')
        self.assertFalse(self.move.sello)
        self.assertEqual(self.move.dte_error, "['x']-malo")

    def test_consulta_evita_reenvio(self):
        """Si MH ya tenía el DTE (intento anterior sin respuesta), no se transmite de nuevo."""
        self._con(self._parches())
        previo = {'estado': 'PROCESADO', 'selloRecibido': 'SELLO-PREVIO'}
        with patch(CLIENTE + '.firmar', return_value='JWS'), \
                patch(CLIENTE + '.consultar_dte', return_value=previo), \
                patch(CLIENTE + '.recepcion_dte') as recepcion:
            self.assertEqual(self.move._fe_transmitir(consultar=True), 'PROCESADO')
        recepcion.assert_not_called()
        self.assertEqual(self.move.sello, 'SELLO-PREVIO')

    def test_codigo_generacion_duplicado_recupera_sello(self):
        """Un reenvío que MH rechaza por código de generación duplicado recupera el sello del primero."""
        self._con(self._parches())
        rechazo = {'estado': 'RECHAZADO', 'codigoMsg': '004', 'observaciones': [],
                   'descripcionMsg': '[identificacion.codigoGeneracion] YA EXISTE UN REGISTRO CON ESE VALOR'}
        previo = {'estado': 'PROCESADO', 'selloRecibido': 'SELLO-PREVIO'}
        with patch(CLIENTE + '.firmar', return_value='JWS'), \
                patch(CLIENTE + '.recepcion_dte', return_value=(json.dumps(rechazo), rechazo)), \
                patch(CLIENTE + '.consultar_dte', return_value=previo):
            self.assertEqual(self.move._fe_transmitir(), 'PROCESADO')
        self.assertEqual(self.move.sello, 'SELLO-PREVIO')
        self.assertFalse(self.move.dte_error)

    def test_codigo_generacion_duplicado_sin_consulta_queda_por_transmitir(self):
        """Si no se puede consultar el sello, el DTE no queda rechazado: se reintenta."""
        self._con(self._parches())
        rechazo = {'estado': 'RECHAZADO', 'codigoMsg': '004', 'observaciones': [],
                   'descripcionMsg': '[identificacion.codigoGeneracion] YA EXISTE UN REGISTRO CON ESE VALOR'}
        with patch(CLIENTE + '.firmar', return_value='JWS'), \
                patch(CLIENTE + '.recepcion_dte', return_value=(json.dumps(rechazo), rechazo)), \
                patch(CLIENTE + '.consultar_dte', return_value=None):
            self.assertIsNone(self.move._fe_transmitir_sync())
        self.assertEqual(self.move.dte_estado, 'POR TRANSMITIR')
        self.assertFalse(self.move.sello)

    def test_sync_error_temporal_queda_por_transmitir(self):
        self._con(self._parches())
        with patch(CLIENTE + '.firmar', side_effect=MHErrorTemporal('timeout')):
            self.assertIsNone(self.move._fe_transmitir_sync())
        self.assertEqual(self.move.dte_estado, 'POR TRANSMITIR')

    # ------------------------------------------------------------------ cola
    def test_encolar_transmision(self):
        self._con(self._parches())
        with trap_jobs() as trap:
            self.move.action_transmitir_dte()
            trap.assert_jobs_count(1, only=self.move._job_transmitir_dte)
        self.assertEqual(self.move.dte_estado, 'EN COLA')
        self.assertTrue(self.move.fe_job_uuid)

    def test_encolar_rechaza_documento_no_transmisible(self):
        self._con(self._parches(preparar=None))
        with trap_jobs() as trap, self.assertRaises(Exception):
            self.move.action_transmitir_dte()
        trap.assert_jobs_count(0)

    def test_job_procesado_encadena_reportes_y_correo(self):
        def transmitir(move, *args, **kwargs):
            move.sello = 'SELLO'
            move.dte_estado = 'PROCESADO'
            return 'PROCESADO'

        with patch.object(self.Move, '_fe_transmitir', transmitir), trap_jobs() as trap:
            self.assertEqual(self.move._job_transmitir_dte(), 'PROCESADO')
            trap.assert_jobs_count(1, only=self.move._job_generar_reportes_dte)
            with patch.object(self.Move, '_fe_generar_reportes'):
                trap.perform_enqueued_jobs()
            trap.assert_jobs_count(1, only=self.move._job_enviar_correo_dte)

    def test_job_error_temporal_reintenta(self):
        with patch.object(self.Move, '_fe_transmitir', side_effect=MHErrorTemporal('MH caído')), \
                patch.object(self.Move, '_fe_job_intento', return_value=(1, 10)):
            with self.assertRaises(RetryableJobError):
                self.move._job_transmitir_dte()

    def test_job_ultimo_intento_queda_por_transmitir(self):
        with patch.object(self.Move, '_fe_transmitir', side_effect=MHErrorTemporal('MH caído')), \
                patch.object(self.Move, '_fe_job_intento', return_value=(10, 10)):
            self.move._job_transmitir_dte()
        self.assertEqual(self.move.dte_estado, 'POR TRANSMITIR')
        self.assertTrue(self.move.activity_ids)

    def test_job_error_definitivo(self):
        with patch.object(self.Move, '_fe_transmitir', side_effect=MHErrorDefinitivo('firma inválida')), \
                patch.object(self.Move, '_fe_job_intento', return_value=(1, 10)):
            self.move._job_transmitir_dte()
        self.assertEqual(self.move.dte_estado, 'ERROR')
        self.assertIn('firma inválida', self.move.dte_error)

    def test_job_rechazado_no_encadena(self):
        def transmitir(move, *args, **kwargs):
            move.dte_estado = 'RECHAZADO'
            move.dte_error = 'malo'
            return 'RECHAZADO'

        with patch.object(self.Move, '_fe_transmitir', transmitir), trap_jobs() as trap:
            self.move._job_transmitir_dte()
            trap.assert_jobs_count(0)
        self.assertTrue(self.move.activity_ids)

    def test_correo_no_se_duplica_si_el_trabajo_esta_en_ejecucion(self):
        self.move.sello = 'SELLO'
        Job = self.env['queue.job']
        job = self.move._fe_encolar_correo()
        registro = Job.search([('uuid', '=', job.uuid)])
        # identity_exact por sí solo no descarta duplicados de un trabajo ya iniciado
        registro.state = 'started'
        self.move.action_enviar_correo_dte_cola()
        self.assertEqual(Job.search_count([('identity_key', '=', registro.identity_key)]), 1)
        # terminado el anterior, un nuevo clic sí reenvía
        registro.state = 'done'
        self.move.action_enviar_correo_dte_cola()
        self.assertEqual(Job.search_count([('identity_key', '=', registro.identity_key)]), 2)

    def test_job_correo_reintenta_si_falla(self):
        self.move.sello = 'SELLO'
        with patch.object(self.Move, 'enviar_correo_dte'), \
                patch.object(self.Move, '_fe_correo_error', return_value='SMTP caído'), \
                patch.object(self.Move, '_fe_job_intento', return_value=(1, 5)):
            with self.assertRaises(RetryableJobError):
                self.move._job_enviar_correo_dte()

    # ------------------------------------------------------------------ token
    def test_token_vigente_no_se_renueva(self):
        with patch(CLIENTE + '.solicitar_token') as solicitar:
            self.assertEqual(self.ambiente._fe_token(), 'Bearer vigente')
        solicitar.assert_not_called()

    def test_token_vencido_se_renueva_con_vencimiento(self):
        self.registry.enter_test_mode(self.cr)
        self.addCleanup(self.registry.leave_test_mode)
        self.ambiente.token_vencimiento = fields.Datetime.now() - timedelta(minutes=1)
        self.ambiente.env.flush_all()
        with patch(CLIENTE + '.solicitar_token', return_value=('Bearer nuevo', {})):
            self.assertEqual(self.ambiente._fe_token(), 'Bearer nuevo')
        self.assertGreater(self.ambiente.token_vencimiento, fields.Datetime.now())


class TestMHClient(TransactionCase):
    """Clasificación de errores del cliente HTTP."""

    def _respuesta(self, status, datos=None):
        class R:
            status_code = status
            ok = status < 400
            text = json.dumps(datos) if datos is not None else '<html>'

            def json(self):
                if datos is None:
                    raise ValueError
                return datos
        return R()

    def test_mh_5xx_es_temporal(self):
        cliente = MHClient('https://mh', 'https://f', obtener_token=lambda: 't')
        with patch('requests.post', return_value=self._respuesta(503)):
            with self.assertRaises(MHErrorTemporal):
                cliente.recepcion_dte({})

    def test_mh_rechazo_400_no_es_error(self):
        cliente = MHClient('https://mh', 'https://f', obtener_token=lambda: 't')
        with patch('requests.post', return_value=self._respuesta(400, {'estado': 'RECHAZADO'})):
            _texto, datos = cliente.recepcion_dte({})
        self.assertEqual(datos['estado'], 'RECHAZADO')

    def test_token_rechazado_se_renueva_una_vez(self):
        descartes = []
        cliente = MHClient('https://mh', 'https://f', obtener_token=lambda: 't',
                           descartar_token=lambda: descartes.append(1))
        respuestas = [self._respuesta(401), self._respuesta(200, {'estado': 'PROCESADO'})]
        with patch('requests.post', side_effect=respuestas):
            _texto, datos = cliente.recepcion_dte({})
        self.assertEqual(datos['estado'], 'PROCESADO')
        self.assertEqual(descartes, [1])

    def test_firmador_rechazo_es_definitivo(self):
        cliente = MHClient('https://mh', 'https://f')
        with patch('requests.post', return_value=self._respuesta(200, {'status': 'ERROR', 'body': 'clave'})):
            with self.assertRaises(MHErrorDefinitivo):
                cliente.firmar('{}')
