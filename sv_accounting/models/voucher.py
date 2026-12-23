# -*- coding: utf-8 -*-
"""Voucher de cheque: cheque arriba y póliza contable abajo. Se imprime desde el pago (reporte
sv_accounting.voucher) o desde el asiento (reporte sv_accounting.voucher_move)."""
from odoo import api, fields, models

_MESES = ['ENERO', 'FEBRERO', 'MARZO', 'ABRIL', 'MAYO', 'JUNIO', 'JULIO', 'AGOSTO', 'SEPTIEMBRE',
          'OCTUBRE', 'NOVIEMBRE', 'DICIEMBRE']

# Monto en letras (mismo criterio que sv_fe/models/numletras.py; sv_accounting no depende de sv_fe).
_CENTENAS = ["", ("CIEN", "CIENTO"), "DOSCIENTOS", "TRESCIENTOS", "CUATROCIENTOS", "QUINIENTOS",
             "SEISCIENTOS", "SETECIENTOS", "OCHOCIENTOS", "NOVECIENTOS"]
_DECENAS = ["",
            ("DIEZ", "ONCE", "DOCE", "TRECE", "CATORCE", "QUINCE", "DIECISEIS", "DIECISIETE", "DIECIOCHO",
             "DIECINUEVE"),
            ("VEINTE", "VEINTIUNO", "VEINTIDOS", "VEINTITRES", "VEINTICUATRO", "VEINTICINCO", "VEINTISEIS",
             "VEINTISIETE", "VEINTIOCHO", "VEINTINUEVE"),
            ("TREINTA", "TREINTA Y"), ("CUARENTA", "CUARENTA Y"), ("CINCUENTA", "CINCUENTA Y"),
            ("SESENTA", "SESENTA Y"), ("SETENTA", "SETENTA Y"), ("OCHENTA", "OCHENTA Y"),
            ("NOVENTA", "NOVENTA Y")]
_UNIDADES = ["", ("UN", "UNO"), "DOS", "TRES", "CUATRO", "CINCO", "SEIS", "SIETE", "OCHO", "NUEVE"]


def _es_metodo_cheque(metodo_linea):
    """El método de pago es cheque: su nombre dice 'cheque' o es el de impresión de cheques de Odoo."""
    if not metodo_linea:
        return False
    nombres = ' '.join(filter(None, [metodo_linea.name, metodo_linea.payment_method_id.name])).lower()
    return 'cheque' in nombres or metodo_linea.payment_method_id.code == 'check_printing'


def _cifra(numero, uno):
    """0..999 a letras; `uno` elige 'UNO' (True) o 'UN' (False) al final."""
    centena, resto = divmod(numero, 100)
    decena, unidad = divmod(resto, 10)
    partes = []
    if centena:
        partes.append(_CENTENAS[1][1 if resto else 0] if centena == 1 else _CENTENAS[centena])
    if decena == 2 and unidad == 1 and not uno:
        partes.append("VEINTIUN")  # VEINTIUN MIL
    elif decena in (1, 2):
        partes.append(_DECENAS[decena][unidad])
    else:
        if decena:
            partes.append(_DECENAS[decena][1 if unidad else 0])
        if unidad:
            partes.append(_UNIDADES[1][1 if uno else 0] if unidad == 1 else _UNIDADES[unidad])
    return " ".join(partes)


def _monto_letras(monto):
    """325.15 -> 'TRESCIENTOS VEINTICINCO 15/100'."""
    centavos_totales = int(round(abs(monto) * 100))
    entero, centavos = divmod(centavos_totales, 100)
    millones, resto = divmod(entero, 1000000)
    miles, unidades = divmod(resto, 1000)
    partes = []
    if millones:
        partes.append("UN MILLON" if millones == 1 else _cifra(millones, False) + " MILLONES")
    if miles:
        partes.append("MIL" if miles == 1 else _cifra(miles, False) + " MIL")
    if unidades:
        partes.append(_cifra(unidades, True))
    return "%s %02d/100" % (" ".join(partes) or "CERO", centavos)


