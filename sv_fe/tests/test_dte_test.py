# -*- coding: utf-8 -*-
"""Pruebas del botón DTE TEST (simulación para demostraciones).

Uso: odoo -d <bd> -i sv_fe --test-enable --test-tags /sv_fe --stop-after-init
"""
import json
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestDteTest(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.move = cls.env['account.move'].create({'move_type': 'entry'})
        cls.move.write({'state': 'posted', 'uuid': 'ABC-123', 'control': 'DTE-01-1',
                        'doc_firmado': 'JWS-REAL'})
        cls.Move = type(cls.move)

    def setUp(self):
        super().setUp()

        def vista_previa(move):
            move.doc_json = json.dumps({'identificacion': {'ambiente': '01', 'fecEmi': '2026-01-31'}})

        # el armado del DTE y el PDF dependen de toda la configuración FE
        for p in (patch.object(self.Move, '_fe_resolver_esquema'),
                  patch.object(self.Move, '_fe_json_vista_previa', vista_previa),
                  patch.object(self.Move, '_fe_test_pdf', return_value=b'%PDF-1.4')):
            p.start()
            self.addCleanup(p.stop)

    def _simular(self, estado):
        with patch('requests.post') as post:
            self.env['sv_fe.dte_test'].create({'move_id': self.move.id, 'estado': estado}).action_simular()
        post.assert_not_called()

    def test_procesado_no_toca_los_datos_reales(self):
        self._simular('PROCESADO')
        self.assertEqual(self.move.dte_test_estado, 'PROCESADO')
        self.assertTrue(self.move.dte_test_sello.startswith('TEST'))
        self.assertFalse(self.move.sello)
        self.assertFalse(self.move.dte_estado)
        self.assertFalse(self.move.doc_respuesta)
        self.assertFalse(self.move.date_confirm)
        self.assertIn('ambiente=00', self.move.dte_qr)
        self.assertIn('fechaEmi=2026-01-31', self.move.dte_qr)

    def test_adjunta_pdf_y_json_en_el_chatter(self):
        self._simular('PROCESADO')
        adjuntos = self.move.message_ids.attachment_ids.sorted('name')
        self.assertEqual(adjuntos.mapped('name'), ['TEST-DTE-01-1.json', 'TEST-DTE-01-1.pdf'])
        datos = json.loads(adjuntos[0].raw)
        self.assertEqual(datos['identificacion']['ambiente'], '00')
        self.assertEqual(datos['selloRecepcion'], self.move.dte_test_sello)
        self.assertIsNone(datos['documento'])

    def test_rechazado_no_tiene_sello(self):
        self._simular('PROCESADO')
        self._simular('RECHAZADO')
        self.assertEqual(self.move.dte_test_estado, 'RECHAZADO')
        self.assertFalse(self.move.dte_test_sello)
        self.assertFalse(self.move.dte_qr)
        respuesta = json.loads(self.move.dte_test_respuesta)
        self.assertEqual(respuesta['estado'], 'RECHAZADO')
        self.assertTrue(respuesta['observaciones'])

    def test_invalidado_conserva_el_sello(self):
        self._simular('PROCESADO')
        sello = self.move.dte_test_sello
        self._simular('INVALIDADO')
        self.assertEqual(self.move.dte_test_estado, 'INVALIDADO')
        self.assertEqual(self.move.dte_test_sello, sello)

    def test_no_disponible_si_ya_se_transmitio(self):
        self.move.sello = 'SELLO-REAL'
        with self.assertRaises(UserError):
            self.move.action_dte_test()
        with self.assertRaises(UserError):
            self._simular('PROCESADO')

    def test_borrador_descarta_la_simulacion(self):
        self._simular('PROCESADO')
        self.move.button_draft()
        self.assertFalse(self.move.dte_test_estado)
        self.assertFalse(self.move.dte_test_sello)

    def test_factura_sin_ordenes_del_pos(self):
        """sv_fe no depende del Punto de Venta: sin él, account.move no tiene pos_order_ids.
        Solo detecta el problema en una base sin point_of_sale."""
        self.assertIsNone(self.move._fe_id_propina())
        posicion = self.env['account.fiscal.position'].create({'name': 'Posición DTE TEST'})
        cliente = self.env['res.partner'].create({
            'name': 'Cliente DTE TEST', 'property_account_position_id': posicion.id})
        factura = self.env['account.move'].new({'move_type': 'out_invoice', 'partner_id': cliente.id})
        factura.cambiar_impuesto()
        factura.actulizar_impuesto()
        self.assertEqual(factura.fiscal_position_id, posicion)
