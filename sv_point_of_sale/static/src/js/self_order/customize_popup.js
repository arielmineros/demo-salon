/** @odoo-module */
import { Component, useState } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";

/**
 * Selector del kiosko: quitar ingredientes y agregar extras con precio
 * adicional antes de agregar el producto al pedido (igual que en el POS).
 */
export class KioskCustomizePopup extends Component {
    static template = "sv_point_of_sale.KioskCustomizePopup";
    static components = { Dialog };
    static props = {
        product: Object,
        ingredients: Array, // [{id, name}]
        extras: Array, // [{id, name, price}]
        formatPrice: Function,
        getPayload: Function,
        close: Function,
    };

    setup() {
        this.state = useState({ excluded: {}, chosen: {} });
    }

    toggleIngredient(id) {
        this.state.excluded[id] = !this.state.excluded[id];
    }

    toggleExtra(id) {
        this.state.chosen[id] = !this.state.chosen[id];
    }

    get chosenExtras() {
        return this.props.extras.filter((extra) => this.state.chosen[extra.id]);
    }

    get extrasTotal() {
        return this.chosenExtras.reduce((sum, extra) => sum + (extra.price || 0), 0);
    }

    confirm() {
        const excluded = this.props.ingredients.filter((ing) => this.state.excluded[ing.id]);
        const extras = this.chosenExtras;
        const parts = [];
        if (excluded.length) {
            parts.push(`Sin: ${excluded.map((ing) => ing.name).join(", ")}`);
        }
        if (extras.length) {
            parts.push(extras.map((extra) => `+ ${extra.name}`).join(", "));
        }
        this.props.getPayload({
            note: parts.join("; "),
            extras,
            priceExtra: this.extrasTotal,
        });
        this.props.close();
    }
}