class sv_accounting_voucher_mixin(models.AbstractModel):
    """Datos del voucher de cheque comunes al pago y al asiento. Cada modelo define
    _voucher_asiento, _voucher_importe, _voucher_a_favor_de, _voucher_numero_cheque y _voucher_concepto."""
    _name = 'sv_accounting.voucher.mixin'
    _description = 'Voucher de cheque'

    def _voucher_fecha(self, con_anio=False):
        """'11 DE NOVIEMBRE' o, con año, '11 DE NOVIEMBRE DE 2026'."""
        self.ensure_one()
        fecha = self.date
        if not fecha:
            return ''
        texto = "%d DE %s" % (fecha.day, _MESES[fecha.month - 1])
        return "%s DE %d" % (texto, fecha.year) if con_anio else texto

    def _voucher_ciudad(self):
        self.ensure_one()
        return (self.company_id.city or '').upper()

    def _voucher_monto(self):
        self.ensure_one()
        return '{:,.2f}'.format(self._voucher_importe())

    def _voucher_monto_asteriscos(self):
        """'*********325.15': el monto relleno con asteriscos a la izquierda (protección del cheque)."""
        self.ensure_one()
        return self._voucher_monto().rjust(15, '*')

    def _voucher_monto_letras(self):
        self.ensure_one()
        return _monto_letras(self._voucher_importe())

    def _voucher_banco(self):
        self.ensure_one()
        return self.journal_id.bank_id.name or ''

    def _voucher_cuenta_bancaria(self):
        self.ensure_one()
        return self.journal_id.bank_acc_number or ''

    def _voucher_partida(self):
        """Número del asiento (No. Pda.)."""
        self.ensure_one()
        return self._voucher_asiento().name or ''

    def _voucher_lineas(self):
        """Apuntes del asiento: primero los del Debe y luego los del Haber, como en la póliza."""
        self.ensure_one()
        lineas = self._voucher_asiento().line_ids.filtered(lambda l: l.debit or l.credit)
        return lineas.filtered(lambda l: l.debit) + lineas.filtered(lambda l: not l.debit)

    def _voucher_centros_costo(self, linea):
        """Centros de costo (cuentas analíticas) del apunte, uno por renglón. La distribución analítica
        es {'id' o 'id1,id2': porcentaje}; si se reparte en varios, se muestra el porcentaje."""
        self.ensure_one()
        distribucion = linea.analytic_distribution or {}
        cuentas = self.env['account.analytic.account'].sudo()
        textos = []
        for clave, porcentaje in distribucion.items():
            ids = [int(i) for i in str(clave).split(',') if i.strip().isdigit()]
            nombres = [c.display_name for c in cuentas.browse(ids).exists()]
            if not nombres:
                continue
            texto = ' / '.join(nombres)
            if len(distribucion) > 1 or round(porcentaje or 0, 2) != 100:
                texto = '%s (%s%%)' % (texto, '{:g}'.format(round(porcentaje or 0, 2)))
            textos.append(texto)
        return textos


