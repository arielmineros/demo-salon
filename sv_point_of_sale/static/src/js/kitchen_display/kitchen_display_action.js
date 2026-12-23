/** @odoo-module */

import { Component, useState, onWillStart, onMounted, onWillUnmount } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { keyLabel, splitKeys } from "./key_labels";

// Valores por defecto si el punto de venta no los trae (se configuran en
// Ajustes del POS: "Tiempos de espera en cocina").
const DEFAULT_WARN_AFTER_MIN = 5;
const DEFAULT_LATE_AFTER_MIN = 10;
// Ventana de "Recuperar": pedidos marcados hace menos de estos minutos.
const RECOVER_WINDOW_MIN = 30;

// Configuración de la pantalla (Punto de venta > Configuración > Pantallas,
// modelo sv.pos.screen). Estos valores por defecto dejan la pantalla tal como
// era antes de ser configurable, así que una acción sin screen_id se ve igual.
const DEFAULT_SETTINGS = {
    config_ids: [],
    title: "",
    subtitle: "",
    done_button_label: "",
    show_customer: true,
    show_order_type: true,
    show_full_ref: true,
    show_notes: true,
    show_combo_details: true,
    show_bump_legend: true,
    show_stock_alerts: false,
    sound_new_order: true,
    sound_late: true,
    recover_window_minutes: RECOVER_WINDOW_MIN,
    warn_minutes: 0,
    late_minutes: 0,
    labels: {},
    // Teclas del bump bar (se cambian en Pantallas > pestaña "Teclas").
    keys: {
        key_order_prev: "Numpad4,ArrowLeft",
        key_order_next: "Numpad6,ArrowRight",
        key_order_first: "Numpad7",
        key_order_last: "Numpad1",
        key_down: "Numpad2,ArrowDown",
        key_up: "Numpad8,ArrowUp",
        key_confirm: "NumpadEnter,Enter",
        key_mark: "NumpadAdd",
        key_unmark: "NumpadSubtract",
        key_unmark_all: "NumpadMultiply",
        key_exit: "Numpad0,Escape",
        key_clear_all: "Delete",
    },
};

// ─── Bump bar ───────────────────────────────────────────────────────────────
// Dos modos de operacion. Las teclas de cada accion se configuran por pantalla
// (Pantallas > pestaña "Teclas"); estas son las de siempre:
//
// MODO ORDEN (default)
//   key_order_prev  (4, ←)     -> orden anterior
//   key_order_next  (6, →)     -> orden siguiente
//   key_order_first (7)        -> primera orden
//   key_order_last  (1)        -> ultima orden
//   key_down        (2, ↓)     -> ENTRAR al modo item (navegar items de la orden)
//   key_confirm     (Enter)    -> BUMP: marcar orden completa / despachar
//
// MODO ITEM (dentro de una orden)
//   key_up          (8, ↑)     -> item anterior
//   key_down        (2, ↓)     -> item siguiente
//   key_mark        (+)        -> marcar item seleccionado como listo
//   key_unmark      (-)        -> desmarcar item seleccionado (volver a pendiente)
//   key_confirm     (Enter)    -> toggle: si listo->desmarcar, si pendiente->marcar
//   key_exit        (0, Esc)   -> SALIR al modo orden
//   key_unmark_all  (*)        -> desmarcar TODOS los items listos de la orden
//
// En cualquier modo: key_clear_all (Supr) -> "Borrar todo".
const KEY_ACTIONS = {
    key_order_prev: "order_prev",
    key_order_next: "order_next",
    key_order_first: "order_first",
    key_order_last: "order_last",
    key_down: "down",
    key_up: "up",
    key_confirm: "confirm",
    key_mark: "mark",
    key_unmark: "unmark",
    key_unmark_all: "unmark_all",
    key_exit: "exit",
    key_clear_all: "clear_all",
};

/**
 * Aviso sonoro ("ding-dong") de dos tonos cuando llega un pedido nuevo, para
 * que el cocinero no tenga que estar mirando la pantalla todo el tiempo.
 * Generado con Web Audio API (sin archivo de audio externo).
 */
function playNewOrderChime() {
    try {
        const AudioCtx = window.AudioContext || window.webkitAudioContext;
        if (!AudioCtx) return;
        const ctx = new AudioCtx();
        const now = ctx.currentTime;
        [880, 1320].forEach((freq, i) => {
            const osc = ctx.createOscillator();
            const gain = ctx.createGain();
            osc.type = "sine";
            osc.frequency.value = freq;
            const start = now + i * 0.16;
            gain.gain.setValueAtTime(0.0001, start);
            gain.gain.exponentialRampToValueAtTime(0.35, start + 0.02);
            gain.gain.exponentialRampToValueAtTime(0.0001, start + 0.4);
            osc.connect(gain).connect(ctx.destination);
            osc.start(start);
            osc.stop(start + 0.42);
        });
        setTimeout(() => ctx.close(), 900);
    } catch {
        // Autoplay bloqueado u otro error de audio: no interrumpe la pantalla.
    }
}

