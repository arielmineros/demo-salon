/** @odoo-module **/
import { patch } from "@web/core/utils/patch";
import { ComboConfiguratorPopup } from "@point_of_sale/app/store/combo_configurator_popup/combo_configurator_popup";
import { AlertDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { _t } from "@web/core/l10n/translation";
import { useService } from "@web/core/utils/hooks";
import { validateProductStock, validateRecipeIngredientsStock } from "./receta_validation";
import { makeAwaitable } from "@point_of_sale/app/store/make_awaitable_dialog";
import { DrinkPickerPopup } from "../drink_picker/drink_picker_popup";
import { getPickerSteps } from "../drink_picker/drink_picker";

/**
 * Valida el stock de ingredientes de cada producto elegido dentro del
 * asistente de combo (hamburguesa / acompañamiento / bebida, etc.) antes
 * de confirmar y agregar el combo a la orden.
 *
 * El bloqueo por qty_available del combo en sí se desactivó en
 * ProductScreen.js (un combo nunca tiene stock propio); el control real
 * de stock para combos pasa a hacerse acá, sobre cada componente elegido.
 */
patch(ComboConfiguratorPopup.prototype, {
    setup() {
        super.setup();
        this.dialog = useService("dialog");
    },

    // Identificador de la plantilla del producto. En algunas versiones de
    // Odoo 18 product_tmpl_id llega sin resolver (undefined) en el modelo
    // del POS y solo está el id en `raw`.
    _tmplId(comboItem) {
        const product = comboItem.product_id;
        const t = product.product_tmpl_id;
        return product.raw?.product_tmpl_id ?? t?.id ?? t;
    },

    // Si el producto del item tiene activado el "Selector por pasos en el
    // POS" y el combo ofrece varias variantes de ese producto, devuelve
    // { items, steps } con todas esas variantes. En ese caso se muestra una
    // sola tarjeta y el cliente elige sus opciones paso a paso (p. ej.
    // Tamaño y Sabor). Los demás productos del grupo (agua, malteadas, etc.)
    // siguen saliendo por separado.
    getStepGroup(combo, comboItem) {
        const steps = getPickerSteps(comboItem.product_id);
        if (!steps) {
            return null;
        }
        const tmplId = this._tmplId(comboItem);
        if (tmplId === undefined || tmplId === null) {
            // Sin forma de saber a qué producto pertenece cada variante: no se agrupa.
            return null;
        }
        const items = combo.combo_item_ids.filter(
            (it) => it.product_id && this._tmplId(it) === tmplId
        );
        return items.length > 1 ? { items, steps } : null;
    },

    // Una sola tarjeta por producto con selector por pasos: la variante elegida, o la primera.
    // La plantilla del combo usa esta lista (ver combo_configurator.xml).
    visibleComboLines(combo) {
        try {
            return this._groupedComboLines(combo);
        } catch (error) {
            // Nunca esconder opciones del combo por un fallo al agrupar.
            console.warn("Selector por pasos (combo): no se pudo agrupar, se muestran todas las opciones", error);
            return combo.combo_item_ids.filter((line) => line.product_id);
        }
    },

    _groupedComboLines(combo) {
        const result = [];
        const seen = new Set();
        for (const item of combo.combo_item_ids.filter((line) => line.product_id)) {
            const group = this.getStepGroup(combo, item);
            if (!group) {
                result.push(item);
                continue;
            }
            const tmplId = this._tmplId(item);
            if (seen.has(tmplId)) {
                continue;
            }
            seen.add(tmplId);
            const selected = group.items.find((it) => it.id === this.state.combo[combo.id]);
            result.push(selected || group.items[0]);
        }
        // Cada item una sola vez: Owl exige claves únicas en t-foreach.
        return result.filter((item, i) => result.findIndex((it) => it.id === item.id) === i);
    },

    comboCardName(combo, comboItem) {
        const group = this.getStepGroup(combo, comboItem);
        const product = comboItem.product_id;
        if (group && !group.items.some((it) => it.id === this.state.combo[combo.id])) {
            return product.display_name.split(" (")[0];
        }
        return product.display_name;
    },

    variantValueIds(comboItem) {
        return comboItem.product_id.product_template_variant_value_ids.map((v) => v.id);
    },

    // Flujo nativo del combo; el selector por pasos se abre sin cantidad.
    async _superClickInCombo(args, ev) {
        this.pos.pickerInCombo = true;
        try {
            return await super.onClickProduct(args, ev);
        } finally {
            this.pos.pickerInCombo = false;
        }
    },

    async onClickProduct({ product, combo_item }, ev) {
        const combo = combo_item.combo_id;
        const group = this.getStepGroup(combo, combo_item);
        if (!group) {
            return this._superClickInCombo({ product, combo_item }, ev);
        }
        // Una combinación por variante que el combo ofrece: el valor de
        // cada paso que esa variante tiene, y su extra en el combo.
        const combinations = [];
        for (const it of group.items) {
            const ids = this.variantValueIds(it);
            const values = group.steps.map((step) => step.values.find((v) => ids.includes(v.id))?.id);
            if (values.every(Boolean)) {
                combinations.push({
                    values,
                    extra: this.pos.getProductPrice(it.product_id, it.extra_price) || 0,
                });
            }
        }
        if (!combinations.length) {
            // Las variantes del combo no traen los valores de los pasos (p. ej.
            // atributos en modo "Nunca"): flujo normal, no un asistente vacío.
            console.warn("Selector por pasos (combo): las variantes no traen los valores de los atributos", {
                producto: product.display_name,
                variantes: group.items.map((it) => this.variantValueIds(it)),
            });
            return this._superClickInCombo({ product, combo_item }, ev);
        }
        const payload = await makeAwaitable(this.dialog, DrinkPickerPopup, {
            product,
            steps: group.steps,
            combinations,
        });
        const chosen = payload && new Set(payload.attribute_value_ids);
        const match =
            chosen &&
            group.items.find((it) => {
                const ids = this.variantValueIds(it);
                return ids.length === chosen.size && ids.every((id) => chosen.has(id));
            });
        // Si se cancela, no queda ninguna opción elegida (igual que el nativo).
        this.state.combo[combo.id] = match ? match.id : 0;
    },

    // Grupos del combo que el cliente debe elegir (los de un solo producto
    // fijo se auto-seleccionan y no se muestran).
    get visibleCombos() {
        return this.props.product.combo_ids.filter((combo) => this.shouldShowCombo(combo));
    },

    confirm() {
        const config = this.pos.config;
        if (config && config.is_restrict_product) {
            const selected = this.getSelectedComboItems();
            const allIssues = [];
            for (const sel of selected) {
                const product = sel.combo_item_id.product_id;
                const issues = [
                    ...validateRecipeIngredientsStock(this.pos, product, 1),
                    ...validateProductStock(this.pos, product, 1),
                ];
                for (const issue of issues) {
                    if (!allIssues.includes(issue)) {
                        allIssues.push(issue);
                    }
                }
            }
            if (allIssues.length > 0) {
                this.dialog.add(AlertDialog, {
                    title: _t("Sin Stock de Ingredientes"),
                    body: _t(
                        "No se puede confirmar este combo.\nNo hay suficiente stock para prepararlo:\n\n%s",
                        allIssues.join("\n")
                    ),
                    confirmLabel: _t("Aceptar"),
                });
                return;
            }
        }
        super.confirm();
    },
});
