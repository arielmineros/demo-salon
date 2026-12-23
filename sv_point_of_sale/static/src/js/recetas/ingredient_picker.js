/** @odoo-module */
import { patch } from "@web/core/utils/patch";
import { ProductScreen } from "@point_of_sale/app/screens/product_screen/product_screen";
import { makeAwaitable } from "@point_of_sale/app/store/make_awaitable_dialog";
import { IngredientPickerPopup } from "./ingredient_picker_popup";
import { getEmpaquesPedido, getRecipeIngredients, pendingIngredientExclusion } from "./receta_validation";
import { expandExtras, extrasNote, extrasTotal, getProductExtras, serializeExtras } from "../extras/extras";

// Categoría de POS a la que se le ofrece elegir/quitar ingredientes antes de
// agregarla a la orden. Solo aplica a productos con receta (mrp.bom) real.
// Los productos con extras configurados (Odoo: pestaña Punto de venta) abren
// el selector sin importar la categoría.
const CUSTOMIZABLE_CATEGORY = "Hamburguesas";

function getCategoryName(product) {
    const posCateg = product.pos_categ_ids?.at(-1);
    return posCateg?.name || product.categ_id?.name || "";
}

// Los nombres de categoría cambian entre bases (HAMBURGUESAS / Hamburguesas): se comparan sin distinguir mayúsculas.
function sameName(a, b) {
    return (a || "").trim().toLowerCase() === b.toLowerCase();
}

/** Las hamburguesas siempre abren el selector: ahí también se pregunta si se parte en porciones. */
export function isBurger(product) {
    return sameName(getCategoryName(product), CUSTOMIZABLE_CATEGORY);
}

// Bebidas que se preparan con hielo: se excluyen las envasadas y las calientes.
// En producción las bebidas se dividen por tamaño (BEBIDAS NORMALES, MEDIANAS, GRANDES, LATA): cuenta cualquier categoría que empiece por "Bebidas".
const DRINK_CATEGORY = /^bebidas(\s|$)/i;
const NO_ICE_CATEGORY = /lata/i;
const NO_ICE_DRINK = /lata|botella|aqua|litro|caf[eé]|leche/i;

/** Las bebidas con hielo preguntan "con hielo / sin hielo" en el mismo selector. */
export function isIceDrink(product) {
    const category = getCategoryName(product).trim();
    return (
        DRINK_CATEGORY.test(category) &&
        !NO_ICE_CATEGORY.test(category) &&
        !NO_ICE_DRINK.test(product.display_name || product.name || "")
    );
}

/** Empaques del tipo de pedido (bolsa, domo... para llevar): se muestran bloqueados, solo informativos. */
function pickerEmpaques(pos, product) {
    return isIceDrink(product) ? [] : getEmpaquesPedido(product.id, pos.get_order()?.sv_order_type);
}

export function isCustomizableProduct(pos, product) {
    if (getProductExtras(pos, product).length > 0) {
        return true;
    }
    return isBurger(product) || isIceDrink(product);
}

/** "Sin: Cebolla; + Extra queso; Partir en 2 porciones" a partir de lo elegido en el selector. */
export function buildNote(ingredients, excludedIds, extras, portions = 1, ice = "") {
    const parts = [];
    const excludedNames = ingredients.filter((ing) => excludedIds.includes(ing.id)).map((ing) => ing.name);
    if (excludedNames.length) {
        parts.push(`Sin: ${excludedNames.join(", ")}`);
    }
    if (extras.length) {
        parts.push(extrasNote(extras));
    }
    if (portions > 1) {
        parts.push(`Partir en ${portions} porciones`);
    }
    if (ice) {
        parts.push(ice);
    }
    return parts.join("; ");
}

/** Hamburguesa elegida dentro de un combo: el selector se abre con la línea ya creada. */
async function applyIngredientChoice(pos, dialog, line) {
    const product = line.product_id;
    const ingredients = getRecipeIngredients(product.id);
    const availableExtras = getProductExtras(pos, product);
    const payload = await makeAwaitable(dialog, IngredientPickerPopup, {
        product,
        ingredients,
        empaques: pickerEmpaques(pos, product),
        extras: availableExtras,
        askPortions: isBurger(product),
        askIce: isIceDrink(product),
    });
    if (!payload) {
        return;
    }
    const chosenExtras = expandExtras(availableExtras, payload.extras);
    const portions = payload.portions || 1;
    const ice = payload.ice || "";
    if (!payload.excluded.length && !chosenExtras.length && portions === 1 && !ice) {
        return;
    }
    if (payload.excluded.length) {
        line.excludedIngredientIds = new Set(payload.excluded);
    }
    const noteText = buildNote(ingredients, payload.excluded, chosenExtras, portions, ice);
    line.note = line.note ? `${line.note}; ${noteText}` : noteText;
    if (chosenExtras.length) {
        // En un combo el precio de la línea lo fija el combo: el extra se suma encima.
        line.set_unit_price(line.price_unit + extrasTotal(chosenExtras));
        line.sv_extras = serializeExtras(chosenExtras);
        line.customer_note = extrasNote(chosenExtras);
    }
}