/**
 * Aviso sonoro más grave y corto que el de pedido nuevo: un pedido acaba de
 * pasar a "atrasado" (rojo). Suena una sola vez por pedido.
 */
function playLateChime() {
    try {
        const AudioCtx = window.AudioContext || window.webkitAudioContext;
        if (!AudioCtx) return;
        const ctx = new AudioCtx();
        const now = ctx.currentTime;
        [330, 330].forEach((freq, i) => {
            const osc = ctx.createOscillator();
            const gain = ctx.createGain();
            osc.type = "square";
            osc.frequency.value = freq;
            const start = now + i * 0.22;
            gain.gain.setValueAtTime(0.0001, start);
            gain.gain.exponentialRampToValueAtTime(0.18, start + 0.02);
            gain.gain.exponentialRampToValueAtTime(0.0001, start + 0.16);
            osc.connect(gain).connect(ctx.destination);
            osc.start(start);
            osc.stop(start + 0.18);
        });
        setTimeout(() => ctx.close(), 700);
    } catch {
        // Autoplay bloqueado u otro error de audio: no interrumpe la pantalla.
    }
}


/**
 * Separa lo que el cliente pidió "de más" o "sin" del nombre del producto, para
 * mostrarlo como lista debajo de él en vez de todo en una línea.
 *   "Hamburguesa Clásica (Sin: Tomate; + Extra Carne, + Extra Cebolla)"
 *     -> { name: "Hamburguesa Clásica", mods: [Sin Tomate, + Extra Carne, + Extra Cebolla] }
 * Los paréntesis que son parte del nombre (tamaño, sabor) no se tocan.
 */
function parseModifierSegments(text) {
    const mods = [];
    for (const segment of String(text || "").split(";")) {
        const seg = segment.trim();
        if (!seg) {
            continue;
        }
        if (/^sin:/i.test(seg)) {
            for (const part of seg.slice(4).split(",")) {
                if (part.trim()) {
                    mods.push({ kind: "sin", text: `Sin ${part.trim()}` });
                }
            }
        } else if (seg.startsWith("+")) {
            for (const part of seg.split(/,\s*(?=\+)/)) {
                const clean = part.replace(/^\+\s*/, "").trim();
                if (clean) {
                    mods.push({ kind: "extra", text: clean });
                }
            }
        } else if (/^partir en /i.test(seg)) {
            mods.push({ kind: "portion", text: seg });
        } else if (/^(con|sin) hielo$/i.test(seg)) {
            mods.push({ kind: "ice", text: seg });
        } else {
            mods.push({ kind: "note", text: seg });
        }
    }
    return mods;
}

export function parseModifiers(value) {
    const text = String(value || "");
    const match = text.match(/\s\((?=(?:Sin:|\+|Partir en |(?:Con|Sin) hielo))([^()]*)\)\s*$/i);
    if (!match) {
        return { name: text, mods: [] };
    }
    return { name: text.slice(0, match.index).trim(), mods: parseModifierSegments(match[1]) };
}

export function parseNote(value) {
    return parseModifierSegments(value);
}

export class KitchenDisplayAction extends Component {
    static template = "sv_point_of_sale.KitchenDisplayAction";

