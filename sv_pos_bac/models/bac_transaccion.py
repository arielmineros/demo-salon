# -*- coding: utf-8 -*-
from odoo import api, fields, models

TIPOS = [
    ("SALE", "Venta"),
    ("VOID", "Anulación"),
    ("REVERSE", "Reversa"),
    ("BATCH_INQUIRY", "Consulta de lote"),
    ("BATCH_SETTLEMENT", "Cierre de lote"),
]

RESULTADOS = [
    ("aprobada", "Aprobada"),
    ("lote_vacio", "Lote vacío"),
    ("revisar", "Revisar"),
    ("sin_conexion", "Sin conexión"),
    ("rechazada", "Rechazada"),
]

# Mismos códigos que en el POS (bac_tm_client.js): el resultado de la venta no es seguro.
CODIGOS_INCIERTOS = {"TO", "CE", "ND", "TR", "NA", "19", "96", "WE", "ERROR_RED"}

# Tiempos que el POS manda después de la aprobación (registrar_tiempos).
CAMPOS_TIEMPO_POSTERIORES = ("seg_guardar", "seg_ticket", "seg_hacienda", "seg_total")


class SvPosBacTransaccion(models.Model):
    """Bitácora de cada operación enviada al BAC Transaction Manager desde el POS.
    Sirve para conciliar con el banco y como evidencia de la certificación."""
    _name = "sv.pos.bac.transaccion"
    _description = "Transacción BAC (datáfono)"
    _order = "id desc"
    _rec_name = "invoice"

    fecha = fields.Datetime(default=fields.Datetime.now, readonly=True)
    tipo = fields.Selection(TIPOS, required=True, readonly=True)
    invoice = fields.Char(string="Factura BAC", readonly=True, index=True)
    monto = fields.Float(readonly=True, digits=(16, 2))
    terminal_id = fields.Char(string="Terminal ID", readonly=True)
    codigo_respuesta = fields.Char(string="Código", readonly=True)
    descripcion_respuesta = fields.Char(string="Respuesta", readonly=True)
    aprobada = fields.Boolean(readonly=True)
    autorizacion = fields.Char(string="Autorización", readonly=True)
    referencia = fields.Char(readonly=True)
    transaction_id = fields.Char(string="Transaction ID", readonly=True)
    tarjeta = fields.Char(readonly=True)
    marca = fields.Char(readonly=True)
    modo_entrada = fields.Char(string="Modo de entrada", readonly=True)
    voucher = fields.Text(readonly=True)
    request_json = fields.Text(string="Request", readonly=True)
    response_json = fields.Text(string="Response", readonly=True)
    payment_method_id = fields.Many2one("pos.payment.method", string="Método de pago", readonly=True)
    session_id = fields.Many2one("pos.session", string="Sesión", readonly=True, index=True)
    config_id = fields.Many2one(related="session_id.config_id", store=True, string="Punto de venta")
    orden_ref = fields.Char(string="Orden", readonly=True)
    payment_uuid = fields.Char(readonly=True, index=True)
    user_id = fields.Many2one("res.users", string="Usuario", default=lambda self: self.env.user, readonly=True)

    # --- Tiempos (segundos), medidos en el navegador de la caja ---
    seg_numero = fields.Float(
        string="Odoo: número BAC (s)", digits=(16, 2), readonly=True, aggregator="avg",
        help="Lo que tardó la caja en pedir a Odoo el número de factura BAC (viaje caja → AWS).")
    seg_tm = fields.Float(
        string="Datáfono y BAC (s)", digits=(16, 2), readonly=True, aggregator="avg",
        help="Desde que se envió la operación al Transaction Manager hasta su respuesta: incluye que "
             "el monto llegue al PinPad, que el cliente pase la tarjeta y la autorización de BAC.")
    seg_guardar = fields.Float(
        string="Odoo: guardar pedido (s)", digits=(16, 2), readonly=True, aggregator="avg",
        help="Lo que tardó Odoo en guardar el pedido y crear la factura después de la aprobación.")
    seg_ticket = fields.Float(
        string="Aprobación → ticket (s)", digits=(16, 2), readonly=True, aggregator="avg",
        help="Desde la aprobación de BAC hasta que la factura está lista para imprimir el ticket.")
    seg_hacienda = fields.Float(
        string="Hacienda, PDF y correo (s)", digits=(16, 2), readonly=True, aggregator="avg",
        help="Transmisión del DTE a Hacienda, más el PDF y el correo al cliente. "
             "Pasa en segundo plano: el ticket no la espera.")
    seg_total = fields.Float(
        string="Total hasta el ticket (s)", digits=(16, 2), readonly=True, aggregator="avg",
        help="Desde que se eligió la tarjeta en el POS hasta que el ticket está listo para imprimir.")

    # --- Presentación (lista, ficha y resumen) ---
    resultado = fields.Selection(
        RESULTADOS, compute="_compute_resultado", store=True,
        help="Aprobada: código 00. Lote vacío: consulta o cierre sin transacciones (21). "
             "Revisar: respuesta no segura, revisar con la Consulta de lote. "
             "Sin conexión: el Transaction Manager no estaba abierto, no llegó al datáfono.")
    monto_neto = fields.Float(
        string="Neto con tarjeta", digits=(16, 2), compute="_compute_monto_neto", store=True,
        help="Ventas aprobadas menos anulaciones aprobadas. Las consultas y cierres de lote no suman.")
    currency_id = fields.Many2one("res.currency", compute="_compute_currency_id")
    tarjeta_corta = fields.Char(string="Tarjeta", compute="_compute_tarjeta_corta")
    order_id = fields.Many2one("pos.order", string="Orden de Odoo", compute="_compute_enlaces")
    payment_id = fields.Many2one("pos.payment", string="Pago de Odoo", compute="_compute_enlaces")
    venta_origen_id = fields.Many2one(
        "sv.pos.bac.transaccion", string="Venta original", compute="_compute_anulacion")
    anulacion_id = fields.Many2one(
        "sv.pos.bac.transaccion", string="Anulada con", compute="_compute_anulacion")
    anulada = fields.Boolean(compute="_compute_anulacion", search="_search_anulada")

    @api.depends("codigo_respuesta", "tipo")
    def _compute_resultado(self):
        for rec in self:
            codigo = (rec.codigo_respuesta or "").strip()
            if codigo == "00":
                rec.resultado = "aprobada"
            elif codigo == "21" and rec.tipo in ("BATCH_INQUIRY", "BATCH_SETTLEMENT"):
                rec.resultado = "lote_vacio"
            elif codigo == "SIN_CONEXION":
                rec.resultado = "sin_conexion"
            elif codigo in CODIGOS_INCIERTOS:
                rec.resultado = "revisar"
            else:
                rec.resultado = "rechazada"

    @api.depends("tipo", "monto", "codigo_respuesta")
    def _compute_monto_neto(self):
        for rec in self:
            aprobada = (rec.codigo_respuesta or "").strip() == "00"
            if aprobada and rec.tipo == "SALE":
                rec.monto_neto = abs(rec.monto)
            elif aprobada and rec.tipo == "VOID":
                rec.monto_neto = -abs(rec.monto)
            else:
                rec.monto_neto = 0.0

    @api.depends("config_id")
    def _compute_currency_id(self):
        for rec in self:
            rec.currency_id = rec.config_id.currency_id or rec.env.company.currency_id

    @api.depends("tarjeta", "marca")
    def _compute_tarjeta_corta(self):
        for rec in self:
            ultimos = (rec.tarjeta or "").strip()[-4:]
            rec.tarjeta_corta = " ".join(p for p in [rec.marca or "", ultimos and "•••• %s" % ultimos] if p)

    def _compute_enlaces(self):
        """Orden y pago de Odoo. La orden se guarda en el servidor después del cobro, por eso se
        buscan al consultar (por el uuid del pago o la referencia de la orden) y no se almacenan."""
        Pago = self.env["pos.payment"]
        pagos = {}
        uuids = [u for u in self.mapped("payment_uuid") if u]
        if uuids and "uuid" in Pago._fields:
            pagos = {p.uuid: p for p in Pago.search([("uuid", "in", uuids)])}
        ordenes = {}
        refs = [r for r in self.mapped("orden_ref") if r]
        if refs:
            ordenes = {o.pos_reference: o for o in self.env["pos.order"].search([("pos_reference", "in", refs)])}
        for rec in self:
            pago = pagos.get(rec.payment_uuid) or Pago
            rec.payment_id = pago
            rec.order_id = pago.pos_order_id or ordenes.get(rec.orden_ref) or False

    def _compute_anulacion(self):
        """Une cada venta con su anulación por el invoice (el VOID usa el invoice de la venta)."""
        invoices = [i for i in self.mapped("invoice") if i]
        aprobadas = self.search([
            ("invoice", "in", invoices), ("tipo", "in", ("SALE", "VOID")), ("aprobada", "=", True),
        ]) if invoices else self.browse()
        for rec in self:
            mismas = aprobadas.filtered(lambda t: t.invoice == rec.invoice and t.id != rec.id)
            venta = mismas.filtered(lambda t: t.tipo == "SALE")[:1] if rec.tipo == "VOID" else self.browse()
            anulacion = (mismas.filtered(lambda t: t.tipo == "VOID")[:1]
                         if rec.tipo == "SALE" and rec.aprobada else self.browse())
            rec.venta_origen_id = venta
            rec.anulacion_id = anulacion
            rec.anulada = bool(anulacion)

    def _search_anulada(self, operator, value):
        invoices = self.search([
            ("tipo", "=", "VOID"), ("aprobada", "=", True), ("invoice", "!=", False),
        ]).mapped("invoice")
        if (operator == "=") == bool(value):
            return [("tipo", "=", "SALE"), ("aprobada", "=", True), ("invoice", "in", invoices)]
        return ["|", "|", ("tipo", "!=", "SALE"), ("aprobada", "=", False), ("invoice", "not in", invoices)]

    @api.depends("tipo", "invoice")
    def _compute_display_name(self):
        etiquetas = dict(TIPOS)
        for rec in self:
            rec.display_name = " ".join(p for p in [etiquetas.get(rec.tipo, ""), rec.invoice or ""] if p)

    @api.model
    def registrar(self, vals):
        """Lo llama el POS después de cada operación con el datáfono."""
        permitidos = {
            name for name, field in self._fields.items()
            if field.store and not field.compute and not field.related
        } - {"id", "user_id", "fecha"}
        limpio = {k: v for k, v in (vals or {}).items() if k in permitidos}
        return self.sudo().create(limpio).id

    @api.model
    def registrar_tiempos(self, payment_uuid, vals):
        """Lo llama el POS cuando termina de medir lo que pasó después de aprobar la venta.
        Devuelve False si todavía no está el registro de la venta (el POS reintenta)."""
        limpio = {}
        for campo in CAMPOS_TIEMPO_POSTERIORES:
            valor = (vals or {}).get(campo)
            if isinstance(valor, (int, float)) and 0 <= valor < 3600:
                limpio[campo] = valor
        if not payment_uuid or not limpio:
            return False
        venta = self.sudo().search([
            ("payment_uuid", "=", payment_uuid), ("tipo", "=", "SALE"), ("aprobada", "=", True),
        ], limit=1)
        if not venta:
            return False
        venta.write(limpio)
        return True
