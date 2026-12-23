"""Utilidades de formato en español para los documentos de RRHH."""
from babel.dates import format_date
from num2words import num2words


def format_long_date(value):
    """16 de octubre de 2026"""
    return format_date(value, "d 'de' MMMM 'de' y", locale='es') if value else ''


def amount_to_words(amount):
    """1250.5 -> 'MIL DOSCIENTOS CINCUENTA 50/100 DÓLARES'"""
    dollars, cents = divmod(round(amount * 100), 100)
    return f"{num2words(dollars, lang='es').upper()} {cents:02d}/100 DÓLARES"