    setup() {
        this.orm = useService("orm");
        this.busService = useService("bus_service");
        this.station = this.props.action?.params?.station || null;
        this.screenId = this.props.action?.params?.screen_id || null;
        this.settings = { ...DEFAULT_SETTINGS };

        this.state = useState({
            // Cajas (puntos de venta) cuyos pedidos muestra la pantalla: todas a la vez.
            configs: [],
            orders: [],
            loading: true,
            now: Date.now(),
            connected: true,
            // Ingredientes agotados o bajo su mínimo en este punto de venta
            stockAlerts: [],
            // Panel "Recuperar": pedidos marcados listos/despachados hace poco
            recoverOpen: false,
            recent: [],
            // Bump bar modo ORDEN: indice de la orden seleccionada (-1 = ninguna)
            selectedOrderIndex: -1,
            // Bump bar modo ITEM: indice del item seleccionado dentro de la orden (-1 = modo orden)
            selectedItemIndex: -1,
        });

        // Referencia al handler para poder removerlo correctamente
        this._onKeyDown = this._handleBumpKey.bind(this);

        this._channels = [];
        this._destroyed = false;
        this._onTicketCreated = () => {
            if (this.settings.sound_new_order) {
                playNewOrderChime();
            }
            this.loadTickets();
        };
        this._onTicketUpdated = () => {
            this.loadTickets();
            if (this.state.recoverOpen) {
                this.loadRecent();
            }
        };
        this._onStockAlert = () => this.loadStockAlerts();
        this._onConnect = () => !this._destroyed && (this.state.connected = true);
        this._onDisconnect = () => !this._destroyed && (this.state.connected = false);

        onWillStart(async () => {
            await this.loadSettings();
            this._buildKeyActions();
            const configDomain = this.settings.config_ids.length ? [["id", "in", this.settings.config_ids]] : [];
            this.state.configs = await this.orm.searchRead("pos.config", configDomain, [
                "id",
                "name",
                "kitchen_warn_minutes",
                "kitchen_late_minutes",
            ]);
            await this.loadTickets();
            this.loadStockAlerts();
        });

        onMounted(() => {
            this.busService.subscribe("kitchen_ticket_created", this._onTicketCreated);
            this.busService.subscribe("kitchen_ticket_updated", this._onTicketUpdated);
            this.busService.subscribe("kitchen_stock_alert", this._onStockAlert);
            this.busService.addEventListener("connect", this._onConnect);
            this.busService.addEventListener("reconnect", this._onConnect);
            this.busService.addEventListener("disconnect", this._onDisconnect);
            this.busService.addEventListener("reconnecting", this._onDisconnect);
            this.busService.start();
            this._subscribeChannels();
            this._pollInterval = setInterval(() => this.loadTickets(), 15000);
            this._stockAlertInterval = setInterval(() => this.loadStockAlerts(), 60000);
            this._clockInterval = setInterval(() => {
                this.state.now = Date.now();
                this._checkLateAlerts();
            }, 1000);
            // Registrar bump bar
            document.addEventListener("keydown", this._onKeyDown);
        });

        onWillUnmount(() => {
            this._destroyed = true;
            this.busService.unsubscribe("kitchen_ticket_created", this._onTicketCreated);
            this.busService.unsubscribe("kitchen_ticket_updated", this._onTicketUpdated);
            this.busService.unsubscribe("kitchen_stock_alert", this._onStockAlert);
            this.busService.removeEventListener("connect", this._onConnect);
            this.busService.removeEventListener("reconnect", this._onConnect);
            this.busService.removeEventListener("disconnect", this._onDisconnect);
            this.busService.removeEventListener("reconnecting", this._onDisconnect);
            for (const channel of this._channels) {
                this.busService.deleteChannel(channel);
            }
            clearInterval(this._pollInterval);
            clearInterval(this._clockInterval);
            clearInterval(this._stockAlertInterval);
            // Quitar bump bar
            document.removeEventListener("keydown", this._onKeyDown);
        });
    }

    /** Tecla (KeyboardEvent.code) -> acción, según la configuración de la pantalla. */
    _buildKeyActions() {
        this._keyActions = new Map();
        for (const [field, action] of Object.entries(KEY_ACTIONS)) {
            for (const code of splitKeys(this.settings.keys[field])) {
                this._keyActions.set(code, action);
            }
        }
    }

    /** Leyenda de teclas de la barra de arriba, con las teclas configuradas. */
    get keyLegend() {
        const first = (field) => keyLabel(splitKeys(this.settings.keys[field])[0]);
        const entries = [
            [[first("key_order_prev"), first("key_order_next")].join(" "), "Orden"],
            [first("key_down"), "Entrar"],
            [first("key_confirm"), "Bump"],
            [[first("key_up"), first("key_down")].join(" "), "Item"],
            [[first("key_mark"), first("key_unmark")].filter(Boolean).join(" / "), "Marcar"],
            [first("key_exit"), "Salir"],
            [first("key_clear_all"), "Borrar todo"],
        ];
        return entries.filter(([keys]) => keys.trim()).map(([keys, text]) => ({ keys, text }));
    }

    /** Lee la configuración de esta pantalla; si falla, quedan los valores por defecto. */
    async loadSettings() {
        if (!this.screenId) {
            return;
        }
        try {
            const settings = await this.orm.call("sv.pos.screen", "get_display_settings", [[this.screenId]]);
            this.settings = {
                ...DEFAULT_SETTINGS,
                ...settings,
                keys: { ...DEFAULT_SETTINGS.keys, ...(settings.keys || {}) },
            };
        } catch {
            // Sin acceso o pantalla borrada: se usa la configuración por defecto.
        }
    }

    get configIds() {
        return this.state.configs.map((c) => c.id);
    }

    /** Pantallas gemelas (misma estación) marcan y recuperan cada una lo suyo: se manda su id al servidor. */
    get screenKwargs() {
        return this.station && this.screenId ? { screen_id: this.screenId } : {};
    }

