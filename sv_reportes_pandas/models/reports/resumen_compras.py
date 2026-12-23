from .base_report import BaseReport
from datetime import datetime
import re

import pytz
from odoo.exceptions import UserError


_MESES = ('ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic')

_NUMERO_CONTROL = re.compile(r'^DTE-\d{2}-[A-Z0-9]{8}-(\d{15})$')


def _factura_corta(factura):
    """Del número de control del DTE (DTE-03-M001P001-000000000017570) deja solo el
    correlativo (17570), como el número de factura del formato anterior."""
    partes = []
    for parte in (factura or '').split(', '):
        coincide = _NUMERO_CONTROL.match(parte.strip())
        partes.append(str(int(coincide.group(1))) if coincide else parte.strip())
    return ', '.join(p for p in partes if p)


def _fecha_corta(fecha):
    """01-nov-2026"""
    return '%02d-%s-%d' % (fecha.day, _MESES[fecha.month - 1], fecha.year)


class ResumenCompras(BaseReport):
    """Resumen de compras: líneas de las órdenes de compra confirmadas del período, agrupadas por
    pedido con su total (formato del 'RESUMEN DE COMPRAS' del sistema anterior). Se imprime en PDF
    con la plantilla sv_reportes_pandas.resumen_compras_template."""

    report_name = 'resumen_compras'
    report_title = 'Resumen de Compras'

    @property
    def parameters(self):
        return {
            'date_from': {'type': 'date', 'string': 'Desde', 'required': True},
            'date_to': {'type': 'date', 'string': 'Hasta', 'required': True},
            'company_ids': {
                'type': 'many2many', 'string': 'Compañías', 'required': False,
                'relation': 'res.company', 'domain': [],
            },
        }

    def _tz(self):
        return self.env.user.tz or 'America/El_Salvador'

    def execute_query(self, params):
        if 'purchase.order' not in self.env:
            raise UserError("El Resumen de Compras necesita el módulo de Compras instalado.")
        if not params.get('date_from') or not params.get('date_to'):
            raise UserError("Indique las fechas Desde y Hasta.")
        if params['date_from'] > params['date_to']:
            raise UserError("La fecha Desde no puede ser posterior a la fecha Hasta.")
        # Una o varias compañías; sin ninguna, la compañía activa. Solo las que el usuario tiene
        # permitidas (la consulta es SQL y no pasa por las reglas de registro).
        companias = params.get('company_ids') or []
        if isinstance(companias, int):
            companias = [companias]
        elif hasattr(companias, 'ids'):
            companias = companias.ids
        permitidas = self.env.user.company_ids.ids
        companias = [c for c in companias if c in permitidas] or [self.env.company.id]
        params['company_ids'] = companias
        params['tz'] = self._tz()
        params['lang'] = self.env.lang or 'en_US'
        return super().execute_query(params)

    def get_query(self, params):
        # FACT.: número de documento de las facturas de proveedor ligadas al pedido (o su
        # referencia); si el pedido aún no tiene factura, la referencia de proveedor del pedido.
        return """
            WITH facturas AS (
                SELECT pol.order_id,
                       string_agg(DISTINCT COALESCE(NULLIF(am.doc_numero, ''), NULLIF(am.ref, ''), NULLIF(am.name, '/')),
                                  ', ') AS fact
                FROM account_move_line aml
                JOIN purchase_order_line pol ON pol.id = aml.purchase_line_id
                JOIN account_move am ON am.id = aml.move_id
                WHERE am.state != 'cancel'
                  AND am.move_type IN ('in_invoice', 'in_refund')
                GROUP BY pol.order_id
            )
            SELECT
                po.name AS pedido,
                (po.date_order AT TIME ZONE 'UTC' AT TIME ZONE %(tz)s) AS fecha,
                prov.name AS proveedor,
                COALESCE(pt.name->>%(lang)s, pt.name->>'en_US', pol.name) AS producto,
                pol.product_qty AS cantidad,
                COALESCE(f.fact, po.partner_ref, '') AS factura,
                pol.price_unit AS precio_unitario,
                pol.price_subtotal AS monto,
                COALESCE(resp.name, '') AS responsable
            FROM purchase_order_line pol
            JOIN purchase_order po ON po.id = pol.order_id
            JOIN res_partner prov ON prov.id = po.partner_id
            LEFT JOIN product_product pp ON pp.id = pol.product_id
            LEFT JOIN product_template pt ON pt.id = pp.product_tmpl_id
            LEFT JOIN res_users u ON u.id = po.user_id
            LEFT JOIN res_partner resp ON resp.id = u.partner_id
            LEFT JOIN facturas f ON f.order_id = po.id
            WHERE po.company_id = ANY(%(company_ids)s)
              AND po.state IN ('purchase', 'done')
              AND pol.display_type IS NULL
              AND (po.date_order AT TIME ZONE 'UTC' AT TIME ZONE %(tz)s)::date
                  BETWEEN %(date_from)s AND %(date_to)s
            ORDER BY po.date_order, po.name, pol.sequence, pol.id
        """

    def get_pdf_values(self, params):
        """Valores para la plantilla PDF: pedidos con sus líneas y total, y el encabezado."""
        pedidos = []
        for linea in self.execute_query(params):
            if not pedidos or pedidos[-1]['pedido'] != linea['pedido']:
                pedidos.append({'pedido': linea['pedido'], 'total': 0.0, 'lineas': []})
            monto = float(linea['monto'] or 0.0)
            pedidos[-1]['total'] += monto
            pedidos[-1]['lineas'].append({
                'pedido': linea['pedido'],
                'fecha': linea['fecha'].strftime('%d/%m/%y %H:%M') if linea['fecha'] else '',
                'proveedor': linea['proveedor'] or '',
                'producto': linea['producto'] or '',
                'cantidad': float(linea['cantidad'] or 0.0),
                'factura': _factura_corta(linea['factura']),
                'precio_unitario': float(linea['precio_unitario'] or 0.0),
                'monto': monto,
                'responsable': linea['responsable'],
            })
        ahora = datetime.now(pytz.timezone(self._tz()))
        return {
            'pedidos': pedidos,
            'total_general': sum(p['total'] for p in pedidos),
            'desde': _fecha_corta(params['date_from']),
            'hasta': _fecha_corta(params['date_to']),
            'impreso': '%s %s' % (ahora.strftime('%I:%M %p'), _fecha_corta(ahora)),
        }
