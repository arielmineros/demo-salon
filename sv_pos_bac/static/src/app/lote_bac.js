/** @odoo-module */
// Consulta y cierre de lote BAC desde el menú del POS, y cierre de lote automático al cerrar la caja.

import { _t } from "@web/core/l10n/translation";
import { patch } from "@web/core/utils/patch";
import { Navbar } from "@point_of_sale/app/navbar/navbar";
import { ClosePosPopup } from "@point_of_sale/app/navbar/closing_popup/closing_popup";
import { ask } from "@point_of_sale/app/store/make_awaitable_dialog";
import { AlertDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { bacMetodosDeCaja, bacOperacionLote } from "./bac_tm_client";

patch(Navbar.prototype, {
    get bacMetodos() {
        return bacMetodosDeCaja(this.pos);
    },

    async bacConsultaLote() {
        const resumenes = [];
        for (const pm of this.bacMetodos) {
            const { resumen } = await bacOperacionLote(this.env, this.pos, pm, "BATCH_INQUIRY");
            resumenes.push(resumen);
        }
        this.env.services.dialog.add(AlertDialog, {
            title: _t("BAC: Consulta de lote"),
            body: resumenes.join("\n"),
        });
    },

    async bacCierreLote() {
        const confirmado = await ask(this.env.services.dialog, {
            title: _t("BAC: Cierre de lote"),
            body: _t(
                "Se cerrará el lote del datáfono: las ventas con tarjeta de hoy ya no se podrán anular. ¿Continuar?"
            ),
            confirmLabel: _t("Cerrar lote"),
            cancelLabel: _t("Cancelar"),
        });
        if (!confirmado) {
            return;
        }
        const resumenes = [];
        for (const pm of this.bacMetodos) {
            const { resumen } = await bacOperacionLote(this.env, this.pos, pm, "BATCH_SETTLEMENT");
            resumenes.push(resumen);
        }
        this.env.services.dialog.add(AlertDialog, {
            title: _t("BAC: Cierre de lote"),
            body: resumenes.join("\n"),
        });
    },
});

patch(ClosePosPopup.prototype, {
    async closeSession() {
        const metodos = bacMetodosDeCaja(this.pos).filter((pm) => pm.bac_tm_cierre_al_cerrar_caja);
        for (const pm of metodos) {
            const { ok, resumen } = await bacOperacionLote(
                this.env,
                this.pos,
                pm,
                "BATCH_SETTLEMENT"
            );
            if (ok) {
                this.env.services.notification.add(resumen, {
                    title: _t("BAC: Cierre de lote completado"),
                    type: "success",
                });
                continue;
            }
            const seguir = await ask(this.dialog, {
                title: _t("BAC: no se pudo hacer el cierre de lote"),
                body: _t(
                    "%s\n\n¿Cerrar la caja de todos modos? El cierre de lote se puede hacer después desde el menú del POS.",
                    resumen
                ),
                confirmLabel: _t("Cerrar caja de todos modos"),
                cancelLabel: _t("No cerrar"),
            });
            if (!seguir) {
                return;
            }
        }
        return await super.closeSession(...arguments);
    },
});
