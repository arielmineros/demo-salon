import { patch } from "@web/core/utils/patch";
import { PaymentScreen } from "@point_of_sale/app/screens/payment_screen/payment_screen";
import { NumberPopup } from "@point_of_sale/app/utils/input_popups/number_popup";
import { _t } from "@web/core/l10n/translation";
import { useState } from "@odoo/owl";

patch(PaymentScreen.prototype, {



    async onMounted() {
        // Guard para evitar ejecuciones concurrentes (race condition)
        if (this._settingPropina) return;
        this._settingPropina = true;

        try {
            const order = this.pos.get_order();
            if (!order) return;

            const propinaId = order.config_id.producto_propina?.id;
            if (!propinaId) return;

            if (!this.pos.config.propinas_activo) {
                console.log("Propinas desactivadas.");
                return;
            }

            // Calcular el total SIN la propina existente (sin remover la línea)
            // para evitar el race condition con el sistema reactivo de Odoo
            const existingTipLine = order.lines.find(
                l => (typeof l.product_id === 'object' ? l.product_id.id : l.product_id) === propinaId
            );

            const totalWithTax = order.get_total_with_tax();
            const existingTipAmount = existingTipLine
                ? (typeof existingTipLine.get_price_with_tax === 'function'
                    ? existingTipLine.get_price_with_tax()
                    : existingTipLine.price * (existingTipLine.qty || 1))
                : 0;
            const totalSinPropina = totalWithTax - existingTipAmount;

            if (totalSinPropina <= 0) {
                console.log("Total menor o igual a cero, no se hace nada.");
                return;
            }

            const porcentaje = this.pos.config.porcentaje_propina || 0;
            const tip_amount = totalSinPropina * (porcentaje / 100);

            // set_tip() actualiza la línea existente si la hay, no duplica
            await this.pos.set_tip(tip_amount);
            console.log(`Propina automática (${porcentaje}%): ${tip_amount}`);

            // Verificación post-set: eliminar duplicados si aun así ocurrieran
            const tipLines = order.lines.filter(
                l => (typeof l.product_id === 'object' ? l.product_id.id : l.product_id) === propinaId
            );
            if (tipLines.length > 1) {
                console.warn(`Se detectaron ${tipLines.length} líneas de propina, eliminando duplicados.`);
                for (let i = 0; i < tipLines.length - 1; i++) {
                    order.removeOrderline(tipLines[i]);
                }
            }
        } finally {
            this._settingPropina = false;
        }
    }


});


