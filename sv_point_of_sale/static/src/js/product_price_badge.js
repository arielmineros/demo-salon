/** @odoo-module */

import { patch } from "@web/core/utils/patch";
import { useService } from "@web/core/utils/hooks";
import { ProductCard } from "@point_of_sale/app/generic_components/product_card/product_card";

patch(ProductCard.prototype, {
    setup() {
        super.setup();
        this.pos = useService("pos");
    },

    get formattedPrice() {
        return this.pos.getProductPriceFormatted(this.props.product);
    },
});
