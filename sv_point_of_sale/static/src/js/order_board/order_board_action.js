/** @odoo-module */

import { Component, useState, onWillStart, onMounted, onWillUnmount } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";

// Configuración de la pantalla (Punto de venta > Configuración > Pantallas).
// Por defecto queda igual que antes de ser configurable.
const DEFAULT_SETTINGS = {
    config_ids: [],
    title: "",
    show_full_ref: true,
    ready_keep_minutes: 10,
    labels: {},
};

export class OrderBoardAction extends Component {
    static template = "sv_point_of_sale.OrderBoardAction";

    setup() {
        this.orm = useService("orm");
        this.busService = useService("bus_service");
        this.screenId = this.props.action?.params?.screen_id || null;
        this.settings = { ...DEFAULT_SETTINGS };

        this.state = useState({
            configIds: [],
            orders: [],
            loading: true,
            now: Date.now(),
        });

        this._channels = [];
        this._destroyed = false;
        this._onTicketEvent = () => this.loadBoard();

        onWillStart(async () => {
            await this.loadSettings();
            // Todas las cajas de la pantalla (o todas las del sistema) en un solo tablero.
            const configDomain = this.settings.config_ids.length ? [["id", "in", this.settings.config_ids]] : [];
            const configs = await this.orm.searchRead("pos.config", configDomain, ["id"]);
            this.state.configIds = configs.map((c) => c.id);
            await this.loadBoard();
        });

        onMounted(() => {
            this.busService.subscribe("kitchen_ticket_created", this._onTicketEvent);
            this.busService.subscribe("kitchen_ticket_updated", this._onTicketEvent);
            this.busService.start();
            this._subscribeChannel();
            this._pollInterval = setInterval(() => this.loadBoard(), 10000);
            this._clockInterval = setInterval(() => (this.state.now = Date.now()), 1000);
        });

        onWillUnmount(() => {
            this._destroyed = true;
            this.busService.unsubscribe("kitchen_ticket_created", this._onTicketEvent);
            this.busService.unsubscribe("kitchen_ticket_updated", this._onTicketEvent);
            for (const channel of this._channels || []) {
                this.busService.deleteChannel(channel);
            }
            clearInterval(this._pollInterval);
            clearInterval(this._clockInterval);
        });
    }

    /** Lee la configuración de esta pantalla; si falla, quedan los valores por defecto. */
    async loadSettings() {
        if (!this.screenId) {
            return;
        }
        try {
            const settings = await this.orm.call("sv.pos.screen", "get_display_settings", [[this.screenId]]);
            this.settings = { ...DEFAULT_SETTINGS, ...settings };
        } catch {
            // Sin acceso o pantalla borrada: se usa la configuración por defecto.
        }
    }

    _subscribeChannel() {
        for (const channel of this._channels || []) {
            this.busService.deleteChannel(channel);
        }
        this._channels = this.state.configIds.map((id) => `pos_kitchen_display_${id}`);
        for (const channel of this._channels) {
            this.busService.addChannel(channel);
        }
    }

    async loadBoard() {
        if (this._destroyed) {
            return;
        }
        if (!this.state.configIds.length) {
            this.state.orders = [];
            this.state.loading = false;
            return;
        }
        let orders;
        try {
            orders = await this.orm.call("pos.kitchen.ticket", "get_order_board", [
                this.state.configIds,
                this.settings.ready_keep_minutes,
            ]);
        } catch (error) {
            if (this._destroyed) {
                return;
            }
            throw error;
        }
        if (this._destroyed) {
            return;
        }
        this.state.orders = orders;
        this.state.loading = false;
    }

    get boardTitle() {
        return this.settings.title || "Estado de tu pedido";
    }

    get preparingTitle() {
        return this.settings.labels.pending || "En preparación";
    }

    get readyTitle() {
        return this.settings.labels.ready || "Listo para retirar";
    }

    get preparingOrders() {
        return this.state.orders.filter((o) => o.status === "preparing");
    }

    get readyOrders() {
        return this.state.orders.filter((o) => o.status === "ready");
    }

    shortRef(ref) {
        if (!ref) {
            return "-";
        }
        // Mismo número de turno que imprime el ticket (lo calcula Odoo así:
        // último dígito de la sesión + consecutivo del pedido, 3 cifras).
        const match = String(ref).match(/(\d+)-(\d+)-(\d+)\s*$/);
        if (match) {
            return String((parseInt(match[1], 10) % 10) * 100 + (parseInt(match[3], 10) % 100)).padStart(3, "0");
        }
        const parts = String(ref).split("-");
        return parts[parts.length - 1] || ref;
    }

    get clockLabel() {
        return new Date(this.state.now).toLocaleTimeString("es-ES", {
            hour: "2-digit",
            minute: "2-digit",
        });
    }

    // Iniciales para el badge de marca del encabezado, a partir del título.
    get brandInitials() {
        return this.boardTitle.slice(0, 2).toUpperCase();
    }
}

registry.category("actions").add("sv_pos_order_board", OrderBoardAction);
