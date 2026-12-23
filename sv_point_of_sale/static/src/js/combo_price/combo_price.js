/** @odoo-module */
import { patch } from "@web/core/utils/patch";
import { formatCurrency } from "@web/core/currency";
import { parseLineExtras, extrasNote } from "../extras/extras";
import { Orderline } from "@point_of_sale/app/generic_components/orderline/orderline";
import { PosOrderline } from "@point_of_sale/app/models/pos_order_line";

// Los extras viajan en los datos de la línea; el componente Orderline valida
// la forma de sus props y rechazaría las claves nuevas.
Orderline.props.line.shape.svExtras = { type: Array, optional: true };
Orderline.props.line.shape.svExtrasAmount = { type: Number, optional: true };

// La línea del combo marca $0.00 porque el precio va repartido en sus componentes.
// Se muestra el total del combo (la línea más sus componentes) en la línea padre.
patch(PosOrderline.prototype, {
    getDisplayData() {
        const data = super.getDisplayData(...arguments);
        // Extras con su precio, para mostrarlos en el ticket electrónico.
        data.svExtras = parseLineExtras(this);
        data.svExtrasAmount = data.svExtras.reduce((sum, e) => sum + (e.price || 0), 0) * (this.qty || 1);
        if (data.svExtras.length && data.customerNote === extrasNote(data.svExtras)) {
            data.customerNote = "";
        }
        // Los componentes de un combo salen en $0.00: el precio va en la línea del combo.
        if (this.combo_parent_id) {
            const zero = formatCurrency(0, this.currency?.id ?? this.currency);
            data.price = zero;
            data.unitPrice = zero;
        }
        try {
            const children = this.combo_line_ids ? [...this.combo_line_ids] : [];
            if (children.length) {
                const total = children.reduce(
                    (sum, l) => sum + (l.get_display_price()),
                    this.get_display_price()
                );
                data.price = formatCurrency(total, this.currency?.id ?? this.currency);
                data.unitPrice = formatCurrency(total / (this.qty || 1), this.currency?.id ?? this.currency);
            }
        } catch (e) {
            // si algo cambia entre versiones, se deja el valor original
        }
        return data;
    },
});
