# -*- coding: utf-8 -*-
"""
Generación de PDF del kardex (ReportLab, sin wkhtmltopdf).

Contiene:
  - action_generate_pdf       → encola generación (botón UI)
  - action_reset_pdf          → reinicia / cancela generación
  - print_kardex              → descarga PDF o genera en tiempo real
  - _do_generate_pdf          → procesa 1 chunk (llamado por cron)
  - _generate_pdf_chunk       → genera PDF ReportLab para N productos
  - _generate_pdf_by_category → PDF resumen agrupado por categoría
  - _build_summary_page       → página final de resumen general
  - _merge_pdf_chunks         → une chunks y crea adjunto final
"""
import base64
import io
import logging
from datetime import datetime as dt

from pypdf import PdfWriter, PdfReader
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle

from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, PageBreak

from odoo import models
from odoo.exceptions import ValidationError

_logger = logging.getLogger(__name__)


class KardexPdf(models.Model):
    _inherit = 'sv.kardex'


    # Umbral: kardex con ≤ N productos se genera sincrónico (sin cron/chunks)
    _PDF_SYNC_THRESHOLD = 100

    def action_generate_pdf(self):
        """
        Genera el PDF del kardex.
        - ≤ 100 productos: sincrónico, descarga inmediata.
        - > 100 productos: asincrónico vía cron (chunks).
        """
        self.ensure_one()
        if self.state != 'done':
            raise ValidationError('El kardex debe estar en estado "Listo" para generar el PDF.')

        # Limpiar adjuntos anteriores
        self.env['ir.attachment'].search([
            ('res_model', '=', 'sv.kardex'),
            ('res_id', '=', self.id),
            ('name', 'like', '_pdfchunk_'),
        ]).unlink()
        if self.pdf_attachment_id:
            self.pdf_attachment_id.unlink()

        total = len(self.product_ids)

        if total <= self._PDF_SYNC_THRESHOLD:
            # ── Generación sincrónica ──────────────────────────────────────────
            if self.tipo_reporte == 'consolidado':
                pdf_data = self._generate_pdf_by_category()
                att = self.env['ir.attachment'].create({
                    'name': f'{self.name}_kardex_consolidado.pdf',
                    'type': 'binary',
                    'datas': base64.b64encode(pdf_data),
                    'res_model': 'sv.kardex',
                    'res_id': self.id,
                    'mimetype': 'application/pdf',
                })
                self.write({
                    'state': 'posted',
                    'pdf_attachment_id': att.id,
                    'pdf_progress': total,
                    'pdf_total': total,
                })
                return {
                    'type': 'ir.actions.act_url',
                    'url': f'/web/content/{att.id}?download=true',
                    'target': 'self',
                }

            # Detallado: líneas por producto + página resumen
            pdf_data = self._generate_pdf_chunk(self.product_ids)
            summary_data = self._build_summary_page()

            writer = PdfWriter()
            if pdf_data:
                for page in PdfReader(io.BytesIO(pdf_data)).pages:
                    writer.add_page(page)
            for page in PdfReader(io.BytesIO(summary_data)).pages:
                writer.add_page(page)

            output = io.BytesIO()
            writer.write(output)
            att = self.env['ir.attachment'].create({
                'name': f'{self.name}_kardex.pdf',
                'type': 'binary',
                'datas': base64.b64encode(output.getvalue()),
                'res_model': 'sv.kardex',
                'res_id': self.id,
                'mimetype': 'application/pdf',
            })

            self.write({
                'state': 'posted',
                'pdf_attachment_id': att.id,
                'pdf_progress': total,
                'pdf_total': total,
            })
            return {
                'type': 'ir.actions.act_url',
                'url': f'/web/content/{att.id}?download=true',
                'target': 'self',
            }

        # ── Generación asincrónica (kardex grande > 100 productos) ────────────
        self.write({'state': 'generando_pdf', 'pdf_progress': 0, 'pdf_total': total})
        return {'type': 'ir.actions.client', 'tag': 'reload'}

    def action_reset_pdf(self):
        """Cancela/reinicia la generación: elimina chunks y PDF previo, vuelve a estado 'done'."""
        self.ensure_one()
        self.env['ir.attachment'].search([
            ('res_model', '=', 'sv.kardex'),
            ('res_id', '=', self.id),
            ('name', 'like', '_pdfchunk_'),
        ]).unlink()
        if self.pdf_attachment_id:
            self.pdf_attachment_id.unlink()
        self.write({
            'state': 'done',
            'pdf_progress': 0,
            'pdf_total': 0,
            'pdf_attachment_id': False,
        })

    def print_kardex(self):
        self.ensure_one()
        if self.pdf_attachment_id:
            return {
                'type': 'ir.actions.act_url',
                'url': f'/web/content/{self.pdf_attachment_id.id}?download=true',
                'target': 'self',
            }
        return self.env.ref('sv_kardex.action_report_kardex').report_action(self)

    # ─────────────────────────────────────────────
    # Orquestación de chunks (llamada por cron)
    # ─────────────────────────────────────────────

    def _do_generate_pdf(self):
        """
        Procesa UN chunk de productos. Llamado por cron cada minuto.
        Para agrupación 'por_categoria' genera el PDF completo en una sola pasada.
        """
        self.ensure_one()

        CHUNK_SIZE = 400
        products = self.product_ids
        total = len(products)
        start = self.pdf_progress

        _logger.info('[KARDEX PDF] %s: chunk %d-%d de %d productos',
                     self.name, start, min(start + CHUNK_SIZE, total), total)

        if start >= total:
            self._merge_pdf_chunks()
            return

        # Consolidado: genera todo en una sola pasada
        if self.tipo_reporte == 'consolidado':
            pdf_data = self._generate_pdf_by_category()
            att = self.env['ir.attachment'].create({
                'name': f'{self.name}_kardex_consolidado.pdf',
                'type': 'binary',
                'datas': base64.b64encode(pdf_data),
                'res_model': 'sv.kardex',
                'res_id': self.id,
                'mimetype': 'application/pdf',
            })
            self.write({'pdf_attachment_id': att.id, 'state': 'posted', 'pdf_progress': total})
            return

        batch = products[start:start + CHUNK_SIZE]
        chunk_pdf = self._generate_pdf_chunk(batch)

        if chunk_pdf:
            self.env['ir.attachment'].create({
                'name': f'{self.name}_pdfchunk_{start:06d}.pdf',
                'type': 'binary',
                'datas': base64.b64encode(chunk_pdf),
                'res_model': 'sv.kardex',
                'res_id': self.id,
                'mimetype': 'application/pdf',
            })

        new_progress = start + len(batch)
        self.write({'pdf_progress': new_progress})
        _logger.info('[KARDEX PDF] %s: progreso guardado %d/%d', self.name, new_progress, total)

        if new_progress >= total:
            self._merge_pdf_chunks()

    # ─────────────────────────────────────────────
    # Generación de PDF por productos
    # ─────────────────────────────────────────────

    def _generate_pdf_chunk(self, products):
        """
        Genera PDF ReportLab para un subconjunto de productos.
        Omite productos sin movimientos.
        Estructura: encabezado de reporte → por cada producto:
          - barra de nombre de producto
          - tabla con header 2 niveles + filas de movimientos
          - footer de página (totales acumulados)
          - footer de producto (última página del producto)
        """
        lines_qs = self.env['kardex.lines'].search([
            ('kardex_id', '=', self.id),
            ('product_id', 'in', products.ids),
        ], order='product_id, sequence')

        lines_by_product = {}
        for line in lines_qs:
            pid = line.product_id.id
            if pid not in lines_by_product:
                lines_by_product[pid] = []
            lines_by_product[pid].append(line)

        if self.excluir_sin_movimiento:
            products_with_lines = [p for p in products if lines_by_product.get(p.id)]
        else:
            products_with_lines = list(products)
        if not products_with_lines:
            return None

        buffer = io.BytesIO()
        doc = SimpleDocTemplate(
            buffer,
            pagesize=landscape(A4),
            rightMargin=8 * mm,
            leftMargin=8 * mm,
            topMargin=12 * mm,
            bottomMargin=10 * mm,
        )

        styles = getSampleStyleSheet()

        # Paleta de colores
        GREEN      = colors.HexColor('#3e8762')
        GREEN_DARK = colors.HexColor('#2d6347')
        BLUE       = colors.HexColor('#004085')
        BLUE_LIGHT = colors.HexColor('#dce8f5')
        ENT_BG     = colors.HexColor('#e8f5ee')   # verde muy claro — entradas
        SAL_BG     = colors.HexColor('#fdecea')   # rojo muy claro  — salidas
        SDO_BG     = colors.HexColor('#e8edf5')   # azul muy claro  — saldo
        GREY_LINE  = colors.HexColor('#bbbbbb')
        ALT_BG     = colors.HexColor('#f7f7f7')

        cell_style = ParagraphStyle('Cell', parent=styles['Normal'],
                                    fontSize=6, fontName='Helvetica',
                                    leading=7, wordWrap='LTR')
        cell_bold  = ParagraphStyle('CellBold', parent=cell_style,
                                    fontName='Helvetica-Bold', textColor=colors.white)
        cell_hdr   = ParagraphStyle('CellHdr', parent=cell_style,
                                    fontName='Helvetica-Bold', textColor=colors.white,
                                    fontSize=5.5, leading=7)
        cell_grp   = ParagraphStyle('CellGrp', parent=cell_style,
                                    fontName='Helvetica-Bold', textColor=colors.white,
                                    fontSize=6.5, leading=8)

        # 18 columnas — anchos suman ≈ 278mm (landscape A4 ≈ 277mm de área)
        COL_WIDTHS = [
            6*mm,   # #
            16*mm,  # Fecha
            20*mm,  # Bodega
            10*mm,  # UOM
            14*mm,  # Tipo Mov
            12*mm,  # Tipo Doc
            28*mm,  # No Doc
            28*mm,  # Partner
            11*mm,  # NRC
            13*mm, 13*mm, 15*mm,  # Entradas: Cant | Costo | Valor
            13*mm, 13*mm, 15*mm,  # Salidas:  Cant | Costo | Valor
            13*mm, 13*mm, 15*mm,  # Saldo:    Cant | Costo | Valor
        ]
        TOTAL_WIDTH = sum(COL_WIDTHS)

        def fmt(val, decimals=4):
            if val is None or val is False:
                return ''
            return ('{:.%df}' % decimals).format(val)

        # Header de 2 niveles
        grp_row = [
            Paragraph('INFORMACIÓN', cell_grp),
            '', '', '', '', '', '', '', '',
            Paragraph('ENTRADAS', cell_grp), '', '',
            Paragraph('SALIDAS', cell_grp),  '', '',
            Paragraph('SALDO', cell_grp),    '', '',
        ]
        col_header_row = [Paragraph(h, cell_hdr) for h in [
            '#', 'Fecha', 'Bodega', 'UOM', 'Tipo Mov', 'Tipo Doc',
            'No. Doc', 'Partner', 'NRC',
            'Cant.', 'Costo', 'Valor',
            'Cant.', 'Costo', 'Valor',
            'Cant.', 'Costo', 'Valor',
        ]]

        # Estilos de footer de página y producto
        footer_bg   = colors.HexColor('#d4edda')   # verde claro
        footer_line = colors.HexColor('#2d6347')   # verde oscuro
        page_ft_bg  = colors.HexColor('#f0f4e8')   # verde muy pálido
        page_ft_ln  = colors.HexColor('#3e8762')

        fs     = ParagraphStyle('FootSub', parent=cell_bold,
                                textColor=colors.HexColor('#004085'), fontSize=6)
        fs_lbl = ParagraphStyle('FootLbl', parent=cell_bold,
                                textColor=colors.HexColor('#004085'), fontSize=5, leading=7)
        fs_pg  = ParagraphStyle('FootPg', parent=cell_bold,
                                textColor=colors.HexColor('#2d6347'), fontSize=5.5, leading=7)

        ROWS_PER_PAGE = 18

        def build_table_style(data_start, data_end, footer_rows):
            """Construye TableStyle dado rango de filas de datos y dict de metadatos de footers."""
            s = [
                # Fila 0: grupos
                ('BACKGROUND', (0, 0),  (8, 0),  GREEN_DARK),
                ('BACKGROUND', (9, 0),  (11, 0), colors.HexColor('#2a7a52')),
                ('BACKGROUND', (12, 0), (14, 0), colors.HexColor('#c0392b')),
                ('BACKGROUND', (15, 0), (17, 0), BLUE),
                ('TEXTCOLOR',  (0, 0),  (-1, 0), colors.white),
                ('FONTNAME',   (0, 0),  (-1, 0), 'Helvetica-Bold'),
                ('ALIGN',      (0, 0),  (-1, 0), 'CENTER'),
                ('VALIGN',     (0, 0),  (-1, 0), 'MIDDLE'),
                ('SPAN',       (0, 0),  (8, 0)),
                ('SPAN',       (9, 0),  (11, 0)),
                ('SPAN',       (12, 0), (14, 0)),
                ('SPAN',       (15, 0), (17, 0)),
                # Fila 1: nombres de columnas
                ('BACKGROUND', (0, 1),  (8, 1),  GREEN),
                ('BACKGROUND', (9, 1),  (11, 1), colors.HexColor('#27ae60')),
                ('BACKGROUND', (12, 1), (14, 1), colors.HexColor('#e74c3c')),
                ('BACKGROUND', (15, 1), (17, 1), colors.HexColor('#2980b9')),
                ('TEXTCOLOR',  (0, 1),  (-1, 1), colors.white),
                ('FONTNAME',   (0, 1),  (-1, 1), 'Helvetica-Bold'),
                ('ALIGN',      (0, 1),  (-1, 1), 'CENTER'),
                ('VALIGN',     (0, 1),  (-1, 1), 'MIDDLE'),
                # Filas de datos
                ('FONTNAME',   (0, data_start), (-1, data_end), 'Helvetica'),
                ('FONTSIZE',   (0, 0),          (-1, -1),       6),
                ('ALIGN',      (0, data_start), (1, data_end),  'CENTER'),
                ('ALIGN',      (9, data_start), (-1, data_end), 'RIGHT'),
                ('ALIGN',      (2, data_start), (8, data_end),  'LEFT'),
                ('VALIGN',     (0, data_start), (-1, data_end), 'TOP'),
                ('BACKGROUND', (9,  data_start), (11, data_end), ENT_BG),
                ('BACKGROUND', (12, data_start), (14, data_end), SAL_BG),
                ('BACKGROUND', (15, data_start), (17, data_end), SDO_BG),
                # Grid y padding
                ('GRID',         (0, 0), (-1, -1), 0.25, GREY_LINE),
                ('TOPPADDING',   (0, 0), (-1, -1), 2),
                ('BOTTOMPADDING',(0, 0), (-1, -1), 2),
                ('LEFTPADDING',  (0, 0), (-1, -1), 2),
                ('RIGHTPADDING', (0, 0), (-1, -1), 2),
                # Separadores de sección
                ('LINEAFTER', (8, 0),  (8, -1),  0.75, colors.HexColor('#555555')),
                ('LINEAFTER', (11, 0), (11, -1), 0.75, colors.HexColor('#555555')),
                ('LINEAFTER', (14, 0), (14, -1), 0.75, colors.HexColor('#555555')),
            ]
            # Filas alternas en columnas de información
            for i in range(data_start, data_end + 1):
                if i % 2 == 0:
                    s.append(('BACKGROUND', (0, i), (8, i), ALT_BG))
            # Estilos de filas footer (página y producto)
            for fi, meta in footer_rows.items():
                s += [
                    ('BACKGROUND', (0, fi), (-1, fi), meta['bg']),
                    ('FONTNAME',   (0, fi), (-1, fi), 'Helvetica-Bold'),
                    ('LINEABOVE',  (0, fi), (-1, fi), 1.0, meta['line']),
                    ('LINEBELOW',  (0, fi), (-1, fi), 0.5, meta['line']),
                ]
                for span in meta.get('spans', []):
                    s.append(('SPAN', span[0], span[1]))
                for align in meta.get('aligns', []):
                    s.append(('ALIGN', align[0], align[1], align[2]))
            return s

        GREEN_HDR  = colors.HexColor('#3e8762')
        lbl_hdr    = ParagraphStyle('LblHdr', parent=styles['Normal'], fontSize=6,
                                    fontName='Helvetica', textColor=colors.HexColor('#888888'), leading=8)
        val_hdr    = ParagraphStyle('ValHdr', parent=styles['Normal'], fontSize=9,
                                    fontName='Helvetica-Bold', textColor=GREEN_HDR, leading=11)
        title_hdr  = ParagraphStyle('TitleHdr', parent=styles['Normal'], fontSize=13,
                                    fontName='Helvetica-Bold', textColor=GREEN_HDR,
                                    alignment=1, leading=15)
        sub_hdr    = ParagraphStyle('SubHdr', parent=styles['Normal'], fontSize=7,
                                    fontName='Helvetica', textColor=colors.HexColor('#555555'),
                                    alignment=1, leading=9)

        # Columna izquierda: empresa y NIT
        col_left = [
            Paragraph(self.company_id.name or '', val_hdr),
            Paragraph(f'NIT: {self.company_id.partner_id.nit or ""}', lbl_hdr),
        ]
        # Columna centro: título
        col_center = [
            Paragraph('KARDEX DE INVENTARIO', title_hdr),
            Paragraph(f'{self.name}', sub_hdr),
        ]
        # Columna derecha: período y filtros
        ubicacion_str = ('Todas las ubicaciones' if self.todas_ubicaciones
                         else ', '.join(self.ubicacion_ids.mapped('name')) or 'Sin filtro')
        partner_str = self.partner_id.name if self.partner_id else ''
        col_right_lines = [
            f'Desde: <b>{self.fecha1}</b>  Hasta: <b>{self.fecha2}</b>',
            f'Ubicación: {ubicacion_str}',
        ]
        if partner_str:
            col_right_lines.append(f'Cliente/Proveedor: <b>{partner_str}</b>')
        col_right = [Paragraph(txt, lbl_hdr) for txt in col_right_lines]

        header_data = [[col_left, col_center, col_right]]
        header_tbl = Table(
            header_data,
            colWidths=[TOTAL_WIDTH * 0.28, TOTAL_WIDTH * 0.44, TOTAL_WIDTH * 0.28],
            rowHeights=[28],
        )
        header_tbl.setStyle(TableStyle([
            ('VALIGN',        (0, 0), (-1, -1), 'MIDDLE'),
            ('ALIGN',         (0, 0), (0, 0),   'LEFT'),
            ('ALIGN',         (1, 0), (1, 0),   'CENTER'),
            ('ALIGN',         (2, 0), (2, 0),   'RIGHT'),
            ('LINEBELOW',     (0, 0), (-1, 0),  1.5, GREEN_HDR),
            ('TOPPADDING',    (0, 0), (-1, -1), 4),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
            ('LEFTPADDING',   (0, 0), (-1, -1), 0),
            ('RIGHTPADDING',  (0, 0), (-1, -1), 0),
        ]))

        elements = []
        elements.append(header_tbl)
        elements.append(Spacer(1, 3 * mm))

        # ── Batch: orderpoints (stock mín/máx) por producto ───────────────────
        orderpoints_by_product = {}
        if products_with_lines:
            orderpoints = self.env['stock.warehouse.orderpoint'].search([
                ('product_id', 'in', [p.id for p in products_with_lines]),
            ])
            for op in orderpoints:
                pid = op.product_id.id
                if pid not in orderpoints_by_product:
                    orderpoints_by_product[pid] = []
                orderpoints_by_product[pid].append(op)

        # Filtro: solo productos bajo stock mínimo
        if self.solo_bajo_minimo:
            products_with_lines = [
                p for p in products_with_lines
                if any((op.qty_on_hand or 0.0) < (op.product_min_qty or 0.0)
                       for op in orderpoints_by_product.get(p.id, []))
            ]
            if not products_with_lines:
                return None

        COLOR_OK   = colors.HexColor('#27ae60')
        COLOR_ADV  = colors.HexColor('#f39c12')
        COLOR_CRIT = colors.HexColor('#e74c3c')
        COLOR_GREY = colors.HexColor('#555555')
        op_cell = ParagraphStyle('OpCell', parent=styles['Normal'],
                                 fontSize=5.5, fontName='Helvetica', leading=7,
                                 textColor=COLOR_GREY)
        op_bold = ParagraphStyle('OpBold', parent=op_cell, fontName='Helvetica-Bold')

        for product in products_with_lines:
            product_lines = lines_by_product.get(product.id, [])
            total_movs = len(product_lines)

            # Saldo inicial (calculado desde la primera línea)
            if product_lines:
                fl = product_lines[0]
                saldo_ini_cant = (fl.saldo_cantidad or 0.0) - (fl.entrada_cantidad or 0.0) + (fl.salida_cantidad or 0.0)
                saldo_ini_val  = (fl.saldo_valor   or 0.0) - (fl.entrada_valor   or 0.0) + (fl.salida_valor   or 0.0)
            else:
                saldo_ini_cant = saldo_ini_val = 0.0

            # Barra de nombre del producto
            prod_code = product.default_code or '—'
            prod_categ = product.categ_id.name if product.categ_id else ''
            hdr_tbl = Table(
                [[Paragraph(
                    f'[{prod_code}]  {product.name}  ·  {prod_categ}',
                    ParagraphStyle('ProdHdrC', parent=styles['Normal'],
                                   fontSize=8, fontName='Helvetica-Bold',
                                   textColor=colors.white, alignment=1, leading=12),
                )]],
                colWidths=[TOTAL_WIDTH],
                rowHeights=[14],
            )
            hdr_tbl.setStyle(TableStyle([
                ('BACKGROUND',    (0, 0), (-1, -1), GREEN),
                ('TOPPADDING',    (0, 0), (-1, -1), 3),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
                ('LEFTPADDING',   (0, 0), (-1, -1), 6),
                ('RIGHTPADDING',  (0, 0), (-1, -1), 6),
            ]))
            elements.append(hdr_tbl)

            # ── Stock mín/máx por ubicación ───────────────────────────────────
            product_ops = orderpoints_by_product.get(product.id, [])
            if product_ops:
                op_hdr_row = [
                    Paragraph('Ubicación', op_bold),
                    Paragraph('Stock Actual', op_bold),
                    Paragraph('Mínimo', op_bold),
                    Paragraph('Máximo', op_bold),
                    Paragraph('Estado', op_bold),
                ]
                op_rows = [op_hdr_row]
                op_row_colors = []
                for op in product_ops:
                    qty  = op.qty_on_hand or 0.0
                    minq = op.product_min_qty or 0.0
                    maxq = op.product_max_qty or 0.0
                    if qty < minq:
                        estado_txt = '● CRÍTICO'
                        est_color  = COLOR_CRIT
                        est_bg     = colors.HexColor('#fdecea')
                    elif qty < maxq:
                        estado_txt = '● ADVERTENCIA'
                        est_color  = COLOR_ADV
                        est_bg     = colors.HexColor('#fff3cd')
                    else:
                        estado_txt = '● OK'
                        est_color  = COLOR_OK
                        est_bg     = colors.HexColor('#e8f5ee')
                    op_rows.append([
                        Paragraph(op.location_id.complete_name or op.location_id.name or '', op_cell),
                        Paragraph(f'{qty:,.4f}', op_bold),
                        Paragraph(f'{minq:,.4f}', op_cell),
                        Paragraph(f'{maxq:,.4f}', op_cell),
                        Paragraph(estado_txt, ParagraphStyle(
                            'OpEst', parent=op_bold, textColor=est_color, alignment=1)),
                    ])
                    op_row_colors.append((est_bg, est_color))

                op_col_w = [
                    TOTAL_WIDTH * 0.38,
                    TOTAL_WIDTH * 0.14,
                    TOTAL_WIDTH * 0.14,
                    TOTAL_WIDTH * 0.14,
                    TOTAL_WIDTH * 0.20,
                ]
                op_tbl = Table(op_rows, colWidths=op_col_w)
                ts_op = [
                    ('BACKGROUND',    (0, 0), (-1, 0),  BLUE_LIGHT),
                    ('FONTNAME',      (0, 0), (-1, 0),  'Helvetica-Bold'),
                    ('FONTSIZE',      (0, 0), (-1, -1), 5.5),
                    ('GRID',          (0, 0), (-1, -1), 0.25, colors.HexColor('#cccccc')),
                    ('TOPPADDING',    (0, 0), (-1, -1), 2),
                    ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
                    ('LEFTPADDING',   (0, 0), (-1, -1), 3),
                    ('RIGHTPADDING',  (0, 0), (-1, -1), 3),
                    ('ALIGN',  (0, 0), (0, -1), 'LEFT'),
                    ('ALIGN',  (1, 0), (3, -1), 'RIGHT'),
                    ('ALIGN',  (4, 0), (4, -1), 'CENTER'),
                    ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                ]
                for i, (bg, _) in enumerate(op_row_colors, start=1):
                    ts_op.append(('BACKGROUND', (4, i), (4, i), bg))
                op_tbl.setStyle(TableStyle(ts_op))
                elements.append(op_tbl)
                elements.append(Spacer(1, 1 * mm))

            # Sin movimientos en el período
            if not product_lines:
                sin_mov_style = ParagraphStyle(
                    'SinMov', parent=styles['Normal'],
                    fontSize=7, fontName='Helvetica-Oblique',
                    textColor=colors.HexColor('#777777'),
                    alignment=1, leading=9,
                )
                sin_mov_tbl = Table(
                    [[Paragraph('Sin movimientos en el período', sin_mov_style)]],
                    colWidths=[TOTAL_WIDTH],
                    rowHeights=[12],
                )
                sin_mov_tbl.setStyle(TableStyle([
                    ('BACKGROUND',    (0, 0), (-1, -1), colors.HexColor('#f5f5f5')),
                    ('BOX',           (0, 0), (-1, -1), 0.5, colors.HexColor('#cccccc')),
                    ('TOPPADDING',    (0, 0), (-1, -1), 3),
                    ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
                ]))
                elements.append(sin_mov_tbl)
                elements.append(Spacer(1, 3 * mm))
                continue

            # Partir líneas en páginas de ROWS_PER_PAGE
            page_chunks = [product_lines[i:i + ROWS_PER_PAGE]
                           for i in range(0, total_movs, ROWS_PER_PAGE)]
            total_pages = len(page_chunks)

            cum_ent_cant = cum_ent_val = 0.0
            cum_sal_cant = cum_sal_val = 0.0
            last_sdo_cant = last_sdo_costo = last_sdo_val = 0.0

            for chunk_idx, chunk_lines in enumerate(page_chunks):
                is_last_chunk = (chunk_idx == total_pages - 1)
                data = [grp_row, col_header_row]

                for line in chunk_lines:
                    fecha_str = line.fecha.strftime('%d/%m/%Y') if line.fecha else ''
                    data.append([
                        str(line.sequence),
                        fecha_str,
                        Paragraph(str(line.bodega_sucursal or ''), cell_style),
                        str(line.uom_name or ''),
                        Paragraph(str(line.tipo_mov or ''), cell_style),
                        Paragraph(str(line.tipo_doc or ''), cell_style),
                        Paragraph(str(line.no_doc or ''), cell_style),
                        Paragraph(str(line.partner_name or ''), cell_style),
                        Paragraph(str(line.partner_nrc or ''), cell_style),
                        fmt(line.entrada_cantidad),
                        fmt(line.entrada_costo),
                        fmt(line.entrada_valor, 2),
                        fmt(line.salida_cantidad),
                        fmt(line.salida_costo),
                        fmt(line.salida_valor, 2),
                        fmt(line.saldo_cantidad),
                        fmt(line.saldo_costo),
                        fmt(line.saldo_valor, 2),
                    ])
                    cum_ent_cant += line.entrada_cantidad or 0.0
                    cum_ent_val  += line.entrada_valor   or 0.0
                    cum_sal_cant += line.salida_cantidad or 0.0
                    cum_sal_val  += line.salida_valor    or 0.0
                    last_sdo_cant  = line.saldo_cantidad  or 0.0
                    last_sdo_costo = line.saldo_costo     or 0.0
                    last_sdo_val   = line.saldo_valor     or 0.0

                data_end_idx = len(data) - 1
                footer_meta = {}

                # Footer de página: totales acumulados hasta esta página
                last_seq  = chunk_lines[-1].sequence if chunk_lines else 0
                pg_lbl_idx = len(data)
                data.append([
                    Paragraph(
                        f'<b>Pág. {chunk_idx+1}/{total_pages}</b>  |  '
                        f'Hasta mov. <b>{last_seq}</b>  |  '
                        f'Saldo ini: {fmt(saldo_ini_cant)} / ${fmt(saldo_ini_val, 2)}',
                        fs_pg,
                    ),
                    '', '', '', '', '', '', '', '',
                    Paragraph(f'<b>{fmt(cum_ent_cant)}</b>', fs_pg),
                    '',
                    Paragraph(f'<b>${fmt(cum_ent_val, 2)}</b>', fs_pg),
                    Paragraph(f'<b>{fmt(cum_sal_cant)}</b>', fs_pg),
                    '',
                    Paragraph(f'<b>${fmt(cum_sal_val, 2)}</b>', fs_pg),
                    Paragraph(f'<b>{fmt(last_sdo_cant)}</b>', fs_pg),
                    Paragraph(f'<b>{fmt(last_sdo_costo)}</b>', fs_pg),
                    Paragraph(f'<b>${fmt(last_sdo_val, 2)}</b>', fs_pg),
                ])
                footer_meta[pg_lbl_idx] = {
                    'bg': page_ft_bg, 'line': page_ft_ln,
                    'spans': [
                        ((0, pg_lbl_idx), (8, pg_lbl_idx)),
                        ((9, pg_lbl_idx), (10, pg_lbl_idx)),
                        ((12, pg_lbl_idx), (13, pg_lbl_idx)),
                    ],
                    'aligns': [
                        ((0, pg_lbl_idx), (8, pg_lbl_idx), 'LEFT'),
                        ((9, pg_lbl_idx), (-1, pg_lbl_idx), 'RIGHT'),
                    ],
                }

                # Footer de producto (solo en última página del producto)
                if is_last_chunk:
                    prod_lbl_idx = len(data)
                    data.append([
                        Paragraph(
                            f'<b>Saldo Inicial:</b> {fmt(saldo_ini_cant)} / ${fmt(saldo_ini_val, 2)}'
                            f'    |    Movimientos: <b>{total_movs}</b>',
                            fs_lbl,
                        ),
                        '', '', '', '', '', '', '', '',
                        Paragraph('TOTAL ENTRADAS', fs_lbl), '', '',
                        Paragraph('TOTAL SALIDAS',  fs_lbl), '', '',
                        Paragraph('SALDO FINAL',    fs_lbl), '', '',
                    ])
                    footer_meta[prod_lbl_idx] = {
                        'bg': footer_bg, 'line': footer_line,
                        'spans': [
                            ((0, prod_lbl_idx), (8, prod_lbl_idx)),
                            ((9, prod_lbl_idx), (11, prod_lbl_idx)),
                            ((12, prod_lbl_idx), (14, prod_lbl_idx)),
                            ((15, prod_lbl_idx), (17, prod_lbl_idx)),
                        ],
                        'aligns': [
                            ((0, prod_lbl_idx), (8, prod_lbl_idx), 'LEFT'),
                            ((9, prod_lbl_idx), (-1, prod_lbl_idx), 'CENTER'),
                        ],
                    }

                    prod_val_idx = len(data)
                    data.append([
                        '', '', '', '', '', '', '', '', '',
                        Paragraph(fmt(cum_ent_cant), fs), '',
                        Paragraph(fmt(cum_ent_val, 2), fs),
                        Paragraph(fmt(cum_sal_cant), fs), '',
                        Paragraph(fmt(cum_sal_val, 2), fs),
                        Paragraph(fmt(last_sdo_cant), fs),
                        Paragraph(fmt(last_sdo_costo), fs),
                        Paragraph(fmt(last_sdo_val, 2), fs),
                    ])
                    footer_meta[prod_val_idx] = {
                        'bg': footer_bg, 'line': footer_line,
                        'spans': [((0, prod_val_idx), (8, prod_val_idx))],
                        'aligns': [((9, prod_val_idx), (-1, prod_val_idx), 'RIGHT')],
                    }

                ts = build_table_style(2, data_end_idx, footer_meta)
                tbl = Table(data, colWidths=COL_WIDTHS, repeatRows=2)
                tbl.setStyle(TableStyle(ts))
                elements.append(tbl)
                elements.append(Spacer(1, 2 * mm))
                elements.append(PageBreak())

        doc.build(elements)
        return buffer.getvalue()

    # ─────────────────────────────────────────────
    # Generación de PDF por categoría
    # ─────────────────────────────────────────────

    def _generate_pdf_by_category(self):
        """
        PDF resumen agrupado por categoría de producto.
        Una fila por categoría: productos, movimientos, entradas, salidas, saldo final.
        """
        self._cr.execute("""
            WITH last_saldo AS (
                SELECT DISTINCT ON (product_id)
                    product_id, saldo_cantidad, saldo_costo, saldo_valor
                FROM kardex_lines
                WHERE kardex_id = %s
                ORDER BY product_id, sequence DESC
            )
            SELECT
                pc.name                                  AS categ_name,
                COUNT(DISTINCT kl.product_id)            AS num_productos,
                COUNT(kl.id)                             AS num_movimientos,
                COALESCE(SUM(kl.entrada_cantidad), 0)    AS ent_cant,
                COALESCE(SUM(kl.entrada_valor),    0)    AS ent_val,
                COALESCE(SUM(kl.salida_cantidad),  0)    AS sal_cant,
                COALESCE(SUM(kl.salida_valor),     0)    AS sal_val,
                COALESCE(SUM(ls.saldo_cantidad),   0)    AS sdo_cant,
                COALESCE(SUM(ls.saldo_costo),      0)    AS sdo_costo,
                COALESCE(SUM(ls.saldo_valor),      0)    AS sdo_val
            FROM kardex_lines kl
            JOIN product_product pp  ON kl.product_id      = pp.id
            JOIN product_template pt ON pp.product_tmpl_id = pt.id
            JOIN product_category pc ON pt.categ_id        = pc.id
            LEFT JOIN last_saldo ls  ON ls.product_id      = kl.product_id
            WHERE kl.kardex_id = %s
            GROUP BY pc.id, pc.name
            ORDER BY pc.name
        """, (self.id, self.id))
        rows = self._cr.fetchall()

        buf = io.BytesIO()
        doc = SimpleDocTemplate(buf, pagesize=landscape(A4),
                                rightMargin=12*mm, leftMargin=12*mm,
                                topMargin=12*mm, bottomMargin=12*mm)

        styles = getSampleStyleSheet()
        GREEN      = colors.HexColor('#3e8762')
        GREEN_DARK = colors.HexColor('#2d6347')
        BLUE       = colors.HexColor('#004085')
        ENT_BG     = colors.HexColor('#e8f5ee')
        SAL_BG     = colors.HexColor('#fdecea')
        SDO_BG     = colors.HexColor('#e8edf5')
        GREY_LINE  = colors.HexColor('#bbbbbb')
        ALT_BG     = colors.HexColor('#f7f7f7')

        def money(v): return f'${v:,.2f}'
        def qty(v):   return f'{v:,.4f}'

        cell   = ParagraphStyle('C',  parent=styles['Normal'], fontSize=7,  fontName='Helvetica',      leading=9)
        cell_b = ParagraphStyle('CB', parent=styles['Normal'], fontSize=7,  fontName='Helvetica-Bold', leading=9,  textColor=colors.white)
        cell_g = ParagraphStyle('CG', parent=styles['Normal'], fontSize=6.5,fontName='Helvetica-Bold', leading=8,  textColor=colors.white)
        ttl    = ParagraphStyle('T',  parent=styles['Normal'], fontSize=7,  fontName='Helvetica-Bold', leading=9,  textColor=BLUE)

        COL_W = [60*mm, 20*mm, 22*mm,   # Categoría | Productos | Movimientos
                 26*mm, 28*mm,           # Ent Cant | Ent Valor
                 26*mm, 28*mm,           # Sal Cant | Sal Valor
                 26*mm, 16*mm, 28*mm]    # Sdo Cant | Sdo Costo | Sdo Valor
        TOTAL_WIDTH = sum(COL_W)

        # ── Encabezado profesional de 3 columnas ──────────────────────────────
        lbl_hdr   = ParagraphStyle('CLbl', parent=styles['Normal'], fontSize=6,
                                   fontName='Helvetica', textColor=colors.HexColor('#888888'), leading=8)
        val_hdr   = ParagraphStyle('CVal', parent=styles['Normal'], fontSize=9,
                                   fontName='Helvetica-Bold', textColor=GREEN, leading=11)
        title_hdr = ParagraphStyle('CTit', parent=styles['Normal'], fontSize=13,
                                   fontName='Helvetica-Bold', textColor=GREEN,
                                   alignment=1, leading=15)
        sub_hdr   = ParagraphStyle('CSub', parent=styles['Normal'], fontSize=7,
                                   fontName='Helvetica', textColor=colors.HexColor('#555555'),
                                   alignment=1, leading=9)

        ubicacion_str = ('Todas las ubicaciones' if self.todas_ubicaciones
                         else ', '.join(self.ubicacion_ids.mapped('name')) or 'Sin filtro')
        col_left   = [
            Paragraph(self.company_id.name or '', val_hdr),
            Paragraph(f'NIT: {self.company_id.partner_id.nit or ""}', lbl_hdr),
        ]
        col_center = [
            Paragraph('KARDEX CONSOLIDADO POR CATEGORÍA', title_hdr),
            Paragraph(f'{self.name}  ·  {dt.now().strftime("%d/%m/%Y %H:%M")}', sub_hdr),
        ]
        col_right = [
            Paragraph(f'Desde: <b>{self.fecha1}</b>  Hasta: <b>{self.fecha2}</b>', lbl_hdr),
            Paragraph(f'Ubicación: {ubicacion_str}', lbl_hdr),
        ]
        hdr_tbl = Table(
            [[col_left, col_center, col_right]],
            colWidths=[TOTAL_WIDTH * 0.28, TOTAL_WIDTH * 0.44, TOTAL_WIDTH * 0.28],
            rowHeights=[28],
        )
        hdr_tbl.setStyle(TableStyle([
            ('VALIGN',        (0, 0), (-1, -1), 'MIDDLE'),
            ('ALIGN',         (0, 0), (0, 0),   'LEFT'),
            ('ALIGN',         (1, 0), (1, 0),   'CENTER'),
            ('ALIGN',         (2, 0), (2, 0),   'RIGHT'),
            ('LINEBELOW',     (0, 0), (-1, 0),  1.5, GREEN),
            ('TOPPADDING',    (0, 0), (-1, -1), 4),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
            ('LEFTPADDING',   (0, 0), (-1, -1), 0),
            ('RIGHTPADDING',  (0, 0), (-1, -1), 0),
        ]))

        ROWS_PER_PAGE = 25

        grp = [
            Paragraph('CATEGORÍA', cell_g),
            Paragraph('Prods.', cell_g),
            Paragraph('Movs.', cell_g),
            Paragraph('ENTRADAS', cell_g), '',
            Paragraph('SALIDAS', cell_g),  '',
            Paragraph('SALDO FINAL', cell_g), '', '',
        ]
        hdr = [Paragraph(h, cell_b) for h in [
            'Categoría', 'Productos', 'Movimientos',
            'Cantidad', 'Valor ($)',
            'Cantidad', 'Valor ($)',
            'Cantidad', 'Costo', 'Valor ($)',
        ]]

        # ── Pre-computar celdas y totales globales ─────────────────────────────
        all_row_cells = []
        gt_ent_cant = gt_ent_val = gt_sal_cant = gt_sal_val = 0.0
        gt_sdo_cant = gt_sdo_val = 0.0

        for r in rows:
            categ_name, num_prods, num_movs, ent_c, ent_v, sal_c, sal_v, sdo_c, sdo_co, sdo_v = r
            all_row_cells.append((
                [
                    Paragraph(str(categ_name), cell),
                    Paragraph(str(int(num_prods)), cell),
                    Paragraph(str(int(num_movs)), cell),
                    Paragraph(qty(ent_c), cell),
                    Paragraph(money(ent_v), cell),
                    Paragraph(qty(sal_c), cell),
                    Paragraph(money(sal_v), cell),
                    Paragraph(qty(sdo_c), cell),
                    Paragraph(f'{sdo_co:,.4f}', cell),
                    Paragraph(money(sdo_v), cell),
                ],
                ent_c, ent_v, sal_c, sal_v, sdo_c, sdo_v,
            ))
            gt_ent_cant += ent_c
            gt_ent_val  += ent_v
            gt_sal_cant += sal_c
            gt_sal_val  += sal_v
            gt_sdo_cant += sdo_c
            gt_sdo_val  += sdo_v

        # Dividir en páginas
        chunks = [all_row_cells[i:i + ROWS_PER_PAGE]
                  for i in range(0, max(len(all_row_cells), 1), ROWS_PER_PAGE)] or [[]]
        num_chunks = len(chunks)

        elements = []

        for ci, chunk in enumerate(chunks):
            is_last = ci == num_chunks - 1

            # Encabezado de empresa en cada página
            elements.append(hdr_tbl)
            elements.append(Spacer(1, 5 * mm))

            # Sub-totales de esta página
            sub_ent_cant = sub_ent_val = sub_sal_cant = sub_sal_val = 0.0
            sub_sdo_cant = sub_sdo_val = 0.0

            data = [grp, hdr]
            for row_cells, ent_c, ent_v, sal_c, sal_v, sdo_c, sdo_v in chunk:
                data.append(row_cells)
                sub_ent_cant += ent_c
                sub_ent_val  += ent_v
                sub_sal_cant += sal_c
                sub_sal_val  += sal_v
                sub_sdo_cant += sdo_c
                sub_sdo_val  += sdo_v

            sub_idx = len(data)  # índice fila subtotal

            # Etiqueta y color: única página → "TOTAL GENERAL", multi → "Subtotal pág. N"
            if num_chunks == 1:
                sub_lbl = '<b>TOTAL GENERAL</b>'
                sub_bg  = colors.HexColor('#d4edda')
            else:
                sub_lbl = f'<b>Subtotal pág. {ci + 1} / {num_chunks}</b>'
                sub_bg  = colors.HexColor('#fff3cd')

            data.append([
                Paragraph(sub_lbl, ttl), '', '',
                Paragraph(f'<b>{qty(sub_ent_cant)}</b>', ttl),
                Paragraph(f'<b>{money(sub_ent_val)}</b>', ttl),
                Paragraph(f'<b>{qty(sub_sal_cant)}</b>', ttl),
                Paragraph(f'<b>{money(sub_sal_val)}</b>', ttl),
                Paragraph(f'<b>{qty(sub_sdo_cant)}</b>', ttl),
                '',
                Paragraph(f'<b>{money(sub_sdo_val)}</b>', ttl),
            ])

            # Fila TOTAL GENERAL solo en última página si hay más de una
            tot_idx = None
            if is_last and num_chunks > 1:
                tot_idx = len(data)
                data.append([
                    Paragraph('<b>TOTAL GENERAL</b>', ttl), '', '',
                    Paragraph(f'<b>{qty(gt_ent_cant)}</b>', ttl),
                    Paragraph(f'<b>{money(gt_ent_val)}</b>', ttl),
                    Paragraph(f'<b>{qty(gt_sal_cant)}</b>', ttl),
                    Paragraph(f'<b>{money(gt_sal_val)}</b>', ttl),
                    Paragraph(f'<b>{qty(gt_sdo_cant)}</b>', ttl),
                    '',
                    Paragraph(f'<b>{money(gt_sdo_val)}</b>', ttl),
                ])

            last_data_row = sub_idx - 1  # última fila de datos (antes del subtotal)

            ts = TableStyle([
                ('BACKGROUND', (0, 0), (2, 0),  GREEN_DARK),
                ('BACKGROUND', (3, 0), (4, 0),  colors.HexColor('#2a7a52')),
                ('BACKGROUND', (5, 0), (6, 0),  colors.HexColor('#c0392b')),
                ('BACKGROUND', (7, 0), (9, 0),  BLUE),
                ('TEXTCOLOR',  (0, 0), (-1, 0), colors.white),
                ('ALIGN',      (0, 0), (-1, 0), 'CENTER'),
                ('VALIGN',     (0, 0), (-1, 0), 'MIDDLE'),
                ('BACKGROUND', (0, 1), (2, 1),  GREEN),
                ('BACKGROUND', (3, 1), (4, 1),  colors.HexColor('#27ae60')),
                ('BACKGROUND', (5, 1), (6, 1),  colors.HexColor('#e74c3c')),
                ('BACKGROUND', (7, 1), (9, 1),  colors.HexColor('#2980b9')),
                ('TEXTCOLOR',  (0, 1), (-1, 1), colors.white),
                ('ALIGN',      (0, 1), (-1, 1), 'CENTER'),
                ('VALIGN',     (0, 1), (-1, 1), 'MIDDLE'),
                ('FONTSIZE',   (0, 0), (-1, -1), 7),
                ('ALIGN',      (0, 2), (2, -1),  'LEFT'),
                ('ALIGN',      (3, 2), (-1, -1), 'RIGHT'),
                ('VALIGN',     (0, 2), (-1, -1), 'MIDDLE'),
                ('BACKGROUND', (3, 2), (4, last_data_row), ENT_BG),
                ('BACKGROUND', (5, 2), (6, last_data_row), SAL_BG),
                ('BACKGROUND', (7, 2), (9, last_data_row), SDO_BG),
                ('GRID',         (0, 0), (-1, -1), 0.25, GREY_LINE),
                ('TOPPADDING',   (0, 0), (-1, -1), 3),
                ('BOTTOMPADDING',(0, 0), (-1, -1), 3),
                ('LEFTPADDING',  (0, 0), (-1, -1), 4),
                ('RIGHTPADDING', (0, 0), (-1, -1), 4),
                ('LINEAFTER',    (2, 0), (2, -1), 0.75, colors.HexColor('#555555')),
                ('LINEAFTER',    (4, 0), (4, -1), 0.75, colors.HexColor('#555555')),
                ('LINEAFTER',    (6, 0), (6, -1), 0.75, colors.HexColor('#555555')),
                # Fila subtotal
                ('BACKGROUND',   (0, sub_idx), (-1, sub_idx), sub_bg),
                ('LINEABOVE',    (0, sub_idx), (-1, sub_idx), 1.5, GREEN_DARK),
                ('LINEBELOW',    (0, sub_idx), (-1, sub_idx), 1.0, GREEN_DARK),
                ('SPAN',         (0, sub_idx), (2, sub_idx)),
                ('SPAN',         (7, sub_idx), (8, sub_idx)),
            ])

            # Filas alternas
            for i in range(2, sub_idx):
                if i % 2 == 0:
                    ts.add('BACKGROUND', (0, i), (2, i), ALT_BG)

            # Fila TOTAL GENERAL (última página, multi-chunk)
            if tot_idx is not None:
                ts.add('BACKGROUND',   (0, tot_idx), (-1, tot_idx), colors.HexColor('#d4edda'))
                ts.add('LINEABOVE',    (0, tot_idx), (-1, tot_idx), 1.5, GREEN_DARK)
                ts.add('LINEBELOW',    (0, tot_idx), (-1, tot_idx), 1.0, GREEN_DARK)
                ts.add('SPAN',         (0, tot_idx), (2, tot_idx))
                ts.add('SPAN',         (7, tot_idx), (8, tot_idx))
                ts.add('FONTSIZE',     (0, tot_idx), (-1, tot_idx), 8)

            tbl = Table(data, colWidths=COL_W)
            tbl.setStyle(ts)
            elements.append(tbl)

            if not is_last:
                elements.append(PageBreak())

        doc.build(elements)
        return buf.getvalue()

    # ─────────────────────────────────────────────
    # Página de resumen + merge de chunks
    # ─────────────────────────────────────────────

    def _build_summary_page(self):
        """Genera la página final de resumen general del kardex."""
        self._cr.execute("""
            SELECT
                COALESCE(SUM(entrada_cantidad), 0),
                COALESCE(SUM(entrada_valor),    0),
                COALESCE(SUM(salida_cantidad),  0),
                COALESCE(SUM(salida_valor),     0),
                COUNT(*),
                COUNT(DISTINCT product_id)
            FROM kardex_lines
            WHERE kardex_id = %s
        """, (self.id,))
        row = self._cr.fetchone()
        gt_ent_cant, gt_ent_val, gt_sal_cant, gt_sal_val, total_movs, total_prods = row

        # Saldo valorizado = suma del último saldo por producto
        self._cr.execute("""
            SELECT COALESCE(SUM(saldo_valor), 0),
                   COALESCE(SUM(saldo_cantidad), 0)
            FROM (
                SELECT DISTINCT ON (product_id) saldo_valor, saldo_cantidad
                FROM kardex_lines
                WHERE kardex_id = %s
                ORDER BY product_id, sequence DESC
            ) last_per_product
        """, (self.id,))
        saldo_row = self._cr.fetchone()
        saldo_total_val, saldo_total_cant = saldo_row

        buf = io.BytesIO()
        doc = SimpleDocTemplate(buf, pagesize=landscape(A4),
                                rightMargin=15*mm, leftMargin=15*mm,
                                topMargin=15*mm, bottomMargin=15*mm)

        styles  = getSampleStyleSheet()
        green   = colors.HexColor('#3e8762')
        blue    = colors.HexColor('#004085')
        light   = colors.HexColor('#dce8f5')
        white   = colors.white

        title_style  = ParagraphStyle('SumTitle', parent=styles['Normal'],
                                      fontSize=16, fontName='Helvetica-Bold',
                                      textColor=green, spaceAfter=4)
        sub_style    = ParagraphStyle('SumSub', parent=styles['Normal'],
                                      fontSize=8, textColor=colors.HexColor('#555555'), spaceAfter=8)
        lbl_style    = ParagraphStyle('SumLbl', parent=styles['Normal'],
                                      fontSize=8, fontName='Helvetica-Bold', textColor=blue)
        val_style    = ParagraphStyle('SumVal', parent=styles['Normal'],
                                      fontSize=11, fontName='Helvetica-Bold', textColor=blue)
        sec_style    = ParagraphStyle('SecHdr', parent=styles['Normal'],
                                      fontSize=7, fontName='Helvetica-Bold',
                                      textColor=white, backColor=green,
                                      leftPadding=4, spaceAfter=0, spaceBefore=8, leading=12)
        filter_style = ParagraphStyle('Filter', parent=styles['Normal'],
                                      fontSize=7, fontName='Helvetica', leading=10)

        def money(v): return f'${v:,.2f}'
        def qty(v):   return f'{v:,.4f}'

        elements = []
        elements.append(Paragraph(f'{self.company_id.name}', title_style))
        elements.append(Paragraph(
            f'RESUMEN GENERAL DE KARDEX  ·  {self.name}  ·  '
            f'Generado: {dt.now().strftime("%d/%m/%Y %H:%M:%S")}',
            sub_style,
        ))

        # Bloque 1: Totales globales
        elements.append(Paragraph('TOTALES GLOBALES', sec_style))
        card_data = [
            [
                Paragraph('TOTAL ENTRADAS', lbl_style),
                Paragraph('TOTAL SALIDAS', lbl_style),
                Paragraph('SALDO VALORIZADO INVENTARIO', lbl_style),
                Paragraph('PRODUCTOS / MOVIMIENTOS', lbl_style),
            ],
            [
                Paragraph(f'{qty(gt_ent_cant)} uds\n{money(gt_ent_val)}', val_style),
                Paragraph(f'{qty(gt_sal_cant)} uds\n{money(gt_sal_val)}', val_style),
                Paragraph(f'{qty(saldo_total_cant)} uds\n{money(saldo_total_val)}', val_style),
                Paragraph(f'{int(total_prods)} productos\n{int(total_movs)} movimientos', val_style),
            ],
        ]
        card_tbl = Table(card_data, colWidths=[65*mm, 65*mm, 80*mm, 57*mm])
        card_tbl.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), light),
            ('BACKGROUND', (0, 1), (-1, 1), colors.white),
            ('BOX',        (0, 0), (-1, -1), 1.0, blue),
            ('INNERGRID',  (0, 0), (-1, -1), 0.5, colors.HexColor('#aaaaaa')),
            ('TOPPADDING',    (0, 0), (-1, -1), 5),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
            ('LEFTPADDING',   (0, 0), (-1, -1), 6),
            ('ALIGN',    (0, 0), (-1, -1), 'LEFT'),
            ('VALIGN',   (0, 0), (-1, -1), 'TOP'),
            ('FONTSIZE', (0, 0), (-1, -1), 8),
        ]))
        elements.append(card_tbl)

        # Bloque 2: Filtros aplicados
        elements.append(Paragraph('FILTROS APLICADOS', sec_style))
        fecha_str = f'{self.fecha1}  →  {self.fecha2}'
        if self.todas_ubicaciones:
            bodegas_str = 'Todas las bodegas/ubicaciones'
        elif self.ubicacion_ids:
            bodegas_str = ', '.join(self.ubicacion_ids.mapped('name'))
        else:
            bodegas_str = 'Sin filtro de ubicación'

        cats = self.product_ids.mapped('categ_id.name')
        cats_uniq = list(dict.fromkeys(cats))
        cats_str = ', '.join(cats_uniq) if cats_uniq else '—'

        filter_data = [
            [Paragraph('<b>Período:</b>', filter_style),     Paragraph(fecha_str, filter_style)],
            [Paragraph('<b>Bodegas:</b>', filter_style),     Paragraph(bodegas_str, filter_style)],
            [Paragraph('<b>Categorías:</b>', filter_style),  Paragraph(cats_str, filter_style)],
            [Paragraph('<b>Tipo reporte:</b>', filter_style), Paragraph(self.tipo_reporte.capitalize(), filter_style)],
            [Paragraph('<b>Compañía:</b>', filter_style),    Paragraph(self.company_id.name, filter_style)],
        ]
        filter_tbl = Table(filter_data, colWidths=[40*mm, 227*mm])
        filter_tbl.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (0, -1), light),
            ('BOX',        (0, 0), (-1, -1), 0.5, blue),
            ('INNERGRID',  (0, 0), (-1, -1), 0.25, colors.HexColor('#cccccc')),
            ('TOPPADDING',    (0, 0), (-1, -1), 3),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
            ('LEFTPADDING',   (0, 0), (-1, -1), 5),
            ('VALIGN',  (0, 0), (-1, -1), 'TOP'),
            ('FONTSIZE',(0, 0), (-1, -1), 7),
        ]))
        elements.append(filter_tbl)

        doc.build(elements)
        return buf.getvalue()

    def _merge_pdf_chunks(self):
        """Mergea todos los chunks en el PDF final, agrega página resumen y limpia temporales."""
        _logger.info('[KARDEX PDF] %s: mergeando chunks...', self.name)
        chunks = self.env['ir.attachment'].search([
            ('res_model', '=', 'sv.kardex'),
            ('res_id', '=', self.id),
            ('name', 'like', '_pdfchunk_'),
        ], order='name asc')

        writer = PdfWriter()
        for chunk in chunks:
            reader = PdfReader(io.BytesIO(base64.b64decode(chunk.datas)))
            for page in reader.pages:
                writer.add_page(page)

        summary_pdf = self._build_summary_page()
        for page in PdfReader(io.BytesIO(summary_pdf)).pages:
            writer.add_page(page)

        output = io.BytesIO()
        writer.write(output)
        merged_pdf = output.getvalue()
        chunks.unlink()

        attachment = self.env['ir.attachment'].create({
            'name': f'{self.name}_kardex.pdf',
            'type': 'binary',
            'datas': base64.b64encode(merged_pdf),
            'res_model': 'sv.kardex',
            'res_id': self.id,
            'mimetype': 'application/pdf',
        })
        self.write({'pdf_attachment_id': attachment.id, 'state': 'posted', 'pdf_progress': 0})
        _logger.info('[KARDEX PDF] %s: PDF final listo. Attachment %d.', self.name, attachment.id)
