/** @odoo-module **/
import { patch } from "@web/core/utils/patch";
import { ProductScreen } from "@point_of_sale/app/screens/product_screen/product_screen";
import { PosStore } from "@point_of_sale/app/store/pos_store";
import { AlertDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { _t } from "@web/core/l10n/translation";
import { rpc } from "@web/core/network/rpc";
import { setBomCacheRef } from "./receta_qty_display";
import { parseLineExtras } from "../extras/extras";

/**
 * bomCache: caché de recetas por sesión de POS.
 * Formato: { productId: [ { ingredient_id, ingredient_name, qty_per_unit, type, qty_available, virtual_available } ] }
 *
 * Se carga UNA SOLA VEZ al iniciar la sesión del POS y se refresca únicamente al pagar.
 * Compartido con receta_qty_display.js para actualizar el badge de porciones.
 */
const bomCache = {};
let bomCacheLoaded = false;

// Compartir referencia del bomCache con el módulo de display de porciones
setBomCacheRef(bomCache);

/**
 * Empaques de la receta que dependen del tipo de pedido (domo, bolsa...), aparte del
 * bomCache: no se pueden quitar ni cuentan para la validación de stock del POS.
 * Formato: { productId: [ { id, name, uso: "llevar" | "aqui" } ] }
 */
const empaqueCache = {};

// Tipo de pedido del POS -> uso de la línea de receta (igual que USO_POR_TIPO_PEDIDO en Python).
const USO_POR_TIPO_PEDIDO = { dine_in: "aqui", takeout: "llevar", delivery: "llevar" };

/** Empaques que lleva el producto según el tipo de pedido: [{id, name}]. */
export function getEmpaquesPedido(productId, orderType) {
    const uso = USO_POR_TIPO_PEDIDO[orderType || "dine_in"];
    return (empaqueCache[productId] || [])
        .filter((emp) => emp.uso === uso)
        .map((emp) => ({ id: emp.id, name: emp.name }));
}

async function loadEmpaqueData(pos) {
    try {
        const productIds = getPosProductIds(pos);
        if (!productIds.length) return;
        const data = await rpc("/web/dataset/call_kw", {
            model: "product.product",
            method: "get_pos_bom_empaques",
            args: [productIds],
            kwargs: {},
        });
        Object.keys(empaqueCache).forEach((k) => delete empaqueCache[k]);
        Object.assign(empaqueCache, data || {});
    } catch (e) {
        console.warn("[sv_pos_receta] No se pudieron cargar los empaques por tipo de pedido:", e);
    }
}

/**
 * True si el producto tiene receta (mrp.bom) en el caché de la sesión.
 */
export function hasRecipe(productId) {
    const bomLines = bomCache[productId];
    return Boolean(bomLines && bomLines.length);
}

/**
 * Valida el stock de un producto que lleva control de inventario pero no tiene
 * receta (Nuggets, Aros, Agua...). Devuelve una lista de avisos; vacía si se
 * puede agregar. Los productos con receta se validan por ingredientes en
 * validateRecipeIngredientsStock.
 */
export function validateProductStock(pos, product, addedQty = 1) {
    const config = pos && pos.config;
    if (!config || !config.is_restrict_product || !product) return [];
    if (product.type === "service" || product.type === "combo" || product.to_weight) return [];
    if (!product.is_storable || hasRecipe(product.id) || product.pos_step_picker) return [];

    const type = config.stock_type;
    let stock;
    if (type === "virtual_qty") {
        stock = product.virtual_available;
    } else if (type === "both") {
        stock = Math.min(product.qty_available, product.virtual_available);
    } else {
        stock = product.qty_available;
    }
    stock = stock || 0;

    const order = pos.get_order();
    const inOrder = order
        ? order
              .get_orderlines()
              .filter((line) => line.product_id.id === product.id)
              .reduce((sum, line) => sum + line.get_quantity(), 0)
        : 0;
    const remaining = Math.max(stock - inOrder, 0);
    if (remaining >= addedQty) return [];
    return [
        `• ${product.display_name}: necesita ${addedQty.toFixed(2)}, quedan ${remaining.toFixed(2)} ` +
            `(disponible ${stock.toFixed(2)}, ya en la orden ${inOrder.toFixed(2)})`,
    ];
}

/**
 * Ingredientes (no-servicio) de la receta de un producto, para mostrar en el
 * selector de ingredientes (ingredient_picker.js). [] si no tiene receta.
 */
export function getRecipeIngredients(productId) {
    const bomLines = bomCache[productId];
    if (!bomLines || !bomLines.length) return [];
    return bomLines
        .filter((ing) => ing.type !== "service")
        .map((ing) => ({ id: ing.ingredient_id, name: ing.ingredient_name }));
}

/**
 * Exclusión de ingredientes pendiente de aplicar al PRÓXIMO addProductToOrder
 * del mismo producto. La fija ingredient_picker.js (patch que se carga
 * después, por eso corre primero) justo antes de llamar a super(), y la lee
 * el Paso 2 de validateRecipeIngredientsStock más abajo en la cadena.
 */
export const pendingIngredientExclusion = { productId: null, excludedIds: null, extras: null };

/**
 * Stock de los ingredientes de los extras (Odoo: Extras del producto), por id
 * de extra: { ingredient_id, ingredient_name, qty, qty_available, virtual_available }.
 * Se carga junto con las recetas al abrir el POS.
 */
const extrasStockCache = {};

function ingredientStockData(extraId) {
    const data = extrasStockCache[extraId];
    if (!data) return null;
    return {
        ingredient_id: data.ingredient_id,
        ingredient_name: data.ingredient_name,
        qty_available: data.qty_available,
        virtual_available: data.virtual_available,
        qty_per_unit: data.qty,
    };
}

/**
 * Obtiene los IDs de todos los productos cargados en la sesión del POS.
 */
function getPosProductIds(pos) {
    if (!pos || !pos.models || !pos.models["product.product"]) return [];
    const products = pos.models["product.product"];
    if (typeof products.getAll === "function") return products.getAll().map(p => p.id);
    if (Array.isArray(products.records)) return products.records.map(p => p.id);
    if (Array.isArray(products)) return products.map(p => p && p.id).filter(Boolean);
    return [];
}

/**
 * Obtiene la ubicación de origen del punto de venta (picking type location).
 * Esto permite validar el stock de la bodega correcta para cada POS:
 * Bar Americano, Bar Piscina y Cafe La Terraza pueden tener bodegas distintas.
 */
function getPosLocationId(pos) {
    const config = pos.config;
    if (!config || !config.picking_type_id) return null;
    // pos_location_src_id es una copia entera (no-relacional) de
    // default_location_src_id, agregada porque stock.location no es un
    // modelo cargado al POS y el Many2one original llega undefined.
    return config.picking_type_id.pos_location_src_id || null;
}

/**
 * Carga las recetas del servidor via RPC para todos los productos del POS.
 * Solo se ejecuta si el caché está vacío o se fuerza el refresco (forceFresh=true).
 * Pasa la ubicación del POS para obtener el stock correcto por bodega.
 */
async function loadBomData(pos, forceFresh = false) {
    if (bomCacheLoaded && !forceFresh) return; // Ya está cargado, no hace falta otra petición
    try {
        const productIds = getPosProductIds(pos);
        if (!productIds.length) return;

        const locationId = getPosLocationId(pos);

        const bomData = await rpc("/web/dataset/call_kw", {
            model: "product.product",
            method: "get_pos_bom_data",
            args: [productIds],
            kwargs: { location_id: locationId },
        });

        // Stock de los ingredientes de los extras (si el modelo existe)
        try {
            const extrasStock = await rpc("/web/dataset/call_kw", {
                model: "sv.product.extra",
                method: "get_pos_extras_stock",
                args: [],
                kwargs: { config_id: pos.config.id },
            });
            Object.keys(extrasStockCache).forEach(k => delete extrasStockCache[k]);
            Object.assign(extrasStockCache, extrasStock || {});
        } catch (e) {
            console.warn("[sv_pos_receta] No se pudo cargar el stock de los extras:", e);
        }

        // Limpiar el caché anterior y recargar
        Object.keys(bomCache).forEach(k => delete bomCache[k]);
        Object.assign(bomCache, bomData || {});
        bomCacheLoaded = true;
        // Notificar al módulo de display de porciones que el caché se actualizó
        setBomCacheRef(bomCache);
    } catch (e) {
        console.warn("[sv_pos_receta] Error cargando datos de recetas:", e);
    }
}

/**
 * Obtiene el stock disponible del ingrediente según el tipo de stock configurado en el POS.
 * Prioriza los datos del caché (que ya vienen filtrados por ubicación del POS).
 */
function getIngredientStock(config, ingData) {
    const type = config ? config.stock_type : "qty_on_hand";
    const qtyAvailable = ingData.qty_available || 0;
    const virtualAvailable = ingData.virtual_available || 0;

    if (type === "virtual_qty") return virtualAvailable;
    if (type === "both") return Math.min(qtyAvailable, virtualAvailable);
    return qtyAvailable;
}

/**
 * Valida el stock acumulado de ingredientes para la orden actual + nuevo producto.
 * - Acumula lo que ya está en la orden (líneas existentes).
 * - Suma la nueva unidad del producto que se intenta agregar.
 * - Si el stock disponible es insuficiente para algún ingrediente, retorna los errores.
 * - Si el producto no tiene receta → siempre permitido.
 * - Si se pasa targetProduct (se está agregando un producto puntual), solo se
 *   reportan faltantes de ingredientes que ESE producto necesita, aunque la
 *   orden ya tenga acumulado un faltante de otro ingrediente de otro producto.
 *   Sin targetProduct (validación previa al pago) se revisa la orden completa.
 */
export function validateRecipeIngredientsStock(pos, targetProduct = null, addedQty = 1, excludedIngredientIds = null) {
    const config = pos.config;

    // Si la restricción está desactivada en la config del POS, no bloquear
    if (config && config.is_restrict_product === false) return [];

    const order = pos.get_order();
    if (!order) return [];

    // Mapa de acumulación: { ingredientId: { name, requiredQty, ingData } }
    const ingredientRequirements = {};

    // --- Paso 1: Acumular ingredientes de lo que ya está en la orden ---
    const lines = order.get_orderlines ? order.get_orderlines() : [];
    for (const line of lines) {
        const prod = line.product_id;
        if (!prod) continue;
        const bomLines = bomCache[prod.id];
        if (!bomLines || !bomLines.length) continue; // Producto sin receta: ignorar

        const lineQty = line.get_quantity ? line.get_quantity() : (line.qty || 0);
        for (const ing of bomLines) {
            if (ing.type === "service") continue; // Servicios no tienen stock físico
            const ingId = ing.ingredient_id;
            // Ingrediente quitado por el cliente en esta línea (selector de
            // ingredientes): no consume stock ni cuenta como requerido.
            if (line.excludedIngredientIds && line.excludedIngredientIds.has(ingId)) continue;
            if (!ingredientRequirements[ingId]) {
                ingredientRequirements[ingId] = { name: ing.ingredient_name, requiredQty: 0, ingData: ing };
            }
            ingredientRequirements[ingId].requiredQty += ing.qty_per_unit * lineQty;
        }
    }

    // --- Extras de las líneas de la orden (extra queso, tocino...) ---
    for (const line of lines) {
        if (!line.sv_extras) continue;
        const lineQty = line.get_quantity ? line.get_quantity() : (line.qty || 0);
        for (const extra of parseLineExtras(line)) {
            const data = ingredientStockData(extra.id);
            if (!data) continue;
            const ingId = data.ingredient_id;
            if (!ingredientRequirements[ingId]) {
                ingredientRequirements[ingId] = { name: data.ingredient_name, requiredQty: 0, ingData: data };
            }
            ingredientRequirements[ingId].requiredQty += data.qty_per_unit * lineQty;
        }
    }

    // --- Paso 2: Sumar lo que requeriría el nuevo producto ---
    // targetIngredientIds acota el aviso a los ingredientes que el producto
    // que se está agregando realmente usa (ver Paso 3): si otro producto ya
    // en la orden le falta un ingrediente que el nuevo producto no necesita
    // para nada, eso no debe bloquear ni aparecer en su mensaje.
    let targetIngredientIds = null;
    if (targetProduct) {
        const bomLines = bomCache[targetProduct.id] || [];
        const pendingExtras =
            pendingIngredientExclusion.productId === targetProduct.id
                ? pendingIngredientExclusion.extras || []
                : [];
        if (!bomLines.length && !pendingExtras.length) {
            // Sin receta ni extras → no bloquear
            return [];
        }
        targetIngredientIds = new Set();
        // Extras que el cliente marcó para este producto: consumen su ingrediente
        for (const extra of pendingExtras) {
            const data = ingredientStockData(extra.id);
            if (!data) continue;
            const ingId = data.ingredient_id;
            targetIngredientIds.add(String(ingId));
            if (!ingredientRequirements[ingId]) {
                ingredientRequirements[ingId] = { name: data.ingredient_name, requiredQty: 0, ingData: data };
            }
            ingredientRequirements[ingId].requiredQty += data.qty_per_unit * addedQty;
            ingredientRequirements[ingId].targetQty =
                (ingredientRequirements[ingId].targetQty || 0) + data.qty_per_unit * addedQty;
        }
        for (const ing of bomLines) {
            if (ing.type === "service") continue;
            const ingId = ing.ingredient_id;
            if (excludedIngredientIds && excludedIngredientIds.has(ingId)) continue;
            targetIngredientIds.add(String(ingId));
            if (!ingredientRequirements[ingId]) {
                ingredientRequirements[ingId] = { name: ing.ingredient_name, requiredQty: 0, ingData: ing };
            }
            ingredientRequirements[ingId].requiredQty += ing.qty_per_unit * addedQty;
            // Lo que necesita solo este producto, para explicarlo en el aviso.
            ingredientRequirements[ingId].targetQty =
                (ingredientRequirements[ingId].targetQty || 0) + ing.qty_per_unit * addedQty;
        }
    }

    // --- Paso 3: Comparar requerimiento acumulado vs stock disponible ---
    const issues = [];
    for (const ingId of Object.keys(ingredientRequirements)) {
        // Si se está agregando un producto puntual, ignorar faltantes de
        // ingredientes que no le pertenecen a ese producto (aunque los deba
        // otro producto que ya estaba en la orden).
        if (targetIngredientIds && !targetIngredientIds.has(String(ingId))) continue;

        const req = ingredientRequirements[ingId];
        const stockAvailable = getIngredientStock(config, req.ingData);
        if (stockAvailable < req.requiredQty) {
            if (req.targetQty !== undefined) {
                // Producto puntual: cuánto necesita él, cuánto queda y cuánto
                // ya está comprometido por lo que hay en la orden.
                const inOrder = req.requiredQty - req.targetQty;
                const remaining = Math.max(stockAvailable - inOrder, 0);
                issues.push(
                    `• ${req.name}: necesita ${req.targetQty.toFixed(2)}, quedan ${remaining.toFixed(2)} ` +
                    `(disponible ${stockAvailable.toFixed(2)}, ya en la orden ${inOrder.toFixed(2)})`
                );
            } else {
                issues.push(
                    `• ${req.name}: necesario ${req.requiredQty.toFixed(2)}, disponible ${stockAvailable.toFixed(2)}`
                );
            }
        }
    }

    return issues;
}

// ============================================================
// Patch PosStore: cargar recetas al iniciar sesión
// ============================================================
patch(PosStore.prototype, {
    async setup() {
        await super.setup(...arguments);
        // Cargar recetas UNA VEZ al abrir el POS (sin lag en clicks posteriores)
        await loadBomData(this, true);
        await loadEmpaqueData(this);
    },

    async pay() {
        // Al pagar: refrescar el stock del servidor antes de la validación final
        await loadBomData(this, true);
        const issues = validateRecipeIngredientsStock(this);
        if (issues.length > 0) {
            this.dialog.add(AlertDialog, {
                title: _t("Stock Insuficiente de Ingredientes"),
                body: _t(
                    "No se puede procesar el pago. Falta stock para preparar los siguientes ingredientes:\n\n%s",
                    issues.join("\n")
                ),
                confirmLabel: _t("Aceptar"),
            });
            return;
        }
        return super.pay();
    },
});

// ============================================================
// Patch ProductScreen: validar en cada click de producto
// ============================================================
patch(ProductScreen.prototype, {
    async addProductToOrder(product, ...args) {
        if (!product) return await super.addProductToOrder(product, ...args);

        // Verificar si el producto tiene receta en el caché. Los productos con
        // selector por pasos se validan después, con la variante elegida en el
        // popup (ver drink_picker.js): la tarjeta solo representa a una variante.
        const hasPendingExtras =
            pendingIngredientExclusion.productId === product.id &&
            (pendingIngredientExclusion.extras || []).length > 0;
        const bomLines = product.pos_step_picker ? null : bomCache[product.id];
        if ((bomLines && bomLines.length > 0) || hasPendingExtras) {
            const excluded =
                pendingIngredientExclusion.productId === product.id
                    ? pendingIngredientExclusion.excludedIds
                    : null;

            // Validar el stock ACUMULADO (lo que ya está en la orden + la nueva unidad)
            // Nota: se usa el caché local para evitar lag en cada click.
            // El stock del caché fue cargado al inicio de sesión desde la bodega del POS.
            const issues = validateRecipeIngredientsStock(this.pos, product, 1, excluded);
            if (issues.length > 0) {
                this.dialog.add(AlertDialog, {
                    title: _t("Sin Stock de Ingredientes"),
                    body: _t(
                        "No se puede agregar '%s'.\nNo hay suficiente stock para prepararlo:\n\n%s",
                        product.display_name,
                        issues.join("\n")
                    ),
                    confirmLabel: _t("Aceptar"),
                });
                return; // Bloquear: no agregar el producto
            }
        }

        return await super.addProductToOrder(product, ...args);
    },
});
