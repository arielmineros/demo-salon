/** @odoo-module */

import { TicketScreen } from "@point_of_sale/app/screens/ticket_screen/ticket_screen";
import { patch } from "@web/core/utils/patch";
import { _t } from "@web/core/l10n/translation";
import { AlertDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { supervisorAutoriza } from "./supervisor_pin/supervisor_pin";

patch(TicketScreen.prototype, {
    async onDoRefund() {
        const allowed_ids = this.pos.config.administrador_caja || [];
        const cashier = this.pos.get_cashier();

        if (allowed_ids.length > 0 && !allowed_ids.includes(cashier.id)) {
            await this.dialog.add(AlertDialog, {
                title: _t("Acceso Denegado"),
                body: _t("No tienes permiso para realizar devoluciones."),
            });
            return;
        }

        // La devolución la autoriza un supervisor con su PIN.
        if (!(await supervisorAutoriza(this.pos, this.dialog, this.env.services.notification))) {
            return;
        }

        return super.onDoRefund(...arguments);
    }
});
