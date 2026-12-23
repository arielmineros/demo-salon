# -*- coding: utf-8 -*-
{
    "name": "SV Suscripciones recurrentes",
    "version": "18.0.1.0.0",
    "summary": 'Suscripciones y facturación recurrente para Odoo Community: planes, cobro automático, MRR y portal de cliente.',
    "description": """
Suscripciones para Odoo Community
=================================

Adaptación del módulo c_subscription de Codfy (LGPL-3), renombrado a
sv_suscripciones para este proyecto.

Lleva las suscripciones de Odoo Enterprise a Community: convierte una orden de
venta en un contrato recurrente con un plan de facturacion, factura de forma
automatica cada periodo y (opcionalmente) cobra la tarjeta del cliente.

FASE 1 (este release): modelo de datos y flujo base
    - Planes de suscripcion (periodicidad semanal / mensual / anual).
    - Estado de la suscripcion (cotizacion, en progreso, pausada, cancelada,
      renovada) con su barra de estado y acciones.
    - Productos recurrentes e ingreso recurrente mensual (MRR) por contrato.
    - Razones de cierre y seguridad por rol.

Las siguientes fases agregan: crons de facturacion + cobro automatico,
recordatorios de pago, metricas/MRR historico, reportes (pivote/grafico) y el
portal de cliente.
""",
    "author": "Codfy",
    "website": "https://www.codfy.mx",
    "category": "Sales/Subscriptions",
    "license": "LGPL-3",
    "depends": [
        "sale_management",
        "payment",
    ],
    "data": [
        "security/subscription_security.xml",
        "security/ir.model.access.csv",
        "wizard/subscription_close_wizard_views.xml",
        "views/sale_subscription_plan_views.xml",
        "views/sale_order_close_reason_views.xml",
        "views/product_template_views.xml",
        "views/sale_order_views.xml",
        "views/sale_subscription_views.xml",
        "views/sale_order_log_report_views.xml",
        "views/sale_subscription_portal_templates.xml",
        "views/sale_subscription_menus.xml",
        "data/sale_subscription_data.xml",
        "data/subscription_cron_data.xml",
    ],
    "images": ["static/description/assets/images/main_screenshot.gif"],
    "installable": True,
    "application": True,
    "auto_install": False,
}
