# -*- coding: utf-8 -*-
"""Panel financiero (sv_panel_eh): bloques para el contador salvadoreño.

Se agregan al snapshot del panel, para el período y la compañía que el usuario
ya eligió en el panel:

* Impuestos del período: F07 (IVA débito, crédito, retenciones/percepciones
  recibidas -> IVA a pagar o remanente), F14 (pago a cuenta 1.75 % de los
  ingresos) y retenciones/percepciones a terceros por enterar.
* DTE de ventas contabilizadas que Hacienda no ha procesado.
* Cuadre con los reportes SV (Estado de Resultados y Balance General).
* Accesos directos a los reportes SV del visor.
"""
import logging
import time
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models

from odoo.addons.sv_reportes_pandas.models.reports.anexo_estados_financieros import (
    AnexosEstadosFinancieros,
)

_logger = logging.getLogger(__name__)

PAGO_A_CUENTA_TASA = 0.0175  # Art. 151 Código Tributario (tasa general)
# Tipos de cuenta que los reportes SV (sv_reportes_pandas) no reconocen
TIPOS_NO_SV = ('income_other', 'expense_depreciation', 'asset_prepayments', 'liability_credit_card')
VENTAS = ('out_invoice', 'out_refund', 'out_receipt')
DTE_PENDIENTE = ('EN COLA', 'POR TRANSMITIR')
# Documentos de las tarjetas "Cuentas por cobrar" / "Cuentas por pagar"
FACTURAS_CLIENTE = ('out_invoice', 'out_refund', 'out_receipt')
FACTURAS_PROVEEDOR = ('in_invoice', 'in_refund', 'in_receipt')
# Bloques que recalculan reportes completos (cuadre) o un año de saldos
# (series): el panel se refresca solo cada 60 s, así que se reutiliza el
# último cálculo durante unos minutos en lugar de rehacerlo en cada refresco.
SV_BLOQUES_CACHE = ('cuadre', 'series')
SV_CACHE_SEGUNDOS = 300
_sv_cache = {}  # por proceso: {llave: (momento, valor)}


