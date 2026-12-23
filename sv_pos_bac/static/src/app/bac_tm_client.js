/** @odoo-module */
// Comunicación con el BAC Transaction Manager (TM) que corre en la PC de la caja.
// Todas las operaciones van por POST <url>/ con un JSON; la respuesta llega cuando
// termina la operación (una venta puede tardar hasta ~90 s esperando la tarjeta).

import { _t } from "@web/core/l10n/translation";

export const BAC_TM_TIMEOUT_MS = 100000;

// Códigos con resultado incierto: la venta pudo quedar aprobada en el banco,
// por eso se manda la reversa (REVERSE) con el mismo invoice.
export const BAC_CODIGOS_INCIERTOS = ["TO", "CE", "ND", "TR", "NA", "19", "96", "WE", "ERROR_RED"];

// "000000005543" -> 55.43
export function bacMontoDesdeCentavos(texto) {
    const n = parseInt(texto || "0", 10);
    return isNaN(n) ? 0 : n / 100;
}

// El voucher trae la copia del comercio y la del cliente; para el ticket solo la del cliente.
export function bacCopiaCliente(voucher) {
    if (!voucher) {
        return "";
    }
    const i = voucher.indexOf("COPIA CLIENTE");
    if (i === -1) {
        return voucher;
    }
    const inicio = voucher.lastIndexOf("\n", i);
    return voucher.slice(inicio + 1);
}

// Copia del comercio (la que se queda el restaurante): es la primera parte del voucher,
// antes de "COPIA CLIENTE". Si el voucher no trae las dos copias, devuelve "".
export function bacCopiaComercio(voucher) {
    if (!voucher) {
        return "";
    }
    const i = voucher.indexOf("COPIA CLIENTE");
    if (i === -1) {
        return "";
    }
    // Sin la línea separadora "- - - -" que va antes de la copia del cliente.
    const texto = voucher.slice(0, voucher.lastIndexOf("\n", i)).replace(/\n[\s-]*$/, "");
    return texto.trim() ? `        ***  COPIA COMERCIO  ***\n\n${texto}\n` : "";
}

// Envía la operación y anota en la respuesta cuántos segundos tardó el TM en contestar
// (propiedad no enumerable: no se mezcla con lo que mandó BAC en la bitácora).
export async function bacTmEnviar(url, request) {
    const inicio = performance.now();
    const res = await _bacTmEnviar(url, request);
    try {
        Object.defineProperty(res, "_segundos", {
            value: bacSegundos(inicio),
            enumerable: false,
            configurable: true,
        });
    } catch {
        // Solo es la medición: si no se puede anotar, el cobro sigue igual.
    }
    return res;
}

// Segundos transcurridos desde `inicio` (performance.now()).
export function bacSegundos(inicio, fin = performance.now()) {
    return Math.round(fin - inicio) / 1000;
}

async function _bacTmEnviar(url, request) {
    const base = (url || "http://localhost:2493").replace(/\/+$/, "");
    const inicio = Date.now();
    try {
        const resp = await fetch(`${base}/`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(request),
            signal: AbortSignal.timeout(BAC_TM_TIMEOUT_MS),
            targetAddressSpace: typeof odoo !== "undefined" && odoo.use_lna ? "local" : undefined,
        });
        const texto = await resp.text();
        let data = null;
        try {
            data = JSON.parse(texto);
        } catch {
            data = null;
        }
        if (!data || typeof data !== "object") {
            return {
                responseCode: "ERROR_RED",
                responseCodeDescription: _t(
                    "Respuesta inválida del Transaction Manager (HTTP %s)",
                    resp.status
                ),
                _raw: texto,
            };
        }
        return data;
    } catch (error) {
        const porTiempo = error?.name === "TimeoutError" || error?.name === "AbortError";
        // Si falla de inmediato, el TM no está abierto: la operación nunca llegó al datáfono.
        if (!porTiempo && Date.now() - inicio < 3000) {
            return {
                responseCode: "SIN_CONEXION",
                responseCodeDescription: _t(
                    "No se pudo conectar con el Transaction Manager en %s. Revise que esté abierto en esta PC.",
                    base
                ),
                _error: String(error),
            };
        }
        return {
            responseCode: "ERROR_RED",
            responseCodeDescription: porTiempo
                ? _t("El Transaction Manager no respondió a tiempo.")
                : _t("Se perdió la comunicación con el Transaction Manager."),
            _error: String(error),
        };
    }
}

