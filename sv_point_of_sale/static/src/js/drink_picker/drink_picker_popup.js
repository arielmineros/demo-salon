/** @odoo-module */
import { Component, useState } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { useService } from "@web/core/utils/hooks";
import { getAvailableUnits, getSameTemplateVariants } from "../recetas/receta_qty_display";

// Asistente por pasos para productos con la casilla "Selector por pasos en
// el POS": un paso por atributo (p. ej. Tamaño y después Sabor). Reemplaza
// el popup nativo de Odoo, que muestra todos los atributos en una pantalla.
export class DrinkPickerPopup extends Component {
    static template = "sv_point_of_sale.DrinkPickerPopup";
    static components = { Dialog };
    static props = {
        product: Object,
        steps: Array, // [{id, name, values: [{id, name, price_extra}]}]
        // Solo dentro de un combo: combinaciones que el combo realmente
        // ofrece, con su extra. Si no viene, se ofrece todo.
        combinations: { type: Array, optional: true }, // [{values: [ids], extra}]
        // Dentro de un combo no se ofrece cantidad (cada opción es una unidad).
        hideQty: { type: Boolean, optional: true },
        getPayload: Function,
        close: Function,
    };

    setup() {
        this.state = useState({ selected: [], qty: 1 });
        this.pos = useService("pos");
    }

    // Una opción se puede elegir si alguna variante que la incluye (junto con
    // lo ya elegido) tiene stock para la cantidad pedida. Solo aplica al
    // vender suelto y con la restricción de stock activa.
    isAvailable(val) {
        const config = this.pos.config;
        if (this.props.combinations || !config.is_restrict_product) {
            return true;
        }
        const chosen = [...this.state.selected.map((v) => v.id), val.id];
        const variants = getSameTemplateVariants(this.pos, this.props.product).filter((p) => {
            const ids = p.raw?.product_template_variant_value_ids || [];
            return chosen.every((id) => ids.includes(id));
        });
        if (!variants.length) {
            return true; // sin variantes reales no se puede saber
        }
        return variants.some((variant) => {
            const units = getAvailableUnits(variant, config);
            return units === null || units >= this.quantity;
        });
    }

    // El selector de cantidad solo se ofrece al vender el producto suelto;
    // dentro de un combo cada opción es una sola unidad.
    get showQty() {
        return !this.props.combinations && !this.props.hideQty;
    }

    get quantity() {
        return Math.max(1, Math.floor(Number(this.state.qty)) || 1);
    }

    changeQty(delta) {
        this.state.qty = Math.max(1, this.quantity + delta);
    }

    // props.product es la variante "representativa" que Odoo usa para
    // mostrar la tarjeta en la grilla (p. ej. "Bebida (Mediano, Sprite)"),
    // no lo que el cliente ya eligió. Se le quita el "(Talla, Sabor)" para
    // no confundir antes de que el cliente elija algo.
    get popupTitle() {
        return this.props.product.display_name.split(" (")[0];
    }

    get currentStep() {
        return this.props.steps[this.state.selected.length];
    }

    // Combinaciones del combo compatibles con lo ya elegido.
    _matching(extraValueId = null) {
        const chosen = this.state.selected.map((v) => v.id);
        if (extraValueId !== null) {
            chosen.push(extraValueId);
        }
        return this.props.combinations.filter((c) => chosen.every((id) => c.values.includes(id)));
    }

    get visibleValues() {
        const step = this.currentStep;
        if (!this.props.combinations) {
            return step.values;
        }
        return step.values.filter((val) => this._matching(val.id).length);
    }

    // Extra a mostrar junto a cada opción: en un combo es el menor extra
    // entre las combinaciones que la incluyen; fuera del combo, el del atributo.
    valueExtra(val) {
        if (!this.props.combinations) {
            return val.price_extra;
        }
        const extras = this._matching(val.id).map((c) => c.extra);
        return extras.length ? Math.min(...extras) : 0;
    }

    formatExtra(value) {
        if (!value) {
            return "";
        }
        const sign = value < 0 ? "- " : "+ ";
        return sign + this.env.utils.formatCurrency(Math.abs(value));
    }

    selectValue(val) {
        if (!this.isAvailable(val)) {
            return;
        }
        this.state.selected.push(val);
        if (this.state.selected.length === this.props.steps.length) {
            // Igual que el configurador nativo: solo los atributos sin variantes
            // aportan su precio extra por el payload.
            const priceExtra = this.state.selected.reduce(
                (sum, val, i) => sum + (this.props.steps[i].noVariant ? val.price_extra || 0 : 0),
                0
            );
            this.props.getPayload({
                attribute_value_ids: this.state.selected.map((v) => v.id),
                attribute_custom_values: [],
                price_extra: priceExtra,
                // El POS usa payload.qty como cantidad de la línea.
                qty: this.showQty ? this.quantity : undefined,
            });
            this.props.close();
        }
    }

    back() {
        this.state.selected.pop();
    }
}
