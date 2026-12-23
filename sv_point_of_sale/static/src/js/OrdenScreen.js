/** @odoo-module */
import { PosStore } from "@point_of_sale/app/store/pos_store";
import { patch } from "@web/core/utils/patch";
import { AlertDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { _t } from "@web/core/l10n/translation";
import { hasRecipe } from "./recetas/receta_validation";


patch(PosStore.prototype, {
    async pay() {
        const config = this.config;

        if (config.is_restrict_product) {
            const type = config.stock_type;
            const productsWithIssues = [];

            for (const line of this.get_order().get_orderlines()) {
                const product = line.product_id;

                // Servicios, productos por peso y combos no se restringen aquí:
                // un combo nunca tiene stock propio (qty_available siempre es 0),
                // por eso bloquearía SIEMPRE el pago. El stock real de sus
                // componentes ya se valida por receta en receta_validation.js
                // (cada línea hija del combo sí tiene bomCache).
                if (product.type === "service" || product.type === "combo" || product.to_weight) {
                    continue;
                }
                // Sin control de inventario y sin receta: qty_available siempre
                // es 0 y bloquearía siempre el pago.
                if (!product.is_storable && !hasRecipe(product.id)) {
                    continue;
                }

                let stockAvailable = 0;
                let stockName = "";

                if (type === "virtual_qty") {
                    stockAvailable = product.virtual_available;
                    stockName = "Cantidad virtual";
                } else if (type === "both") {
                    stockAvailable = Math.min(
                        product.qty_available,
                        product.virtual_available
                    );
                    stockName = "Cantidad disponible";
                } else {
                    stockAvailable = product.qty_available;
                    stockName = "Cantidad disponible";
                }

                if (stockAvailable <= 0 || line.qty > stockAvailable) {
                    productsWithIssues.push(
                        `• ${product.display_name}: necesita ${Number(line.qty).toFixed(2)}, ` +
                        `${stockName.toLowerCase()} ${Math.max(stockAvailable, 0).toFixed(2)}`
                    );
                }
            }

            if (productsWithIssues.length > 0) {
                this.dialog.add(AlertDialog, {
                    body: _t(
                        "No se puede procesar el pago:\n\n%s",
                        productsWithIssues.join("\n")
                    ),
                    confirmLabel: _t("Aceptar"),
                });
                return;
            }
        }

        return super.pay();
    },
});