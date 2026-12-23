# Módulo sv_fe

## Propósito general

Este addon implementa la facturación electrónica de El Salvador dentro de Odoo. El módulo se declara en [__manifest__.py](__manifest__.py) y depende de `base`, `account`, `sv_accounting`, `sv_caja` y `web`. Su objetivo principal es extender la gestión contable y de documentos con catalogos, autenticación con Hacienda, generación de DTE y reportes asociados.

## Estructura del módulo

- `models/`: lógica central del módulo.
  - `catalogos.py`: define modelos maestros como ambientes, tipo de documento, modelo, transmisión y otros catalogos.
  - `dte_account_move.py`: extiende `account.move` con campos y lógica para operación DTE, tax info, QR y manejo del documento fiscal.
  - `partner.py`, `product_template.py`, `dte_stock_picking.py`, `reversal.py`: integraciones con contactos, productos, entregas y anulaciones.
  - `descarga_dtes.py`, `reiniciar_sca.py`, `wizard_donacion.py`: utilidades operativas y flujos de apoyo.
- `data/`: registros maestros y secuencias XML. Aquí se cargan ambientes, tipos de documento, municipios, identificaciones, formas de pago, etc.
- `views/`: pantallas y formularios de configuración y administración del módulo.
- `reports/`: plantillas XML para DTE, JSON y remisiones.
- `security/`: permisos y accesos para modelos personalizados.
- `wizard/`: asistentes y procesos de ayuda.

## Flujo funcional principal

### 1. Configuración de ambientes

En `catalogos.py` existe el modelo `sv_fe.ambiente`, que guarda la URL, usuario, contraseña, token y vencimiento del token de Hacienda. Tiene métodos como:

- `action_test_hacienda_connection()`: prueba autenticación contra Hacienda.
- `get_token()`: solicita o renueva el token si expiró o no existe.

Esto permite que el sistema pueda autenticarse contra el servicio del Ministerio de Hacienda antes de emitir o consultar documentos.

### 2. Extensión de facturas y movimientos contables

En `dte_account_move.py` se hereda de `account.move` mediante `sv_fe_move` (`_inherit='account.move'`). Ahí se agregan campos como:

- `tipo_operaciondte`
- `tipo_operaciondte_compras`
- `clasificacion`
- `tipo_ingresodte`
- `es_factura_devolucion`
- `fecha_retencion`
- `generacion_retencion`
- `incluye_retencion`

También se calculan valores del QR y se prepara la integración de documentos tributarios con la factura Odoo.

### 3. Catálogos y registros base

El módulo carga datos XML desde `data/*.xml` para registrar:

- actividades económicas
- departamentos y municipios
- tipos de documento
- tipos de persona
- estimación de cotización/regimen
- catalogos de facturación
- secuencias

Esto hace que el sistema tenga los valores maestros necesarios para emitir documentos válidos.

### 4. Reportes y documentos DTE

La carpeta `reports/` contiene XML de documentos y salidas JSON, como:

- `dte_general.xml`
- `dte_remison.xml`
- `dte_donacion.xml`
- `dte_json.xml`
- `json_remision.xml`

Estos archivos se usan para presentar y generar los documentos tributarios según el formato requerido por la normativa de El Salvador.

### 5. Seguridad y UI

El módulo integra vistas y permisos para configurar:

- ambientes
- tipos de documentos
- compañías
- socios
- productos
- diarios
- stock
- contabilidad

La seguridad está definida en `security/security.xml` y `security/ir.model.access.csv`.

### 6. Versiones de esquema y normativas FE

Las versiones del JSON de Hacienda se manejan como datos, no en código:

- `sv_fe.normativa` (Normativa 1.0, 2.0, ...) y `sv_fe.esquema_dte` (documento + versión + normativa) se cargan desde `data/data_normativa.xml`. `implementado` marca lo que los builders saben construir.
- La empresa tiene `fe_normativa_id`. Se cambia una sola vez con el botón "Activar normativa", que valida requisitos (esquemas implementados, distrito del emisor).
- `odoosv.fiscal.document.fe_esquema_id` permite fijar una versión puntual de un documento; `version` ahora es calculado.
- Cada DTE guarda `fe_esquema_id` al emitirse (mixin `sv_fe.dte.mixin`). Una vez sellado no cambia: los históricos conservan su versión.
- La invalidación usa el esquema de evento de la normativa vigente de la empresa (o el de la normativa del DTE si `politica_invalidacion = original`).
- En los builders se ramifica con `f._fe_esquema()._desde('2.0')` (o `esquema.version >= n` para un cambio puntual de un documento). Una normativa nueva hereda el comportamiento de las anteriores salvo donde se agregue una rama `_desde('3.0')`.

