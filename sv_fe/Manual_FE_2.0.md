# Manual de configuración: normativas FE en `sv_fe`

Este manual cubre dos casos: **A)** actualizar una instancia que ya factura con `sv_fe` y pasarla a la Normativa 2.0, y **B)** instalar `sv_fe` desde cero.

> Estado: el código de la versión `18.0.17.0.0` se verificó solo de forma estática (compilación, XML, permisos). Antes de usarlo con un cliente, haga el procedimiento completo en una copia de su base y contra el ambiente de pruebas de Hacienda (`00`, `https://apitest.dtes.mh.gob.sv`). Nunca pruebe contra producción.

## Conceptos que necesita saber

| Concepto | Qué es |
| --- | --- |
| **Normativa** (`sv_fe.normativa`) | Conjunto de reglas de Hacienda: 1.0 (la actual de los clientes) y 2.0. Cada empresa tiene una normativa activa. |
| **Esquema** (`sv_fe.esquema_dte`) | Versión del JSON de un documento (p. ej. CCF v3 en la 1.0, CCF v4 en la 2.0) o de un evento (invalidación, contingencia). |
| **Implementado** | Marca los esquemas que el módulo sabe construir. Solo esos se usan para emitir DTE nuevos. |
| **Versión congelada** | Cada DTE guarda el esquema con el que se emitió. Una vez sellado por Hacienda no cambia, aunque la empresa cambie de normativa. |
| **Política de invalidación** | Con qué evento se anula un DTE de una normativa anterior: `vigente` (evento de la normativa activa de la empresa, valor por defecto) u `original` (evento de la normativa en que se emitió el DTE). |

Los menús están en **Contabilidad > Configuración > Normativas FE** y **Esquemas DTE**. Requieren el grupo *Admin SV FE (Acceso Total)* o administrador del sistema.

* * *

## Parte A: instancia ya implementada (con `sv_fe` en producción)

El objetivo es que, tras actualizar, **todo siga funcionando igual** (normativa 1.0) y que el paso a 2.0 sea una decisión posterior, hecha una sola vez.

### A.1 Antes de actualizar

1.  **Respaldo** de la base de datos y del filestore.
    
2.  **Trabaje primero en una copia.** Restaure el respaldo en un servidor de pruebas y haga ahí todo el procedimiento.
    
3.  Confirme la versión instalada:
    
    ```sql
    SELECT latest_version FROM ir_module_module WHERE name = 'sv_fe';
    ```
    
    Debe dar `18.0.16.0` (o menor). Si da una versión **mayor** que `18.0.17.0.0`, la migración no correrá: avise antes de continuar.
    
4.  Anote cuántos DTE tiene sin sello (rechazados o en contingencia); después de la transición se reemitirán con la normativa nueva:
    
    ```sql
    SELECT count(*) FROM account_move WHERE state='posted' AND sello IS NULL AND doc_firmado IS NOT NULL;
    ```
    
5.  Anote la versión configurada hoy en cada tipo de documento fiscal (Contabilidad > Configuración > Documentos Fiscales > sección *Factura Electronica*) para compararla después.
    

### A.2 Actualizar el módulo

```
odoo -u sv_fe,sv_point_of_sale -d <base>
```

(incluya los módulos que dependan de `sv_fe` que tenga instalados). Revise el log: no debe haber errores, y debe ver líneas de la migración como `sv_fe: N registros de account_move con esquema DTE identificado`.

### A.3 Verificar que nada cambió (todavía en normativa 1.0)

1.  **Empresa:** Ajustes > Empresas > su empresa > pestaña *Factura Electronica*. *Normativa FE* debe decir **Normativa 1.0** (la migración la asigna a toda empresa que ya emitió DTE).
    
2.  **Tipos de documento fiscal:** el campo *Versión* (ahora calculado, solo lectura) debe coincidir con lo que anotó en A.1. Si un tipo tenía una versión distinta de la vigente en 1.0, la migración la conservó en *Esquema fijado*; en el log aparece `conserva la versión X`. Si apareció un aviso `tenía la versión X ... que el módulo no construye`, esa versión ya no se usa: revise el caso con soporte.
    
3.  **Históricos:** abra un DTE antiguo sellado. En su pestaña FE el campo *Versión DTE emitido* debe tener la versión de su JSON.
    
4.  **Regresión automática** (recomendado, en la copia):
    
    ```
    odoo shell -c <conf> -d <base_copia> --no-http --log-level=error < sv_fe/scripts/regresion_json.py
    ```
    
    Regenera el JSON de los DTE ya procesados y lo compara con el aceptado por Hacienda. Debe decir que son idénticos. También imprime con qué esquema de invalidación se anularía hoy cada tipo.
    
5.  **Prueba de emisión** en ambiente `00`: emita un DTE de cada tipo que use el cliente y confirme `PROCESADO`.
    
6.  **Prueba de invalidación** en `00` de un DTE antiguo. Debe funcionar igual que antes.
    

Si todo está bien, la instancia puede quedar en 1.0 tanto tiempo como se necesite.