class EhAccountDashboard(models.Model):
    _inherit = 'eh.account.dashboard'

    # ------------------------------------------------------------------ snapshot
    def get_dashboard_snapshot(self):
        snapshot = super().get_dashboard_snapshot()
        sv = {}
        for key, builder in (('impuestos', self._sv_impuestos),
                             ('dte', self._sv_dte),
                             ('cuadre', self._sv_cuadre),
                             ('series', self._sv_series),
                             ('reportes', self._sv_reportes)):
            try:
                if key in SV_BLOQUES_CACHE:
                    sv[key] = self._sv_bloque_cacheado(key, builder)
                else:
                    sv[key] = builder()
            except Exception:  # un bloque con error no debe tumbar el panel
                _logger.exception("Panel SV: no se pudo calcular el bloque %s", key)
                sv[key] = {'error': True}
        try:
            sv['atencion'] = self._sv_atencion(sv)
        except Exception:
            _logger.exception("Panel SV: no se pudo calcular 'Requiere atención'")
            sv['atencion'] = []
        snapshot['sv'] = sv
        return snapshot

    def _sv_bloque_cacheado(self, key, builder):
        """Resultado de un bloque pesado, reutilizado hasta SV_CACHE_SEGUNDOS
        para el mismo panel, usuario, compañía, período y estado de asientos."""
        self.ensure_one()
        llave = (self.env.cr.dbname, self.env.uid, self.id, key, tuple(self._eh_company_ids()),
                 fields.Date.to_string(self.period_date_from),
                 fields.Date.to_string(self.period_date_to), bool(self.posted_only))
        ahora = time.monotonic()
        guardado = _sv_cache.get(llave)
        if guardado and ahora - guardado[0] < SV_CACHE_SEGUNDOS:
            return guardado[1]
        valor = builder()
        # Limpia lo vencido para que el diccionario no crezca sin límite
        for vieja in [k for k, (t, _v) in _sv_cache.items() if ahora - t >= SV_CACHE_SEGUNDOS]:
            _sv_cache.pop(vieja, None)
        _sv_cache[llave] = (ahora, valor)
        return valor

    # --------------------------------------------- cuentas por cobrar / pagar
    # Las tarjetas muestran lo pendiente de las facturas (cliente o
    # proveedor, con notas de crédito) y su enlace abre esas mismas
    # facturas, así el monto siempre cuadra con la lista. Lo que no es
    # factura (pagos sin aplicar, asientos manuales) no se cuenta aquí.
    def _sv_facturas_pendientes_domain(self, tipos):
        self.ensure_one()
        return [
            ('company_id', 'in', self._eh_company_ids()),
            ('move_type', 'in', tipos),
            ('state', '=', 'posted'),
            ('amount_residual', '!=', 0),
        ]

    def _sv_facturas_pendientes(self, tipos):
        """(total, vencido, vencimiento más antiguo) en moneda de la compañía.
        amount_residual_signed: positivo en facturas de cliente y negativo en
        las de proveedor; las notas de crédito restan."""
        self.ensure_one()
        Move = self.env['account.move']
        domain = self._sv_facturas_pendientes_domain(tipos)
        [(total,)] = Move._read_group(domain, aggregates=['amount_residual_signed:sum'])
        hoy = fields.Date.context_today(self)
        [(vencido, mas_antiguo)] = Move._read_group(
            domain + [('invoice_date_due', '<', hoy)],
            aggregates=['amount_residual_signed:sum', 'invoice_date_due:min'])
        return total or 0.0, vencido or 0.0, mas_antiguo

    @api.depends('company_id', 'posted_only')
    def _compute_receivables(self):
        hoy = fields.Date.context_today(self)
        for rec in self:
            total, vencido, mas_antiguo = rec._sv_facturas_pendientes(FACTURAS_CLIENTE)
            rec.receivable_total = total
            rec.receivable_overdue = vencido
            rec.receivable_days_overdue_max = (hoy - mas_antiguo).days if vencido and mas_antiguo else 0

    @api.depends('company_id', 'posted_only')
    def _compute_payables(self):
        for rec in self:
            total, vencido, _mas_antiguo = rec._sv_facturas_pendientes(FACTURAS_PROVEEDOR)
            rec.payable_total = -total
            rec.payable_overdue = -vencido

    def _sv_facturas_pendientes_action(self, nombre, tipos, vista):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': nombre,
            'res_model': 'account.move',
            'view_mode': 'list,form',
            'views': [(self.env.ref(vista).id, 'list'), (False, 'form')],
            'domain': self._sv_facturas_pendientes_domain(tipos),
            'context': {'default_move_type': tipos[0], 'create': False},
        }

    def action_drilldown_receivables(self):
        return self._sv_facturas_pendientes_action(
            _("Facturas por cobrar"), FACTURAS_CLIENTE, 'account.view_out_invoice_tree')

    def action_drilldown_payables(self):
        return self._sv_facturas_pendientes_action(
            _("Facturas por pagar"), FACTURAS_PROVEEDOR, 'account.view_in_invoice_tree')

    # ------------------------------------------------------------------ helpers
    def _sv_estado_domain(self):
        return [('parent_state', '=', 'posted')] if self.posted_only else [('parent_state', '!=', 'cancel')]

    def _sv_vencimiento(self):
        """F07/F14: dentro de los 10 primeros días hábiles del mes siguiente
        (aproximado: no descuenta asuetos)."""
        dia = (self.period_date_to.replace(day=1) + relativedelta(months=1))
        habiles = 0
        while True:
            if dia.weekday() < 5:
                habiles += 1
                if habiles == 10:
                    return dia
            dia += timedelta(days=1)

    # ------------------------------------------------------------------ impuestos
    def _sv_impuestos(self):
        self.ensure_one()
        tiene_codigo = 'code' in self.env['account.tax.group']._fields
        domain = [
            ('company_id', 'in', self._eh_company_ids()),
            ('date', '>=', self.period_date_from),
            ('date', '<=', self.period_date_to),
            ('tax_line_id', '!=', False),
        ] + self._sv_estado_domain()
        grupos = self.env['account.move.line']._read_group(domain, ['tax_line_id'], ['balance:sum'])

        r = dict(iva_debito=0.0, iva_credito=0.0, retencion_recibida=0.0, percepcion_pagada=0.0,
                 retencion_iva_terceros=0.0, retencion_isr_terceros=0.0, percepcion_cobrada=0.0)
        for tax, balance in grupos:
            code = ((tax.tax_group_id.code or '') if tiene_codigo else '').strip().lower()
            uso = tax.type_tax_use
            if code in ('iva', 'ivai'):
                if uso == 'sale':
                    r['iva_debito'] += -balance
                elif uso == 'purchase':
                    r['iva_credito'] += balance
            elif code == 'retencion':
                if uso == 'sale':      # el cliente nos retuvo 1 % (anticipo de IVA)
                    r['retencion_recibida'] += balance
                elif uso == 'purchase':  # retuvimos 1 % al proveedor (por enterar)
                    r['retencion_iva_terceros'] += -balance
            elif code in ('percepcion', 'persepcion'):
                if uso == 'purchase':  # el proveedor nos percibió 1 % (anticipo de IVA)
                    r['percepcion_pagada'] += balance
                elif uso == 'sale':      # percibimos 1 % al cliente (por enterar)
                    r['percepcion_cobrada'] += -balance
            elif code == 'isr' and uso == 'purchase':  # renta retenida a terceros
                r['retencion_isr_terceros'] += -balance

        ingresos = -sum(b for _a, b in self.env['account.move.line']._read_group(
            [('company_id', 'in', self._eh_company_ids()),
             ('date', '>=', self.period_date_from), ('date', '<=', self.period_date_to),
             ('account_id.account_type', 'in', ('income', 'income_other'))] + self._sv_estado_domain(),
            ['account_id'], ['balance:sum']))

        iva_neto = r['iva_debito'] - r['iva_credito'] - r['retencion_recibida'] - r['percepcion_pagada']
        r.update({
            'iva_neto': iva_neto,
            'ingresos_brutos': ingresos,
            'pago_a_cuenta': max(ingresos, 0.0) * PAGO_A_CUENTA_TASA,
            'por_enterar': r['retencion_iva_terceros'] + r['retencion_isr_terceros'] + r['percepcion_cobrada'],
            'vence': fields.Date.to_string(self._sv_vencimiento()),
            'sin_codigos': not tiene_codigo,
        })
        return {k: (round(v, 2) if isinstance(v, float) else v) for k, v in r.items()}

    # ------------------------------------------------------------------ DTE
    def _sv_dte_domain(self, tipo=None):
        domain = [
            ('company_id', 'in', self._eh_company_ids()),
            ('move_type', 'in', VENTAS),
            ('state', '=', 'posted'),
            ('date', '>=', self.period_date_from),
            ('date', '<=', self.period_date_to),
        ]
        if tipo == 'rechazado':
            domain.append(('dte_estado', '=', 'RECHAZADO'))
        elif tipo == 'error':
            domain.append(('dte_estado', '=', 'ERROR'))
        elif tipo == 'pendiente':
            domain += ['|', ('dte_estado', 'in', DTE_PENDIENTE), ('dte_estado', 'in', (False, ''))]
        else:
            domain += ['|', ('dte_estado', '=', False),
                       ('dte_estado', 'not in', ('PROCESADO', 'INVALIDADO'))]
        return domain

    def _sv_dte(self):
        self.ensure_one()
        Move = self.env['account.move']
        if 'dte_estado' not in Move._fields:
            return {'disponible': False}
        res = {'disponible': True}
        for tipo in ('rechazado', 'error', 'pendiente'):
            # Conteo y suma en la base de datos: leer las facturas cargaba cada
            # account.move completo, con el JSON y la firma de su DTE.
            [(cantidad, monto)] = Move._read_group(
                self._sv_dte_domain(tipo), aggregates=['__count', 'amount_total_signed:sum'])
            res[tipo] = {'count': cantidad, 'monto': round(monto or 0.0, 2)}
        return res

    def _sv_dte_action(self, tipo, titulo):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': titulo,
            'res_model': 'account.move',
            'view_mode': 'list,form',
            'views': [(False, 'list'), (False, 'form')],
            'domain': self._sv_dte_domain(tipo),
        }

    def action_sv_dte_rechazados(self):
        return self._sv_dte_action('rechazado', _("DTE rechazados por Hacienda"))

    def action_sv_dte_error(self):
        return self._sv_dte_action('error', _("DTE con error de transmisión"))

    def action_sv_dte_pendientes(self):
        return self._sv_dte_action('pendiente', _("DTE pendientes de transmitir"))

    # ------------------------------------------------------------------ cuadre
    def _sv_render(self, code, date_from):
        report = self.env['eh.account.dynamic.report'].search([('code', '=', code)], limit=1)
        if not report:
            return None
        payload = report.render({
            'date': {'mode': 'range', 'date_from': date_from or '',
                     'date_to': fields.Date.to_string(self.period_date_to)},
            'company_ids': self._eh_company_ids(),
            'posted_only': bool(self.posted_only),
            'sv_nivel_detalle': 1,  # solo se necesitan los totales
            'sv_acumulativo': False,
        })
        return payload.get('totals') or {}

    def _sv_cuadre(self):
        self.ensure_one()
        resultados = self._sv_render('sv_estado_resultados', fields.Date.to_string(self.period_date_from)) or {}
        balance = self._sv_render('sv_balance_general', '') or {}  # saldos acumulados al cierre
        activos = balance.get('activos', 0.0)
        pasivos = balance.get('pasivos_capital', 0.0)
        return {
            'excedente': resultados.get('utilidad', 0.0),
            'ingresos': resultados.get('ingresos', 0.0),
            'costos_gastos': resultados.get('costos_gastos', 0.0),
            'activos': activos,
            'pasivos_capital': pasivos,
            'diferencia': round(activos - pasivos, 2),
        }

    def action_sv_abrir_resultados(self):
        return self._sv_open_report('sv_estado_resultados', fields.Date.to_string(self.period_date_from))

    def action_sv_abrir_balance(self):
        return self._sv_open_report('sv_balance_general', '')

    def _sv_open_report(self, code, date_from):
        self.ensure_one()
        report = self.env['eh.account.dynamic.report'].search([('code', '=', code)], limit=1)
        return {
            'type': 'ir.actions.client',
            'tag': 'eh_account_dynamic_report',
            'name': report.name or code,
            'context': {
                'report_code': code,
                'sv_options': {
                    'date': {'mode': 'range', 'date_from': date_from,
                             'date_to': fields.Date.to_string(self.period_date_to)},
                    'company_ids': self._eh_company_ids(),
                    'posted_only': bool(self.posted_only),
                },
            },
        }

    # ------------------------------------------------------------------ accesos
    def _sv_reportes(self):
        reports = self.env['eh.account.dynamic.report'].search([('code', '=like', 'sv\\_%')], order='sequence')
        return [{'code': r.code, 'name': r.name} for r in reports]

    # ------------------------------------------------------------------ series
    def _sv_series(self):
        """Por mes del año del período (enero .. mes de cierre): ingresos y
        costos+gastos con la lógica de Anexos Estados Financieros, e IVA neto."""
        self.ensure_one()
        cierre = self.period_date_to
        inicio = cierre.replace(month=1, day=1)
        params = {
            'date_from': fields.Date.to_string(inicio),
            'date_to': fields.Date.to_string(cierre),
            'company_id': self._eh_company_ids(),  # principal y sucursales marcadas
            'move_status': 'posted' if self.posted_only else 'all',
        }
        data = AnexosEstadosFinancieros(self.env).execute_query(dict(params)) or []
        meses = range(1, cierre.month + 1)
        ingresos = {m: 0.0 for m in meses}
        egresos = {m: 0.0 for m in meses}
        for row in data:
            destino = ingresos if row.get('categoria') == 'INGRESOS' else egresos
            for m in meses:
                destino[m] += (row.get('monthly_balance') or {}).get(m, 0.0)

        iva = {m: 0.0 for m in meses}
        tiene_codigo = 'code' in self.env['account.tax.group']._fields
        if tiene_codigo:
            for tax, mes, balance in self.env['account.move.line']._read_group(
                    [('company_id', 'in', self._eh_company_ids()), ('date', '>=', inicio), ('date', '<=', cierre),
                     ('tax_line_id', '!=', False)] + self._sv_estado_domain(),
                    ['tax_line_id', 'date:month'], ['balance:sum']):
                code = (tax.tax_group_id.code or '').strip().lower()
                if code not in ('iva', 'ivai', 'retencion', 'percepcion', 'persepcion'):
                    continue
                if code in ('retencion', 'percepcion', 'persepcion') and not (
                        (code == 'retencion' and tax.type_tax_use == 'sale')
                        or (code != 'retencion' and tax.type_tax_use == 'purchase')):
                    continue  # solo anticipos de IVA a favor (como en el F07)
                iva[mes.month] += -balance  # débito (crédito contable) suma; crédito fiscal y anticipos restan

        fecha = lambda m: fields.Date.to_string(inicio.replace(month=m))
        serie = lambda d: [{'date': fecha(m), 'value': round(d[m], 2)} for m in meses]
        return {'ingresos': serie(ingresos), 'costos_gastos': serie(egresos), 'iva_neto': serie(iva),
                'anio': cierre.year}

    # ------------------------------------------------------------------ requiere atención
    def _sv_atencion(self, sv):
        self.ensure_one()
        cids = self._eh_company_ids()
        Move = self.env['account.move']
        items = []

        def item(key, label, sub, count, tone, drill):
            items.append({'key': key, 'label': label, 'sub': sub, 'count': int(count or 0),
                          'tone': tone if count else 'neutral', 'drill': drill})

        dte = sv.get('dte') or {}
        if dte.get('disponible'):
            item('dte_rechazados', _("DTE rechazados por Hacienda"), _("Ventas que deben corregirse y reenviarse"),
                 dte['rechazado']['count'], 'danger', 'action_sv_dte_rechazados')
            item('dte_error', _("DTE con error de transmisión"), _("No llegaron a Hacienda"),
                 dte['error']['count'], 'danger', 'action_sv_dte_error')
            item('dte_pendientes', _("DTE pendientes de transmitir"), _("En cola o sin enviar"),
                 dte['pendiente']['count'], 'warn', 'action_sv_dte_pendientes')

        cuadre = sv.get('cuadre') or {}
        if 'diferencia' in cuadre:
            item('balance', _("Balance General SV no cuadra"),
                 _("Activos ≠ Pasivos y Capital al cierre"),
                 1 if abs(cuadre['diferencia']) >= 0.01 else 0, 'danger', 'action_sv_abrir_balance')

        if 'tipo_documento_id' in Move._fields:
            item('sin_tipo_doc', _("Facturas sin tipo de documento"),
                 _("No se clasifican en los libros de IVA"),
                 Move.search_count(self._sv_sin_tipo_doc_domain()), 'warn', 'action_sv_sin_tipo_doc')
            if 'nrc' in self.env['res.partner']._fields:
                item('ccf_sin_nrc', _("Créditos fiscales sin NRC"),
                     _("Cliente o proveedor contribuyente sin NRC"),
                     Move.search_count(self._sv_ccf_sin_nrc_domain()), 'warn', 'action_sv_ccf_sin_nrc')

        item('cuentas_sin_grupo', _("Cuentas con saldo sin grupo"),
             _("Quedan fuera del Balance y del Estado de Resultados SV"),
             len(self._sv_cuentas_sin_grupo()), 'danger', 'action_sv_cuentas_sin_grupo')
        item('cuentas_tipo', _("Cuentas con tipo no reconocido"),
             _("Otros ingresos, depreciación, anticipos o tarjeta de crédito"),
             self.env['account.account'].search_count(self._sv_cuentas_tipo_domain()), 'warn',
             'action_sv_cuentas_tipo')
        if 'code' in self.env['account.tax.group']._fields:
            item('impuestos_sin_codigo', _("Grupos de impuestos sin código SV"),
                 _("No se reflejan en F07 ni en los libros de IVA"),
                 len(self._sv_grupos_sin_codigo()), 'warn', 'action_sv_grupos_sin_codigo')
        if 'nivel' in self.env['account.group']._fields:
            item('grupos_sin_nivel', _("Grupos de cuentas sin nivel"),
                 _("Configurar niveles en la compañía"),
                 self.env['account.group'].search_count([('company_id', 'in', cids), ('nivel', '=', 0)]),
                 'warn', 'action_sv_grupos_sin_nivel')

        docs = {
            'late_invoices': (self.late_invoice_count, _("Facturas de clientes vencidas"),
                              _("Contabilizadas, vencidas y sin cobrar"), 'info', 'action_drilldown_late_invoices'),
            'draft_invoices': (self.draft_invoice_count, _("Facturas de clientes en borrador"),
                               _("Pendientes de validar"), 'info', 'action_drilldown_draft_invoices'),
            'draft_bills': (self.draft_bill_count, _("Facturas de proveedores en borrador"),
                            _("Pendientes de validar"), 'info', 'action_drilldown_draft_bills'),
        }
        for key, (count, label, sub, tone, drill) in docs.items():
            item(key, label, sub, count, tone, drill)
        return items

    # dominios y acciones de "Requiere atención"
    def _sv_doc_domain(self):
        return [('company_id', 'in', self._eh_company_ids()), ('state', '=', 'posted'),
                ('move_type', 'in', VENTAS + ('in_invoice', 'in_refund')),
                ('date', '>=', self.period_date_from), ('date', '<=', self.period_date_to)]

    def _sv_sin_tipo_doc_domain(self):
        return self._sv_doc_domain() + [('tipo_documento_id', '=', False)]

    def _sv_ccf_sin_nrc_domain(self):
        return self._sv_doc_domain() + [('tipo_documento_id.contribuyente', '=', True),
                                        '|', ('partner_id.nrc', '=', False), ('partner_id.nrc', '=', '')]

    def _sv_cuentas_sin_grupo(self):
        con_saldo = self.env['account.move.line']._read_group(
            [('company_id', 'in', self._eh_company_ids()), ('date', '<=', self.period_date_to)]
            + self._sv_estado_domain(), ['account_id'], [])
        return [a.id for (a,) in con_saldo if not a.group_id]

    def _sv_cuentas_tipo_domain(self):
        return [('company_ids', 'in', self._eh_company_ids()), ('account_type', 'in', TIPOS_NO_SV)]

    def _sv_grupos_sin_codigo(self):
        usados = self.env['account.move.line']._read_group(
            [('company_id', 'in', self._eh_company_ids()), ('date', '>=', self.period_date_from),
             ('date', '<=', self.period_date_to), ('tax_line_id', '!=', False)], ['tax_line_id'], [])
        grupos = self.env['account.tax.group'].browse({t.tax_group_id.id for (t,) in usados})
        return grupos.filtered(lambda g: not (g.code or '').strip()).ids

    def _sv_window(self, name, model, domain, views=('list', 'form')):
        return {'type': 'ir.actions.act_window', 'name': name, 'res_model': model,
                'view_mode': ','.join(views), 'views': [(False, v) for v in views], 'domain': domain}

    def action_sv_sin_tipo_doc(self):
        return self._sv_window(_("Facturas sin tipo de documento"), 'account.move', self._sv_sin_tipo_doc_domain())

    def action_sv_ccf_sin_nrc(self):
        return self._sv_window(_("Créditos fiscales sin NRC"), 'account.move', self._sv_ccf_sin_nrc_domain())

    def action_sv_cuentas_sin_grupo(self):
        return self._sv_window(_("Cuentas con saldo sin grupo"), 'account.account',
                               [('id', 'in', self._sv_cuentas_sin_grupo())])

    def action_sv_cuentas_tipo(self):
        return self._sv_window(_("Cuentas con tipo no reconocido por los reportes SV"), 'account.account',
                               self._sv_cuentas_tipo_domain())

    def action_sv_grupos_sin_codigo(self):
        return self._sv_window(_("Grupos de impuestos sin código SV"), 'account.tax.group',
                               [('id', 'in', self._sv_grupos_sin_codigo())])

    def action_sv_grupos_sin_nivel(self):
        return self._sv_window(_("Grupos de cuentas sin nivel"), 'account.group',
                               [('company_id', 'in', self._eh_company_ids()), ('nivel', '=', 0)])
