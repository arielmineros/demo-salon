# -*- coding: utf-8 -*-
"""
Procesamiento por cron del kardex.

Contiene:
  - _process_kardex_batch → cron que calcula líneas de kardex en estado 'procesar'
  - _process_pdf_batch    → cron que genera PDF de kardex en estado 'generando_pdf'
"""
import logging
from odoo import api, models

_logger = logging.getLogger(__name__)


class KardexCron(models.Model):
    _inherit = 'sv.kardex'

    @api.model
    def _process_kardex_batch(self):
        """
        Cron: procesa UN kardex en estado 'procesar' a la vez.
        Mantiene state='procesar' durante compute_lines() para que el PDF
        cron no pueda interferir. Solo cambia a 'done' DESPUÉS de que las
        líneas estén calculadas, luego encola generación de PDF.
        """
        kardex = self.search([('state', '=', 'procesar')], limit=1, order='create_date asc')
        if kardex:
            try:
                _logger.info('Cron procesando kardex %s: calculando líneas...', kardex.name)
                # compute_lines() corre con state='procesar' → bloquea PDF cron y botones UI
                kardex.compute_lines()
                kardex.state = 'done'
                _logger.info('Kardex %s: líneas calculadas (%d). Listo para generar PDF.', kardex.name, len(kardex.line_ids))
            except Exception as e:
                _logger.error('Error procesando kardex %s: %s', kardex.name, str(e))
        else:
            _logger.info('No hay kardex en estado "procesar" pendientes.')
        return True

    @api.model
    def _process_pdf_batch(self):
        """
        Cron: genera PDF de UN kardex en estado 'generando_pdf' a la vez.
        Llama a _do_generate_pdf() que procesa un chunk y guarda el progreso.
        Si hay error, revierte a 'done' para permitir reintento.
        """
        kardex = self.search([('state', '=', 'generando_pdf')], limit=1, order='create_date asc')
        if kardex:
            try:
                _logger.info('[KARDEX PDF CRON] Procesando %s...', kardex.name)
                kardex._do_generate_pdf()
                _logger.info('[KARDEX PDF CRON] %s completado.', kardex.name)
            except Exception as e:
                _logger.error('[KARDEX PDF CRON] Error en %s: %s', kardex.name, str(e), exc_info=True)
                kardex.write({'state': 'done'})  
        else:
            _logger.info('[KARDEX PDF CRON] No hay kardex pendientes de PDF.')
        return True