### A.4 Preparar el paso a Normativa 2.0

La 2.0 exige el **Distrito (CAT-008)** en toda dirección. Haga esto *antes* de activar:

1.  **Empresa emisora:** en el contacto de la empresa, pestaña *Factura Electronica*, complete Municipio y **Distrito**. El distrito depende del departamento del municipio.
    
2.  **Clientes:** cualquier contacto con municipio necesita distrito (las facturas de exportación, tipo 11, no lo exigen). Los DTE de un cliente sin distrito se **bloquean** con un mensaje que lo indica. Busque pendientes:
    
    ```sql
    SELECT count(*) FROM res_partner WHERE fe_municipio_id IS NOT NULL AND fe_distrito_id IS NULL;
    ```
    
    Complételos manualmente o por importación. El asistente de activación le muestra este conteo.
    
3.  **Cajas:** confirme que las cajas tengan sus códigos de establecimiento y punto de venta (`codEstable`, `codPuntoVenta`). En 2.0 ya no se envían los códigos `...MH`.
    
4.  **POS y otros módulos que generan DTE:** pruebe un flujo completo (venta, DTE, correo) en la copia con la 2.0 activa.
    

### A.5 Activar la Normativa 2.0 (una sola vez por empresa)

Haga primero todo el procedimiento en la **copia con ambiente `00`**.

1.  Empresa > pestaña *Factura Electronica* > junto a *Normativa FE*, botón **Activar normativa**.
2.  Elija *Normativa 2.0*. El asistente muestra:
    - **Impide la activación** (en rojo): tipos de documento sin esquema implementado en esa normativa, o empresa emisora sin distrito. Corríjalo y vuelva a abrir el asistente.
    - **Advertencias** (en naranja): contactos sin distrito y DTE firmados sin sello que se reemitirán en la nueva versión.
3.  Pulse **Activar**. Desde ese momento:
    - Los DTE **nuevos** se emiten con los esquemas 2.0.
    - Los DTE **ya sellados** conservan su versión y se pueden seguir invalidando.
    - Los DTE firmados pero **sin sello** que se reintenten se emitirán en 2.0.
    - Si el asistente se activa con un esquema fijado de otra normativa en algún tipo de documento, se quita el fijado.

> Los tipos de documento 08 (Comprobante de liquidación) y 09 (Documento contable de liquidación) todavía no están implementados en este módulo. Si el cliente tiene documentos fiscales configurados con esos tipos, el asistente bloqueará la activación hasta que se desactiven o se retire el tipo de DTE de su configuración.

### A.6 Validar en ambiente `00` con 2.0 activa

1.  Emita un DTE de cada tipo y confirme `PROCESADO`.
2.  **Invalide un DTE antiguo (1.0)** con la política por defecto (`vigente`: evento de invalidación v3). Si Hacienda lo rechaza, vaya a Contabilidad > Configuración > Normativas FE > *Normativa 2.0* y cambie *Invalidación de DTE de normativas anteriores* a *Con el evento de la normativa en que se emitió el DTE* (`original`: evento v2); pruebe de nuevo y deje la política que Hacienda acepte.
3.  Invalide un DTE emitido ya en 2.0.
4.  Reintente un DTE que haya quedado rechazado antes de la activación; debe salir en 2.0.

### A.7 Pase a producción

1.  Repita A.1 a A.5 en la instancia productiva, en una ventana sin facturación.
2.  Ambiente de la empresa: confirme que apunta al ambiente de producción antes de reanudar la emisión.
3.  Emita y envíe un DTE real de bajo riesgo para confirmar `PROCESADO`.

### A.8 Marcha atrás

- **Antes de activar la 2.0:** restaure el respaldo. Nada más cambia.
- **Después de activar:** el asistente permite elegir *Normativa 1.0* de nuevo, y los DTE nuevos vuelven a emitirse en 1.0. Los emitidos en 2.0 conservan su versión. No se pierde ninguna invalidación. Use esto solo como contingencia: Hacienda ya aceptó esos documentos como 2.0.

* * *

## Parte B: instalación desde cero

### B.1 Requisitos

- Odoo 18 con los módulos `sv_accounting` y `sv_caja` disponibles en los addons (dependencias de `sv_fe`: `base`, `account`, `sv_accounting`, `sv_caja`, `web`).
- Un firmador de Hacienda accesible por HTTP (servicio aparte) y las credenciales del ambiente de pruebas (`00`). Para producción, las de producción.
- Certificado/llave privada de la empresa y usuario/clave de la API de Hacienda.

### B.2 Instalación

1.  Instale el módulo **sv_electronica** (carpeta `sv_fe`) desde Aplicaciones, o por línea de comandos:
    
    ```
    odoo -i sv_fe -d <base>
    ```
    
2.  Al instalar se cargan los catálogos de Hacienda (actividades, departamentos, municipios, **distritos**, etc.), las secuencias y las **normativas y esquemas**.
    
