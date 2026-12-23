# -*- coding: utf-8 -*-
"""Validación de IVA retenido / percibido en el resumen del CCF.

Se prueba la lógica con apuntes simulados (sin crear facturas ni conectar a MH).
Uso: odoo -d <bd> -i sv_fe --test-enable --test-tags /sv_fe --stop-after-init
"""
from types import SimpleNamespace

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


class _Esquema:
    def __init__(self, v2):
        self.v2 = v2

    def _desde(self, version):
        return self.v2


def _linea(grupo, balance):
    return SimpleNamespace(
        balance=balance,
        tax_line_id=SimpleNamespace(tax_group_id=SimpleNamespace(code=grupo)) if grupo else False)


@tagged('post_install', '-at_install')
class TestCcfRetencionPercepcion(TransactionCase):

    def _validar(self, lineas, resumen, v2=True):
        fake = SimpleNamespace(
            ensure_one=lambda: None,
            line_ids=lineas,
            _fe_esquema=lambda: _Esquema(v2))
        return type(self.env['account.move'])._validar_retencion_percepcion_ccf(fake, resumen)

    def test_cuadra_v2(self):
        lineas = [_linea('retencion', 1.0), _linea('persepcion', -2.0), _linea('iva', 13.0)]
        self._validar(lineas, {'ivaRete': 1.0, 'ivaPerci': 2.0})

    def test_cuadra_v1(self):
        lineas = [_linea('retencion', -1.0)]
        self._validar(lineas, {'ivaRete1': 1.0, 'ivaPerci1': 0.0}, v2=False)

    def test_codigo_grupo_con_mayuscula(self):
        lineas = [_linea('Percepcion', 50.0), _linea('Retencion', -1.0)]
        self._validar(lineas, {'ivaRete': 1.0, 'ivaPerci': 50.0})

    def test_sin_impuestos(self):
        self._validar([_linea('iva', 13.0), _linea(None, 100.0)], {'ivaRete': 0, 'ivaPerci': 0})

    def test_falta_campo(self):
        with self.assertRaises(UserError):
            self._validar([_linea('retencion', 1.0)], {'ivaPerci': 0})

    def test_retencion_no_viaja(self):
        with self.assertRaises(UserError):
            self._validar([_linea('retencion', 1.0)], {'ivaRete': 0, 'ivaPerci': 0})

    def test_percepcion_no_viaja(self):
        with self.assertRaises(UserError):
            self._validar([_linea('persepcion', 2.0)], {'ivaRete': 0, 'ivaPerci': 0})

    def test_nombre_v1_en_v2_falla(self):
        with self.assertRaises(UserError):
            self._validar([], {'ivaRete1': 0, 'ivaPerci1': 0}, v2=True)
