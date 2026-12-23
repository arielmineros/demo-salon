# models/estado_cuenta.py

from odoo import models, fields, api
from odoo.exceptions import UserError
from datetime import datetime, timedelta
import logging
# from .base_report import dte_filtro_activo  # filtro DTE desactivado

_logger = logging.getLogger(__name__)

class AgingReportWizard(models.TransientModel):
    _name = 'aging.report.wizard'
    _description = 'Aging Report Wizard'
    
    def _get_default_date_to(self):
        return fields.Date.today()
    
    def _get_default_date_from(self):
        # Ya no se usa como default, pero se mantiene por compatibilidad
        return None
    
    date_from = fields.Date(
        'Fecha Desde', 
        required=False,  # ✅ CAMBIO: Ahora es opcional
        help="Dejar vacío para mostrar todas las facturas hasta la fecha 'Hasta'"
    )
    date_to = fields.Date(
        'Fecha Hasta', 
        required=True, 
        default=_get_default_date_to,
        help="Fecha de corte del reporte. Se mostrarán facturas con saldo pendiente a esta fecha."
    )
    company_ids = fields.Many2many('res.company', string='Compañías', required=True,
                                   default=lambda self: self.env.company,
                                   domain=lambda self: [('id', 'in', self.env.user.company_ids.ids)])
    partner_id = fields.Many2one('res.partner', string='Cliente Específico', 
                                domain=[('customer_rank', '>', 0)],
                                help="Dejar vacío para incluir todos los clientes")
    period_length = fields.Integer('Período en días', default=30, required=True,
                                  help="Número de días para agrupar las facturas vencidas")
    include_not_due = fields.Boolean('Incluir no vencidas', default=True,
                                    help="Incluir facturas que aún no han vencido")
    show_invoice_detail = fields.Boolean('Mostrar detalle de facturas', default=False,
                                        help="Mostrar el detalle individual de cada factura")
    estado_fecha = fields.Boolean(
        'Estado a la fecha', 
        default=True,  # ✅ CAMBIO: Ahora True por defecto para el comportamiento correcto
        help="Mostrar el estado de cuenta a la fecha seleccionada, considerando solo pagos realizados hasta esa fecha"
    )
    
    @api.constrains('date_from', 'date_to')
    def _check_dates(self):
        for record in self:
            # ✅ CAMBIO: Solo validar si date_from tiene valor
            if record.date_from and record.date_to and record.date_from > record.date_to:
                raise UserError("La fecha desde no puede ser mayor que la fecha hasta")
    
    @api.constrains('period_length')
    def _check_period_length(self):
        for record in self:
            if record.period_length <= 0:
                raise UserError("El período debe ser mayor a 0 días")
    
    def action_print_report(self):
        """Genera el reporte QWeb"""
        self.ensure_one()
        
        # Obtener los datos del reporte
        report_data = self._get_report_data()
        
        # Preparar el contexto con todos los datos necesarios
        context = {
            'company_name': ', '.join(self.company_ids.mapped('name')),
            'date_from': self.date_from.strftime('%d/%m/%Y') if self.date_from else 'Inicio',
            'date_to': self.date_to.strftime('%d/%m/%Y') if self.date_to else '',
            'partner_name': self.partner_id.name if self.partner_id else 'Todos los clientes',
            'period_length': self.period_length,
            'include_not_due': self.include_not_due,
            'show_invoice_detail': self.show_invoice_detail,
            'estado_fecha': self.estado_fecha,
            'partners_data': report_data['partners_data'],
            'totals': report_data['totals'],
            'period_headers': report_data['period_headers'],
        }
        
        # Renderizar el reporte con el contexto personalizado
        return {
            'type': 'ir.actions.report',
            'report_name': 'sv_reportes_pandas.aging_report_template',
            'report_type': 'qweb-pdf',
            'data': context,
            'context': context,
        }
    
    def _get_report_data(self):
        """Obtiene los datos para el reporte de antigüedad - VERSIÓN CORREGIDA"""
    
        _logger.info("\n" + "="*80)
        _logger.info("INICIANDO GENERACIÓN DE REPORTE DE ANTIGÜEDAD")
        _logger.info(f"Fecha desde: {self.date_from if self.date_from else 'Sin límite'}")
        _logger.info(f"Fecha hasta: {self.date_to}")
        _logger.info(f"Cliente: {self.partner_id.name if self.partner_id else 'Todos'}")
        _logger.info("="*80)
    
        # Domain base - buscar TODAS las facturas hasta la fecha de corte
        domain = [
            ('move_type', 'in', ['out_invoice', 'out_refund']),
            ('state', '=', 'posted'),
            ('company_id', 'in', self.company_ids.ids),
        ]
        
        # Filtro DTE desactivado temporalmente (por si se necesita luego).
        # En ambiente de pruebas (código '00') se muestran todas las facturas
        # filtrar_dte = dte_filtro_activo(self.env, self.company_ids.ids)
        # if filtrar_dte:
        #     domain.append(('dte_estado', '=', 'PROCESADO'))
    
        # Filtro de fecha - solo facturas emitidas hasta date_to
        domain.append(('invoice_date', '<', self.date_to))
    
        # Si hay fecha desde, aplicar filtro
        if self.date_from:
            domain.append(('invoice_date', '>=', self.date_from))
    
        # Filtro adicional para DTE procesados si aplica (desactivado)
        # if filtrar_dte and 'dte_estado' in self.env['account.move']._fields:
        #     domain.append(('dte_estado', 'in', ['PROCESADO', False]))  # Incluir facturas sin DTE también
    
        # Filtro de cliente específico
        if self.partner_id:
            domain.append(('partner_id', '=', self.partner_id.id))
    
        # Obtener todas las facturas que cumplen los criterios
        invoices = self.env['account.move'].search(domain, order='partner_id, invoice_date')
    
        _logger.info(f"Facturas encontradas inicialmente: {len(invoices)}")
    
        # Agrupar por cliente y calcular antigüedad
        partners_data = {}
        reference_date = self.date_to  # Fecha de referencia para el cálculo
    
        facturas_procesadas = 0
        facturas_con_saldo = 0
        facturas_pagadas = 0
    
        for invoice in invoices:
            facturas_procesadas += 1
        
            # PASO CRÍTICO: Calcular el saldo de la factura a la fecha de corte
            # Esto determinará si la factura aparece o no en el reporte
            amount_residual = self._calculate_residual_at_date(invoice, reference_date)
        
            # Si la factura NO tiene saldo pendiente, no incluirla
            if abs(amount_residual) < 0.01:
                facturas_pagadas += 1
                continue
        
            facturas_con_saldo += 1
        
            partner = invoice.partner_id
            if partner.id not in partners_data:
                partners_data[partner.id] = {
                    'partner': {
                        'id': partner.id,
                        'name': partner.name,
                        'vat': partner.vat or 'N/A'
                    },
                    'total_due': 0.0,
                    'not_due': 0.0,
                    'periods': {},
                    'invoices': []
                }
        
            # Determinar en qué período cae esta factura
            if invoice.invoice_date_due:
                days_overdue = (reference_date - invoice.invoice_date_due).days
            else:
                days_overdue = (reference_date - invoice.invoice_date).days
        
            # Clasificar por período
            if days_overdue <= 0:
                period_classification = 'not_due'
                period_display = 'No Vencido'
            else:
                period_num = (days_overdue - 1) // self.period_length + 1
                period_classification = f"period_{period_num}"
                period_display = f"{(period_num-1)*self.period_length + 1}-{period_num*self.period_length} días"
        
            # Agregar detalle de factura si se solicita
            if self.show_invoice_detail:
                invoice_detail = {
                    'name': invoice.name,
                    'control': invoice.control or '',
                    'invoice_date': invoice.invoice_date.strftime('%d/%m/%Y') if invoice.invoice_date else '',
                    'invoice_date_due': invoice.invoice_date_due.strftime('%d/%m/%Y') if invoice.invoice_date_due else '',
                    'amount_total': invoice.amount_total,
                    'amount_residual': amount_residual,
                    'days_overdue': days_overdue,
                    'period_classification': period_classification,
                    'period_display': period_display,
                    'move_type': invoice.move_type
                }
                partners_data[partner.id]['invoices'].append(invoice_detail)
        
            # Acumular montos
            partners_data[partner.id]['total_due'] += amount_residual
        
            if days_overdue <= 0 and self.include_not_due:
                partners_data[partner.id]['not_due'] += amount_residual
            elif days_overdue > 0:
                period_num = (days_overdue - 1) // self.period_length + 1
                period_key = f"period_{period_num}"
            
                if period_key not in partners_data[partner.id]['periods']:
                    partners_data[partner.id]['periods'][period_key] = {
                        'days_range': f"{(period_num-1)*self.period_length + 1}-{period_num*self.period_length}",
                        'amount': 0.0
                    }
            
                partners_data[partner.id]['periods'][period_key]['amount'] += amount_residual
    
        _logger.info("\n" + "-"*60)
        _logger.info("RESUMEN DEL PROCESAMIENTO:")
        _logger.info(f"  - Facturas procesadas: {facturas_procesadas}")
        _logger.info(f"  - Facturas PAGADAS (excluidas): {facturas_pagadas}")
        _logger.info(f"  - Facturas con SALDO PENDIENTE (incluidas): {facturas_con_saldo}")
        _logger.info("-"*60 + "\n")
    
        # Filtrar clientes sin saldo
        filtered_data = {k: v for k, v in partners_data.items() if abs(v['total_due']) > 0.01}
    
        # Calcular totales generales
        totals = {
            'total_due': sum(data['total_due'] for data in filtered_data.values()),
            'not_due': sum(data['not_due'] for data in filtered_data.values()),
            'periods': {}
        }
    
        # Calcular totales por período
        all_periods = set()
        for data in filtered_data.values():
            all_periods.update(data['periods'].keys())
    
        for period in all_periods:
            totals['periods'][period] = {
                'days_range': '',
                'amount': sum(data['periods'].get(period, {}).get('amount', 0.0) 
                            for data in filtered_data.values())
            }
            if filtered_data:
                for data in filtered_data.values():
                    if period in data['periods']:
                        totals['periods'][period]['days_range'] = data['periods'][period]['days_range']
                        break
    
        return {
            'partners_data': list(filtered_data.values()),
            'totals': totals,
            'period_headers': sorted(all_periods, key=lambda x: int(x.split('_')[1]) if '_' in x else 0)
        }
    
    def _calculate_residual_at_date(self, invoice, cutoff_date):
        """
        Calcula el saldo pendiente de una factura dentro de un rango de fechas.
        Excluye pagos cuya fecha esté dentro del rango (usa account.payment.date real).
        """
        # Asegurar formato date
        # if hasattr(date_from, 'date'):
        #     date_from = date_from.date()
        # if hasattr(date_to, 'date'):
        #     date_to = date_to.date()

        amount_total = abs(invoice.amount_total_signed)

        reconciled_lines = invoice.line_ids.filtered(
            lambda line: line.account_id.account_type in ('asset_receivable', 'liability_payable')
            and line.reconciled
        )

        if not reconciled_lines:
            _logger.info(f"Factura {invoice.name}: sin pagos reconciliados. Residual = {amount_total:.2f}")
            return amount_total if invoice.move_type == 'out_invoice' else -amount_total

        amount_paid = 0.0
        pagos_considerados = 0
        pagos_excluidos = 0

        for line in reconciled_lines:
            partial_reconciles = line.matched_debit_ids | line.matched_credit_ids

            for reconcile in partial_reconciles:
                # Detectar cuál línea pertenece al pago
                if reconcile.debit_move_id.move_id.id == invoice.id:
                    payment_line = reconcile.credit_move_id
                else:
                    payment_line = reconcile.debit_move_id

                # 🔹 Obtener el pago real y su fecha
                payment = payment_line.payment_id
                payment_date = payment.date if payment else payment_line.move_id.date

                if hasattr(payment_date, 'date'):
                    payment_date = payment_date.date()

                # 🔸 EXCLUIR pagos dentro del rango (date_from ≤ payment_date ≤ date_to)
                if payment_date < cutoff_date: #date_from or payment_date > date_to:
                    amount_paid += reconcile.amount
                    pagos_considerados += 1
                    _logger.info(
                        f"  ✓ Pago considerado - Factura: {invoice.name}, "
                        f"Pago: {payment_line.move_id.name}, "
                        f"Fecha pago: {payment_date}, "
                        f"Monto: {reconcile.amount:.2f}"
                    )
                else:
                    pagos_excluidos += 1
                    _logger.info(
                        f"  ✗ Pago excluido (en rango {cutoff_date} a {cutoff_date}) - Factura: {invoice.name}, "
                        f"Pago: {payment_line.move_id.name}, "
                        f"Fecha pago: {payment_date}, "
                        f"Monto: {reconcile.amount:.2f}"
                    )

        residual = amount_total - amount_paid

        _logger.info(
            f"RESUMEN - Factura {invoice.name}: "
            f"Total={amount_total:.2f}, "
            f"Pagado fuera del rango ({cutoff_date}–{cutoff_date})={amount_paid:.2f}, "
            f"Residual={residual:.2f}, "
            f"Pagos: {pagos_considerados} considerados, {pagos_excluidos} excluidos"
        )

        if invoice.move_type == 'out_refund':
            residual = -residual

        return residual
