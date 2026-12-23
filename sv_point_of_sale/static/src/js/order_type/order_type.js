/** @odoo-module */
import { Component } from "@odoo/owl";
import { patch } from "@web/core/utils/patch";
import { usePos } from "@point_of_sale/app/store/pos_hook";
import { PosStore } from "@point_of_sale/app/store/pos_store";
import { PosOrder } from "@point_of_sale/app/models/pos_order";
import { ProductScreen } from "@point_of_sale/app/screens/product_screen/product_screen";

// Tipos de pedido. El cargo de "Para llevar" (empaque) se configura en
// Ajustes del POS con un producto de tipo servicio.
export const ORDER_TYPES = [
    { id: "dine_in", label: "Aquí", long: "Para comer aquí", icon: "fa-cutlery" },
    { id: "takeout", label: "Llevar", long: "Para llevar", icon: "fa-shopping-bag" },
];

export function orderTypeLabel(type) {
    return (ORDER_TYPES.find((t) => t.id === (type || "dine_in")) || ORDER_TYPES[0]).long;
}

/** Selector "Aquí / Llevar / Delivery" sobre los botones de la orden. */
export class OrderTypeSelector extends Component {
    static template = "sv_point_of_sale.OrderTypeSelector";
    static props = {};

    setup() {
        this.pos = usePos();
    }

    get types() {
        return ORDER_TYPES;
    }

    get current() {
        return this.pos.get_order()?.sv_order_type || "dine_in";
    }

    get locked() {
        const order = this.pos.get_order();
        return !order || order.finalized;
    }

    select(type) {
        if (!this.locked) {
            this.pos.setOrderType(type);
        }
    }
}

patch(ProductScreen, {
    components: { ...ProductScreen.components, OrderTypeSelector },
});

patch(PosStore.prototype, {
    async processProductAttributes() {
        await super.processProductAttributes(...arguments);
        // El cargo de empaque se agrega solo a la orden: no debe aparecer como
        // producto en la grilla del POS.
        const fee = this.config.sv_takeout_fee_product_id;
        if (fee) {
            this.hiddenProductIds.add(fee.id);
        }
    },

    /**
     * Cambia el tipo de la orden actual y ajusta el cargo: lo quita al volver a
     * "Aquí" y lo agrega al elegir "Llevar" si está configurado en el POS.
     */
    async setOrderType(type) {
        const order = this.get_order();
        if (!order || order.finalized || (order.sv_order_type || "dine_in") === type) {
            return;
        }
        order.update({ sv_order_type: type });

        const takeoutFee = this.config.sv_takeout_fee_product_id;
        if (takeoutFee) {
            for (const line of [...order.get_orderlines()]) {
                if (line.product_id.id === takeoutFee.id) {
                    order.removeOrderline(line);
                }
            }
        }
        const fee = type === "takeout" ? takeoutFee : null;
        if (fee) {
            await this.addLineToOrder({ product_id: fee, qty: 1 }, order, {}, false);
        }
    },
});

patch(PosOrder.prototype, {
    setup() {
        super.setup(...arguments);
        if (!this.sv_order_type && !this.finalized) {
            this.update({ sv_order_type: "dine_in" });
        }
    },

    export_for_printing(baseUrl, headerData) {
        const result = super.export_for_printing(baseUrl, headerData);
        result.headerData.sv_order_type_label = orderTypeLabel(this.sv_order_type);
        return result;
    },
});
