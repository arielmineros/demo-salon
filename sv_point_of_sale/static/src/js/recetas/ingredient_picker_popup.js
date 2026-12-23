/** @odoo-module */
import { Component, useState } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";

// Máximo de unidades que se pueden agregar de cada extra en una misma línea.
export const MAX_EXTRA_QTY = 5;

// Cómo se parte la hamburguesa: 1 = sin partirla.
const PORTION_OPTIONS = [
    { value: 1, label: "Sin partirla" },
    { value: 2, label: "2 porciones" },
    { value: 4, label: "4 porciones" },
];

// Bebidas: se pide siempre una de las dos (viene "Con hielo").
const ICE_OPTIONS = [
    { value: "Con hielo", label: "Con hielo" },
    { value: "Sin hielo", label: "Sin hielo" },
];

export class IngredientPickerPopup extends Component {
    static template = "sv_point_of_sale.IngredientPickerPopup";
    static components = { Dialog };
    static props = {
        product: Object,
        ingredients: Array, // [{id, name}]
        empaques: { type: Array, optional: true }, // [{id, name}] según el tipo de pedido: bloqueados
        extras: { type: Array, optional: true }, // extras del producto [{id, name, price}]
        askPortions: { type: Boolean, optional: true }, // pregunta si se parte en porciones (hamburguesas)
        askIce: { type: Boolean, optional: true }, // pregunta con/sin hielo (bebidas)
        getPayload: Function,
        close: Function,
    };

    setup() {
        // excluded[ingredientId] = true  ->  el cliente NO quiere ese ingrediente
        // chosen[extraId] = cuántas unidades de ese extra quiere el cliente (0 a MAX_EXTRA_QTY)
        this.state = useState({ excluded: {}, chosen: {}, portions: 1, ice: "Con hielo" });
        this.maxExtraQty = MAX_EXTRA_QTY;
        this.portionOptions = PORTION_OPTIONS;
        this.iceOptions = ICE_OPTIONS;
    }

    setIce(value) {
        this.state.ice = value;
    }

    setPortions(value) {
        this.state.portions = value;
    }

    get empaques() {
        return this.props.empaques || [];
    }

    get extras() {
        return this.props.extras || [];
    }

    extraQty(extraId) {
        return this.state.chosen[extraId] || 0;
    }

    addExtra(extraId) {
        if (this.extraQty(extraId) < MAX_EXTRA_QTY) {
            this.state.chosen[extraId] = this.extraQty(extraId) + 1;
        }
    }

    removeExtra(extraId) {
        if (this.extraQty(extraId) > 0) {
            this.state.chosen[extraId] = this.extraQty(extraId) - 1;
        }
    }

    get extrasTotal() {
        return this.extras.reduce((sum, extra) => sum + (extra.price || 0) * this.extraQty(extra.id), 0);
    }

    formatPrice(value) {
        return this.env.utils.formatCurrency(value);
    }

    toggle(ingredientId) {
        this.state.excluded[ingredientId] = !this.state.excluded[ingredientId];
    }

    confirm() {
        const excludedIds = Object.keys(this.state.excluded)
            .filter((id) => this.state.excluded[id])
            .map((id) => parseInt(id, 10));
        // Un id por cada unidad elegida (2 carnes extra -> [id, id]): el stock, el
        // precio y el ticket ya cuentan cada elemento de la lista.
        const extraIds = this.extras.flatMap((extra) => Array(this.extraQty(extra.id)).fill(extra.id));
        this.props.getPayload({ excluded: excludedIds, extras: extraIds, portions: this.state.portions,
            ice: this.props.askIce ? this.state.ice : "",
        });
        this.props.close();
    }
}
