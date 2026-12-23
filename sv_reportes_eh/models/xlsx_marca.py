# -*- coding: utf-8 -*-
"""Quita la línea "Made with ... from Melbourne by ERP Heritage" de los Excel
genéricos de eh (no edita el código de eh: reemplaza el método al cargar)."""
from odoo.addons.sv_base_eh.tools.xlsx_writer import XlsxReportWriter


def _sin_pie_de_marca(self):
    return None


XlsxReportWriter._write_brand_footer = _sin_pie_de_marca
