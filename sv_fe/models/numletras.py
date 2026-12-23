# -*- coding: utf-8 -*-
"""Utilidades para convertir números a letras. Librería pura, no define modelos de Odoo."""

_INDICADOR = [("", ""), ("MIL", "MIL"), ("MILLON", "MILLONES"), ("MIL", "MIL"), ("BILLON", "BILLONES")]
_CENTENAS = ["", ("CIEN", "CIENTO"), "DOSCIENTOS", "TRESCIENTOS", "CUATROCIENTOS", "QUINIENTOS",
             "SEISCIENTOS", "SETECIENTOS", "OCHOCIENTOS", "NOVECIENTOS"]
_DECENAS = ["",
            ("DIEZ", "ONCE", "DOCE", "TRECE", "CATORCE", "QUINCE", "DIECISEIS", "DIECISIETE", "DIECIOCHO", "DIECINUEVE"),
            ("VEINTE", "VEINTIUNO", "VEINTIDOS", "VEINTITRES", "VEINTICUATRO", "VEINTICINCO", "VEINTISEIS",
             "VEINTISIETE", "VEINTIOCHO", "VEINTINUEVE"),
            ("TREINTA", "TREINTA Y "), ("CUARENTA", "CUARENTA Y "), ("CINCUENTA", "CINCUENTA Y "),
            ("SESENTA", "SESENTA Y "), ("SETENTA", "SETENTA Y "), ("OCHENTA", "OCHENTA Y "),
            ("NOVENTA", "NOVENTA Y ")]
_UNIDADES = ["", ("UN", "UNO"), "DOS", "TRES", "CUATRO", "CINCO", "SEIS", "SIETE", "OCHO", "NUEVE"]
_DIGITOS = {'0': 'cero', '1': 'uno', '2': 'dos', '3': 'tres', '4': 'cuatro', '5': 'cinco',
            '6': 'seis', '7': 'siete', '8': 'ocho', '9': 'nueve', '-': '-'}


def numero_to_letras(numero):
    """Convierte un monto a letras, ej. 1250.5 -> 'MIL DOSCIENTOS CINCUENTA CON 50/100'."""
    entero = int(numero)
    decimal = int(round((numero - entero) * 100))
    contador = 0
    numero_letras = ""
    while entero > 0:
        a = entero % 1000
        en_letras = convierte_cifra(a, 1 if contador == 0 else 0).strip()
        if a == 0:
            numero_letras = en_letras + " " + numero_letras
        elif a == 1:
            if contador in (1, 3):
                numero_letras = _INDICADOR[contador][0] + " " + numero_letras
            else:
                numero_letras = en_letras + " " + _INDICADOR[contador][0] + " " + numero_letras
        else:
            numero_letras = en_letras + " " + _INDICADOR[contador][1] + " " + numero_letras
        numero_letras = numero_letras.strip()
        contador += 1
        entero = int(entero / 1000)
    return (numero_letras or "CERO") + " CON " + (str(decimal) if decimal >= 10 else '0' + str(decimal)) + "/100"


def convierte_cifra(numero, sw):
    """Convierte un número de 0 a 999 a letras. `sw` elige 'UN'(0) o 'UNO'(1) y 'CIEN'/'CIENTO'."""
    centena = int(numero / 100)
    decena = int((numero - (centena * 100)) / 10)
    unidad = int(numero - (centena * 100 + decena * 10))

    texto_centena = _CENTENAS[centena]
    if centena == 1:
        texto_centena = texto_centena[1] if (decena + unidad) != 0 else texto_centena[0]

    texto_decena = _DECENAS[decena]
    if decena in (1, 2):
        texto_decena = texto_decena[unidad]
    elif decena > 2:
        texto_decena = texto_decena[1] if unidad != 0 else texto_decena[0]

    texto_unidad = ""
    if decena not in (1, 2):  # del 10 al 29 la decena ya trae la unidad (ONCE, VEINTICINCO)
        texto_unidad = _UNIDADES[unidad]
        if unidad == 1:
            texto_unidad = texto_unidad[sw]
    return " ".join(p.strip() for p in (texto_centena, texto_decena, texto_unidad) if p.strip())


def calculo_letras(campo):
    """Deletrea los dígitos de una cadena: '12-3' -> 'uno dos - tres'."""
    return ' '.join(_DIGITOS[c] for c in campo if c in _DIGITOS)
