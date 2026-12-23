/** @odoo-module **/
// Extiende el visor de sv_visor_eh para los reportes de
// El Salvador (códigos "sv_*"): opciones propias (nivel de detalle, saldos
// previos, firmas), parámetros iniciales desde "Reportes Personalizados" y
// desglose de grupos de cuentas. No modifica el comportamiento de los demás
// reportes del visor.

import { patch } from "@web/core/utils/patch";
import { EhDynamicReportViewer } from "@sv_visor_eh/components/dynamic_report/dynamic_report";

const SV_PREFIX = "sv_";
const SV_DRILLABLE = /^((sv_group|account)-\d+|sv_prefix-[a-z]+-\d+|sv_move-\d+-\d+|sv_(dia|total_dia)-\d{4}-\d{2}-\d{2}|sv_dia_cuenta-\d+-\d{4}-\d{2}-\d{2}-\d+)$/;

export const SV_NIVELES = [
    [1, "Nivel 1 (1 dígito)"],
    [2, "Nivel 2 (2 dígitos)"],
    [4, "Nivel 3 (4 dígitos)"],
    [6, "Nivel 4 (6 dígitos)"],
    [8, "Nivel 5 (8 dígitos)"],
];

function svDefaultOptions() {
    const today = new Date();
    const pad = (n) => String(n).padStart(2, "0");
    const todayIso = `${today.getFullYear()}-${pad(today.getMonth() + 1)}-${pad(today.getDate())}`;
    return {
        // Por defecto el mes en curso (un año de movimientos es pesado)
        date: { mode: "range", date_from: `${today.getFullYear()}-${pad(today.getMonth() + 1)}-01`, date_to: todayIso },
        sv_nivel_detalle: 4,
        sv_acumulativo: false,
        sv_representante: "",
        sv_contador: "",
        sv_auditor: "",
        sv_cuenta_desde: "1",
        sv_cuenta_hasta: "9",
        sv_mostrar_detalle: true,
        sv_analitica_ids: [],
    };
}

// Valores por defecto propios de cada reporte (los mismos que su reporte SV)
const SV_REPORT_DEFAULTS = {
    sv_libro_mayor: { sv_acumulativo: true },
};

patch(EhDynamicReportViewer.prototype, {
    setup() {
        super.setup(...arguments);
        this._svPendingCompanyIds = null;
        this.state.svAnaliticas = [];
        if (!this.isSvReport()) {
            return;
        }
        const ctx = (this.props.action && this.props.action.context) || {};
        const initial = {
            ...svDefaultOptions(),
            ...(SV_REPORT_DEFAULTS[this.reportCode] || {}),
            ...(ctx.sv_options || {}),
        };
        // bootstrap() fija las compañías permitidas; la del asistente se
        // aplica justo antes del primer cálculo (ver refresh()).
        if (Array.isArray(initial.company_ids) && initial.company_ids.length) {
            this._svPendingCompanyIds = initial.company_ids.slice();
        }
        delete initial.company_ids;
        for (const [key, value] of Object.entries(initial)) {
            this.state.options[key] = key === "date" ? { ...value } : value;
        }
    },

    isSvReport() {
        return typeof this.reportCode === "string" && this.reportCode.startsWith(SV_PREFIX);
    },

    async bootstrap() {
        if (this.isSvReport()) {
            // Opciones del control "Columnas analíticas" (Estado de Resultados)
            try {
                this.state.svAnaliticas = await this.orm.call(
                    "eh.account.dynamic.report", "sv_analytic_choices", [],
                );
            } catch {
                this.state.svAnaliticas = [];
            }
        }
        return super.bootstrap(...arguments);
    },

    onSvAnaliticasChange(event) {
        this.state.options.sv_analitica_ids = [...event.target.selectedOptions]
            .map((opt) => parseInt(opt.value, 10))
            .filter((id) => Number.isInteger(id));
        this.refresh();
    },

    async refresh() {
        if (this._svPendingCompanyIds) {
            this.state.options.company_ids = this._svPendingCompanyIds;
            this._svPendingCompanyIds = null;
        }
        return super.refresh(...arguments);
    },

    isDrillableLine(line) {
        if (this.isSvReport()) {
            return Boolean(line && typeof line.id === "string" && SV_DRILLABLE.test(line.id));
        }
        return super.isDrillableLine(...arguments);
    },

    savedViewOptionDefaults() {
        const defaults = super.savedViewOptionDefaults(...arguments);
        if (!this.isSvReport()) {
            return defaults;
        }
        const sv = svDefaultOptions();
        delete sv.date;
        return { ...defaults, ...sv };
    },

    svSupports(control) {
        // Cada reporte SV declara en su payload qué controles usa (meta.sv_controls)
        const meta = this.state.payload && this.state.payload.meta;
        if (!meta || !Array.isArray(meta.sv_controls)) {
            return false;
        }
        return meta.sv_controls.includes(control);
    },

    svDetalleLabel() {
        const meta = this.state.payload && this.state.payload.meta;
        return (meta && meta.sv_detalle_label) || "Mostrar detalle de movimientos";
    },

    svNivelChoices() {
        return SV_NIVELES;
    },

    onSvNivelChange(event) {
        const value = parseInt(event.target.value, 10);
        this.state.options.sv_nivel_detalle = Number.isInteger(value) ? value : 4;
        this.refresh();
    },

    onSvAcumulativoToggle(event) {
        this.state.options.sv_acumulativo = event.target.checked;
        this.refresh();
    },

    onSvCuentaChange(key, event) {
        this.state.options[key] = (event.target.value || "").trim();
        this.refresh();
    },

    onSvDetalleToggle(event) {
        this.state.options.sv_mostrar_detalle = event.target.checked;
        this.refresh();
    },

    onSvFirmaChange(key, event) {
        // Las firmas solo salen en el Excel: no hace falta recalcular.
        this.state.options[key] = event.target.value || "";
    },
});