class sv_accounting_voucher_payment(models.Model):
    _name = 'account.payment'
    _inherit = ['account.payment', 'sv_accounting.voucher.mixin']

    numero_cheque = fields.Char("No. Cheque", copy=False)
    es_cheque = fields.Boolean("Es cheque", compute='_compute_es_cheque',
                               help="El método de pago es Cheque (muestra el No. Cheque).")

    @api.depends('payment_method_line_id')
    def _compute_es_cheque(self):
        for pago in self:
            pago.es_cheque = _es_metodo_cheque(pago.payment_method_line_id)

    def _voucher_asiento(self):
        self.ensure_one()
        return self.move_id

    def _voucher_importe(self):
        self.ensure_one()
        return self.amount

    def _voucher_a_favor_de(self):
        """Beneficiario: el campo 'a_nombre_de' si algún módulo lo agrega; si no, el contacto del pago."""
        self.ensure_one()
        if 'a_nombre_de' in self._fields and self.a_nombre_de:
            return self.a_nombre_de
        return self.partner_id.name or ''

    def _voucher_numero_cheque(self):
        """No. Cheque del pago; si está instalado el módulo de impresión de cheques, también usa el suyo."""
        self.ensure_one()
        if self.numero_cheque:
            return self.numero_cheque
        if 'check_number' in self._fields:
            return self.check_number or ''
        return ''

    def _voucher_concepto(self):
        """Concepto: en Odoo 18 el pago usa 'memo' (antes 'ref')."""
        self.ensure_one()
        for campo in ('memo', 'ref'):
            if campo in self._fields and self[campo]:
                return self[campo]
        return ''


class sv_accounting_voucher_move(models.Model):
    """Voucher impreso desde el asiento (reporte sv_accounting.voucher_move). Si el asiento es de un
    pago, el beneficiario, monto, concepto y No. Cheque salen del pago (salvo el No. Cheque del asiento)."""
    _name = 'account.move'
    _inherit = ['account.move', 'sv_accounting.voucher.mixin']

    cheque = fields.Boolean("Cheque", copy=False, help="El asiento es un cheque (filtro 'Cheque' en la búsqueda).")
    numero_cheque = fields.Char("No. Cheque", copy=False)

    def _compute_suitable_journal_ids(self):
        """Los asientos contables (entry) también pueden ir en diarios de banco y de efectivo, para
        registrar cheques a mano; Odoo solo permite los diarios de tipo 'Varios'."""
        super()._compute_suitable_journal_ids()
        for move in self.filtered(lambda m: m.move_type == 'entry'):
            company = move.company_id or self.env.company
            move.suitable_journal_ids = self.env['account.journal'].search([
                *self.env['account.journal']._check_company_domain(company),
                ('type', 'in', ('general', 'bank', 'cash')),
            ])

    def _voucher_asiento(self):
        self.ensure_one()
        return self

    def _voucher_importe(self):
        """Monto del cheque: el del pago; si no hay pago, lo que sale de la cuenta del banco del diario
        y, si el asiento no la mueve, el total del asiento."""
        self.ensure_one()
        if self.origin_payment_id:
            return self.origin_payment_id.amount
        banco = self.journal_id.default_account_id
        salida = sum(self.line_ids.filtered(lambda l: banco and l.account_id == banco).mapped('credit'))
        return salida or sum(self.line_ids.mapped('debit'))

    def _voucher_a_favor_de(self):
        self.ensure_one()
        if self.origin_payment_id:
            return self.origin_payment_id._voucher_a_favor_de()
        partner = self.partner_id or self.line_ids.partner_id[:1]
        return partner.name or ''

    def _voucher_numero_cheque(self):
        self.ensure_one()
        if self.numero_cheque:
            return self.numero_cheque
        if self.origin_payment_id:
            return self.origin_payment_id._voucher_numero_cheque()
        return ''

    def _voucher_concepto(self):
        self.ensure_one()
        if self.origin_payment_id:
            return self.origin_payment_id._voucher_concepto() or self.ref or ''
        return self.ref or ''


class sv_accounting_voucher_payment_register(models.TransientModel):
    _inherit = 'account.payment.register'

    numero_cheque = fields.Char("No. Cheque")
    es_cheque = fields.Boolean("Es cheque", compute='_compute_es_cheque')

    @api.depends('payment_method_line_id')
    def _compute_es_cheque(self):
        for wizard in self:
            wizard.es_cheque = _es_metodo_cheque(wizard.payment_method_line_id)

    def _create_payment_vals_from_wizard(self, batch_result):
        vals = super()._create_payment_vals_from_wizard(batch_result)
        if self.numero_cheque and self.es_cheque:
            vals['numero_cheque'] = self.numero_cheque
        return vals
