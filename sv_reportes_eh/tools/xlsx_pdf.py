# -*- coding: utf-8 -*-
"""Convierte un Excel (openpyxl) en HTML con el mismo formato para imprimirlo
como PDF. Así el PDF de un reporte SV es exactamente su Excel: mismas celdas,
celdas combinadas, negritas, colores, bordes, alineación, anchos de columna y
formato numérico.
"""
import datetime
import re
from html import escape
from io import BytesIO

from openpyxl import load_workbook
from openpyxl.utils import column_index_from_string, get_column_letter

DEFAULT_COL_WIDTH = 8.43
DEFAULT_FONT_SIZE = 11

CSS = """
@page { margin: 0; }
body { font-family: Arial, Helvetica, sans-serif; margin: 0; color: #000; }
.sv-sheet { page-break-after: always; }
.sv-sheet:last-child { page-break-after: auto; }
table.sv-xlsx { border-collapse: collapse; table-layout: fixed; width: 100%; }
/* Como en Excel: el texto se desborda sobre la celda vacía de la derecha */
table.sv-xlsx td { padding: 1px 4px; vertical-align: bottom; white-space: pre;
                   overflow: visible; font-size: 9pt; }
table.sv-xlsx tr { page-break-inside: avoid; }
table.sv-xlsx tr.sv-empty td { height: 12px; }
"""


def _rgb(color):
    """Color de openpyxl -> '#RRGGBB' (None si es de tema o vacío)."""
    if color is None:
        return None
    value = getattr(color, 'rgb', None)
    if not isinstance(value, str) or len(value) < 6:
        return None
    value = value[-6:]
    if not re.fullmatch(r'[0-9A-Fa-f]{6}', value):
        return None
    return '#' + value


def _format_number(value, fmt):
    fmt = fmt or 'General'
    if fmt == 'General':
        if isinstance(value, float):
            return ('%.2f' % value).rstrip('0').rstrip('.') if value != int(value) else str(int(value))
        return str(value)
    decimals = 0
    match = re.search(r'0\.(0+)', fmt)
    if match:
        decimals = len(match.group(1))
    thousands = ',' in fmt
    text = ('{:,.%df}' if thousands else '{:.%df}') % decimals
    text = text.format(abs(value))
    prefix = '$ ' if '$' in fmt else ''
    if '%' in fmt:
        text = (('{:,.%df}' if thousands else '{:.%df}') % decimals).format(abs(value) * 100) + '%'
        prefix = ''
    sign = '-' if value < 0 else ''
    return f'{sign}{prefix}{text}'


def _format_date(value, fmt):
    fmt = (fmt or '').upper()
    if 'DD/MM/YYYY' in fmt or 'DD/MM/YY' in fmt:
        return value.strftime('%d/%m/%Y')
    return value.strftime('%d/%m/%Y')


def _cell_value(ws, cell, depth=0):
    """Valor de la celda; las fórmulas =SUM(A1:B9) se calculan (un Excel
    generado con openpyxl no guarda el resultado de sus fórmulas)."""
    value = cell.value
    if isinstance(value, str) and value.startswith('='):
        match = re.fullmatch(r'=SUM\(\$?([A-Z]+)\$?(\d+):\$?([A-Z]+)\$?(\d+)\)', value.replace(' ', '').upper())
        if not match or depth > 20:
            return None
        c1, r1 = column_index_from_string(match.group(1)), int(match.group(2))
        c2, r2 = column_index_from_string(match.group(3)), int(match.group(4))
        total = 0.0
        for r in range(min(r1, r2), max(r1, r2) + 1):
            for c in range(min(c1, c2), max(c1, c2) + 1):
                v = _cell_value(ws, ws.cell(row=r, column=c), depth + 1)
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    total += v
        return total
    return value


def _cell_text(cell, value):
    if value is None:
        return ''
    if isinstance(value, bool):
        return 'VERDADERO' if value else 'FALSO'
    if isinstance(value, (int, float)):
        return _format_number(value, cell.number_format)
    if isinstance(value, (datetime.date, datetime.datetime)):
        return _format_date(value, cell.number_format)
    return str(value)