    /** Se escuchan los avisos de todas las cajas, para que los pedidos nuevos lleguen al instante. */
    _subscribeChannels() {
        for (const channel of this._channels) {
            this.busService.deleteChannel(channel);
        }
        this._channels = this.configIds.map((id) => `pos_kitchen_display_${id}`);
        for (const channel of this._channels) {
            this.busService.addChannel(channel);
        }
    }

    // ─── Tiempos de espera ────────────────────────────────────────────────────

    get _config() {
        // Los tiempos de espera salen de la primera caja; si la pantalla los define, esos mandan.
        return this.state.configs[0] || {};
    }

    get warnAfterMin() {
        return this.settings.warn_minutes || this._config.kitchen_warn_minutes || DEFAULT_WARN_AFTER_MIN;
    }

    get lateAfterMin() {
        return this.settings.late_minutes || this._config.kitchen_late_minutes || DEFAULT_LATE_AFTER_MIN;
    }

    /** Pedidos pendientes que ya pasaron el tiempo de "rojo". */
    get lateCount() {
        return this.pendingOrders.filter((o) => this.urgency(o.create_date) === "late").length;
    }

    /**
     * Suena una vez cuando un pedido pasa a rojo. Al abrir la pantalla los
     * que ya estaban atrasados se registran sin sonar, para no hacer ruido de más.
     */
    _checkLateAlerts() {
        if (this._destroyed || this.state.loading) {
            return;
        }
        const late = new Set(
            this.pendingOrders
                .filter((o) => this.urgency(o.create_date) === "late")
                .map((o) => o.key)
        );
        if (this._lateAlerted === null || this._lateAlerted === undefined) {
            this._lateAlerted = late;
            return;
        }
        let rang = false;
        for (const ref of late) {
            if (!this._lateAlerted.has(ref)) {
                this._lateAlerted.add(ref);
                rang = true;
            }
        }
        // Olvida los pedidos que ya salieron para que, si vuelven, suenen otra vez.
        for (const ref of [...this._lateAlerted]) {
            if (!late.has(ref)) {
                this._lateAlerted.delete(ref);
            }
        }
        if (rang && this.settings.sound_late) {
            playLateChime();
        }
    }

    // ─── Recuperar pedidos marcados por error ─────────────────────────────────

    async toggleRecover() {
        this.state.recoverOpen = !this.state.recoverOpen;
        if (this.state.recoverOpen) {
            await this.loadRecent();
        }
    }

    /** Pedidos que se marcaron listos (estación) o despachados (despacho) hace poco. */
    async loadRecent() {
        if (!this.state.configs.length) {
            return;
        }
        const cutoff = new Date(Date.now() - this.recoverWindowMin * 60000)
            .toISOString()
            .replace("T", " ")
            .slice(0, 19);
        const byScreen = Boolean(this.station && this.screenId);
        const dateField = byScreen ? "last_mark_date" : "ready_date";
        const domain = [
            ["config_id", "in", this.configIds],
            [dateField, ">=", cutoff],
        ];
        if (byScreen) {
            // Lo que marcó esta pantalla, aunque la gemela todavía no lo termine.
            domain.push(["ready_screen_ids", "in", [this.screenId]], ["state", "!=", "done"]);
        } else {
            domain.push(["state", "=", this.station ? "ready" : "done"]);
        }
        if (this.station) {
            domain.push(["category_name", "=", this.station]);
        }
        const tickets = await this.orm.searchRead(
            "pos.kitchen.ticket",
            domain,
            ["id", "order_ref", "config_id", "product_name", "quantity", "parent_id", dateField],
            { order: `${dateField} desc` }
        );
        const byOrder = new Map();
        for (const t of tickets) {
            // La misma referencia puede repetirse en cajas distintas: se separan por caja.
            const key = `${t.config_id?.[0] || 0}|${t.order_ref || "-"}`;
            if (!byOrder.has(key)) {
                byOrder.set(key, {
                    key,
                    order_ref: t.order_ref || "-",
                    config_name: t.config_id?.[1] || "",
                    ready_date: t[dateField],
                    ids: [],
                    names: [],
                });
            }
            const entry = byOrder.get(key);
            entry.ids.push(t.id);
            if (!t.parent_id) {
                entry.names.push(`${t.quantity}x ${t.product_name}`);
            }
        }
        if (!this._destroyed) {
            this.state.recent = Array.from(byOrder.values());
        }
    }

    async restoreOrder(entry) {
        await this.orm.call("pos.kitchen.ticket", "action_recover", [entry.ids], this.screenKwargs);
        await this.loadTickets();
        await this.loadRecent();
    }

    get recoverWindowMin() {
        return this.settings.recover_window_minutes || RECOVER_WINDOW_MIN;
    }

    minutesAgo(dateStr) {
        return this.elapsedMinutes(dateStr);
    }

