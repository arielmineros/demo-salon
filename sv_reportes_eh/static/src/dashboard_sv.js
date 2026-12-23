/** @odoo-module **/
// Panel contable de El Salvador: reemplaza el cuerpo del Panel financiero de eh
// (impuestos, estados financieros SV, liquidez, gráficas SV, requiere atención
// y accesos a reportes).
// Extiende el componente de sv_panel_eh sin modificar su código.

import { useState } from "@odoo/owl";
import { patch } from "@web/core/utils/patch";
import { session } from "@web/session";
import { user } from "@web/core/user";
import { EhDashboard } from "@sv_panel_eh/dashboard/dashboard";
import { SvBarChart } from "./bar_chart_sv";

// Gráficas de barras por mes en lugar de las de línea (solo visual).
EhDashboard.components = { ...EhDashboard.components, SvBarChart };

// Preferencia de apariencia del Panel (claro / oscuro). Solo visual: se guarda
// en el navegador por base de datos y usuario; no llama al servidor ni cambia
// ningún cálculo. Por defecto el Panel sigue en oscuro, como hasta ahora.
const SV_TEMA_PREFIJO = "sv_reportes_eh.panel_tema.v1";

function svTemaClave() {
    const db = encodeURIComponent(String((session && session.db) || "default"));
    const uid = (user && user.userId) || "anon";
    return `${SV_TEMA_PREFIJO}.${db}.${uid}`;
}

function svTemaCargar() {
    try {
        const guardado = window.localStorage.getItem(svTemaClave());
        return guardado === "light" ? "light" : "dark";
    } catch (_error) {
        return "dark";
    }
}

function svTemaGuardar(tema) {
    try {
        window.localStorage.setItem(svTemaClave(), tema);
    } catch (_error) {
        // Almacenamiento bloqueado: el tema se aplica igual en esta sesión.
    }
}

patch(EhDashboard.prototype, {
    setup() {
        super.setup(...arguments);
        this.svApariencia = useState({ tema: svTemaCargar() });
    },

    // ---- apariencia (claro / oscuro)
    get svTema() {
        return this.svApariencia.tema;
    },
    onSvTema(tema) {
        const nuevo = tema === "light" ? "light" : "dark";
        if (nuevo === this.svApariencia.tema) return;
        this.svApariencia.tema = nuevo;
        svTemaGuardar(nuevo);
    },

    get sv() {
        return (this.state.snapshot && this.state.snapshot.sv) || {};
    },

    svFecha(iso) {
        if (!iso) return "";
        const [y, m, d] = iso.split("-");
        return `${d}/${m}/${y}`;
    },

    // ---- impuestos
    svIvaCaption() {
        const imp = this.sv.impuestos || {};
        return (imp.iva_neto || 0) >= 0 ? "IVA a pagar (F07)" : "Remanente de IVA (F07)";
    },
    svIvaAbs() {
        const imp = this.sv.impuestos || {};
        return Math.abs(imp.iva_neto || 0);
    },
    svIvaSecondary() {
        const imp = this.sv.impuestos || {};
        const anticipos = (imp.retencion_recibida || 0) + (imp.percepcion_pagada || 0);
        return `Débito ${this.formatMoney(imp.iva_debito || 0)} · Crédito ${this.formatMoney(imp.iva_credito || 0)}`
            + (anticipos ? ` · Ret./Perc. ${this.formatMoney(anticipos)}` : "")
            + (imp.vence ? ` · Vence ≈ ${this.svFecha(imp.vence)}` : "");
    },
    svPagoCuentaSecondary() {
        const imp = this.sv.impuestos || {};
        return `1.75 % de ingresos ${this.formatMoney(imp.ingresos_brutos || 0)}`
            + (imp.vence ? ` · Vence ≈ ${this.svFecha(imp.vence)}` : "");
    },
    svPorEnterarSecondary() {
        const imp = this.sv.impuestos || {};
        const partes = [];
        if (imp.retencion_isr_terceros) partes.push(`ISR ${this.formatMoney(imp.retencion_isr_terceros)}`);
        if (imp.retencion_iva_terceros) partes.push(`Ret. IVA ${this.formatMoney(imp.retencion_iva_terceros)}`);
        if (imp.percepcion_cobrada) partes.push(`Perc. IVA ${this.formatMoney(imp.percepcion_cobrada)}`);
        return partes.length ? partes.join(" · ") : "Sin retenciones en el período";
    },

    // ---- liquidez
    svCuentasSecondary(count) {
        return `${this.formatInt(count || 0)} cuenta(s) de caja y bancos`;
    },
    svVencidoSecondary(vencido) {
        return vencido ? `Vencido ${this.formatMoney(vencido)}` : "Nada vencido";
    },

    // ---- gráficas
    svAnio() {
        return (this.sv.series && this.sv.series.anio) || "";
    },
    svSerie(key) {
        const serie = this.sv.series && this.sv.series[key];
        return Array.isArray(serie) ? serie : [];
    },

    // ---- requiere atención
    svAtencionAbiertos() {
        return (this.sv.atencion || []).filter((item) => item.count).length;
    },
    svAtencionIcono(item) {
        const iconos = {
            dte_rechazados: "fa-ban",
            dte_error: "fa-exclamation-triangle",
            dte_pendientes: "fa-clock-o",
            balance: "fa-balance-scale",
            sin_tipo_doc: "fa-file-o",
            ccf_sin_nrc: "fa-id-card-o",
            cuentas_sin_grupo: "fa-sitemap",
            cuentas_tipo: "fa-tags",
            impuestos_sin_codigo: "fa-percent",
            grupos_sin_nivel: "fa-list-ol",
            late_invoices: "fa-exclamation-circle",
            draft_invoices: "fa-file-text-o",
            draft_bills: "fa-file-text-o",
        };
        return iconos[item.key] || "fa-info-circle";
    },

    // ---- cuadre
    svBalanceCuadra() {
        const c = this.sv.cuadre || {};
        return Math.abs(c.diferencia || 0) < 0.01;
    },
    svBalanceValue() {
        const c = this.sv.cuadre || {};
        return this.svBalanceCuadra() ? "Cuadra" : this.formatMoney(c.diferencia || 0);
    },
    svBalanceSecondary() {
        const c = this.sv.cuadre || {};
        return `Activos ${this.formatMoney(c.activos || 0)} · Pasivos y capital ${this.formatMoney(c.pasivos_capital || 0)}`;
    },
    svResultadoSecondary() {
        const c = this.sv.cuadre || {};
        return `Ingresos ${this.formatMoney(c.ingresos || 0)} · Costos y gastos ${this.formatMoney(c.costos_gastos || 0)}`;
    },

    // ---- accesos
    async onSvOpenReport(report) {
        const p = (this.state.snapshot && this.state.snapshot.period) || {};
        const company = this.state.snapshot && this.state.snapshot.company;
        await this.action.doAction({
            type: "ir.actions.client",
            tag: "eh_account_dynamic_report",
            name: report.name,
            context: {
                report_code: report.code,
                sv_options: {
                    date: { mode: "range", date_from: p.date_from || "", date_to: p.date_to || "" },
                    posted_only: p.posted_only !== false,
                    ...(company ? { company_ids: [company.id] } : {}),
                },
            },
        });
    },
});
