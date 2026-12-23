/** @odoo-module */

import { patch } from "@web/core/utils/patch";
import { PaymentScreen } from "@point_of_sale/app/screens/payment_screen/payment_screen";
import { AlertDialog } from "@web/core/confirmation_dialog/confirmation_dialog";

const UMBRAL_CONSISTENCIA = 0.50; // diferencia máx tolerada entre mecánico y OWL
const UMBRAL_PAGO         = 0.01; // tolerancia de redondeo en pago
const UMBRAL_PROPINA      = 0.05; // diferencia mínima para corregir propina
const ESPERA_OWL_MS       = 50;   // ms para que OWL estabilice tras re-trigger
const ESPERA_PROPINA_MS   = 100;  // ms para que OWL estabilice tras set_tip

const sleep = ms => new Promise(r => setTimeout(r, ms));

const fmt = n => `$${Number(n).toFixed(2)}`;

patch(PaymentScreen.prototype, {

    /** Suma price_unit × qty × (1-discount%) desde atributos planos — sin getters OWL. */
    _calcularSubtotalMecanico(order) {
        const decimals = this.pos.currency?.decimal_places ?? 2;
        const factor   = Math.pow(10, decimals);
        const raw = order.lines.reduce((sum, l) => {
            const p = l.price_unit ?? 0;
            const q = l.qty        ?? 0;
            const d = l.discount   ?? 0;
            return sum + p * q * (1 - d / 100);
        }, 0);
        return Math.round(raw * factor) / factor;
    },

    /**
     * Fuerza recomputación reactiva de OWL en todas las líneas.
     * set_unit_price con el mismo valor invalida el caché reactivo → OWL recalcula totales.
     */
    async _refrescarLineasOWL(order) {
        for (const line of order.lines) {
            if (typeof line.set_unit_price === 'function') {
                line.set_unit_price(line.price_unit);
            }
        }
        await sleep(ESPERA_OWL_MS);
    },

    /**
     * Verifica consistencia (mecánico vs OWL) y suficiencia del pago.
     * Consistencia ok si mecánico cuadra con get_total_with_tax O get_total_without_tax
     * (cubre precios con IVA incluido y excluido).
     */
    _verificarOrden(order) {
        const mecanico    = this._calcularSubtotalMecanico(order);
        const conIVA      = order.get_total_with_tax();
        const sinIVA      = order.get_total_without_tax();
        const difConIVA   = Math.abs(mecanico - conIVA);
        const difSinIVA   = Math.abs(mecanico - sinIVA);
        const totalPagado = order.get_total_paid();
        const difPago     = totalPagado - conIVA;

        const resultado = {
            consistencia: {
                ok: difConIVA <= UMBRAL_CONSISTENCIA || difSinIVA <= UMBRAL_CONSISTENCIA,
                mecanico, conIVA, sinIVA, difConIVA, difSinIVA,
            },
            pago: {
                ok: totalPagado >= conIVA - UMBRAL_PAGO,
                totalPagado, totalOWL: conIVA, difPago,
            },
        };

        console.log(
            `[verificar] Mecánico: ${fmt(mecanico)} | ` +
            `c/IVA: ${fmt(conIVA)} (Δ${fmt(difConIVA)}) | ` +
            `s/IVA: ${fmt(sinIVA)} (Δ${fmt(difSinIVA)}) | ` +
            `Consistencia: ${resultado.consistencia.ok} | ` +
            `Pagado: ${fmt(totalPagado)} | ΔPago: ${fmt(difPago)} | Pago: ${resultado.pago.ok}`
        );

        return resultado;
    },

    /** Corrige propina si difiere del % configurado, usando subtotal mecánico como base. */
    async _recalcularOrden() {
        const order          = this.currentOrder;
        const propinaId      = order?.config_id?.producto_propina?.id;
        const propinasActivo = this.pos.config.propinas_activo;

        if (!order || !propinaId || !propinasActivo) return false;

        // Devolución — no tocar propina en órdenes con total negativo
        const totalConIVA = order.get_total_with_tax?.() ?? 0;
        if (totalConIVA <= 0) return false;

        await sleep(0); // cede thread para que OWL procese pendientes

        const tipLine = order.lines.find(l =>
            (typeof l.product_id === 'object' ? l.product_id.id : l.product_id) === propinaId
        );
        if (!tipLine) return false; // sin línea de propina = usuario la quitó, no reintroducir

        const tipActual = tipLine.price_unit ?? 0;
        const subtotal       = this._calcularSubtotalMecanico(order);
        const base           = subtotal - tipActual;
        const porcentaje     = this.pos.config.porcentaje_propina || 0;
        const tipCorrecta    = base * (porcentaje / 100);

        if (Math.abs(tipActual - tipCorrecta) <= UMBRAL_PROPINA) return false;

        await this.pos.set_tip(tipCorrecta);
        console.warn(`[propina] ${fmt(tipActual)} → ${fmt(tipCorrecta)}`);
        await sleep(ESPERA_PROPINA_MS);
        return true;
    },

    /** Botón de prueba — ejecuta validaciones sin procesar la orden. */
    async probarValidacion() {
        if (!navigator.onLine) {
            return this._bloquear("Sin conexión", "No se puede validar la orden sin conexión al servidor.");
        }

        await this._recalcularOrden();
        const { consistencia: c, pago: p } = this._verificarOrden(this.currentOrder);

        if (!c.ok) {
            return this._bloquear("Inconsistencia en totales",
                `Calculado desde líneas: ${fmt(c.mecanico)}\n` +
                `OWL con IVA: ${fmt(c.conIVA)} (Δ ${fmt(c.difConIVA)})\n` +
                `OWL sin IVA: ${fmt(c.sinIVA)} (Δ ${fmt(c.difSinIVA)})\n\n` +
                `No coincide con ningún escenario. Recargue el POS.`
            );
        }

        if (!p.ok) {
            return this._bloquear("Pago insuficiente",
                `Pagado:        ${fmt(p.totalPagado)}\n` +
                `Total con IVA: ${fmt(p.totalOWL)}\n` +
                `Falta:         ${fmt(Math.abs(p.difPago))}\n\n` +
                `El pago no cubre el total de la orden.`
            );
        }

        console.log(`[TEST] OK — Mecánico: ${fmt(c.mecanico)} | c/IVA: ${fmt(c.conIVA)} | Pagado: ${fmt(p.totalPagado)}`);
    },

    /** Muestra AlertDialog de bloqueo. Helper para no repetir boilerplate. */
    _bloquear(title, body) {
        this.dialog.add(AlertDialog, { title, body });
    },

    async _finalizeValidation(...args) {
        const order = this.currentOrder;

        // Devolución — valores predefinidos, pasar directo sin validaciones
        const totalConIVA = order?.get_total_with_tax?.() ?? 0;
        if (totalConIVA <= 0) {
            return super._finalizeValidation(...args);
        }

        if (!navigator.onLine) {
            await this._recalcularOrden();
            return this._bloquear("Sin conexión",
                "No se puede validar la orden sin conexión al servidor. Espere a que se restablezca la conexión e intente de nuevo."
            );
        }

        // 1. Corregir propina desde subtotal mecánico
        await this._recalcularOrden();

        // 2. Forzar recomputación OWL → sincroniza caché con price_unit actuales
        await this._refrescarLineasOWL(this.currentOrder);

        // 3. Verificar tras recompute — si sigue fallando, corrupción real
        const { consistencia: c, pago: p } = this._verificarOrden(this.currentOrder);

        if (!c.ok) {
            return this._bloquear("Error — no se puede procesar la orden",
                `Totales no cuadran después de recomputar.\n\n` +
                `Calculado desde líneas: ${fmt(c.mecanico)}\n` +
                `OWL con IVA: ${fmt(c.conIVA)} (Δ ${fmt(c.difConIVA)})\n` +
                `OWL sin IVA: ${fmt(c.sinIVA)} (Δ ${fmt(c.difSinIVA)})\n\n` +
                `Recargue el POS e intente de nuevo.`
            );
        }

        if (!p.ok) {
            return this._bloquear("Pago insuficiente",
                `Pagado:        ${fmt(p.totalPagado)}\n` +
                `Total con IVA: ${fmt(p.totalOWL)}\n` +
                `Falta:         ${fmt(Math.abs(p.difPago))}\n\n` +
                `Por favor ajuste el pago antes de continuar.`
            );
        }

        await super._finalizeValidation(...args);
    },
});