    /** Ingredientes agotados o bajo su mínimo, para el aviso de la parte superior. */
    async loadStockAlerts() {
        if (!this.state.configs.length || this._destroyed) {
            return;
        }
        if (!this.settings.show_stock_alerts) {
            this.state.stockAlerts = [];
            return;
        }
        try {
            // Un aviso por ingrediente: si varias cajas avisan lo mismo, se muestra una vez.
            const byName = new Map();
            for (const configId of this.configIds) {
                const alerts = await this.orm.call("pos.stock.alert", "get_active_alerts", [configId]);
                for (const alert of alerts) {
                    if (!byName.has(alert.name)) {
                        byName.set(alert.name, alert);
                    }
                }
            }
            if (!this._destroyed) {
                this.state.stockAlerts = Array.from(byName.values());
            }
        } catch {
            // Sin acceso o sin el modelo: la pantalla funciona igual sin el aviso.
        }
    }

    async loadTickets() {
        if (this._destroyed) {
            return;
        }
        if (!this.state.configs.length) {
            this.state.orders = [];
            this.state.loading = false;
            return;
        }
        // La Pantalla de Despacho (sin estación) muestra el pedido completo:
        // además de lo pendiente, incluye lo que ya quedó listo en cada
        // estación, para que el despachador vea el avance sin perder la
        // línea. Las pantallas de estación siguen mostrando solo lo
        // pendiente de su propia área, como antes.
        const states = this.station ? ["pending"] : ["pending", "ready"];
        const domain = [["config_id", "in", this.configIds], ["state", "in", states]];
        if (this.station) {
            domain.push(["category_name", "=", this.station]);
            if (this.screenId) {
                // Lo que otra pantalla gemela ya marcó sigue en esta hasta que se marque aquí.
                domain.push(["ready_screen_ids", "not in", [this.screenId]]);
            }
        }
        let tickets;
        try {
            tickets = await this.orm.searchRead(
                "pos.kitchen.ticket",
                domain,
                ["id", "order_ref", "config_id", "partner_name", "product_name", "quantity", "category_name", "notes", "combo_details", "parent_id", "child_ids", "order_type", "create_date", "state"],
                { order: "create_date asc" }
            );
        } catch (error) {
            if (this._destroyed) {
                // The component was unmounted while the request was in flight; ignore.
                return;
            }
            throw error;
        }
        if (this._destroyed) {
            return;
        }
        const grouped = {};
        // Componentes de combo (tickets hijos), agrupados por ticket padre.
        const childrenByParent = new Map();
        for (const t of tickets) {
            if (t.parent_id) {
                const parentId = t.parent_id[0];
                if (!childrenByParent.has(parentId)) {
                    childrenByParent.set(parentId, []);
                }
                childrenByParent.get(parentId).push(t);
            }
        }
        for (const t of tickets) {
            if (this.station && t.child_ids.length) {
                // En una estacion no se muestra la fila del combo: cada
                // componente aparece como un item normal en su estacion.
                continue;
            }
            if (t.parent_id && !this.station) {
                continue; // se agrega junto a su combo
            }
            // Pedidos de todas las cajas en la misma pantalla: la clave incluye la caja.
            const key = `${t.config_id?.[0] || 0}|${t.order_ref || "-"}`;
            if (!grouped[key]) {
                grouped[key] = {
                    key,
                    config_id: t.config_id?.[0] || 0,
                    config_name: t.config_id?.[1] || "",
                    order_ref: t.order_ref || "-",
                    partner_name: t.partner_name || "",
                    order_type: t.order_type || "dine_in",
                    create_date: t.create_date,
                    itemsByKey: new Map(),
                    ids: [],
                };
            }
            const g = grouped[key];
            g.ids.push(t.id);

            const children = this.station ? null : childrenByParent.get(t.id);
            if (children) {
                // Combo: una fila para el combo y una fila seleccionable por
                // cada componente. Los combos no se suman entre si.
                for (const c of children) {
                    g.ids.push(c.id);
                }
                g.itemsByKey.set(`combo||${t.id}`, {
                    ids: [t.id],
                    product_name: t.product_name,
                    quantity: t.quantity,
                    notes: t.notes,
                    combo_details: [],
                    has_children: true,
                    create_date: t.create_date,
                    ready: t.state === "ready",
                });
                for (const c of children) {
                    g.itemsByKey.set(`child||${c.id}`, {
                        ids: [c.id],
                        product_name: c.product_name,
                        quantity: c.quantity,
                        notes: c.notes,
                        combo_details: [],
                        is_child: true,
                        create_date: c.create_date,
                        ready: c.state === "ready",
                    });
                }
                continue;
            }

            // Varias líneas del mismo producto se suman en una sola fila.
            // Se separan por notas o combo_details distintos y estado.
            const itemKey = `${t.product_name}||${t.notes || ""}||${t.combo_details || ""}||${t.state}`;
            const existing = g.itemsByKey.get(itemKey);
            if (existing) {
                existing.quantity += t.quantity;
                existing.ids.push(t.id);
                if (t.create_date < existing.create_date) {
                    existing.create_date = t.create_date;
                }
            } else {
                g.itemsByKey.set(itemKey, {
                    ids: [t.id],
                    product_name: t.product_name,
                    quantity: t.quantity,
                    notes: t.notes,
                    combo_details: t.combo_details ? t.combo_details.split("\n").filter(Boolean) : [],
                    create_date: t.create_date,
                    ready: t.state === "ready",
                });
            }
        }
        this.state.orders = Object.values(grouped).map((g) => ({
            key: g.key,
            config_id: g.config_id,
            config_name: g.config_name,
            order_ref: g.order_ref,
            partner_name: g.partner_name,
            order_type: g.order_type,
            create_date: g.create_date,
            ids: g.ids,
            items: Array.from(g.itemsByKey.values()),
        }));
        this.state.loading = false;
    }