def _cell_style(cell, value):
    styles = []
    font = cell.font
    if font is not None:
        if font.b:
            styles.append('font-weight:bold')
        if font.i:
            styles.append('font-style:italic')
        if font.u:
            styles.append('text-decoration:underline')
        size = font.sz or DEFAULT_FONT_SIZE
        # Escala para que una hoja de ~130 caracteres quepa en carta horizontal
        styles.append('font-size:%.1fpt' % (float(size) * 1.0))
        color = _rgb(font.color)
        if color:
            styles.append('color:%s' % color)
    fill = cell.fill
    if fill is not None and fill.fill_type == 'solid':
        bg = _rgb(fill.fgColor) or _rgb(fill.start_color)
        if bg and bg.upper() != '#000000':
            styles.append('background-color:%s' % bg)
    align = cell.alignment
    horizontal = align.horizontal if align is not None else None
    if not horizontal or horizontal == 'general':
        horizontal = 'right' if isinstance(value, (int, float)) and not isinstance(value, bool) else 'left'
    if horizontal in ('center', 'centerContinuous'):
        horizontal = 'center'
    if horizontal not in ('left', 'right', 'center', 'justify'):
        horizontal = 'left'
    styles.append('text-align:%s' % horizontal)
    if align is not None and align.wrap_text:
        styles.append('white-space:pre-wrap')
    if align is not None and align.vertical == 'center':
        styles.append('vertical-align:middle')
    border = cell.border
    if border is not None:
        for side_name in ('top', 'right', 'bottom', 'left'):
            side = getattr(border, side_name)
            if side is not None and side.style:
                width = '2px' if side.style in ('medium', 'thick', 'double') else '1px'
                kind = 'double' if side.style == 'double' else 'solid'
                styles.append('border-%s:%s %s %s' % (side_name, width, kind, _rgb(side.color) or '#000'))
    return ';'.join(styles)


def _sheet_html(ws):
    max_row = ws.max_row or 0
    max_col = ws.max_column or 0
    if not max_row or not max_col:
        return ''

    spans = {}
    covered = set()
    for rng in ws.merged_cells.ranges:
        spans[(rng.min_row, rng.min_col)] = (rng.max_row - rng.min_row + 1, rng.max_col - rng.min_col + 1)
        for r in range(rng.min_row, rng.max_row + 1):
            for c in range(rng.min_col, rng.max_col + 1):
                if (r, c) != (rng.min_row, rng.min_col):
                    covered.add((r, c))
        max_col = max(max_col, rng.max_col)
        max_row = max(max_row, rng.max_row)

    widths = []
    for c in range(1, max_col + 1):
        dim = ws.column_dimensions.get(get_column_letter(c))
        width = dim.width if dim is not None and dim.width else DEFAULT_COL_WIDTH
        widths.append(float(width))
    total = sum(widths) or 1.0

    out = ['<div class="sv-sheet"><table class="sv-xlsx"><colgroup>']
    for width in widths:
        out.append('<col style="width:%.3f%%"/>' % (width * 100.0 / total))
    out.append('</colgroup><tbody>')
    for r in range(1, max_row + 1):
        cells = []
        has_content = False
        for c in range(1, max_col + 1):
            if (r, c) in covered:
                continue
            cell = ws.cell(row=r, column=c)
            value = _cell_value(ws, cell)
            text = _cell_text(cell, value)
            has_content = has_content or bool(text.strip())
            attrs = ''
            if (r, c) in spans:
                rowspan, colspan = spans[(r, c)]
                if rowspan > 1:
                    attrs += ' rowspan="%d"' % rowspan
                if colspan > 1:
                    attrs += ' colspan="%d"' % colspan
            style = _cell_style(cell, value)
            vecina = ws.cell(row=r, column=c + 1).value if c < max_col else None
            if (r, c) in spans or (vecina not in (None, '') and (r, c + 1) not in covered):
                # Como en Excel: el texto solo se desborda sobre una celda vacía;
                # las celdas combinadas nunca se desbordan.
                style += ';overflow:hidden'
            cells.append('<td%s style="%s">%s</td>' % (attrs, style, escape(text)))
        out.append('<tr%s>%s</tr>' % ('' if has_content else ' class="sv-empty"', ''.join(cells)))
    out.append('</tbody></table></div>')
    return ''.join(out)


def xlsx_to_html(content, title=''):
    """Bytes de un .xlsx -> documento HTML completo (una sección por hoja)."""
    workbook = load_workbook(BytesIO(content))  # con fórmulas: se calculan en _cell_value
    body = ''.join(_sheet_html(ws) for ws in workbook.worksheets)
    return (
        '<!DOCTYPE html><html><head><meta charset="utf-8"/>'
        '<title>%s</title><style>%s</style></head><body>%s</body></html>'
        % (escape(title or ''), CSS, body)
    )
