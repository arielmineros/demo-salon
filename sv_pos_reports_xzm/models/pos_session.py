from odoo import fields, models, api, _
from datetime import datetime, timezone, timedelta
import calendar
import pytz

from odoo.exceptions import AccessError, UserError, ValidationError
class PosSession(models.Model):
    _inherit = 'pos.session'

    x_cortez = fields.Boolean(string='Aplicar Corte X')
    cortex_id = fields.Many2one('corte.x', string='Corte X')
    cortez_id = fields.Many2one('corte.z', related='cortex_id.cortez_id', readonly=True, string='Corte Z')

    def _fecha_local(self):
        """Fecha de apertura de la sesión en hora local (start_at se guarda en UTC)."""
        self.ensure_one()
        tz = pytz.timezone(self.env.context.get('tz') or self.env.user.tz or 'America/El_Salvador')
        return pytz.utc.localize(self.start_at).astimezone(tz).strftime('%Y-%m-%d')

    def generar_cortex(self):
        fecha = self._fecha_local()
        cortez = self.env['corte.z'].search([('fecha', '=', fecha)])
        cortez=0
        #if len(cortez) == 0:
        sesion=self.id
        
        invoice_fac = self.env['account.move'].search([
                                        ('invoice_date', '=', fecha),
                                        ('tipo_documento_id.fe_tipo_doc_id.codigo', '=', '01'),
                                        ('state', '=', 'posted'),
                                        ('pos_order_ids.session_id', '=', self.id),
                                        ('pos_order_ids.devoluciones_detectadas', '=', False)
                                        
                                    ])
        invoice_ccf = self.env['account.move'].search([('invoice_date', '=', fecha), ('tipo_documento_id.fe_tipo_doc_id.codigo', '=', '03'), ('state', '=', 'posted'), ('pos_order_ids.session_id', '=', self.id),('pos_order_ids.devoluciones_detectadas', '=', False),('pos_order_ids.devoluciones_detectadas', '=', False)])
        invoice_ndc= self.env['account.move'].search([('invoice_date', '=', fecha), ('tipo_documento_id.fe_tipo_doc_id.codigo', '=','05' ), ('state', '=', 'posted'), ('pos_order_ids.session_id', '=', self.id)])
        invoice_contado = self.env['account.move'].search([('invoice_date', '=', fecha), ('invoice_payment_term_id', '=', 'Pago inmediato'),('pos_order_ids.session_id', '=', self.id)])
        invoice_contado_pos = self.env['account.move'].search([('invoice_date', '=', fecha), ('invoice_payment_term_id', '=', fecha)])
        invoice_credito = self.env['account.move'].search([('invoice_date', '=', fecha), ('invoice_payment_term_id', '!=', 'Pago inmediato')])
        efectivo_ids, tarjeta_ids = self._metodos_efectivo_tarjeta()
        facturas_efectivo=self.obtener_pagos(invoice_fac,*efectivo_ids)
        facturas_tarjeta=self.obtener_pagos(invoice_fac,*tarjeta_ids)
        ccf_tarjeta=self.obtener_pagos(invoice_ccf,*tarjeta_ids)
        ccf_efectivo=self.obtener_pagos(invoice_ccf,*efectivo_ids)
        _pm_existentes = set(self.env['pos.payment.method'].search([('id', 'in', [6, 7, 8, 9])]).ids)
        consumo_social     = (self.obtener_pagos(invoice_fac, 6) + self.obtener_pagos(invoice_ccf, 6)) if 6 in _pm_existentes else 0.0
        consumo_junta      = (self.obtener_pagos(invoice_fac, 7) + self.obtener_pagos(invoice_ccf, 7)) if 7 in _pm_existentes else 0.0
        consumo_escrutinio = (self.obtener_pagos(invoice_fac, 8) + self.obtener_pagos(invoice_ccf, 8)) if 8 in _pm_existentes else 0.0
        consumo_comites    = (self.obtener_pagos(invoice_fac, 9) + self.obtener_pagos(invoice_ccf, 9)) if 9 in _pm_existentes else 0.0
        # Alimentación de empleados: pagos con el método "Total Empleado" (id 6) de todos
        # los pedidos de la sesión, tengan o no factura (estos pedidos no suelen facturarse).
        pagos_empleado = self.order_ids.filtered(
            lambda o: o.state in ('paid', 'done', 'invoiced') and not getattr(o, 'devoluciones_detectadas', False)
        ).mapped('payment_ids').filtered(lambda p: p.payment_method_id.id == 6)
        total_empleado = round(sum(pagos_empleado.mapped('amount')), 2)
        
        
        #
        fac_grav_total = 0.00
        fac_exen_total = 0.00
        fac_total_nosuj = 0.00
        nogravado=0.00


        if invoice_fac:
            invoice_fac_sorted = sorted(
                invoice_fac,
                key=lambda f: int(f.control.split('-')[-1]) if f.control else 0
            )
            fact_total_num_desde = invoice_fac_sorted[0].control
            fact_total_num_hasta = invoice_fac_sorted[-1].control
        else:
            fact_total_num_desde = 0
            fact_total_num_hasta = 0

        if invoice_ccf:
            invoice_ccf_sorted = sorted(
                invoice_ccf,
                key=lambda f: int(f.control.split('-')[-1]) if f.control else 0
            )
            ccf_total_num_desde = invoice_ccf_sorted[0].control
            ccf_total_num_hasta = invoice_ccf_sorted[-1].control
        else:
            ccf_total_num_desde = 0
            ccf_total_num_hasta = 0
        

        # CCF
        ccf_grav_total = 0.00
        ccf_exen_total = 0.00
        ccf_total_nosuj = 0.00
        

        #CREDITO O CONTADO
        nogravada_ccf=0.00
        invoice_contado_set = 0.00
        invoice_contado_pos_set = 0.00
        invoice_credito_set = 0.00

        

        # SUMATORIA DE CONSUMIDOR FINAL
        for invoice_orders_fac in invoice_fac:
            if invoice_orders_fac.state != 'posted':
                continue  

            for line in invoice_orders_fac.invoice_line_ids:
                if line.tax_ids and line.tax_ids.tax_group_id.code == 'iva':
                    fac_grav_total += line.price_total
                elif line.tax_ids and line.tax_ids.tax_group_id.code == 'exento':
                    fac_exen_total += line.price_total
                elif line.tax_ids and line.tax_ids.tax_group_id.code == 'nosujeto':
                    fac_total_nosuj += line.price_total
                elif line.tax_ids and line.tax_ids.tax_group_id.code == 'nogravada':
                    nogravado += line.price_total

        


        #SUMATORIA DE CREDITOS FISCALES
        for invoice_orders_ccf in invoice_ccf:
            if invoice_orders_fac.state != 'posted':
                continue  
            for lines in invoice_orders_ccf.invoice_line_ids:
                if lines.tax_ids.tax_group_id.code == 'iva':
                    ccf_grav_total += lines.price_total
                
                if lines.tax_ids.tax_group_id.code == 'exento':
                    ccf_exen_total += lines.price_total
                if lines.tax_ids.tax_group_id.code == 'noSujeto':
                    ccf_total_nosuj += lines.price_total
                if lines.tax_ids.tax_group_id.code == 'nogravada':
                    nogravada_ccf += lines.price_total


        


        #SUMATORIA DE CONTADO Y CREDITO
        for invoice_orders_contado in invoice_contado:
            invoice_contado_set += invoice_orders_contado.amount_total
        for invoice_orders_contado in invoice_contado_pos:
            invoice_contado_pos_set += invoice_orders_contado.amount_total
        for invoice_orders_credito in invoice_credito:
            invoice_credito_set += invoice_orders_credito.amount_total

        cortex = self.env['corte.x']
        cortex_id = cortex.create({
            'fecha': fecha,
            'fecha_impresion': datetime.now(),
            'fact_total_num_desde': fact_total_num_desde,
            'fact_total_num_hasta': fact_total_num_hasta,
            'fact_vent_grav': fac_grav_total,
            'fact_vent_exen': fac_exen_total,
            'fact_vent_nosj': 0.00,
            'fact_total': (facturas_efectivo + facturas_tarjeta ),
            'fac_nogravado':nogravado,

            'ccf_total_num_desde': ccf_total_num_desde,
            'ccf_total_num_hasta': ccf_total_num_hasta,
            'ccf_vent_grav': ccf_grav_total,
            'ccf_vent_exen': ccf_exen_total,
            'ccf_vent_nosj': ccf_total_nosuj,
            'ccf_nogravado':nogravada_ccf,
            'ccf_total': (ccf_grav_total + ccf_exen_total + ccf_total_nosuj),

            'total_contado': (facturas_efectivo + facturas_tarjeta+ccf_tarjeta+ccf_efectivo ),
            'total_tarjeta': (ccf_tarjeta+facturas_tarjeta),
            'total_efectivo': (facturas_efectivo+ccf_efectivo),
            'total_consumo_social': consumo_social,
            'total_consumo_junta': consumo_junta,
            'total_consumo_escrutinio': consumo_escrutinio,
            'total_consumo_comites': consumo_comites,
            'total_empleado': total_empleado,

            'pos_sesion_id': self.id,
            'company_id': self.company_id.id
        })
        invoice_cortex = self.env['account.move'].search([('invoice_date', '=', fecha)])
        for invoice_cortex_update in invoice_cortex:
            if not invoice_cortex_update.cortex_id:
                invoice_cortex_update.write({'cortex_id': cortex_id.id})
        for orders_cortex in self.order_ids:
            if not orders_cortex.cortex_id:
                orders_cortex.write({'cortex_id': cortex_id.id})
        self.cortex_id = cortex_id.id
        cortex_id.name_cortex()
        return {
        'name': _('CORTE X'),
        'type': 'ir.actions.act_window',
        'res_model': 'corte.x',
        'view_mode': 'form',
        'res_id': cortex_id.id,
        'target': 'current',
    }
       
        



    # def obtener_pagos(self, moves, *metodo_ids):
    #     total = 0.0
    #     if not moves or not metodo_ids:
    #         return total

    #     for move in moves.filtered(lambda m: getattr(m, 'state', '') == 'posted'):
    #         pos_payments = move.pos_order_ids.mapped('payment_ids') if move.pos_order_ids else self.env['pos.payment'].browse([])
    #         pos_payments = pos_payments.filtered(lambda p: getattr(p, 'payment_method_id', False) and p.payment_method_id.id in metodo_ids)
    #         total += sum(float(p.amount or 0.0) for p in pos_payments)

    #     return round(total, 2)
    def _metodos_efectivo_tarjeta(self):
        """(ids de efectivo, ids de tarjeta) para el Corte X.

        Efectivo: los métodos que cuentan efectivo (antes fijos 1, 4 y 5).
        Tarjeta: el método 'Tarjeta' original (id 2) y cualquier otro que no sea de efectivo y se llame
        'Tarjeta...' o use terminal de pago (p. ej. 'Tarjeta Caja 2/3/4' con el datáfono BAC).
        """
        metodos = self.env['pos.payment.method'].with_context(active_test=False)
        efectivo = metodos.search([('is_cash_count', '=', True)])
        tarjeta = metodos.search([
            ('is_cash_count', '=', False),
            '|', '|', ('id', '=', 2), ('name', 'ilike', 'tarjeta'), ('use_payment_terminal', '!=', False),
        ])
        return efectivo.ids, tarjeta.ids

    def obtener_pagos(self, moves, *metodo_ids):
        total = 0.0
        if not moves or not metodo_ids:
            return total

        for move in moves.filtered(lambda m: getattr(m, 'state', '') == 'posted'):
            pos_orders = move.pos_order_ids.filtered(lambda o: not getattr(o, 'devoluciones_detectadas', False))
            pos_payments = pos_orders.mapped('payment_ids') if pos_orders else self.env['pos.payment'].browse([])
            pos_payments = pos_payments.filtered(
                lambda p: getattr(p, 'payment_method_id', False) and p.payment_method_id.id in metodo_ids
            )

            total += sum(float(p.amount or 0.0) for p in pos_payments)

        return round(total, 2)




            
        

    def generar_cortez(self):
        fecha = self._fecha_local()
        
        if self.env['corte.z'].search([('fecha', '=', fecha)]):
            raise UserError('Ya existe un Corte Z en este día.')
        
        if self.state != 'closed':
            raise UserError('La sesión del POS %s no está cerrada.' % self.name)
        if not self.cortex_id:
            raise UserError('La sesión del POS %s no tiene un Corte X.' % self.name)
        
        cortex_all = self.env['corte.x'].search([('fecha', '=', fecha)], order='create_date desc')
        if not cortex_all:
            raise UserError('No se encontraron cortes X para la fecha %s.' % fecha)
        
        cortex = cortex_all[0]
        
        totals = {
            'fact': {'grav': 0.0, 'exen': 0.0, 'nosj': 0.0, 'total': 0.0, 'nogravado': 0.0},
            'ccf': {'grav': 0.0, 'exen': 0.0, 'nosj': 0.0, 'total': 0.0, 'nogravado': 0.0},
            'ndc': {'grav': 0.0, 'exen': 0.0, 'nosj': 0.0, 'total': 0.0},
            'general': {'credito': 0.0, 'contado': 0.0, 'tarjeta': 0.0, 'efectivo': 0.0,
                        'consumo_social': 0.0, 'consumo_junta': 0.0,
                        'consumo_escrutinio': 0.0, 'consumo_comites': 0.0}
        }
        
        corte = cortex
        # Facturas
        totals['fact']['grav'] += corte.fact_vent_grav
        totals['fact']['exen'] += corte.fact_vent_exen
        totals['fact']['nosj'] += corte.fact_vent_nosj
        totals['fact']['total'] += corte.fact_total
        totals['fact']['nogravado'] += corte.fac_nogravado
        
        # Créditos Fiscales
        totals['ccf']['grav'] += corte.ccf_vent_grav
        totals['ccf']['exen'] += corte.ccf_vent_exen
        totals['ccf']['nosj'] += corte.ccf_vent_nosj
        totals['ccf']['total'] += corte.ccf_total
        totals['ccf']['nogravado'] += corte.ccf_nogravado
        
        # Notas de Débito
        totals['ndc']['grav'] += corte.ndc_vent_grav
        totals['ndc']['exen'] += corte.ndc_vent_exen
        totals['ndc']['nosj'] += corte.ndc_vent_nosj
        totals['ndc']['total'] += corte.ndc_total
        
        # Totales generales
        totals['general']['credito'] += corte.total_credito
        totals['general']['contado'] += corte.total_contado
        totals['general']['tarjeta'] += corte.total_tarjeta
        totals['general']['efectivo'] += corte.total_efectivo
        totals['general']['consumo_social'] += corte.total_consumo_social
        totals['general']['consumo_junta'] += corte.total_consumo_junta
        totals['general']['consumo_escrutinio'] += corte.total_consumo_escrutinio
        totals['general']['consumo_comites'] += corte.total_consumo_comites
        
        # Obtener rangos de numeración del corte más reciente
        fact_desde = getattr(corte, 'fact_total_num_desde', 0) or 0
        fact_hasta = getattr(corte, 'fact_total_num_hasta', 0) or 0
        ccf_desde = getattr(corte, 'ccf_total_num_desde', 0) or 0
        ccf_hasta = getattr(corte, 'ccf_total_num_hasta', 0) or 0
        ndc_desde = getattr(corte, 'ndc_total_num_desde', 0) or 0
        ndc_hasta = getattr(corte, 'ndc_total_num_hasta', 0) or 0
        
        # Crear el Corte Z
        cortez_id = self.env['corte.z'].create({
            'fecha': fecha,
            'fecha_impresion': datetime.now(),
            'fact_total_num_desde': fact_desde,
            'fact_total_num_hasta': fact_hasta,
            'fact_vent_grav': totals['fact']['grav'],
            'fact_vent_exen': totals['fact']['exen'],
            'fact_vent_nosj': totals['fact']['nosj'],
            'fact_total': totals['fact']['total'],
            'fac_nogravado': totals['fact']['nogravado'],
            'ccf_total_num_desde': ccf_desde,
            'ccf_total_num_hasta': ccf_hasta,
            'ccf_vent_grav': totals['ccf']['grav'],
            'ccf_vent_exen': totals['ccf']['exen'],
            'ccf_vent_nosj': totals['ccf']['nosj'],
            'ccf_total': totals['ccf']['total'],
            'ccf_nogravado': totals['ccf']['nogravado'],
            'ndc_total_num_desde': ndc_desde,
            'ndc_total_num_hasta': ndc_hasta,
            'ndc_vent_grav': totals['ndc']['grav'],
            'ndc_vent_exen': totals['ndc']['exen'],
            'ndc_vent_nosj': totals['ndc']['nosj'],
            'ndc_total': totals['ndc']['total'],
            'total_contado': totals['general']['contado'],
            'total_credito': totals['general']['credito'],
            'total_tarjeta': totals['general']['tarjeta'],
            'total_efectivo': totals['general']['efectivo'],
            'total_consumo_social': totals['general']['consumo_social'],
            'total_consumo_junta': totals['general']['consumo_junta'],
            'total_consumo_escrutinio': totals['general']['consumo_escrutinio'],
            'total_consumo_comites': totals['general']['consumo_comites'],
            'company_id': self.company_id.id,
            'config_id': self.config_id.id
        })
        cortez_id.action_confirm()
        cortex.write({'cortez_id': cortez_id.id})
        
        return {
            'name': _('CORTE Z'),
            'type': 'ir.actions.act_window',
            'res_model': 'corte.z',
            'view_mode': 'form',
            'res_id': cortez_id.id,
            'target': 'current',
        }
       
    def generar_cortezm(self):

        today = datetime.now()

        InicioMes = "%s-%s-01" % (today.year, today.month)
        FinMes = "%s-%s-%s" % (today.year, today.month, calendar.monthrange(today.year - 1, today.month - 1)[1])


        fecha = datetime.strftime(self.start_at, '%Y-%m-%d')
        session_pos = self.env['pos.session'].search([('start_at', '=', fecha)])
        # cortezm = self.env['corte.zm'].search([('fecha', '=', fecha)])

        cortezm = self.env['corte.zm'].search([('fecha', '>=', InicioMes), ('fecha', '<=', FinMes)])

        if len(cortezm) > 0:
            raise UserError('Ya existe un Corte ZM en este mes.')

        else:
            cortez = self.env['corte.z'].search([('fecha', '>=', InicioMes), ('fecha', '<=', FinMes)])
            for verify_session in session_pos:
                if not verify_session.state == 'closed':
                    raise UserError('La sesion del POS %s no esta cerrada.', verify_session.name)
                if not verify_session.cortex_id:
                    raise UserError('La sesion del POS %s no tiene un Corte X.', verify_session.name)
            # FAC
            z_fact_vent_grav = 0.00
            z_fact_vent_exen = 0.00
            z_fact_vent_nosj = 0.00
            z_fact_total = 0.00
            z_fact_total_num_desde = 0
            z_fact_total_num_hasta = 0

            # CCF
            z_ccf_vent_grav = 0.00
            z_ccf_vent_exen = 0.00
            z_ccf_vent_nosj = 0.00
            z_ccf_total = 0.00
            z_ccf_total_num_desde = 0
            z_ccf_total_num_hasta = 0

            # TK
            z_tk_vent_grav = 0.00
            z_tk_vent_exen = 0.00
            z_tk_vent_nosj = 0.00
            z_tk_total = 0.00
            z_tk_total_num_desde = 0
            z_tk_total_num_hasta = 0


            # ND
            z_ndc_vent_grav = 0.00
            z_ndc_vent_exen = 0.00
            z_ndc_vent_nosj = 0.00
            z_ndc_total = 0.00
            z_ndc_total_num_desde = 0
            z_ndc_total_num_hasta = 0

            z_total_credito = 0.00
            z_total_contado = 0.00


            if len(cortez) > 0:
                for lines in cortez:
                    # FAC
                    z_fact_vent_grav += lines.fact_vent_grav
                    z_fact_vent_exen += lines.fact_vent_exen
                    z_fact_vent_nosj += lines.fact_vent_nosj
                    z_fact_total += lines.fact_total
                    z_fact_total_num_desde = cortez[-1].fact_total_num_desde
                    if  cortez[0].fact_total_num_hasta == '0':
                        z_fact_total_num_hasta = cortez[-1].fact_total_num_hasta
                    else:
                        z_fact_total_num_hasta = cortez[0].fact_total_num_hasta

                    # CCF
                    z_ccf_vent_grav += lines.ccf_vent_grav
                    z_ccf_vent_exen += lines.ccf_vent_exen
                    z_ccf_vent_nosj += lines.ccf_vent_nosj
                    z_ccf_total += lines.ccf_total
                    z_ccf_total_num_desde = cortez[-1].ccf_total_num_desde
                    if cortez[0].ccf_total_num_hasta == '0':
                        z_ccf_total_num_hasta = cortez[-1].ccf_total_num_hasta
                    else:
                        z_ccf_total_num_hasta = cortez[0].ccf_total_num_hasta


                    # TK
                    z_tk_vent_grav += lines.tk_vent_grav
                    z_tk_vent_exen += lines.tk_vent_exen
                    z_tk_vent_nosj += lines.tk_vent_nosj
                    z_tk_total += lines.tk_total
                    # z_tk_total_num_desde = cortez[-1].tk_total_num_desde
                    # z_tk_total_num_hasta = cortez[0].tk_total_num_hasta

                    for desde in reversed(cortez):
                        if z_tk_total_num_desde == 0:
                            if desde.tk_total_num_desde != '0':
                                z_tk_total_num_desde = desde.tk_total_num_desde
                    for hasta in cortez:
                        if z_tk_total_num_hasta == 0:
                            if hasta.tk_total_num_hasta != '0':
                                z_tk_total_num_hasta = hasta.tk_total_num_hasta

                    # NDC
                    z_ndc_vent_grav += lines.ndc_vent_grav
                    z_ndc_vent_exen += lines.ndc_vent_exen
                    z_ndc_vent_nosj += lines.ndc_vent_nosj
                    z_ndc_total += lines.ndc_total
                    z_ndc_total_num_desde = cortez[-1].ndc_total_num_desde
                    if cortez[0].ndc_total_num_hasta == '0':
                        z_ccf_total_num_hasta = cortez[-1].ndc_total_num_hasta
                    else:
                        z_ndc_total_num_hasta = cortez[0].ndc_total_num_hasta


                    z_total_credito += lines.total_credito
                    z_total_contado += lines.total_contado

            cortezm = self.env['corte.zm']
            cortezm_id = cortezm.create({
                'fecha': datetime.now(),
                'fecha_impresion': datetime.now(),
                'fact_total_num_desde': z_fact_total_num_desde,
                'fact_total_num_hasta': z_fact_total_num_hasta,
                'fact_vent_grav': z_fact_vent_grav,
                'fact_vent_exen': z_fact_vent_exen,
                'fact_vent_nosj': z_fact_vent_nosj,
                'fact_total': z_fact_total,
                'ccf_total_num_desde': z_ccf_total_num_desde,
                'ccf_total_num_hasta': z_ccf_total_num_hasta,
                'ccf_vent_grav': z_ccf_vent_grav,
                'ccf_vent_exen': z_ccf_vent_exen,
                'ccf_vent_nosj': z_ccf_vent_nosj,
                'ccf_total': z_ccf_total,

                'tk_total_num_desde': z_tk_total_num_desde,
                'tk_total_num_hasta': z_tk_total_num_hasta,
                'tk_vent_grav': z_tk_vent_grav,
                'tk_vent_exen': z_tk_vent_exen,
                'tk_vent_nosj': z_tk_vent_nosj,

                'ndc_total_num_desde': z_ndc_total_num_desde,
                'ndc_total_num_hasta': z_ndc_total_num_hasta,
                'ndc_vent_grav': z_ndc_vent_grav,
                'ndc_vent_exen': z_ndc_vent_exen,
                'ndc_vent_nosj': z_ndc_vent_nosj,

                'tk_total': z_tk_total,
                'total_contado': z_total_contado,
                'total_credito': z_total_credito,
                'company_id': self.company_id.id
            })

            if len(cortez) > 0:
                for lines in cortez:
                    lines.cortezm_id = cortezm_id.id

        return True
    def imprimir_auditoria(self):
        self.ensure_one()
        report = self.env.ref('sv_pos_reports_xzm.action_report_auditoria')
        return report.with_context(lang='es_ES').report_action(self)