Para soportar una versión nueva: agregar el registro en `data/data_normativa.xml`, la rama en el builder y marcarlo `implementado`. Para verificar que los históricos no cambian: `scripts/regresion_json.py` en `odoo shell`.

### 7. Transmisión en segundo plano (queue_job)

Todas las llamadas al firmador y a MH pasan por `models/mh_client.py`, que clasifica los errores en temporales (red, timeout, HTTP 5xx: se reintenta) y definitivos (rechazo del firmador o credenciales: no se reintenta). El token se guarda con su vencimiento y se renueva en un cursor aparte con el ambiente bloqueado.

Los botones del formulario encolan el trabajo (`models/dte_queue.py`, en el mixin `sv_fe.dte.mixin`):

1. **Transmitir DTE** (`action_transmitir_dte`): valida y arma el JSON en el momento, deja el DTE `EN COLA` y encola `_job_transmitir_dte`.
2. El trabajo firma y transmite. Si MH lo procesa, encola `_job_generar_reportes_dte` y este `_job_enviar_correo_dte`, cada uno en su transacción.
3. Los errores temporales se reintentan según `data/queue_job.xml`. En el último intento el DTE queda `POR TRANSMITIR` y el usuario recibe una actividad. Antes de reintentar se consulta a MH si ya recibió el documento, para no transmitirlo dos veces.

`generar_fe()` y `revertir_fe()` siguen siendo síncronos: los usan el POS y sus crons.

Configuración de Odoo necesaria (sin ella los trabajos se crean pero no se ejecutan):

```ini
[options]
workers = 2
server_wide_modules = base,web,queue_job

[queue_job]
channels = root:4,root.sv_fe:2
```

Para depurar sin la cola, `QUEUE_JOB__NO_DELAY=1` ejecuta los trabajos en el momento. Pruebas: `odoo -d <bd> -i sv_fe --test-enable --test-tags /sv_fe --stop-after-init`.

### 8. DTE TEST (demostraciones sin Hacienda)

El botón verde **DTE TEST** de la factura (`models/dte_test.py`) arma el JSON y el PDF con los mismos métodos que el envío real, los adjunta en el chatter y muestra el estado elegido en el asistente (PROCESADO, RECHAZADO, INVALIDADO o POR TRANSMITIR). No firma, no transmite y no envía correo.

- El resultado queda en `dte_test_estado`, `dte_test_sello` y `dte_test_respuesta`. No toca `sello` ni `dte_estado`, así que la factura no cuenta como transmitida en los reportes y se puede transmitir después.
- El JSON adjunto lleva ambiente `00` y el sello simulado empieza con `TEST`; el PDF indica que es un documento de prueba.
- Usa el código de generación y el número de control reales de la factura, igual que la vista previa del PDF.

## Puntos importantes para trabajar sobre este módulo

1. Siempre revisar el `__manifest__.py` antes de hacer cambios para confirmar dependencias y archivos cargados.
2. La lógica tributaria está muy acoplada a la factura contable (`account.move`), así que cualquier cambio de estructura debe validar compatibilidad con el flujo de emisión.
3. Los tokens de Hacienda se manejan con fecha de vencimiento; no se debe asumir que el token siempre está vigente.
4. El módulo usa muchas definiciones XML y archivos de datos, por lo que cambios de ID, nombre de modelo o permisos pueden afectar la instalación y la visualización.
5. El idioma predominante en el código y en la UI es el español, por lo que conviene mantener ese estilo al agregar campos o mensajes.

## Archivos clave

- [__manifest__.py](__manifest__.py)
- [models/catalogos.py](models/catalogos.py)
- [models/dte_account_move.py](models/dte_account_move.py)
- [security/ir.model.access.csv](security/ir.model.access.csv)
- [reports/dte_general.xml](reports/dte_general.xml)
- [views/account_move.xml](views/account_move.xml)

## Observación general

Este módulo no es un “CRUD genérico”; es un addon de integración fiscal. Su funcionamiento depende de la relación entre Odoo, los catálogos de Hacienda, los datos maestros del sistema y los XML de documentos de emisión.
