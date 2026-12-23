# -*- coding: utf-8 -*-
"""Catálogos y utilidades compartidas.

Fuentes de los catálogos de las columnas S, T, U y V del anexo F-14:
"Manual de Usuario para la carga de Archivo del Anexo de Retenciones de Impuesto sobre la Renta ...
F-14 V16, octubre 2025", Ministerio de Hacienda, págs. 5-7. Los códigos son los mismos que sv_fe
usa en las compras (account.move), por eso se reutilizan sus listas.
"""
import re
import unicodedata

from odoo.addons.sv_fe.models.dte_account_move import (
    CLASIFICACION,
    SECTOR,
    TIPO_COSTO_GASTO,
    TIPO_OPERACIONDTE_COMPRAS,
)

OPERATION_TYPES = TIPO_OPERACIONDTE_COMPRAS      # Columna S
CLASSIFICATIONS = CLASIFICACION                  # Columna T
SECTORS = SECTOR                                 # Columna U
COST_TYPES = TIPO_COSTO_GASTO                    # Columna V

DOMICILE = [('1', 'Domiciliado'), ('2', 'No domiciliado')]

# Clasificación tributaria del tipo de retención (requisito funcional, no es una columna del archivo).
TAX_CLASSIFICATIONS = [
    ('acreditable', 'Retención acreditable'),
    ('definitiva', 'Retención definitiva'),
    ('no_domiciliado', 'Retención a no domiciliados'),
    ('financiera', 'Retención por operaciones financieras'),
    ('otra', 'Otra retención'),
]

# Categorías del apéndice "Código de retenciones de impuesto sobre la renta" del manual F-14 v16.
INCOME_CODE_CATEGORIES = [
    ('acreditable', 'Retenciones acreditables en liquidación anual'),
    ('definitiva', 'Retenciones no acreditables (entero definitivo)'),
    ('sin_retencion', 'Ingresos gravados sin retención'),
    ('no_gravado', 'Ingresos no gravados'),
]

RECORD_STATES = [
    ('draft', 'Borrador'),
    ('confirmed', 'Confirmada'),
    ('posted', 'Contabilizada'),
    ('included', 'Incluida en declaración'),
    ('declared', 'Declarada'),
    ('paid', 'Pagada'),
    ('cancel', 'Cancelada'),
]
# Estados en los que la retención ya está en una declaración: no se modifica ni se elimina.
PROTECTED_STATES = ('included', 'declared', 'paid')

RECORD_ORIGINS = [
    ('invoice', 'Factura de proveedor'),
    ('payroll', 'Nómina'),
    ('manual', 'Manual'),
]

MONTHS = [(str(m), name) for m, name in enumerate(
    ['Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio', 'Julio', 'Agosto', 'Septiembre',
     'Octubre', 'Noviembre', 'Diciembre'], start=1)]

# Código de país de El Salvador en la tabla de países del manual F-14 v16 (pág. 19).
SV_COUNTRY_CODE = '9300'


def only_digits(value):
    """Documento sin guiones, espacios ni otros caracteres; '' si está vacío o es 'NA'."""
    value = (value or '').strip()
    if value.upper() == 'NA':
        return ''
    return re.sub(r'\D', '', value)


def clean_name(value, max_len=None):
    """Mayúsculas, sin tildes ni diéresis (se conserva la Ñ), sin comillas, comas ni punto y coma y
    con un solo espacio entre palabras. Los manuales piden el nombre en mayúsculas, sin comillas
    (F-14) y sin comas ni acentos (F-910)."""
    value = (value or '').upper().replace('Ñ', '\0')
    value = unicodedata.normalize('NFKD', value)
    value = ''.join(c for c in value if not unicodedata.combining(c)).replace('\0', 'Ñ')
    value = re.sub(r'["\';,]', ' ', value)
    value = re.sub(r'\s+', ' ', value).strip()
    if max_len:
        value = value[:max_len].strip()
    return value


def valid_fiscal_combination(operation, classification, sector, cost_type):
    """Regla de uso de los códigos S, T, U y V (manual F-14 v16, págs. 5 y 6).

    Devuelve un mensaje de error o False si la combinación es válida."""
    values = (operation or '', classification or '', sector or '', cost_type or '')
    if not all(values):
        return "Complete Tipo de operación, Clasificación, Sector y Tipo de costo/gasto."
    for special in ('0', '8', '9'):
        if special in values and values != (special,) * 4:
            return ("Con el código %s las cuatro columnas (Tipo de operación, Clasificación, Sector y "
                    "Tipo de costo/gasto) deben llevar %s." % (special, special))
    if values[0] in ('0', '8', '9'):
        return False
    if values[1] == '1':  # Costo
        allowed = {'4', '5', '6', '7'} if values[2] == '1' else {'4', '5'}
    else:                 # Gasto
        allowed = {'1', '2', '3'}
    if values[3] not in allowed:
        return ("El tipo de costo/gasto %s no es válido para la clasificación %s en el sector %s." %
                (values[3], values[1], values[2]))
    return False