    parseModifiers(value) {
        return parseModifiers(value);
    }

    parseNote(value) {
        return parseNote(value);
    }

    async markOrderReady(order) {
        // En una pantalla de estación, "Marcar Orden Completa" cierra lo
        // pendiente de esa estación. En la Pantalla de Despacho, entrega el
        // pedido completo (haya o no items ya marcados listos) y recién ahí
        // desaparece de la vista.
        const action = this.station ? "action_mark_ready" : "action_mark_dispatched";
        await this.orm.call("pos.kitchen.ticket", action, [order.ids], this.screenKwargs);
        await this.loadTickets();
    }

    /**
     * "Borrar todo": marca de una vez todos los pedidos que muestra la pantalla
     * (listos en una estación, despachados en Despacho). No pide confirmación:
     * los pedidos quedan guardados y se recuperan con el botón "Recuperar".
     */
    async clearAll() {
        const orders = this.state.orders;
        if (!orders.length || this._clearing) {
            return;
        }
        this._clearing = true;
        try {
            const action = this.station ? "action_mark_ready" : "action_mark_dispatched";
            const ids = orders.flatMap((order) => order.ids);
            await this.orm.call("pos.kitchen.ticket", action, [ids], this.screenKwargs);
            await this.loadTickets();
            if (this.state.recoverOpen) {
                await this.loadRecent();
            }
        } finally {
            this._clearing = false;
        }
    }

    onItemClick(item) {
        if (item.ready) {
            return;
        }
        this.markItemReady(item.ids);
    }

    async markItemReady(itemIds) {
        await this.orm.call("pos.kitchen.ticket", "action_mark_ready", [itemIds], this.screenKwargs);
        await this.loadTickets();
    }

    // ─── Bump bar ─────────────────────────────────────────────────────────────

    /** Lista plana de todas las ordenes visibles que el bump bar puede navegar. */
    get _bumpOrders() {
        return [...this.pendingOrders, ...this.readyOrders];
    }

    /** Orden actualmente seleccionada por el bump bar, o null. */
    get _selectedOrder() {
        const orders = this._bumpOrders;
        const idx = this.state.selectedOrderIndex;
        return (idx >= 0 && idx < orders.length) ? orders[idx] : null;
    }

    /** Mueve la seleccion de orden y hace scroll automatico. Limpia modo item. */
    _selectOrder(index) {
        const orders = this._bumpOrders;
        if (!orders.length) {
            this.state.selectedOrderIndex = -1;
            this.state.selectedItemIndex = -1;
            return;
        }
        this.state.selectedOrderIndex =
            ((index % orders.length) + orders.length) % orders.length;
        this.state.selectedItemIndex = -1; // salir del modo item al cambiar de orden

        requestAnimationFrame(() => {
            const el = document.querySelector(
                `[data-bump-index="${this.state.selectedOrderIndex}"]`
            );
            if (el) el.scrollIntoView({ behavior: "smooth", block: "nearest" });
        });
    }

    /** Entra al modo item: selecciona el primer item de la orden activa. */
    _enterItemMode() {
        const order = this._selectedOrder;
        if (!order || !order.items.length) return;
        // Entrar al primer item pendiente, o al primero si todos estan listos
        // Se prefiere un componente/producto pendiente antes que la fila del combo
        const firstPendingIdx = order.items.findIndex((it) => !it.ready && !it.has_children);
        this.state.selectedItemIndex = firstPendingIdx >= 0 ? firstPendingIdx : 0;
    }

    /** Sale del modo item de vuelta al modo orden. */
    _exitItemMode() {
        this.state.selectedItemIndex = -1;
    }

