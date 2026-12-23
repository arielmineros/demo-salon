/** @odoo-module */
// Tiempos de cada cobro con tarjeta para la bitácora BAC (sv.pos.bac.transaccion).
// Solo observa: lee cuánto tardaron las peticiones que el navegador ya hizo (Resource Timing)
// y escucha el aviso "factura-dte-ready" del ticket electrónico (sv_point_of_sale). No cambia,
// no retrasa ni espera nada del cobro; si algo falla, simplemente no se guardan los tiempos.

import { bacSegundos } from "./bac_tm_client";

// Si en este tiempo no llegó todo (p. ej. no se validó la orden), se guarda lo que haya.
const ESPERA_MAXIMA_MS = 120000;
// Si el registro de la venta aún no está en el servidor, se reintenta una vez.
const REINTENTO_MS = 5000;
const URL_GUARDAR = "/pos.order/sync_from_ui";
const URL_HACIENDA = "/factura/generar_dte";

let actual = null;
let observador = null;

/**
 * Empieza a medir lo que pasa después de que BAC aprobó la venta.
 * @param {Object} orm servicio orm del POS
 * @param {Object} datos { uuid, tInicio, tAprobado, seg_numero, seg_tm }
 */
export function bacMedirCobro(orm, datos) {
    try {
        if (actual) {
            terminar(actual);
        }
        observar();
        const medicion = { orm, ...datos };
        medicion.timer = setTimeout(() => terminar(medicion), ESPERA_MAXIMA_MS);
        actual = medicion;
    } catch (error) {
        console.warn("BAC: no se pudieron medir los tiempos del cobro", error);
    }
}

function observar() {
    if (observador || typeof PerformanceObserver === "undefined") {
        return;
    }
    observador = new PerformanceObserver((lista) => {
        for (const entrada of lista.getEntries()) {
            revisarPeticion(entrada);
        }
    });
    observador.observe({ type: "resource" });
}

function revisarPeticion(entrada) {
    const m = actual;
    if (!m || entrada.startTime < m.tAprobado) {
        return;
    }
    if (m.seg_guardar === undefined && entrada.name.includes(URL_GUARDAR)) {
        m.seg_guardar = Math.round(entrada.duration) / 1000;
    } else if (m.seg_hacienda === undefined && entrada.name.includes(URL_HACIENDA)) {
        m.seg_hacienda = Math.round(entrada.duration) / 1000;
        terminar(m);
    }
}

// La factura está lista: el ticket electrónico ya se puede imprimir.
window.addEventListener("factura-dte-ready", () => {
    const m = actual;
    if (m && m.seg_ticket === undefined) {
        const ahora = performance.now();
        m.seg_ticket = bacSegundos(m.tAprobado, ahora);
        m.seg_total = bacSegundos(m.tInicio, ahora);
    }
});

function terminar(m) {
    clearTimeout(m.timer);
    if (actual === m) {
        actual = null;
    }
    const vals = {};
    for (const campo of ["seg_guardar", "seg_ticket", "seg_total", "seg_hacienda"]) {
        if (typeof m[campo] === "number") {
            vals[campo] = m[campo];
        }
    }
    if (!m.uuid || !Object.keys(vals).length) {
        return;
    }
    enviar(m, vals, true);
}

function enviar(m, vals, reintentar) {
    m.orm.silent
        .call("sv.pos.bac.transaccion", "registrar_tiempos", [m.uuid, vals])
        .then((guardado) => {
            if (!guardado && reintentar) {
                setTimeout(() => enviar(m, vals, false), REINTENTO_MS);
            }
        })
        .catch((error) => console.warn("BAC: no se pudieron guardar los tiempos", error, vals));
}