3.  Las empresas existentes quedan con la normativa **más reciente con esquemas implementados** (hoy 2.0). Las empresas que cree después también.
    
    - Si quiere operar en 1.0, use el botón *Activar normativa* de la empresa antes de emitir (el asistente deja pasar a 1.0 sin exigir distrito).

### B.3 Configuración de la empresa

1.  **Contacto de la empresa:** NIT, NRC, nombre, teléfono, correo, actividad económica, **Municipio y Distrito** y dirección.
2.  **Ajustes > Empresas > pestaña *Factura Electronica*:**
    - *Ambiente*: el de Hacienda (ver B.4).
    - *Modelo de facturación*, *Modelo de transmisión*, *Tipo de contingencia* y *Tipo de establecimiento*.
    - *Normativa FE*: debe aparecer la activa. Cámbiela solo con el botón.
3.  **Cajas** (`odoosv.caja`): código de establecimiento y punto de venta (`codEstable`, `codPuntoVenta`; y los `...MH` solo si trabaja en 1.0).

### B.4 Ambiente de Hacienda

En el menú de ambientes (`sv_fe.ambiente`) cree o edite el ambiente:

| Campo | Valor |
| --- | --- |
| Código | `00` pruebas, `01` producción |
| URL | `https://apitest.dtes.mh.gob.sv` (pruebas) / URL de producción |
| Usuario y contraseña | Los de la API de Hacienda |
| Llave privada | La de firma del certificado |
| Firmador | URL del servicio de firma |

Use el botón **Probar conexión** para validar las credenciales antes de emitir. Mantenga la empresa en el ambiente `00` hasta terminar las pruebas.

### B.5 Catálogos maestros del negocio

1.  **Impuestos:** cada impuesto con su *Tributo* de Hacienda; el IVA debe usar el tributo **20**. Los *grupos de impuestos* deben tener exactamente los códigos `iva`, `exento`, `nosujeto`, `retencion`, `persepcion`, `isr` (y `nogravada` si la instancia lo usa).
2.  **Productos:** *Tipo de ítem*. **Unidades de medida:** *Unidad* de Hacienda.
3.  **Términos de pago:** *Condición*. **Diarios:** *Forma de pago*.
4.  **Clientes:** NIT/DUI, NRC, actividad, municipio y **distrito** (ver nota de la 2.0 en A.4).

### B.6 Tipos de documento fiscal

Contabilidad > Configuración > Documentos Fiscales. Para cada documento a emitir (factura 01, CCF 03, nota de crédito 05, etc.), en la sección *Factura Electronica*:

- *Tipo de documento* (el DTE de Hacienda), *Tipo de generación*, *Numeración* (secuencia) y las opciones de reversión.
- **No** necesita fijar la versión: *Versión* es calculada y muestra la que se usará. Use *Esquema fijado* solo si necesita una versión puntual distinta de la vigente de la normativa.
- Si el tipo no tiene un esquema implementado en la normativa de la empresa, el sistema lo indica al emitir.

### B.7 Seguridad

Asigne a quien administre la facturación electrónica el grupo **Admin SV FE (Acceso Total)** (puede ver y editar normativas, esquemas y activar normativa). Los emisores usan *Emisores FE (Solo Lectura)*. El grupo *Descargar DTES* da acceso al módulo de descarga masiva.

### B.8 Pruebas antes de producción

1.  Emita un DTE de cada tipo en ambiente `00` y confirme `PROCESADO`.
2.  Invalide uno y confirme que Hacienda lo acepta.
3.  Pruebe contingencia si el cliente la usa.
4.  Pruebe un cliente **sin distrito** y confirme que el sistema lo bloquea con un mensaje claro.
5.  Cambie la empresa al ambiente de producción solo al terminar.

* * *

## Cómo se soportan versiones nuevas (referencia para el equipo de desarrollo)

- **Versión nueva de un documento** (p. ej. CCF v5): un registro en `data/data_normativa.xml` y la rama en su builder (`esquema.version >= 5`). Márquelo `implementado` cuando el builder esté listo. Si debe adoptarse antes que el resto de la normativa, fíjelo por tipo de documento en *Esquema fijado*.
- **Normativa nueva** (p. ej. 3.0): registro en `sv_fe.normativa`, sus esquemas, y ramas `_desde('3.0')` solo donde cambie algo. Después, cada empresa la activa con el asistente.
- **Verificación:** `sv_fe/scripts/regresion_json.py` confirma que los DTE históricos regeneran igual.

## Limitaciones conocidas

- Los tipos 08 y 09 aún no están implementados; tampoco los documentos y eventos nuevos de v2 (liquidación, retorno, operaciones especiales).
- En donación (15) y exportación (11) el emisor sigue enviando `tipoEstablecimiento` y no hay `fusion` en 01, 03, 11, 14 y 15 en 2.0. Confírmelo contra el Anexo VI de Hacienda en las pruebas del ambiente `00`.
- El código no se ha ejecutado contra un Odoo real en esta revisión: los pasos de las partes A y B son la lista de verificación para hacerlo.