    /** Navega entre items dentro de la orden activa. */
    _selectItem(index) {
        const order = this._selectedOrder;
        if (!order) return;
        const count = order.items.length;
        if (!count) return;
        this.state.selectedItemIndex = ((index % count) + count) % count;

        // Scroll al item seleccionado
        requestAnimationFrame(() => {
            const el = document.querySelector(
                `[data-bump-item-index="${this.state.selectedItemIndex}"][data-bump-order="${this.state.selectedOrderIndex}"]`
            );
            if (el) el.scrollIntoView({ behavior: "smooth", block: "nearest" });
        });
    }

    /** Manejador central del bump bar. */
    async _handleBumpKey(ev) {
        const tag = document.activeElement?.tagName?.toLowerCase();
        if (["input", "select", "textarea"].includes(tag)) return;
        const action = this._keyActions?.get(ev.code);
        if (!action) return;

        ev.preventDefault();

        // "Borrar todo" funciona en cualquier modo, haya o no una orden seleccionada.
        if (action === "clear_all") {
            await this.clearAll();
            return;
        }

        const orders = this._bumpOrders;
        if (!orders.length) return;

        // Sin seleccion: activar la primera orden
        if (this.state.selectedOrderIndex < 0) {
            this._selectOrder(0);
            return;
        }

        const inItemMode = this.state.selectedItemIndex >= 0;
        const order = this._selectedOrder;

        // ─── MODO ITEM ────────────────────────────────────────────────────────
        if (inItemMode) {
            const itemIdx = this.state.selectedItemIndex;
            const item = order?.items[itemIdx];

            switch (action) {
                case "up":
                    this._selectItem(itemIdx - 1);
                    break;

                case "down":
                    this._selectItem(itemIdx + 1);
                    break;

                // Marcar item seleccionado como listo
                case "mark":
                    if (item && !item.ready) {
                        await this.markItemReady(item.ids);
                    }
                    break;

                // Desmarcar item seleccionado
                case "unmark":
                    if (item && item.ready) {
                        await this.markItemPending(item.ids);
                    }
                    break;

                // Toggle del item seleccionado
                case "confirm":
                    if (item) {
                        if (item.ready) {
                            await this.markItemPending(item.ids);
                        } else {
                            await this.markItemReady(item.ids);
                        }
                        // Intentar mantener la seleccion en el mismo indice
                        // (tras recargar puede quedar en un item diferente si
                        // productos iguales se agruparon de otra forma)
                        const newOrder = this._selectedOrder;
                        if (newOrder) {
                            const clamp = Math.min(itemIdx, newOrder.items.length - 1);
                            this._selectItem(clamp);
                        }
                    }
                    break;

                // Desmarcar TODOS los items listos de la orden
                case "unmark_all": {
                    if (!order) break;
                    const readyIds = order.items.filter((it) => it.ready).flatMap((it) => it.ids);
                    if (readyIds.length) await this.markItemPending(readyIds);
                    break;
                }

                // Salir al modo orden
                case "exit":
                    this._exitItemMode();
                    break;
            }
            return;
        }

        // ─── MODO ORDEN ───────────────────────────────────────────────────────
        const idx = this.state.selectedOrderIndex;

        switch (action) {
            case "order_prev":
                this._selectOrder(idx - 1);
                break;

            case "order_next":
                this._selectOrder(idx + 1);
                break;

            case "order_first":
                this._selectOrder(0);
                break;

            case "order_last":
                this._selectOrder(orders.length - 1);
                break;

            // ENTRAR al modo item
            case "down":
                this._enterItemMode();
                break;

            // BUMP completo de la orden
            case "confirm":
                if (order) {
                    await this.markOrderReady(order);
                    const newOrders = this._bumpOrders;
                    if (newOrders.length) {
                        this._selectOrder(Math.min(idx, newOrders.length - 1));
                    } else {
                        this.state.selectedOrderIndex = -1;
                    }
                }
                break;

            // Sin modo item: marcar el siguiente pendiente automaticamente
            case "mark": {
                if (!order) break;
                const nextPending = order.items.find((it) => !it.ready && !it.has_children);
                if (nextPending) await this.markItemReady(nextPending.ids);
                break;
            }

            // Sin modo item: desmarcar el ultimo listo
            case "unmark": {
                if (!order) break;
                const lastReady = [...order.items].reverse().find((it) => it.ready);
                if (lastReady) await this.markItemPending(lastReady.ids);
                break;
            }

            // Desmarcar todos
            case "unmark_all": {
                if (!order) break;
                const readyIds = order.items.filter((it) => it.ready).flatMap((it) => it.ids);
                if (readyIds.length) await this.markItemPending(readyIds);
                break;
            }
        }
    }

