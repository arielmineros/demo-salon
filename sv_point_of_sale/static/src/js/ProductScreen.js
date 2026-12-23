/** @odoo-module **/
import { patch } from "@web/core/utils/patch";
import { ProductScreen } from "@point_of_sale/app/screens/product_screen/product_screen";
import { useService } from "@web/core/utils/hooks";
import { AlertDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { _t } from "@web/core/l10n/translation";
import { validateProductStock } from "./recetas/receta_validation";


patch(ProductScreen.prototype, {
    setup() {
        super.setup();
        this.dialog = useService("dialog");
    },
    async addProductToOrder(product, ...args) {
        // Productos con control de inventario y sin receta. Los combos, los
        // servicios, los productos por peso, los que usan el selector por pasos
        // (se validan con la variante elegida, ver drink_picker.js) y los que
        // tienen receta (se validan por ingredientes, ver receta_validation.js)
        // no se restringen aquí.
        const issues = validateProductStock(this.pos, product, 1);
        if (issues.length > 0) {
            this.dialog.add(AlertDialog, {
                title: _t("Sin Stock"),
                body: _t(
                    "No se puede agregar '%s'.\nNo hay suficiente stock:\n\n%s",
                    product.display_name,
                    issues.join("\n")
                ),
                confirmLabel: _t("Aceptar"),
            });
            return;
        }

        await super.addProductToOrder(product, ...args);
    },
});