// Guarda la operación en la bitácora (sv.pos.bac.transaccion). No bloquea el cobro si falla.
export function bacRegistrar(env, tipo, request, response, extra = {}) {
    const vals = {
        tipo,
        invoice: request.invoice || response.invoice || false,
        monto: parseFloat(request.totalAmount) || bacMontoDesdeCentavos(response.salesAmount),
        terminal_id: request.terminalId || response.terminalId || false,
        codigo_respuesta: response.responseCode || false,
        descripcion_respuesta: response.responseCodeDescription || false,
        aprobada: response.responseCode === "00",
        autorizacion: response.authorizationNumber || false,
        referencia: (response.referenceNumber || "").trim() || false,
        transaction_id: response.transactionId || false,
        tarjeta: response.maskedCardNumber || false,
        marca: response.applicationLabel || response.cardBrand || false,
        modo_entrada: response.entryMode || false,
        voucher: response.voucher || false,
        request_json: JSON.stringify(request, null, 2),
        response_json: JSON.stringify(response, null, 2),
        seg_tm: response._segundos,
        ...extra,
    };
    return env.services.orm.silent
        .call("sv.pos.bac.transaccion", "registrar", [vals])
        .catch((error) => console.warn("BAC: no se pudo guardar la bitácora", error, vals));
}

export function bacDetalleError(response) {
    const errores = Array.isArray(response.errors) ? response.errors.join(", ") : "";
    return `${response.responseCode || "?"} - ${response.responseCodeDescription || ""}${
        errores ? ` (${errores})` : ""
    }`;
}

// Métodos de pago BAC de esta caja, uno por Terminal ID.
export function bacMetodosDeCaja(pos) {
    const vistos = new Set();
    return (pos.config.payment_method_ids || []).filter((pm) => {
        if (pm.use_payment_terminal !== "bac_tm" || vistos.has(pm.bac_tm_terminal_id)) {
            return false;
        }
        vistos.add(pm.bac_tm_terminal_id);
        return true;
    });
}

// Consulta (BATCH_INQUIRY) o cierre (BATCH_SETTLEMENT) de lote de un método de pago.
// "21 SIN TRANSACCIONES" no es error: el lote está vacío.
export async function bacOperacionLote(env, pos, pm, tipo) {
    const request = { transactionType: tipo, terminalId: pm.bac_tm_terminal_id };
    const response = await bacTmEnviar(pm.bac_tm_url, request);
    bacRegistrar(env, tipo, request, response, {
        payment_method_id: pm.id,
        session_id: pos.session.id,
    });
    const ok = ["00", "21"].includes(response.responseCode);
    const vacio = response.responseCode === "21";
    return {
        ok,
        response,
        resumen: ok
            ? _t(
                  "Terminal %(terminal)s: %(ventas)s ventas por $%(monto)s; %(devs)s devoluciones por $%(montoDevs)s",
                  {
                      terminal: pm.bac_tm_terminal_id,
                      ventas: vacio ? 0 : parseInt(response.salesTransactions || "0", 10),
                      monto: bacMontoDesdeCentavos(vacio ? "0" : response.salesAmount).toFixed(2),
                      devs: vacio ? 0 : parseInt(response.refundsTransactions || "0", 10),
                      montoDevs: bacMontoDesdeCentavos(
                          vacio ? "0" : response.refundsAmount
                      ).toFixed(2),
                  }
              )
            : _t("Terminal %(terminal)s: %(error)s", {
                  terminal: pm.bac_tm_terminal_id,
                  error: bacDetalleError(response),
              }),
    };
}
