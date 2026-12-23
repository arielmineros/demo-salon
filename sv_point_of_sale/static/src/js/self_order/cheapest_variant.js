/** @odoo-module */

import { patch } from "@web/core/utils/patch";
import { SelfOrder } from "@pos_self_order/app/self_order_service";

// En el kiosko, un producto con variantes (Papas Fritas: Pequeña, Mediana,
// Grande) se muestra con una sola tarjeta, y Odoo deja la primera variante
// que cargue, que puede ser la Mediana ($1.50). Se muestra la variante más
// barata que se pueda pedir, igual que en el POS.
patch(SelfOrder.prototype, {
    initData() {
        super.initData(...arguments);
        this._svUseCheapestVariantAsCard();
    },

    _svUseCheapestVariantAsCard() {
        const byTemplate = new Map();
        for (const product of this.models["product.product"].getAll()) {
            const tmplId = product.raw?.product_tmpl_id;
            if (tmplId === undefined || tmplId === null) {
                continue;
            }
            if (!byTemplate.has(tmplId)) {
                byTemplate.set(tmplId, []);
            }
            byTemplate.get(tmplId).push(product);
        }
        for (const [categId, list] of Object.entries(this.productByCategIds)) {
            if (categId === "0") {
                continue; // productos sin categoría: no se agrupan por variante
            }
            const seen = new Set();
            this.productByCategIds[categId] = list
                .map((card) => {
                    const variants = byTemplate.get(card.raw?.product_tmpl_id) || [];
                    if (variants.length < 2) {
                        return card;
                    }
                    const orderable = variants.filter((v) => v.self_order_available !== false);
                    if (!orderable.length) {
                        return card;
                    }
                    const cheapest = orderable.reduce((best, v) => (v.lst_price < best.lst_price ? v : best));
                    if (cheapest === card) {
                        return card;
                    }
                    // Mismo estado interno que tenía la tarjeta original
                    const flag = card.available_in_pos;
                    card.available_in_pos = cheapest.available_in_pos;
                    cheapest.available_in_pos = flag;
                    return cheapest;
                })
                .filter((card) => {
                    if (seen.has(card.id)) {
                        return false;
                    }
                    seen.add(card.id);
                    return true;
                });
        }
    },
});
