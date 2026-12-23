/** @odoo-module **/
import { FormController } from "@web/views/form/form_controller";
import { patch } from "@web/core/utils/patch";
import { onWillStart, onWillUnmount } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";

// Recarga el formulario abierto cuando un trabajo de queue_job termina de procesar su DTE.
patch(FormController.prototype, {
    setup() {
        super.setup(...arguments);
        const busService = useService("bus_service");
        const onRefresh = async (payload) => {
            const root = this.model.root;
            if (
                !root ||
                root.resModel !== payload.model ||
                !payload.ids.includes(root.resId) ||
                root.dirty
            ) {
                return;
            }
            await root.load();
        };
        onWillStart(() => busService.subscribe("sv_fe_refresh", onRefresh));
        onWillUnmount(() => busService.unsubscribe("sv_fe_refresh", onRefresh));
    },
});