// Este patch se carga DESPUÉS de recetas/receta_validation.js en el manifest,
// así que es la capa más externa: corre primero, antes de la validación de
// stock por receta y del control de stock por unidad (ProductScreen.js).
patch(ProductScreen.prototype, {
    async addProductToOrder(product, ...args) {
        // Caso 1: se hace click directo en un producto personalizable (no dentro
        // de un combo). Se pregunta ANTES de agregar, así la validación de stock
        // (capa interna) ya conoce los ingredientes que se excluyen y los extras.
        const isDirect = isCustomizableProduct(this.pos, product);
        let directExcludedIds = [];
        if (isDirect) {
            const ingredients = getRecipeIngredients(product.id);
            const availableExtras = getProductExtras(this.pos, product);
            const payload = await makeAwaitable(this.dialog, IngredientPickerPopup, {
                product,
                ingredients,
                empaques: pickerEmpaques(this.pos, product),
                extras: availableExtras,
                askPortions: isBurger(product),
                askIce: isIceDrink(product),
            });
            if (payload === undefined) {
                // Cerrado sin confirmar: no se agrega nada.
                return;
            }
            directExcludedIds = payload.excluded;
            const chosenExtras = expandExtras(availableExtras, payload.extras);
            pendingIngredientExclusion.productId = product.id;
            pendingIngredientExclusion.excludedIds = new Set(directExcludedIds);
            pendingIngredientExclusion.extras = chosenExtras;

            // Lo elegido viaja con la línea al crearla (nota, extras y precio
            // extra): así no se junta con otra línea igual pero sin personalizar.
            const portions = payload.portions || 1;
            const ice = payload.ice || "";
            if (directExcludedIds.length || chosenExtras.length || portions > 1 || ice) {
                const lineVals = { note: buildNote(ingredients, directExcludedIds, chosenExtras, portions, ice) };
                if (chosenExtras.length) {
                    lineVals.price_extra = extrasTotal(chosenExtras);
                    lineVals.sv_extras = serializeExtras(chosenExtras);
                    lineVals.customer_note = extrasNote(chosenExtras);
                }
                this.pos.pendingLineVals = { productId: product.id, vals: lineVals };
            }
        }

        const order = this.pos.get_order();
        const qtyBefore = new Map(order.get_orderlines().map((l) => [l.uuid, l.get_quantity()]));

        let result;
        try {
            result = await super.addProductToOrder(product, ...args);
        } finally {
            if (isDirect) {
                pendingIngredientExclusion.productId = null;
                pendingIngredientExclusion.excludedIds = null;
                pendingIngredientExclusion.extras = null;
                this.pos.pendingLineVals = null;
            }
        }

        // Líneas que efectivamente cambiaron con este click: nuevas, o con
        // cantidad incrementada. Cubre tanto el agregado directo como las
        // líneas hijas que deja un combo (Elige tu Hamburguesa) recién
        // confirmado — Odoo arma esas líneas adentro de
        // super.addProductToOrder(), sin pasar por acá.
        const changedLines = order.get_orderlines().filter((line) => {
            const prevQty = qtyBefore.get(line.uuid);
            return prevQty === undefined || line.get_quantity() > prevQty;
        });

        for (const line of changedLines) {
            if (!isCustomizableProduct(this.pos, line.product_id)) {
                continue;
            }
            if (isDirect && line.product_id.id === product.id) {
                // Caso 1 (agregado directo): ya se preguntó arriba; la nota, el
                // precio y los extras entraron al crear la línea.
                if (directExcludedIds.length && !line.excludedIngredientIds) {
                    line.excludedIngredientIds = new Set(directExcludedIds);
                }
                // Combo: Odoo calcula el precio de la línea padre como precio del combo + extra,
                // pero el precio del combo ya va repartido en sus componentes. En el padre
                // solo debe quedar el extra.
                if (line.combo_line_ids?.length && line.price_extra) {
                    line.set_unit_price(line.price_extra);
                }
                continue;
            }
            // Caso 2: producto elegido DENTRO de un combo. El chequeo de stock
            // del combo ya corrió (combo_stock_validation.js) sin conocer esta
            // elección, pero la validación acumulada al pagar sí la respeta
            // (receta_validation.js lee line.excludedIngredientIds y los extras
            // de cualquier línea del pedido).
            if (!line.excludedIngredientIds && !line.sv_extras) {
                await applyIngredientChoice(this.pos, this.dialog, line);
            }
        }

        return result;
    },
});
