/** @odoo-module */
import { patch } from "@web/core/utils/patch";
import { ControlButtons } from "@point_of_sale/app/screens/product_screen/control_buttons/control_buttons";
import { supervisorAutoriza } from "../supervisor_pin/supervisor_pin";

// El botón Descuento (Acciones) pide el PIN de un supervisor antes de abrir el porcentaje.
patch(ControlButtons.prototype, {
    async clickDiscount() {
        if (!(await supervisorAutoriza(this.pos, this.dialog, this.notification))) {
            return;
        }
        return super.clickDiscount(...arguments);
    },
});
