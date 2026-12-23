/** @odoo-module */
import { Component, useState, useRef, onMounted } from "@odoo/owl";
import { patch } from "@web/core/utils/patch";
import { Dialog } from "@web/core/dialog/dialog";
import { ControlButtons } from "@point_of_sale/app/screens/product_screen/control_buttons/control_buttons";
import { makeAwaitable } from "@point_of_sale/app/store/make_awaitable_dialog";

/** Ventana con un solo campo: el nombre del cliente. */
export class CustomerNamePopup extends Component {
    static template = "sv_point_of_sale.CustomerNamePopup";
    static components = { Dialog };
    static props = {
        name: { type: String, optional: true },
        getPayload: Function,
        close: Function,
    };

    setup() {
        this.state = useState({ name: this.props.name || "" });
        this.inputRef = useRef("input");
        onMounted(() => this.inputRef.el?.focus());
    }

    onKeydown(ev) {
        if (ev.key === "Enter") {
            ev.preventDefault();
            this.confirm();
        }
    }

    confirm() {
        this.props.getPayload(this.state.name.trim());
        this.props.close();
    }

    clear() {
        this.props.getPayload("");
        this.props.close();
    }
}

patch(ControlButtons.prototype, {
    /**
     * Botón "Nombre": solo pide el nombre con el que se llama al cliente.
     * Se guarda en la orden (sv_customer_name) y sale en el ticket y en las
     * pantallas de cocina; no crea ni cambia el cliente de la orden (el botón
     * nativo "Cliente" sigue igual).
     */
    async clickCustomerName() {
        const order = this.pos.get_order();
        if (!order) {
            return;
        }
        const name = await makeAwaitable(this.dialog, CustomerNamePopup, {
            name: order.sv_customer_name || "",
        });
        if (name === undefined) {
            return;
        }
        order.update({ sv_customer_name: name });
    },
});
