import { ProductScreen } from "@point_of_sale/app/screens/product_screen/product_screen";
import { PartnerList } from "@point_of_sale/app/screens/partner_list/partner_list";
import { patch } from "@web/core/utils/patch";
import { onMounted } from "@odoo/owl";

patch(ProductScreen.prototype, {
    setup() {
        super.setup();

        onMounted(async () => {
            setTimeout(async () => {
                try {
                    const loadedPartners = this.pos.models["res.partner"].getAll().length;
                    //console.log(`🔹 Partners actualmente cargados: ${loadedPartners}`);

                    if (loadedPartners < 30) {
                        const partners = await PartnerList.prototype.getNewPartners.call(this);
                        //console.log(`🔹 Cargando ${partners.length} partners...`);
                    } else {
                        ///console.log(`🔹 Ya hay ${loadedPartners} partners cargados, no se recargan`);
                    }
                } catch (err) {
                    console.error("❌ Error llamando getNewPartners:", err);
                }

                const currentOrder = this.pos.get_order();
                const partner = currentOrder.get_partner();
                if (!partner) {
                    this.pos.selectPartner();
                }
            }, 100);
        });
    },
});
