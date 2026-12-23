/** @odoo-module **/

/**
 * receta_qty_display.js
 *
 * Calcula y expone cuántos platos/porciones se pueden preparar de un producto
 * con receta, basándose en el stock disponible de sus ingredientes (bomCache).
 */

import { patch } from "@web/core/utils/patch";
import { ProductCard } from "@point_of_sale/app/generic_components/product_card/product_card";

// Referencia al bomCache compartida desde receta_validation.js
let _bomCache = null;

/**
 * Llamado desde receta_validation.js para compartir la referencia al bomCache.
 */
export function setBomCacheRef(cache) {
    _bomCache = cache;
}

/**
 * Calcula cuántos platos de un producto se pueden preparar dado el stock
 * disponible de sus ingredientes (ingrediente más limitante).
 *
 * @param {Object} product - El producto del POS
 * @param {Object} config  - La configuración del POS (pos.config)
 * @returns {number|null}  - Porciones posibles, o null si no tiene receta
 */
export function getRecipePortions(product, config) {
    if (!_bomCache || !product) return null;

    const bomLines = _bomCache[product.id];
    if (!bomLines || !bomLines.length) return null; // Sin receta: no mostrar badge

    const stockType = config ? config.stock_type : "qty_on_hand";
    let minPortions = Infinity;

    for (const ing of bomLines) {
        if (ing.type === "service") continue;

        const qtyAvailable = ing.qty_available || 0;
        const virtualAvailable = ing.virtual_available || 0;

        let stock;
        if (stockType === "virtual_qty") {
            stock = virtualAvailable;
        } else if (stockType === "both") {
            stock = Math.min(qtyAvailable, virtualAvailable);
        } else {
            stock = qtyAvailable;
        }

        const qtyPerUnit = ing.qty_per_unit;
        if (qtyPerUnit <= 0) continue;

        const portions = Math.floor(stock / qtyPerUnit);
        if (portions < minPortions) {
            minPortions = portions;
        }
    }

    return minPortions === Infinity ? null : minPortions;
}

/**
 * Variantes del mismo producto (plantilla) que hay en el POS.
 */
export function getSameTemplateVariants(pos, product) {
    const tmplId = product.raw?.product_tmpl_id ?? product.product_tmpl_id?.id;
    if (tmplId === undefined || tmplId === null) return [product];
    return pos.models["product.product"]
        .getAll()
        .filter((p) => (p.raw?.product_tmpl_id ?? p.product_tmpl_id?.id) === tmplId);
}

/**
 * Unidades que se pueden vender de un producto según su stock: porciones por
 * receta, o la cantidad del producto si lleva control de inventario.
 * null = sin control de stock (siempre disponible).
 */
export function getAvailableUnits(product, config) {
    const portions = getRecipePortions(product, config);
    if (portions !== null) return portions;
    if (!product || !product.is_storable) return null;
    const type = config ? config.stock_type : "qty_on_hand";
    if (type === "virtual_qty") return product.virtual_available;
    if (type === "both") return Math.min(product.qty_available, product.virtual_available);
    return product.qty_available;
}

/**
 * True si el producto no se puede vender porque no alcanza el stock. Para los
 * productos con selector por pasos, solo cuando todas sus variantes están agotadas.
 */
export function isProductSoldOut(pos, product) {
    const config = pos && pos.config;
    if (!config || !config.is_restrict_product || !product) return false;
    if (product.type === "combo" || product.type === "service" || product.to_weight) return false;
    const variants = product.pos_step_picker ? getSameTemplateVariants(pos, product) : [product];
    if (!variants.length) return false;
    return variants.every((variant) => {
        const units = getAvailableUnits(variant, config);
        return units !== null && units <= 0;
    });
}

/**
 * Indica si algún ingrediente de la receta está en o por debajo de su stock
 * mínimo configurado (Reglas de Reabastecimiento), aunque todavía alcance
 * para preparar más unidades. Sirve para avisar "conviene reabastecer"
 * antes de que el producto se quede realmente sin stock.
 *
 * @returns {string|null} - Nombre del primer ingrediente bajo mínimo, o null.
 */
export function getRecipeLowStockIngredient(product) {
    if (!_bomCache || !product) return null;

    const bomLines = _bomCache[product.id];
    if (!bomLines || !bomLines.length) return null;

    for (const ing of bomLines) {
        if (ing.type === "service") continue;
        if (!ing.min_qty) continue; // Sin regla de reabastecimiento configurada
        if ((ing.qty_available || 0) <= ing.min_qty) {
            return ing.ingredient_name;
        }
    }
    return null;
}

/**
 * Patch de ProductCard.
 * Se definen solo getters en el prototipo (NO se llama a ningún hook de Owl).
 * El acceso a `this.env.services.pos` es seguro desde cualquier componente Owl.
 */
patch(ProductCard.prototype, {
    /**
     * Cuántas porciones se pueden preparar con la receta del producto.
     * Retorna null si el producto no tiene receta (no se muestra badge).
     */
    get recipePortions() {
        const product = this.props && this.props.product;
        if (!product) return null;
        const config = this.env && this.env.services && this.env.services.pos
            ? this.env.services.pos.config
            : null;
        return getRecipePortions(product, config);
    },

    /**
     * Clase CSS del badge según la cantidad de porciones.
     */
    get recipePortionsClass() {
        const portions = this.recipePortions;
        if (portions === null) return "";
        return portions <= 0 ? "display_qty not-available" : "display_qty";
    },

    /**
     * True si el producto está agotado (se marca en la tarjeta).
     */
    get svSoldOut() {
        const product = this.props && this.props.product;
        const pos = this.env && this.env.services && this.env.services.pos;
        return Boolean(product && pos && isProductSoldOut(pos, product));
    },

    /**
     * Nombre del ingrediente bajo su stock mínimo, o null si todos están bien.
     */
    get recipeLowStockIngredient() {
        const product = this.props && this.props.product;
        if (!product) return null;
        return getRecipeLowStockIngredient(product);
    },
});
