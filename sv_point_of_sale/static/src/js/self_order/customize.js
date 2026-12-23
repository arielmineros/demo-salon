/** @odoo-module */
import { patch } from "@web/core/utils/patch";
import { rpc } from "@web/core/network/rpc";
import { SelfOrder } from "@pos_self_order/app/self_order_service";
import { ProductCard } from "@pos_self_order/app/components/product_card/product_card";
import { KioskCustomizePopup } from "./customize_popup";

patch(SelfOrder.prototype, {
    /** Ingredientes y extras por plantilla de producto (una sola consulta por sesión del kiosko). */
    svLoadCustomization() {
        if (!this._svCustomization) {
            this._svCustomization = rpc("/sv/kiosk/customization", {
                access_token: this.access_token,
            }).catch(() => ({}));
        }
        return this._svCustomization;
    },

    async svCustomizationFor(product) {
        const data = await this.svLoadCustomization();
        const entry = data[String(product.raw?.product_tmpl_id)];
        if (!entry || (!entry.extras.length && !entry.ingredients.length)) {
            return null;
        }
        return entry;
    },

    /**
     * Agrega el producto con lo elegido en el selector: la nota ("Sin: ...; + Extra"),
     * el precio extra y los extras (el servidor descuenta su inventario al cobrar).
     * Odoo no deja ganchos en addToCart, así que lo elegido se inyecta al crear la línea.
     */
    async addToCartCustomized(product, qty, choice) {
        const model = this.models["pos.order.line"];
        const hadOwn = Object.prototype.hasOwnProperty.call(model, "create");
        const original = model.create;
        model.create = (vals, ...rest) => {
            if (choice.extras.length) {
                vals.sv_extras = JSON.stringify(
                    choice.extras.map((extra) => ({ id: extra.id, name: extra.name, price: extra.price }))
                );
                vals.customer_note = choice.extras.map((extra) => `+ ${extra.name}`).join(", ");
                vals.price_extra = (vals.price_extra || 0) + choice.priceExtra;
                vals.price_unit = (vals.price_unit || 0) + choice.priceExtra;
            }
            return original.call(model, vals, ...rest);
        };
        try {
            await this.addToCart(product, qty, choice.note);
        } finally {
            if (hadOwn) {
                model.create = original;
            } else {
                delete model.create;
            }
        }
    },
});

patch(ProductCard.prototype, {
    async selectProduct(qty = 1) {
        const product = this.props.product;
        const plain =
            !product.self_order_available ||
            !this.isAvailable ||
            product.isCombo() ||
            product.isConfigurable() ||
            !this.selfOrder.ordering;
        if (plain) {
            return super.selectProduct(qty);
        }
        const entry = await this.selfOrder.svCustomizationFor(product);
        if (!entry) {
            return super.selectProduct(qty);
        }
        const choice = await new Promise((resolve) => {
            this.dialog.add(
                KioskCustomizePopup,
                {
                    product,
                    ingredients: entry.ingredients,
                    extras: entry.extras,
                    formatPrice: (value) => this.selfOrder.formatMonetary(value),
                    getPayload: resolve,
                },
                { onClose: () => resolve(undefined) }
            );
        });
        if (!choice) {
            return;
        }
        this.flyToCart();
        this.scaleUpPrice();
        await this.selfOrder.addToCartCustomized(product, qty, choice);
    },
});
