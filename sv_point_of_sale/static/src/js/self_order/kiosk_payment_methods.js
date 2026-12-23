/** @odoo-module */

import { patch } from "@web/core/utils/patch";
import { SelfOrder } from "@pos_self_order/app/self_order_service";

// El kiosko de autoservicio de Odoo solo habilita en pantalla los métodos de
// pago con terminal Adyen/Stripe (filterPaymentMethods). Sin esas
// integraciones instaladas, el kiosko nunca muestra la pantalla de pago y
// manda todo a "Pagar en caja". Para poder demostrar el flujo completo
// (kiosko → pago → cocina) sin hardware de pago real, se habilitan también
// los métodos de pago asignados al kiosko que no tengan terminal
// configurada; el backend (_payment_request_from_kiosk) simula el cobro.
patch(SelfOrder.prototype, {
    filterPaymentMethods(pms) {
        if (this.config.self_ordering_mode !== "kiosk") {
            return super.filterPaymentMethods(pms);
        }
        const withTerminal = pms.filter((rec) => ["adyen", "stripe"].includes(rec.use_payment_terminal));
        if (withTerminal.length > 0) {
            return withTerminal;
        }
        return pms.filter((rec) => !rec.is_cash_count);
    },
});