    /** True si la orden en ese indice es la seleccionada por el bump bar. */
    isBumpSelected(order) {
        const orders = this._bumpOrders;
        const idx = this.state.selectedOrderIndex;
        return idx >= 0 && orders[idx]?.key === order.key;
    }

    /** Indice bump de una orden (para data-bump-index en el DOM). */
    bumpIndexOf(order) {
        return this._bumpOrders.findIndex((o) => o.key === order.key);
    }

    /**
     * True si el item en itemIndex dentro de la orden activa esta seleccionado.
     * Se usa en el XML para pintar el resaltado del modo item.
     */
    isBumpItemSelected(order, itemIndex) {
        if (!this.isBumpSelected(order)) return false;
        return this.state.selectedItemIndex === itemIndex;
    }

    /** True si estamos en modo item (navegando dentro de una orden). */
    get inItemMode() {
        return this.state.selectedItemIndex >= 0;
    }

    /** Revierte items ya marcados listos de vuelta a pendiente. */
    async markItemPending(itemIds) {
        await this.orm.call("pos.kitchen.ticket", "action_mark_pending", [itemIds], this.screenKwargs);
        await this.loadTickets();
    }

    /** Icono (Font Awesome) del tipo de pedido. */
    orderTypeIcon(type) {
        return { dine_in: "fa-cutlery", takeout: "fa-shopping-bag", delivery: "fa-motorcycle" }[type] || "fa-cutlery";
    }

    /** Etiqueta corta del tipo de pedido para la tarjeta de cocina. */
    orderTypeLabel(type) {
        return { dine_in: "Aquí", takeout: "Llevar", delivery: "Delivery" }[type] || "Aquí";
    }

    elapsedMinutes(dateStr) {
        if (!dateStr) {
            return 0;
        }
        const created = new Date(dateStr.replace(" ", "T") + "Z");
        return Math.max(0, Math.floor((this.state.now - created.getTime()) / 60000));
    }

    urgency(dateStr) {
        const min = this.elapsedMinutes(dateStr);
        if (min >= this.lateAfterMin) {
            return "late";
        }
        if (min >= this.warnAfterMin) {
            return "warn";
        }
        return "ok";
    }

    get pendingCount() {
        return this.state.orders.length;
    }

    // En la Pantalla de Despacho (sin estación) se muestran dos columnas:
    // pedidos con algo todavía sin marcar listo, y pedidos donde todo ya
    // está listo (a falta de despachar). Las pantallas de estación no usan
    // esto: ahí solo llegan tickets 'pending' (ver loadTickets), así que
    // pendingOrders es simplemente todos los pedidos y readyOrders queda
    // vacío siempre.
    isOrderReady(order) {
        return order.items.length > 0 && order.items.every((it) => it.ready);
    }

    get pendingOrders() {
        return this.state.orders.filter((o) => !this.isOrderReady(o));
    }

    get readyOrders() {
        return this.state.orders.filter((o) => this.isOrderReady(o));
    }

    // Etiqueta de estado del pedido: "Listo" si ya se puede entregar,
    // "Armado" si ya hay algo listo pero falta otra cosa, "Cocinando" si
    // todavía no se ha marcado nada.
    orderStatusLabel(order) {
        if (this.isOrderReady(order)) {
            return "Listo";
        }
        return order.items.some((it) => it.ready) ? "Armado" : "Cocinando";
    }

    get screenTitle() {
        if (this.settings.title) {
            return this.settings.title;
        }
        return this.station ? `Pantalla de ${this.station}` : "Pantalla de Despacho";
    }

    get screenSubtitle() {
        if (this.settings.subtitle) {
            return this.settings.subtitle;
        }
        return this.station
            ? `Pedidos en preparación · área de ${this.station.toLowerCase()}`
            : "Todos los pedidos · pendientes y ya listos para entregar";
    }

    get pendingZoneTitle() {
        return this.settings.labels.pending || "Pedidos Pendientes";
    }

    get readyZoneTitle() {
        return this.settings.labels.ready || "Pedidos Listos";
    }

    // Iniciales para el badge de marca del encabezado: el nombre de la
    // estación (p. ej. "Hamburguesas" -> "HA") o de la pantalla general.
    get screenInitials() {
        const source = this.station || "Despacho";
        return source.slice(0, 2).toUpperCase();
    }

    get doneButtonLabel() {
        if (this.settings.done_button_label) {
            return this.settings.done_button_label;
        }
        return this.station ? "Marcar orden completa" : "Despachar pedido";
    }

    // Igual que en el Tablero de Pedidos: la referencia completa
    // (00014-009-0005) es larga para el número grande de la comanda, así
    // que se muestra solo el último tramo y la referencia completa queda
    // como texto chico debajo.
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
}

registry.category("actions").add("sv_pos_kitchen_display", KitchenDisplayAction);
