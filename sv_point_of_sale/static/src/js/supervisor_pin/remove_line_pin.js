/** @odoo-module */
import { patch } from "@web/core/utils/patch";
import { OrderSummary } from "@point_of_sale/app/screens/product_screen/order_summary/order_summary";
import { supervisorAutoriza } from "./supervisor_pin";

// Quitar una línea del pedido (tecla borrar del teclado numérico) pide el PIN de un supervisor.
patch(OrderSummary.prototype, {
    // Odoo necesita dos pulsaciones de borrar (la 1.ª vacía la cantidad, la 2.ª quita la línea):
    // aquí la primera ya quita la línea.
    async updateSelectedOrderline({ buffer, key }) {
        if (key === "Backspace" && buffer === "" && this.pos.numpadMode === "quantity") {
            buffer = null;
        }
        return super.updateSelectedOrderline({ buffer, key });
    },
    _setValue(val) {
        if (val !== "remove") {
            return super._setValue(...arguments);
        }
        // _setValue es síncrono: la línea se quita cuando el supervisor confirma.
        supervisorAutoriza(this.pos, this.dialog, this.env.services.notification).then((ok) => {
            if (ok) {
                super._setValue("remove");
            }
        });
    },
});
