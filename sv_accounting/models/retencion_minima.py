# -*- coding: utf-8 -*-
"""Impuestos que solo se aplican desde un monto mínimo.

Caso: Retención IVA 1 % (grandes contribuyentes), que solo va cuando el
subtotal sin IVA de la factura llega a $100. Las líneas que llevan la
retención se toman de la posición fiscal (IVA 13 % -> IVA 13 % + Retención 1 %).
"""
from collections import defaultdict

from odoo import api, fields, models, Command

# Contexto para obtener los impuestos de la posición fiscal sin aplicar el mínimo.
CTX_SIN_MINIMO = 'sv_sin_monto_minimo'


class AccountTax(models.Model):
    _inherit = 'account.tax'

    sv_monto_minimo_activo = fields.Boolean(
        string="Aplicar solo desde un monto mínimo",
        help="El impuesto se pone en la factura solo si el subtotal sin IVA de las "
             "líneas que lo llevan llega al monto mínimo; si queda por debajo se quita. "
             "Las líneas que lo llevan se toman de la posición fiscal de la factura.")
    sv_monto_minimo = fields.Float(
        string="Monto mínimo (sin IVA)", default=100.0, digits='Account',
        help="En la moneda de la compañía.")


class AccountMoveLine(models.Model):
    _inherit = 'account.move.line'

    def _get_computed_taxes(self):
        # Se engancha aquí (y no en _compute_tax_ids) porque lo usan Odoo, el
        # cambio de posición fiscal de sv_fe y el _compute_tax_ids de
        # sv_compras_dte, que no llama a super().
        taxes = super()._get_computed_taxes()
        if self.env.context.get(CTX_SIN_MINIMO) or not taxes:
            return taxes
        minimos = taxes.filtered('sv_monto_minimo_activo')
        if not minimos or not self.move_id or not self.move_id._sv_aplica_monto_minimo():
            return taxes
        bases = self.move_id._sv_bases_monto_minimo(linea_actual=self, impuestos_actual=taxes)
        return taxes - minimos.filtered(lambda t: not self.move_id._sv_cumple_minimo(t, bases[t]))

    def _sv_base_sin_iva(self, taxes):
        """Subtotal sin impuestos de la línea, calculado con `taxes`."""
        self.ensure_one()
        move = self.move_id
        # Igual que account.move._prepare_product_base_line_for_taxes_computation
        # (para facturas), pero pasando tax_ids: así no se lee tax_ids de la
        # línea mientras se está calculando.
        AccountTax = self.env['account.tax']
        base_line = AccountTax._prepare_base_line_for_taxes_computation(
            self,
            price_unit=self.price_unit,
            quantity=self.quantity,
            discount=self.discount,
            rate=move._get_product_base_line_currency_rate(self),
            sign=move.direction_sign,
            special_mode=False,
            name=self.name,
            tax_ids=taxes,
        )
        AccountTax._add_tax_details_in_base_line(base_line, self.company_id)
        return base_line['tax_details']['raw_total_excluded_currency']


class AccountMove(models.Model):
    _inherit = 'account.move'

    _SV_MONTO_MINIMO_TIPOS = ('out_invoice', 'in_invoice')

    def _sv_aplica_monto_minimo(self):
        """Solo borradores de factura de cliente o proveedor. No notas de
        crédito (deben llevar lo mismo que la factura original) ni facturas
        del POS (su total ya se cobró en la caja)."""
        self.ensure_one()
        if self.state != 'draft' or self.move_type not in self._SV_MONTO_MINIMO_TIPOS:
            return False
        return not ('pos_order_ids' in self._fields and self.pos_order_ids)

    def _sv_candidatos_monto_minimo(self, linea_actual=None, impuestos_actual=None):
        """{línea: impuestos con mínimo que debe llevar}: los que ya tiene y los
        que le asigna la posición fiscal."""
        self.ensure_one()
        candidatos = {}
        for line in self.invoice_line_ids.filtered(lambda l: l.display_type == 'product'):
            if linea_actual is not None and line == linea_actual:
                taxes = impuestos_actual
            else:
                taxes = line.tax_ids | line.with_context(**{CTX_SIN_MINIMO: True})._get_computed_taxes()
            taxes = taxes.filtered('sv_monto_minimo_activo')
            if taxes:
                candidatos[line] = taxes
        return candidatos

    def _sv_bases_monto_minimo(self, linea_actual=None, impuestos_actual=None):
        """{impuesto: subtotal sin IVA (moneda de la factura) de las líneas que lo llevan}."""
        self.ensure_one()
        bases = defaultdict(float)
        for line, minimos in self._sv_candidatos_monto_minimo(linea_actual, impuestos_actual).items():
            es_actual = linea_actual is not None and line == linea_actual
            taxes = impuestos_actual if es_actual else line.tax_ids
            base = line._sv_base_sin_iva(taxes - minimos)
            for tax in minimos:
                bases[tax] += base
        return bases

    def _sv_cumple_minimo(self, tax, base):
        self.ensure_one()
        company_currency = self.company_currency_id
        if self.currency_id and self.currency_id != company_currency:
            fecha = self.invoice_date or fields.Date.context_today(self)
            base = self.currency_id._convert(base, company_currency, self.company_id, fecha)
        return company_currency.compare_amounts(base, tax.sv_monto_minimo) >= 0

    def _sv_cambios_monto_minimo(self):
        """{línea: impuestos nuevos} de las líneas a las que hay que poner o
        quitar un impuesto con monto mínimo."""
        cambios = {}
        for move in self:
            if not move._sv_aplica_monto_minimo():
                continue
            candidatos = move._sv_candidatos_monto_minimo()
            if not candidatos:
                continue
            bases = move._sv_bases_monto_minimo()
            nuevos = {line: line.tax_ids for line in candidatos}
            for tax in set().union(*candidatos.values()):
                cumple = move._sv_cumple_minimo(tax, bases[tax])
                for line, minimos in candidatos.items():
                    if tax in minimos:
                        nuevos[line] = (nuevos[line] | tax) if cumple else (nuevos[line] - tax)
            for line, taxes in nuevos.items():
                if taxes != line.tax_ids:
                    cambios[line] = taxes
        return cambios

    @api.onchange('invoice_line_ids')
    def _onchange_sv_monto_minimo(self):
        # Cambios de cantidad, precio o descuento, o líneas borradas: no
        # recalculan tax_ids, así que se revisa aquí.
        for line, taxes in self._sv_cambios_monto_minimo().items():
            line.tax_ids = taxes

    def _post(self, soft=True):
        # Se revisa otra vez al confirmar: cubre facturas importadas o creadas
        # desde otras apps, que no pasan por el formulario.
        for move in self:
            cambios = move._sv_cambios_monto_minimo()
            if cambios:
                move.write({'invoice_line_ids': [
                    Command.update(line.id, {'tax_ids': [Command.set(taxes.ids)]})
                    for line, taxes in cambios.items()
                ]})
        return super()._post(soft=soft)
