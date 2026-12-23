# -*- coding: utf-8 -*-
"""Serialización de los JSON de DTE. Librería pura, no define modelos de Odoo."""
import json


def _limpiar(valor, vacios_a_null):
    """Convierte False (y opcionalmente '') en None, recursivamente. No toca el contenido de los textos."""
    if valor is False:
        return None
    if vacios_a_null and valor == '' and isinstance(valor, str):
        return None
    if isinstance(valor, dict):
        return {k: _limpiar(v, vacios_a_null) for k, v in valor.items()}
    if isinstance(valor, (list, tuple)):
        return [_limpiar(v, vacios_a_null) for v in valor]
    return valor


def dumps_dte(datos, vacios_a_null=False):
    """json.dumps donde los booleanos False salen como null (campos vacíos de Odoo) y,
    con `vacios_a_null`, los textos vacíos también.

    Reemplaza la limpieza anterior hecha con str.replace sobre el JSON ya serializado, que
    alteraba cualquier texto con 'None', 'False', 'false', comillas finales o '' (descripciones,
    firma, contraseña) y podía dejar un JSON inválido."""
    return json.dumps(_limpiar(datos, vacios_a_null))
