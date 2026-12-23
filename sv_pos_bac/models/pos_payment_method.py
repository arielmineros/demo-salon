# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import float_compare


class PosPaymentMethod(models.Model):
    _inherit = "pos.payment.method"

    bac_tm_url = fields.Char(
        string="URL Transaction Manager",
        default="http://localhost:2493",
        help="Dirección del BAC Transaction Manager visto desde el navegador de la caja. "
             "Usar http://localhost:2493 (el TM corre en la misma PC que el POS).")
    bac_tm_terminal_id = fields.Char(
        string="Terminal ID BAC", size=8,
        help="Terminal ID asignado por BAC (8 caracteres). Va en todas las operaciones.")
    bac_tm_cierre_al_cerrar_caja = fields.Boolean(
        string="Cierre de lote al cerrar la caja", default=True,
        help="Al cerrar la sesión del POS se envía el Cierre de lote (BATCH_SETTLEMENT) al datáfono.")

    def _get_payment_terminal_selection(self):
        return super()._get_payment_terminal_selection() + [("bac_tm", "BAC Credomatic")]

    @api.model
    def _load_pos_data_fields(self, config_id):
        result = super()._load_pos_data_fields(config_id)
        return result + ["bac_tm_url", "bac_tm_terminal_id", "bac_tm_cierre_al_cerrar_caja"]

    @api.constrains("use_payment_terminal", "bac_tm_terminal_id")
    def _check_bac_tm_terminal_id(self):
        for pm in self:
            if pm.use_payment_terminal == "bac_tm" and not (pm.bac_tm_terminal_id or "").strip():
                raise ValidationError("El método de pago BAC Credomatic necesita el Terminal ID BAC.")

    def bac_tm_datos_anulacion(self, lineas_devueltas_ids, monto):
        """Devolución con tarjeta: busca el cobro BAC de la venta original y revisa que se pueda
        anular (VOID). BAC solo anula el mismo día, antes del cierre de lote, y por el total del
        cobro. Devuelve {"ok": True, ...datos del cobro} o {"ok": False, "error": texto}."""
        self.ensure_one()
        lineas = self.env["pos.order.line"].browse(lineas_devueltas_ids or []).exists()
        ordenes = lineas.order_id
        if not ordenes:
            return {"ok": False, "error": _(
                "Para devolver a la tarjeta, haga la devolución desde Pedidos sobre la venta "
                "original que se pagó con tarjeta.")}
        if len(ordenes) > 1:
            return {"ok": False, "error": _(
                "La devolución incluye productos de varias ventas. Haga una devolución por cada venta.")}
        pagos = ordenes.payment_ids.filtered(
            lambda p: p.payment_method_id.use_payment_terminal == "bac_tm"
            and p.amount > 0 and p.transaction_id and p.bac_invoice)
        if not pagos:
            return {"ok": False, "error": _(
                "La venta %s no tiene un cobro aprobado con el datáfono BAC. Devuelva con otro método de pago.",
                ordenes.name)}
        pago = pagos.filtered(lambda p: float_compare(p.amount, monto, precision_digits=2) == 0)[:1]
        if not pago:
            return {"ok": False, "error": _(
                "BAC solo anula el cobro completo: la venta %(venta)s se cobró con tarjeta por $%(cobrado)s "
                "y la devolución es por $%(monto)s. Para devolver solo una parte use otro método de pago.",
                venta=ordenes.name,
                cobrado=", $".join("%.2f" % p.amount for p in pagos),
                monto="%.2f" % monto)}
        bitacora = self.env["sv.pos.bac.transaccion"].sudo()
        if bitacora.search_count([
                ("tipo", "=", "VOID"), ("aprobada", "=", True), ("invoice", "=", pago.bac_invoice)]):
            return {"ok": False, "error": _(
                "El cobro con tarjeta de la venta %s ya fue anulado.", ordenes.name)}
        fecha_pago = fields.Date.context_today(self, pago.payment_date)
        if fecha_pago != fields.Date.context_today(self):
            return {"ok": False, "error": _(
                "BAC solo permite anular el mismo día de la venta, antes del cierre de lote. "
                "La venta %(venta)s es del %(fecha)s: devuelva con otro método de pago.",
                venta=ordenes.name, fecha=fecha_pago.strftime("%d/%m/%Y"))}
        terminal = pago.payment_method_id.bac_tm_terminal_id
        if bitacora.search_count([
                ("tipo", "=", "BATCH_SETTLEMENT"), ("aprobada", "=", True),
                ("terminal_id", "=", terminal), ("fecha", ">", pago.payment_date)]):
            return {"ok": False, "error": _(
                "Ya se hizo el cierre de lote después de la venta %s, y BAC ya no permite anularla. "
                "Devuelva con otro método de pago.", ordenes.name)}
        return {
            "ok": True,
            "terminalId": terminal,
            "invoice": pago.bac_invoice,
            "transactionId": pago.transaction_id,
            "authorizationNumber": pago.payment_method_authcode or "",
            "referenceNumber": (pago.payment_ref_no or "").strip(),
            "card_no": pago.card_no or "",
            "card_brand": pago.card_brand or "",
            "venta": ordenes.name,
        }

    def bac_tm_siguiente_invoice(self):
        """Número de factura para el datáfono: 12 dígitos, único por transacción
        (BAC lo usa para encontrar la venta en una reversa)."""
        return self.env["ir.sequence"].sudo().next_by_code("sv_pos_bac.invoice")
