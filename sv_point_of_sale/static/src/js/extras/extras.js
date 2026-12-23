/** @odoo-module */
import { patch } from "@web/core/utils/patch";
import { PosStore } from "@point_of_sale/app/store/pos_store";

/** Extras configurados en el producto (Odoo: pestaña Punto de venta → Extras). */
export function getProductExtras(pos, product) {
    const model = pos.models["sv.product.extra"];
    if (!model || !product) {
        return [];
    }
    const tmplId = product.raw?.product_tmpl_id ?? product.product_tmpl_id?.id;
    return model
        .getAll()
        .filter((extra) => extra.tmpl_id === tmplId)
        .sort((a, b) => a.sequence - b.sequence || a.id - b.id);
}

export function extrasTotal(extras) {
    return extras.reduce((sum, extra) => sum + (extra.price || 0), 0);
}

/**
 * Extras elegidos en el selector: cada id de la lista es una unidad, así que
 * [7, 7, 9] son dos unidades del extra 7 y una del 9 (el mismo extra se repite).
 */
export function expandExtras(availableExtras, ids) {
    return ids.map((id) => availableExtras.find((extra) => extra.id === id)).filter(Boolean);
}

/**
 * Texto para la nota de la línea (cocina y ticket): "+ Extra queso, + 2 × Tocino".
 * Las unidades repetidas de un mismo extra se juntan en una sola entrada.
 */
export function extrasNote(extras) {
    const groups = new Map();
    for (const extra of extras) {
        const key = extra.id ?? extra.name;
        const group = groups.get(key);
        if (group) {
            group.qty += 1;
        } else {
            groups.set(key, { name: extra.name, qty: 1 });
        }
    }
    return [...groups.values()]
        .map(({ name, qty }) => (qty > 1 ? `+ ${qty} × ${name}` : `+ ${name}`))
        .join(", ");
}

/** JSON guardado en la línea; el servidor lo lee para descontar el stock. */
export function serializeExtras(extras) {
    return JSON.stringify(
        extras.map((extra) => ({
            id: extra.id,
            name: extra.name,
            price: extra.price,
            // raw: el ingrediente no es un producto del POS y su relación no se resuelve
            ingredient_id: extra.raw?.ingredient_id ?? extra.ingredient_id?.id ?? false,
            qty: extra.qty,
        }))
    );
}

export function parseLineExtras(line) {
    try {
        const data = JSON.parse(line.sv_extras || "[]");
        return Array.isArray(data) ? data : [];
    } catch {
        return [];
    }
}

patch(PosStore.prototype, {
    /**
     * El selector de ingredientes y extras deja aquí lo que debe llevar la
     * próxima línea de ese producto (nota, precio extra, extras). Se aplica al
     * crearla para que el POS no la junte con otra línea distinta.
     */
    async addLineToOrder(vals, order, opts = {}, configure = true) {
        const pending = this.pendingLineVals;
        if (pending) {
            const productId = typeof vals.product_id === "number" ? vals.product_id : vals.product_id?.id;
            if (productId === pending.productId) {
                Object.assign(vals, pending.vals);
                this.pendingLineVals = null;
            }
        }
        return super.addLineToOrder(vals, order, opts, configure);
    },
});
