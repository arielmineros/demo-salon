/** @odoo-module */
// Terminal de pago "BAC Credomatic": al elegir el método de pago, el monto se envía solo al
// datáfono (SALE). Si la respuesta es incierta se reversa (REVERSE); al revertir en el POS
// un pago aprobado se anula (VOID). En una devolución con Tarjeta se anula (VOID) el cobro
// de la venta original.

import { _t } from "@web/core/l10n/translation";
import { PaymentInterface } from "@point_of_sale/app/payment/payment_interface";
import { register_payment_method } from "@point_of_sale/app/store/pos_store";
import { AlertDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import {
    BAC_CODIGOS_INCIERTOS,
    bacCopiaCliente,
    bacCopiaComercio,
    bacDetalleError,
    bacRegistrar,
    bacSegundos,
    bacTmEnviar,
} from "./bac_tm_client";
import { bacMedirCobro } from "./tiempos_bac";

export class PaymentBacTM extends PaymentInterface {
    setup() {
        super.setup(...arguments);
        this.enable_reversals();
    }

    async send_payment_request(uuid) {
        await super.send_payment_request(...arguments);
        const line = this._linea(uuid);
        const pm = this.payment_method_id;
        if (!line) {
            return false;
        }
        if (line.amount < 0) {
            return await this._devolverConAnulacion(line);
        }
        if (!(line.amount > 0)) {
            this._alerta(
                _t("Monto inválido"),
                _t(
                    "El datáfono BAC solo cobra montos mayores a cero. Para devolver un pago con tarjeta use la anulación."
                )
            );
            return false;
        }
        line.set_payment_status("waitingCard");
        // Tiempos para la bitácora (solo se miden, no cambian el cobro).
        const tInicio = performance.now();

        let invoice;
        try {
            invoice = await this.env.services.orm.call(
                "pos.payment.method",
                "bac_tm_siguiente_invoice",
                [[pm.id]]
            );
        } catch {
            this._alerta(
                _t("Sin conexión con Odoo"),
                _t(
                    "No se pudo obtener el número de factura para el datáfono. Revise la conexión e intente de nuevo."
                )
            );
            return false;
        }
        line.update({ bac_invoice: invoice });
        const segNumero = bacSegundos(tInicio);

        const request = {
            transactionType: "SALE",
            terminalId: pm.bac_tm_terminal_id,
            totalAmount: line.amount.toFixed(2),
            invoice,
        };
        const res = await bacTmEnviar(pm.bac_tm_url, request);
        bacRegistrar(this.env, "SALE", request, res, {
            ...this._contexto(line),
            seg_numero: segNumero,
        });

        if (res.responseCode === "00") {
            bacMedirCobro(this.env.services.orm, {
                uuid: line.uuid,
                tInicio,
                tAprobado: performance.now(),
            });
            const tarjeta = res.maskedCardNumber || res.maskedCard || "";
            line.update({
                transaction_id: res.transactionId || "",
                payment_method_authcode: res.authorizationNumber || "",
                payment_ref_no: (res.referenceNumber || "").trim(),
                card_no: tarjeta.slice(-4),
                card_brand: res.applicationLabel || res.cardBrand || "",
                card_type: res.applicationLabel || "",
                cardholder_name: (res.cardHolderName || "").trim(),
                payment_method_issuer_bank: res.cardBrand || "",
                payment_method_payment_mode: res.entryMode || "",
            });
            const copia = bacCopiaCliente(res.voucher);
            if (copia) {
                line.set_receipt_info(copia);
            }
            // El ticket que se imprime es el del DTE (sv_point_of_sale), que no lleva el voucher:
            // se imprimen aparte las dos copias, primero la del restaurante y luego la del cliente.
            this._imprimirCopias(res.voucher);
            return true;
        }

        if (res.responseCode === "SIN_CONEXION") {
            this._alerta(_t("Datáfono no disponible"), res.responseCodeDescription);
            return false;
        }

        if (BAC_CODIGOS_INCIERTOS.includes(res.responseCode)) {
            const reversada = await this._reversar(line, invoice);
            if (reversada) {
                this._alerta(
                    _t("Pago con tarjeta no completado"),
                    _t(
                        "El datáfono no dio una respuesta segura (%s). La transacción se reversó automáticamente; puede intentar cobrar de nuevo.",
                        bacDetalleError(res)
                    )
                );
            } else {
                this._alerta(
                    _t("ATENCIÓN: revisar el cobro"),
                    _t(
                        "El datáfono no dio una respuesta segura (%(error)s) y no se pudo reversar automáticamente (factura BAC %(invoice)s). No vuelva a cobrar hasta revisar con la Consulta de lote si el cargo quedó aplicado.",
                        { error: bacDetalleError(res), invoice }
                    )
                );
            }
            return false;
        }

        this._alerta(_t("Pago rechazado"), bacDetalleError(res));
        return false;
    }

    async send_payment_cancel(order, uuid) {
        await super.send_payment_cancel(...arguments);
        // El TM no permite cancelar por API un cobro que ya está en el datáfono.
        this._alerta(
            _t("Cancelar en el datáfono"),
            _t(
                "El cobro ya está en el datáfono. Cancélelo en el PinPad o espere a que se agote el tiempo; el POS se actualiza solo."
            )
        );
        return false;
    }

    // Devolución (Pedidos → Devolución → Tarjeta): BAC regresa el dinero a la tarjeta anulando
    // (VOID) el cobro de la venta original. Solo el mismo día, antes del cierre de lote y por el
    // total del cobro; el servidor revisa esas condiciones antes de enviar nada al datáfono.
    async _devolverConAnulacion(line) {
        const pm = this.payment_method_id;
        const lineasOrigen = (line.pos_order_id?.lines || [])
            .map((l) => l.refunded_orderline_id?.id)
            .filter(Boolean);
        let datos;
        try {
            datos = await this.env.services.orm.call(
                "pos.payment.method",
                "bac_tm_datos_anulacion",
                [[pm.id], lineasOrigen, -line.amount]
            );
        } catch (error) {
            // Si el servidor respondió con un error, se muestra tal cual para poder corregirlo.
            const detalle = error?.data?.message || error?.message || String(error);
            console.error("BAC: error al consultar la venta original", error);
            this._alerta(
                _t("No se pudieron consultar los datos de la venta original"),
                detalle
            );
            return false;
        }
        if (!datos?.ok) {
            this._alerta(_t("No se puede devolver a la tarjeta"), datos?.error || "");
            return false;
        }
        const request = {
            transactionType: "VOID",
            terminalId: datos.terminalId,
            invoice: datos.invoice,
            transactionId: datos.transactionId,
            authorizationNumber: datos.authorizationNumber,
            referenceNumber: datos.referenceNumber,
        };
        const res = await bacTmEnviar(pm.bac_tm_url, request);
        bacRegistrar(this.env, "VOID", request, res, {
            ...this._contexto(line),
            monto: line.amount,
        });
        if (res.responseCode === "00") {
            line.update({
                bac_invoice: datos.invoice,
                transaction_id: datos.transactionId,
                payment_method_authcode: datos.authorizationNumber,
                payment_ref_no: datos.referenceNumber,
                card_no: datos.card_no,
                card_brand: datos.card_brand,
            });
            const copia = bacCopiaCliente(res.voucher);
            if (copia) {
                line.set_receipt_info(copia);
            }
            // El ticket que se imprime es el del DTE (sv_point_of_sale), que no lleva el voucher:
            // se imprimen aparte las dos copias, primero la del restaurante y luego la del cliente.
            this._imprimirCopias(res.voucher);
            return true;
        }
        if (res.responseCode === "SIN_CONEXION") {
            this._alerta(_t("Datáfono no disponible"), res.responseCodeDescription);
        } else if (BAC_CODIGOS_INCIERTOS.includes(res.responseCode)) {
            this._alerta(
                _t("ATENCIÓN: revisar la anulación"),
                _t(
                    "El datáfono no dio una respuesta segura (%(error)s). Antes de intentar de nuevo, revise con la Consulta de lote si la venta %(venta)s quedó anulada.",
                    { error: bacDetalleError(res), venta: datos.venta }
                )
            );
        } else {
            this._alerta(_t("No se pudo anular el pago"), bacDetalleError(res));
        }
        return false;
    }

    async send_payment_reversal(uuid) {
        await super.send_payment_reversal(...arguments);
        const line = this._linea(uuid);
        const pm = this.payment_method_id;
        if (!line) {
            return false;
        }
        if (line.amount < 0) {
            // Ya es una anulación hecha en el datáfono: BAC no permite deshacerla.
            this._alerta(
                _t("No se puede revertir"),
                _t("Esta devolución ya se anuló en el datáfono y no se puede deshacer.")
            );
            return false;
        }
        const request = {
            transactionType: "VOID",
            terminalId: pm.bac_tm_terminal_id,
            invoice: line.bac_invoice,
            transactionId: line.transaction_id,
            authorizationNumber: line.payment_method_authcode,
            referenceNumber: line.payment_ref_no,
        };
        if (!request.invoice || !request.transactionId || !request.authorizationNumber) {
            this._alerta(
                _t("No se puede anular"),
                _t("Faltan los datos de la venta original para anularla en el datáfono.")
            );
            return false;
        }
        const res = await bacTmEnviar(pm.bac_tm_url, request);
        bacRegistrar(this.env, "VOID", request, res, {
            ...this._contexto(line),
            monto: line.amount,
        });
        if (res.responseCode === "00") {
            // La línea de pago se quita y no queda en ningún ticket: se imprimen las dos copias
            // (restaurante y cliente) en un ticket aparte.
            this._imprimirVoucher(res.voucher);
            return true;
        }
        this._alerta(_t("No se pudo anular el pago"), bacDetalleError(res));
        return false;
    }

    // Copia del restaurante y copia del cliente, cada una en su propio ticket y en ese orden.
    // Si el voucher no trae las dos copias por separado, se imprime una sola vez completo.
    async _imprimirCopias(voucher) {
        const comercio = bacCopiaComercio(voucher);
        if (comercio) {
            await this._imprimirVoucher(comercio);
        }
        await this._imprimirVoucher(bacCopiaCliente(voucher));
    }

    // Imprime un voucher de BAC en la impresora de tickets del POS como un ticket aparte.
    async _imprimirVoucher(texto) {
        const printer = this.pos.hardwareProxy?.printer;
        if (!texto || !printer?.printReceipt) {
            return;
        }
        // Igual que el ticket electrónico (sv_point_of_sale): el puente local habla http.
        if (/^https:\/\/(localhost|127\.0\.0\.1)(:|\/)/.test(printer.address || "")) {
            printer.address = printer.address.replace("https:", "http:");
        }
        const wrapper = document.createElement("div");
        wrapper.style.cssText =
            "width: 576px; box-sizing: border-box; padding: 12px; background: #fff; color: #000;";
        const pre = document.createElement("pre");
        pre.style.cssText =
            // Negrita y una sombra de medio punto para engrosar el trazo: en papel térmico la
            // letra delgada sale tenue.
            "margin: 0; font-family: 'Courier New', monospace; font-size: 22px; font-weight: 700; line-height: 1.3; white-space: pre; color: #000; background: #fff; text-shadow: 0.6px 0 0 #000, -0.6px 0 0 #000;";
        pre.textContent = texto;
        wrapper.appendChild(pre);
        try {
            const result = await printer.printReceipt(wrapper);
            if (result?.successful) {
                return;
            }
        } catch (error) {
            console.warn("BAC: no se pudo imprimir el voucher", error);
        }
        this.env.services.notification.add(
            _t("No se pudo imprimir la copia del voucher BAC. Se puede ver en Transacciones BAC."),
            { type: "warning" }
        );
    }

    async _reversar(line, invoice) {
        const pm = this.payment_method_id;
        const request = { transactionType: "REVERSE", terminalId: pm.bac_tm_terminal_id, invoice };
        const res = await bacTmEnviar(pm.bac_tm_url, request);
        bacRegistrar(this.env, "REVERSE", request, res, {
            ...this._contexto(line),
            monto: line.amount,
        });
        return res.responseCode === "00";
    }

    _linea(uuid) {
        const order = this.pos.get_order();
        return (
            order?.payment_ids.find((line) => line.uuid === uuid) ||
            order?.get_selected_paymentline()
        );
    }

    _contexto(line) {
        return {
            payment_method_id: this.payment_method_id.id,
            session_id: this.pos.session.id,
            orden_ref: line.pos_order_id?.name || false,
            payment_uuid: line.uuid,
        };
    }

    _alerta(title, body) {
        this.env.services.dialog.add(AlertDialog, { title, body });
    }
}

register_payment_method("bac_tm", PaymentBacTM);
