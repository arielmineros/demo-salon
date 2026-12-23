/** @odoo-module */
import { patch } from "@web/core/utils/patch";
import { PosStore } from "@point_of_sale/app/store/pos_store";
import { makeAwaitable } from "@point_of_sale/app/store/make_awaitable_dialog";
import { AlertDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { _t } from "@web/core/l10n/translation";
import { DrinkPickerPopup } from "./drink_picker_popup";
import { validateRecipeIngredientsStock } from "../recetas/receta_validation";

// Asistente por pasos, configurable desde Odoo: los productos con la casilla
// "Selector por pasos en el POS" piden sus atributos uno por uno, en el
// orden de las líneas de atributo del producto. El título de cada paso es
// el nombre del atributo. Nada depende de nombres escritos en el código.
export function getPickerSteps(product) {
    if (!product.pos_step_picker) {
        return null;
    }
    const steps = product.attribute_line_ids.map((line) => ({
        id: line.id,
        name: line.attribute_id?.name || "",
        // Con variantes reales Odoo suma el extra de la variante; con
        // atributos en modo "Nunca" el extra viaja en el payload.
        noVariant: line.attribute_id?.create_variant === "no_variant",
        values: line.product_template_value_ids.map((val) => ({
            id: val.id,
            name: val.name,
            price_extra: val.price_extra,
        })),
    }));
    if (!steps.length || steps.some((step) => !step.values.length)) {
        // Sin valores no hay nada que elegir: se usa el popup nativo.
        console.warn("Selector por pasos: producto sin atributos o sin valores en el POS", {
            product: product.display_name,
            pasos: steps.map((s) => [s.name, s.values.length]),
        });
        return null;
    }
    return steps;
}

patch(PosStore.prototype, {
    async processProductAttributes() {
        await super.processProductAttributes(...arguments);
        this._useCheapestVariantAsMain();
    },

    // Odoo muestra en la grilla una sola tarjeta por producto con variantes,
    // la que quede al final de la lista (puede ser la Mediana). Para los
    // productos con selector por pasos se muestra la variante más barata
    // (la más chica), con su precio y su stock.
    _useCheapestVariantAsMain() {
        const byTemplate = new Map();
        for (const product of this.models["product.product"].getAll()) {
            if (!product.pos_step_picker || !product.raw?.product_template_variant_value_ids?.length) {
                continue;
            }
            const key = product.raw.product_tmpl_id;
            if (!byTemplate.has(key)) {
                byTemplate.set(key, []);
            }
            byTemplate.get(key).push(product);
        }
        for (const variants of byTemplate.values()) {
            if (variants.length < 2) {
                continue;
            }
            const main = variants.reduce((best, p) => (p.lst_price < best.lst_price ? p : best));
            for (const product of variants) {
                if (product === main) {
                    product.available_in_pos = true;
                    delete this.mainProductVariant[product.id];
                } else {
                    product.available_in_pos = false;
                    this.mainProductVariant[product.id] = main;
                }
            }
        }
    },

    async openConfigurator(product, opts = {}) {
        const steps = getPickerSteps(product);
        if (!steps) {
            return super.openConfigurator(product, opts);
        }
        const payload = await makeAwaitable(this.dialog, DrinkPickerPopup, {
            product,
            steps,
            hideQty: Boolean(this.pickerInCombo),
        });
        if (!payload) {
            return payload;
        }
        // El stock se valida con la variante que el cliente eligió (la tarjeta
        // de la grilla representa a una sola, p. ej. la Mediana).
        const variant = this._variantFromPayload(product, payload);
        if (variant) {
            const issues = validateRecipeIngredientsStock(this, variant, payload.qty || 1);
            if (issues.length > 0) {
                this.dialog.add(AlertDialog, {
                    title: _t("Sin Stock de Ingredientes"),
                    body: _t(
                        "No se puede agregar '%s'.\nNo hay suficiente stock para prepararlo:\n\n%s",
                        variant.display_name,
                        issues.join("\n")
                    ),
                    confirmLabel: _t("Aceptar"),
                });
                return;
            }
        }
        return payload;
    },

    // Variante del mismo producto cuyos valores de atributo coinciden con lo elegido.
    _variantFromPayload(product, payload) {
        const chosen = new Set(payload.attribute_value_ids);
        const tmplId = product.raw?.product_tmpl_id ?? product.product_tmpl_id?.id;
        return this.models["product.product"].getAll().find((p) => {
            const ids = p.raw?.product_template_variant_value_ids || [];
            return (
                (p.raw?.product_tmpl_id ?? p.product_tmpl_id?.id) === tmplId &&
                ids.length === chosen.size &&
                ids.every((id) => chosen.has(id))
            );
        });
    },
});
