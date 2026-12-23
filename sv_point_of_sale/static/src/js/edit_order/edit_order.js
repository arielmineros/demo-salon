/** @odoo-module */
import { Component, useState } from "@odoo/owl";
import { patch } from "@web/core/utils/patch";
import { Dialog } from "@web/core/dialog/dialog";
import { AlertDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { usePos } from "@point_of_sale/app/store/pos_hook";
import { useService } from "@web/core/utils/hooks";
import { roundDecimals } from "@web/core/utils/numbers";
import { getPickerSteps } from "../drink_picker/drink_picker";
import { OrderTypeSelector } from "../order_type/order_type";
import { getRecipeIngredients } from "../recetas/receta_validation";
import { buildNote, isCustomizableProduct } from "../recetas/ingredient_picker";
import { MAX_EXTRA_QTY } from "../recetas/ingredient_picker_popup";
import { supervisorAutoriza } from "../supervisor_pin/supervisor_pin";
import { extrasNote, extrasTotal, getProductExtras, parseLineExtras, serializeExtras } from "../extras/extras";

/** Quita de la nota lo que generó el selector ("Sin: ..." y "+ extra") y deja lo que escribió el cajero. */
function manualNoteParts(note) {
    return (note || "")
        .split("; ")
        .map((part) => part.trim())
        .filter((part) => part && !part.startsWith("Sin: ") && !part.startsWith("+ "));
}

/** Ingredientes quitados de una línea: lo guardado en memoria o, si no, lo que dice su nota ("Sin: A, B"). */
function currentExcludedIds(line, ingredients) {
    if (line.excludedIngredientIds) {
        return [...line.excludedIngredientIds];
    }
    const part = (line.note || "").split("; ").find((p) => p.trim().startsWith("Sin: "));
    if (!part) {
        return [];
    }
    const names = part.trim().slice(5).split(",").map((n) => n.trim());
    return ingredients.filter((ing) => names.includes(ing.name)).map((ing) => ing.id);
}

export class EditOrderPopup extends Component {
    static template = "sv_point_of_sale.EditOrderPopup";
    static components = { Dialog };
    static props = { close: Function };

    setup() {
        this.pos = usePos();
        this.dialog = useService("dialog");
        this.order = this.pos.get_order();
        this.state = useState({ lines: {}, open: {}, error: "" });
        this.maxExtraQty = MAX_EXTRA_QTY;
        this.entries = [];
        for (const line of this.order.get_orderlines()) {
            if (line.combo_parent_id || this.isFee(line)) {
                continue;
            }
            const children = [...(line.combo_line_ids || [])];
            for (const child of children) {
                this.initLine(child);
            }
            this.initLine(line);
            this.entries.push({ line, children: children.map((child) => ({ line: child })) });
        }
    }

    isFee(line) {
        const fee = this.pos.config.sv_takeout_fee_product_id;
        return Boolean(fee && line.product_id.id === fee.id);
    }

    /** Estado editable de una línea, tomado de lo que ya tiene. */
    initLine(line) {
        const ingredients = getRecipeIngredients(line.product_id.id);
        const excluded = {};
        for (const id of currentExcludedIds(line, ingredients)) {
            excluded[id] = true;
        }
        const chosen = {};
        // chosen[extraId] = unidades de ese extra (cada repetición en la línea es una unidad)
        for (const extra of parseLineExtras(line)) {
            chosen[extra.id] = (chosen[extra.id] || 0) + 1;
        }
        const values = {};
        const have = new Set([
            ...[...(line.attribute_value_ids || [])].map((a) => a.id),
            ...(line.product_id.raw?.product_template_variant_value_ids || []),
        ]);
        for (const step of this.stepsOf(line, line.product_id)) {
            const val = step.values.find((v) => have.has(v.id));
            if (val) {
                values[step.id] = val.id;
            }
        }
        this.state.lines[line.uuid] = {
            qty: line.get_quantity(),
            remove: false,
            itemId: line.combo_item_id?.id || null,
            values,
            initialValues: { ...values },
            excluded,
            chosen,
        };
    }

    st(line) {
        return this.state.lines[line.uuid];
    }

    // ── Lo que se puede editar de cada línea, según el producto elegido ──

    itemsOf(line) {
        if (!line.combo_parent_id || !line.combo_item_id) {
            return [];
        }
        const items = (line.combo_item_id.combo_id?.combo_item_ids || []).filter((it) => it.product_id);
        return items.length > 1 ? items : [];
    }

    currentItem(line) {
        const id = this.st(line).itemId;
        return this.itemsOf(line).find((it) => it.id === id) || line.combo_item_id;
    }

    productOf(line) {
        return this.currentItem(line)?.product_id || line.product_id;
    }

    /** Pasos de atributos (tamaño, sabor...). Dentro de un combo solo los que no cambian de variante. */
    stepsOf(line, product = null) {
        const steps = getPickerSteps(product || this.productOf(line)) || [];
        return line.combo_parent_id ? steps.filter((step) => step.noVariant) : steps;
    }

    ingredientsOf(line) {
        return getRecipeIngredients(this.productOf(line).id);
    }

    extrasOf(line) {
        return getProductExtras(this.pos, this.productOf(line));
    }

    isCustomizable(line) {
        const product = this.productOf(line);
        return (
            (isCustomizableProduct(this.pos, product) &&
                (this.ingredientsOf(line).length || this.extrasOf(line).length)) ||
            false
        );
    }

    hasOptions(line) {
        return this.isCustomizable(line) || this.stepsOf(line).length > 0 || this.itemsOf(line).length > 1;
    }

    itemLabel(item) {
        return item.product_id.display_name;
    }

    itemExtra(item) {
        return item.extra_price ? "+ " + this.formatPrice(item.extra_price) : "";
    }

    formatPrice(value) {
        return this.env.utils.formatCurrency(value);
    }

    lineTotal(entry) {
        const lines = [entry.line, ...(entry.children || []).map((c) => c.line)];
        return lines.reduce((sum, l) => sum + l.get_display_price(), 0);
    }

    // ── Acciones de la ventana ──

    changeQty(entry, delta) {
        const st = this.st(entry.line);
        st.remove = false;
        st.qty = Math.max(1, st.qty + delta);
    }

    async toggleRemove(entry) {
        const st = this.st(entry.line);
        // Quitar una línea pide el PIN del supervisor; deshacer el quitado no.
        if (!st.remove && !(await supervisorAutoriza(this.pos, this.dialog, this.env.services.notification))) {
            return;
        }
        st.remove = !st.remove;
    }

    toggleOpen(line) {
        this.state.open[line.uuid] = !this.state.open[line.uuid];
    }

    toggleIngredient(line, id) {
        const st = this.st(line);
        st.excluded[id] = !st.excluded[id];
    }

    extraQty(line, id) {
        return this.st(line).chosen[id] || 0;
    }

    addExtra(line, id) {
        if (this.extraQty(line, id) < MAX_EXTRA_QTY) {
            this.st(line).chosen[id] = this.extraQty(line, id) + 1;
        }
    }

    removeExtra(line, id) {
        if (this.extraQty(line, id) > 0) {
            this.st(line).chosen[id] = this.extraQty(line, id) - 1;
        }
    }

    /** Extras elegidos de la línea, con cada extra repetido tantas veces como unidades pidió. */
    chosenExtrasOf(line) {
        const st = this.st(line);
        return this.extrasOf(line).flatMap((e) => Array(st.chosen[e.id] || 0).fill(e));
    }

    pickValue(line, step, valueId) {
        this.st(line).values[step.id] = valueId;
    }

    pickItem(line, item) {
        const st = this.st(line);
        if (st.itemId === item.id) {
            return;
        }
        st.itemId = item.id;
        // Otro producto: sus atributos, ingredientes y extras empiezan limpios.
        st.values = {};
        st.excluded = {};
        st.chosen = {};
        this.state.open[line.uuid] = true;
    }

    summary(line) {
        const st = this.st(line);
        const parts = [];
        const product = this.productOf(line);
        if (this.itemsOf(line).length > 1) {
            parts.push(product.display_name);
        }
        const picked = this.stepsOf(line)
            .map((step) => step.values.find((v) => v.id === st.values[step.id])?.name)
            .filter(Boolean);
        if (picked.length) {
            parts.push(picked.join(", "));
        }
        const names = this.ingredientsOf(line).filter((i) => st.excluded[i.id]).map((i) => i.name);
        if (names.length) {
            parts.push("Sin: " + names.join(", "));
        }
        const chosen = this.chosenExtrasOf(line);
        if (chosen.length) {
            parts.push(extrasNote(chosen));
        }
        return parts.join(" · ");
    }

    // ── Guardar ──

    /** Falta elegir algún paso (tamaño, sabor) de un producto que lo pide. */
    firstMissing(line) {
        const st = this.st(line);
        const step = this.stepsOf(line).find((s) => !st.values[s.id]);
        return step ? `${this.productOf(line).display_name.split(" (")[0]}: elige ${step.name}` : null;
    }

    /** Precios de los componentes del combo, igual que los reparte Odoo al armarlo. */
    comboPrices(parent, confs) {
        const decimals = this.pos.currency?.decimal_places ?? 2;
        const parentPrice = parent.product_id.get_price(this.order.pricelist_id, 1);
        const originalTotal = confs.reduce((acc, c) => acc + (c.item.combo_id.base_price || 0), 0);
        let remaining = parentPrice;
        return confs.map((conf, i) => {
            let price = roundDecimals(
                originalTotal ? (conf.item.combo_id.base_price * parentPrice) / originalTotal : 0,
                decimals
            );
            remaining -= price;
            if (i === confs.length - 1) {
                price += remaining;
            }
            const attrExtra = conf.attrs.reduce((sum, a) => sum + (a.price_extra || 0), 0);
            return price + attrExtra + (conf.item.extra_price || 0);
        });
    }

    attrRecords(line) {
        const st = this.st(line);
        const model = this.pos.models["product.template.attribute.value"];
        return this.stepsOf(line)
            .filter((step) => step.noVariant)
            .map((step) => model.get(st.values[step.id]))
            .filter(Boolean);
    }

    extrasState(line) {
        const st = this.st(line);
        const chosen = this.chosenExtrasOf(line);
        const excludedIds = this.ingredientsOf(line).filter((i) => st.excluded[i.id]).map((i) => i.id);
        return { chosen, excludedIds };
    }

    /** Nota, ingredientes quitados y extras de la línea; devuelve lo que cambia en el precio. */
    writeCustomization(line) {
        const { chosen, excludedIds } = this.extrasState(line);
        const ingredients = this.ingredientsOf(line);
        const oldTotal = parseLineExtras(line).reduce((sum, e) => sum + (e.price || 0), 0);
        const oldExtras = parseLineExtras(line);
        const generated = buildNote(ingredients, excludedIds, chosen);
        line.note = [...manualNoteParts(line.note), ...(generated ? [generated] : [])].join("; ");
        line.excludedIngredientIds = excludedIds.length ? new Set(excludedIds) : null;
        const oldNote = oldExtras.length ? extrasNote(oldExtras) : "";
        if (!line.customer_note || line.customer_note === oldNote) {
            line.customer_note = chosen.length ? extrasNote(chosen) : "";
        }
        line.sv_extras = chosen.length ? serializeExtras(chosen) : "";
        return { oldTotal, newTotal: extrasTotal(chosen) };
    }

    applyComboEntry(entry) {
        const parent = entry.line;
        const children = entry.children.map((c) => c.line);
        const structural = children.some((child) => {
            const st = this.st(child);
            return (
                (st.itemId || null) !== (child.combo_item_id?.id || null) ||
                JSON.stringify(st.values) !== JSON.stringify(st.initialValues)
            );
        });
        let fresh = null;
        if (structural) {
            fresh = this.comboPrices(
                parent,
                children.map((child) => ({ item: this.currentItem(child), attrs: this.attrRecords(child) }))
            );
        }
        children.forEach((child, i) => {
            const st = this.st(child);
            const swapped = (st.itemId || null) !== (child.combo_item_id?.id || null);
            if (swapped || structural) {
                const item = this.currentItem(child);
                if (swapped) {
                    child.note = "";
                    child.sv_extras = "";
                    child.customer_note = "";
                    child.excludedIngredientIds = null;
                }
                child.update({
                    product_id: item.product_id,
                    combo_item_id: item,
                    tax_ids: [["set", ...(item.product_id.taxes_id || [])]],
                    attribute_value_ids: [["set", ...this.attrRecords(child)]],
                });
                child.set_full_product_name?.();
            }
            const touchesExtras = swapped || this.isCustomizable(child);
            const { oldTotal: prevTotal, newTotal } = touchesExtras
                ? this.writeCustomization(child)
                : { oldTotal: 0, newTotal: 0 };
            if (fresh) {
                child.set_unit_price(fresh[i] + newTotal);
            } else if (touchesExtras) {
                child.set_unit_price(child.price_unit - prevTotal + newTotal);
            }
        });
    }

    applyDirectEntry(entry) {
        const line = entry.line;
        const st = this.st(line);
        const steps = this.stepsOf(line);
        let delta = 0;
        if (steps.length && JSON.stringify(st.values) !== JSON.stringify(st.initialValues)) {
            const oldProduct = line.product_id;
            const variantIds = steps.filter((s) => !s.noVariant).map((s) => st.values[s.id]);
            let variant = oldProduct;
            if (variantIds.length) {
                variant = this.pos._variantFromPayload(oldProduct, { attribute_value_ids: variantIds }) || oldProduct;
            }
            const noVariantExtra = (vals) =>
                steps
                    .filter((s) => s.noVariant)
                    .reduce((sum, s) => sum + (s.values.find((v) => v.id === vals[s.id])?.price_extra || 0), 0);
            const qty = line.get_quantity() || 1;
            const pricelist = this.order.pricelist_id;
            const variantDelta =
                variant === oldProduct ? 0 : variant.get_price(pricelist, qty, 0) - oldProduct.get_price(pricelist, qty, 0);
            const attrDelta = noVariantExtra(st.values) - noVariantExtra(st.initialValues);
            delta = variantDelta + attrDelta;
            line.update({
                product_id: variant,
                attribute_value_ids: [["set", ...this.attrRecords(line)]],
            });
            line.set_full_product_name?.();
            if (line.price_extra !== undefined) {
                line.price_extra = (line.price_extra || 0) + attrDelta;
            }
        }
        let extrasDelta = 0;
        if (this.isCustomizable(line)) {
            const { oldTotal, newTotal } = this.writeCustomization(line);
            extrasDelta = newTotal - oldTotal;
            if (extrasDelta && line.price_extra !== undefined) {
                line.price_extra = (line.price_extra || 0) + extrasDelta;
            }
        }
        if (delta || extrasDelta) {
            line.set_unit_price(line.price_unit + delta + extrasDelta);
        }
    }

    async save() {
        for (const entry of this.entries) {
            if (this.st(entry.line).remove) {
                continue;
            }
            const missing = [entry.line, ...entry.children.map((c) => c.line)].map((l) => this.firstMissing(l)).find(Boolean);
            if (missing) {
                this.state.error = missing;
                return;
            }
        }
        const errors = [];
        for (const entry of this.entries) {
            const st = this.st(entry.line);
            if (st.remove) {
                this.order.removeOrderline(entry.line);
                continue;
            }
            if (entry.children.length) {
                this.applyComboEntry(entry);
            } else {
                this.applyDirectEntry(entry);
            }
            if (st.qty !== entry.line.get_quantity()) {
                const isCombo = Boolean(entry.children.length);
                const result = entry.line.set_quantity(st.qty, isCombo);
                for (const child of entry.children) {
                    child.line.set_quantity(st.qty, true);
                }
                if (result !== true && result) {
                    errors.push(result);
                }
            }
        }
        this.props.close();
        if (errors.length) {
            this.dialog.add(AlertDialog, errors[0]);
        }
    }
}

export class EditOrderButton extends Component {
    static template = "sv_point_of_sale.EditOrderButton";
    static props = {};

    setup() {
        this.pos = usePos();
        this.dialog = useService("dialog");
    }

    get disabled() {
        const order = this.pos.get_order();
        return !order || order.finalized || !order.get_orderlines().length;
    }

    open() {
        if (!this.disabled) {
            this.dialog.add(EditOrderPopup);
        }
    }
}

patch(OrderTypeSelector, {
    components: { ...OrderTypeSelector.components, EditOrderButton },
});
