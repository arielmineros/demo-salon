/** @odoo-module */
import { patch } from "@web/core/utils/patch";
import { PosStore } from "@point_of_sale/app/store/pos_store";
import { supervisorAutoriza } from "./supervisor_pin";

// "Cancelar orden" (botones de control) y el bote de basura de la lista de pedidos pasan por
// onDeleteOrder: si el pedido tiene productos, lo autoriza un supervisor con su PIN.
patch(PosStore.prototype, {
    async onDeleteOrder(order) {
        if (order?.get_orderlines().length > 0) {
            if (!(await supervisorAutoriza(this, this.dialog, this.notification))) {
                return false;
            }
        }
        return super.onDeleteOrder(...arguments);
    },
});
