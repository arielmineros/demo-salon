-- =====================================================================
-- Renombra en la base de datos los módulos de ERP Heritage a los nombres
-- nuevos del repositorio, SIN desinstalarlos (no se pierden permisos
-- asignados, vistas guardadas, notas ni bitácora):
--
--   eh_account_base             -> sv_base_eh
--   eh_account_dynamic_reports  -> sv_visor_eh
--   eh_account_dashboard        -> sv_panel_eh
--
-- Cuándo: una sola vez por base que ya tenga instalados los eh_account_*.
-- En una base nueva no hace falta: se instala sv_reportes_eh y listo.
--
-- Pasos:
--   1. Con el código VIEJO todavía en el servidor, desinstalar
--      "Dynamic Reports Pro" (eh_account_dynamic_reports_pro) desde
--      Aplicaciones. Este script se detiene si sigue instalado.
--   2. Detener Odoo.
--   3. Correr este script en la base:
--        psql -d <base> -v ON_ERROR_STOP=1 -f renombrar_modulos_eh.sql
--   4. Poner el código nuevo y actualizar:
--        odoo -d <base> -u sv_base_eh,sv_visor_eh,sv_panel_eh,sv_reportes_eh --stop-after-init
--   5. Iniciar Odoo.
-- =====================================================================
BEGIN;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM ir_module_module
               WHERE name = 'eh_account_dynamic_reports_pro'
                 AND state IN ('installed', 'to upgrade', 'to remove')) THEN
        RAISE EXCEPTION 'Primero desinstale "Dynamic Reports Pro" (eh_account_dynamic_reports_pro) desde Aplicaciones.';
    END IF;
    IF EXISTS (SELECT 1 FROM ir_module_module
               WHERE name IN ('sv_base_eh', 'sv_visor_eh', 'sv_panel_eh')) THEN
        RAISE EXCEPTION 'La base ya tiene módulos con los nombres nuevos: el renombrado ya se hizo o hay que limpiarlos antes.';
    END IF;
END $$;

CREATE TEMP TABLE sv_eh_renombres (viejo varchar, nuevo varchar) ON COMMIT DROP;
INSERT INTO sv_eh_renombres VALUES
    ('eh_account_base', 'sv_base_eh'),
    ('eh_account_dynamic_reports', 'sv_visor_eh'),
    ('eh_account_dashboard', 'sv_panel_eh');

-- Módulo y dependencias declaradas
UPDATE ir_module_module m SET name = r.nuevo
  FROM sv_eh_renombres r WHERE m.name = r.viejo;
UPDATE ir_module_module_dependency d SET name = r.nuevo
  FROM sv_eh_renombres r WHERE d.name = r.viejo;
UPDATE ir_module_module_exclusion e SET name = r.nuevo
  FROM sv_eh_renombres r WHERE e.name = r.viejo;

-- Identificadores externos (XML IDs) de los registros de cada módulo
UPDATE ir_model_data d SET module = r.nuevo
  FROM sv_eh_renombres r WHERE d.module = r.viejo;
-- XML ID del propio módulo (base.module_<nombre>)
UPDATE ir_model_data d SET name = 'module_' || r.nuevo
  FROM sv_eh_renombres r WHERE d.module = 'base' AND d.name = 'module_' || r.viejo;

-- Llave de las vistas QWeb (<modulo>.<plantilla>)
UPDATE ir_ui_view v SET key = r.nuevo || substr(v.key, length(r.viejo) + 1)
  FROM sv_eh_renombres r WHERE v.key LIKE r.viejo || '.%';

COMMIT;
