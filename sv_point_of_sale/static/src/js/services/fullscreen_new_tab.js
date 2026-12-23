/** @odoo-module */

import { menuService } from "@web/webclient/menus/menu_service";
import { patch } from "@web/core/utils/patch";

// Las pantallas de Cocina/Despacho/Tablero de Pedidos son acciones
// target="fullscreen" (pensadas para un TV/tablet dedicado, no para
// navegar el backend). Si el usuario les da clic desde el menu
// "Pantallas" del backend, por defecto Odoo navega la MISMA pestana hacia
// la pantalla y no hay forma de volver al backend sin perder el lugar
// donde estaba. Aca se abren en una pestana nueva en su lugar, dejando el
// backend intacto en la pestana original.
if (!menuService.dependencies.includes("orm")) {
    menuService.dependencies.push("orm");
}

patch(menuService, {
    async start(env) {
        const menus = await super.start(env);

        let fullscreenActionIdsPromise = null;
        const getFullscreenActionIds = () => {
            if (!fullscreenActionIdsPromise) {
                fullscreenActionIdsPromise = env.services.orm
                    .searchRead("ir.actions.client", [["target", "=", "fullscreen"]], ["id"])
                    .then((records) => new Set(records.map((r) => r.id)))
                    .catch(() => new Set());
            }
            return fullscreenActionIdsPromise;
        };

        const originalSelectMenu = menus.selectMenu.bind(menus);
        menus.selectMenu = async (menu) => {
            const menuRecord = typeof menu === "number" ? menus.getMenu(menu) : menu;
            const actionId = menuRecord && menuRecord.actionID;
            if (actionId) {
                const fullscreenIds = await getFullscreenActionIds();
                if (fullscreenIds.has(actionId)) {
                    window.open(`/odoo/action-${actionId}`, "_blank");
                    return;
                }
            }
            return originalSelectMenu(menu);
        };

        return menus;
    },
});
