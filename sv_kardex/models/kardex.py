# -*- coding: utf-8 -*-
"""
Modelo principal sv.kardex.

Contiene:
  - Definición del modelo (campos y configuración)
  - Acciones básicas del ciclo de vida: publicar, calcular, borrador
  - Modelos auxiliares: KardexLines, Stocklandedcost

La lógica pesada está dividida en archivos separados:
  kardex_queries.py  → SQL: get_valores, get_valoresdetalle, get_valoresdetalle_batch
  kardex_compute.py  → compute_lines, action_cargar_por_categoria
  kardex_pdf.py      → generación PDF con ReportLab
  kardex_cron.py     → procesamiento en segundo plano (cron)
  kardex_export.py   → exportación a Excel
"""
import logging
import time

from odoo import api, fields, models
from odoo.exceptions import ValidationError

_logger = logging.getLogger(__name__)


class kardex(models.Model):
    _name = 'sv.kardex'
    _description = 'Kardex de Inventario'

    # ─────────────────────────────────────────────
    # Campos
    # ─────────────────────────────────────────────

    name = fields.Char(string='Kardex', readonly=True, copy=False)

    state = fields.Selection([
        ('draft',         'Borrador'),
        ('done',          'Listo'),
        ('procesar',      'Por procesar'),
        ('generando_pdf', 'Generando PDF'),
        ('posted',        'PDF Listo'),
    ], string='Estado', default='draft')

    # Progreso del PDF (chunked async)
    pdf_progress     = fields.Integer(string='Progreso PDF (productos procesados)', default=0)
    pdf_total        = fields.Integer(string='Total productos PDF', default=0)
    pdf_attachment_id = fields.Many2one('ir.attachment', string='PDF Generado',
                                        readonly=True, copy=False)

    # Período y empresa
    fecha1     = fields.Date(string='Desde', default=fields.Date.today)
    fecha2     = fields.Date(string='Hasta',  default=fields.Date.today)
    company_id = fields.Many2one('res.company', string='Compañía',
                                 default=lambda self: self.env.company)

    # Ubicaciones
    ubicacion_ids      = fields.Many2many('stock.location', string='Ubicación')
    todas_ubicaciones       = fields.Boolean(string='Tomar todas las ubicaciones', default=False)
    excluir_sin_movimiento  = fields.Boolean(string='Excluir productos sin movimiento en el período', default=True)

    # Tipo de reporte y agrupación
    tipo_reporte = fields.Selection([
        ('detallado',   'Detallado'),
        ('consolidado', 'Consolidado'),
    ], string='Tipo de Reporte', default='detallado', required=True)

    agrupacion = fields.Selection([
        ('por_producto',  'Por Producto'),
        ('por_categoria', 'Por Categoría'),
    ], string='Agrupación', default='por_producto', required=True)

    # Filtro por cliente/proveedor
    partner_id = fields.Many2one('res.partner', string='Filtrar por Cliente/Proveedor')

    # Productos y categorías
    product_ids = fields.Many2many('product.product', string='Productos')
    categ_ids   = fields.Many2many(
        'product.category', string='Filtrar por Categorías',
        help='Seleccione una o más categorías para cargar sus productos automáticamente',
    )

    # Filtro de stock
    solo_bajo_minimo = fields.Boolean(
        string='Solo productos bajo stock mínimo',
        default=False,
        help='Al generar PDF/Excel incluye únicamente productos con stock actual < mínimo configurado.',
    )

    # Líneas calculadas
    line_ids = fields.One2many('kardex.lines', 'kardex_id', string='Líneas de Kardex')

    # ─────────────────────────────────────────────
    # Ciclo de vida básico
    # ─────────────────────────────────────────────

    @api.model
    def create(self, vals):
        if vals.get('name', '/') == '/':
            vals['name'] = self.env['ir.sequence'].next_by_code('sv.kardex') or '/'
        return super().create(vals)

    def action_publish(self):
        """Publica el kardex (draft → done o procesar según cantidad de productos)."""
        self.ensure_one()
        if self.state != 'draft':
            return True

        # Validar que haya productos o categorías configurados
        if self.tipo_reporte == 'detallado':
            if self.agrupacion == 'por_producto' and not self.product_ids:
                raise ValidationError('Agregue al menos un producto antes de publicar.')
            if self.agrupacion == 'por_categoria' and not self.categ_ids:
                raise ValidationError('Seleccione al menos una categoría antes de publicar.')
        elif not self.product_ids:
            raise ValidationError('Agregue al menos un producto antes de publicar.')

        # Consolidado usa SQL puro, no necesita compute_lines → directo a done
        if self.tipo_reporte == 'consolidado':
            self.state = 'done'
            _logger.info('Kardex %s (consolidado) marcado como listo.', self.name)
            return True

        num_productos = len(self.product_ids)

        if num_productos > 500:
            en_proceso = self.search([
                ('state', '=', 'procesar'),
                ('id', '!=', self.id),
            ], limit=1)
            if en_proceso:
                raise ValidationError(
                    f'⚠️ No se puede procesar este kardex en este momento.\n\n'
                    f'El kardex "{en_proceso.name}" ya está siendo procesado en segundo plano.\n\n'
                    f'Por favor espere a que termine (estado cambiará a "Listo") antes de publicar '
                    f'otro kardex con más de 500 productos.\n\n'
                    f'💡 Sugerencia: Puede reducir la cantidad de productos para procesarlo manualmente.'
                )
            self.state = 'procesar'
            _logger.info('Kardex %s con %d productos marcado para procesamiento por cron.',
                         self.name, num_productos)
        else:
            self.state = 'done'
            _logger.info('Kardex %s con %d productos listo para cálculo manual.',
                         self.name, num_productos)
        return True

    def action_calculate(self):
        """Calcula las líneas del kardex y lanza generación de PDF."""
        self.ensure_one()
        start = time.time()
        _logger.info('Iniciando cálculo de líneas para kardex %s...', self.name)

        self.compute_lines()

        elapsed = time.time() - start
        minutes = int(elapsed // 60)
        seconds = elapsed % 60
        if minutes > 0:
            _logger.info('Kardex %s calculado en %d min %.2f seg (%d líneas).',
                         self.name, minutes, seconds, len(self.line_ids))
        else:
            _logger.info('Kardex %s calculado en %.2f segundos (%d líneas).',
                         self.name, seconds, len(self.line_ids))

        return self.action_generate_pdf()

    def action_to_draft(self):
        """Vuelve el kardex a estado Borrador y elimina el PDF si existía."""
        self.ensure_one()
        if self.pdf_attachment_id:
            self.pdf_attachment_id.unlink()
        self.state = 'draft'
        return True


# ─────────────────────────────────────────────────────────────────────────────
# Modelos auxiliares
# ─────────────────────────────────────────────────────────────────────────────

class Stocklandedcost(models.Model):
    _inherit = 'stock.landed.cost'
    declaracion = fields.Char(string='No. Declaración')
