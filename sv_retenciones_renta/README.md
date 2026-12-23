# sv_retenciones_renta — Retenciones de Impuesto sobre la Renta (El Salvador)

Módulo para Odoo 18 Community. Registra las retenciones de renta desde la factura de proveedor o el
recibo de nómina que las origina hasta el anexo de la declaración mensual F-14 y el informe anual F-910.

## 1. Instalación

Dependencias (todas en este repositorio o en Odoo Community):

| Módulo | Para qué |
|---|---|
| `account` | Facturas, asientos y pagos |
| `hr`, `om_hr_payroll`, `om_hr_payroll_account` | Nómina Community (Odoo Mates); `hr_payroll` es de Enterprise y no se usa |
| `sv_rrhh` | Reglas de planilla de El Salvador, datos del empleado (NIT, DUI, AFP) y parámetro del aguinaldo exento |
| `sv_partner` | NIT, DUI, nombres y apellidos del contacto |
| `sv_accounting` | Grupo de impuestos ISR de la compañía |
| `sv_fe` | Columnas del anexo en la compra (tipo de operación, clasificación, sector, tipo de costo/gasto) |

Python: `xlsxwriter` (ya lo pide `sv_rrhh`). No hace falta `report_xlsx`.

Pasos:

1. Copiar la carpeta `sv_retenciones_renta` en la ruta de addons.
2. Actualizar la lista de aplicaciones e instalar **Gestión de Retenciones de Impuesto sobre la Renta – El Salvador**.
3. Al instalar, el módulo llena la configuración vacía de todas las compañías con las reglas de `sv_rrhh`
   y los tipos de retención de nómina, y pone el código MH 9300 a El Salvador.

> `sv_fe` hereda `stock.picking` sin declarar `stock` en sus dependencias. En una base sin Inventario hay que
> instalar `stock` antes.

## 2. Configuración

Todo está en **Retenciones Renta > Configuración** (solo para el grupo *Administrador de retenciones*).

### 2.1 Grupos

- **Usuario de retenciones:** consulta y registra retenciones, consulta períodos y declaraciones y genera reportes.
- **Administrador de retenciones:** además configura tipos, cuentas y reglas, valida y reabre períodos y administra
  las declaraciones F-14 y F-910.

### 2.2 Tipos de retención

Cada tipo lleva:

- El código de ingreso del apéndice del manual F-14.
- La clasificación tributaria: acreditable, definitiva, no domiciliados, operaciones financieras u otra.
- La base de cálculo.
- **Los porcentajes con su vigencia y base legal.** El módulo no trae porcentajes de ley: los carga el contador.
- Los valores por defecto de las columnas S a V del anexo.
- **Los impuestos de ISR de compras que lo generan.**
- La cuenta de pasivo y, para las retenciones manuales, la de contrapartida.

Los tipos de nómina **Servicios de carácter permanente** (código 01) y **Honorarios en planilla** (código 11)
vienen creados y no llevan porcentaje: el ISR de empleados lo calcula `sv_rrhh` con las tablas de retención.

### 2.3 Impuestos de ISR en compras

El impuesto de renta de compras ya existe (porcentaje negativo, p. ej. −10 %). Hay que:

1. Dejarlo en el grupo de impuestos ISR de la compañía (`sv_accounting`), o asignarlo a un tipo de retención.
2. Configurar su línea de reparto de impuesto con la cuenta *ISR retenido por pagar*.
3. Asignarlo al tipo de retención en **Contabilidad > Impuestos de ISR**.

### 2.4 Ajustes (Retenciones Renta > Configuración > Ajustes)

- **Reglas salariales por concepto:** ISR de empleados, ISR de honorarios, monto devengado, bonificaciones,
  aguinaldo, ISSS, AFP/IPSFA, INPEP, CEFAFA, Bienestar Magisterial e ISSS IVM. Se eligen reglas (registros), no
  códigos: así se distingue el `BASIC` de la planilla ordinaria del `BASIC` del aguinaldo.
- Estructuras que generan retenciones (vacío: todas).
- Tipos de retención de nómina y columnas S a V de la planilla.
- Diario para las retenciones manuales.
- Topes de AFP ($472.93) e ISSS ($30.00) que valida el anexo, y codificación de los archivos.

Valores por defecto con `sv_rrhh`:

| Concepto | Reglas |
|---|---|
| ISR empleados | `SV_ISR`, `SV_ISR_RECALC`, `SV_AGUINALDO_ISR` |
| ISR honorarios | `SV_ISR_FEES` |
| Devengado | `BASIC` (ordinaria, vacación, incapacidad), `SV_OT_DAY`, `SV_NIGHT_SHIFT`, `SV_HOLIDAY_DAY`, `SV_VACATION`, `SV_COMMISSION` |
| Aguinaldo | `BASIC` y `SV_AGUINALDO_BONUS` de la estructura de aguinaldo |
| ISSS / AFP | `SV_ISSS` / `SV_PENSION` |

La Quincena 25 y la indemnización no se incluyen por defecto: revise con el contador en qué código y anexo se
informan antes de agregarlas.

### 2.5 Países

Los sujetos no domiciliados necesitan el **código de país MH** (4 dígitos, tabla del manual F-14) en
**Configuración > Códigos de país MH**. Solo viene cargado el de El Salvador (9300).

## 3. Uso

### 3.1 Retenciones de proveedores

1. Registre la factura de compra con el impuesto de ISR en las líneas, como siempre.
2. Al **publicarla**, se crea una retención *Contabilizada* por cada línea de impuesto de ISR:
   - Base: la base del impuesto.
   - Importe: el ISR del asiento.
   - Tipo: el que tiene ese impuesto.
   - Columnas S a V: las de la factura.
3. La factura muestra la pestaña **Retenciones de renta** y el botón **Retenciones**. El pago también tiene un
   botón con las retenciones de las facturas que concilia.
4. Pasar la factura a borrador o cancelarla cancela su retención; al publicarla de nuevo se crea otra. Si la
   retención ya está en una declaración, no se permite.
5. Las notas de crédito de proveedor generan retenciones negativas, que restan en el mes.

**Retención manual** (p. ej. cuando se decide retener al pagar): **Retenciones de proveedores > Nuevo**.

1. Elija el contacto, el tipo, la factura relacionada y la base. El importe se calcula con el porcentaje vigente.
2. **Confirmar** y luego **Contabilizar** genera el asiento: debe la cuenta por pagar, haber el ISR por pagar.
   Si la factura está publicada, el asiento se concilia con ella y rebaja su saldo como un pago parcial.
3. **Revertir asiento** lo anula con un asiento de reversión.

### 3.2 Retenciones de nómina

1. Confirme los recibos de nómina como siempre (el asiento lo genera `sv_rrhh`).
2. Vaya a **Retenciones > Generar desde nómina**, elija el rango de fechas y, si quiere, estructuras o empleados.
3. Se crea una retención en **borrador** por recibo, con:
   - El devengado, el ISR, el aguinaldo exento y gravado, ISSS y AFP o IPSFA.
   - El código de ingreso: 01 si hubo retención, 60 si no, 11 para honorarios.
4. Revise y corrija lo necesario y **Confirme** (también desde la lista, con selección múltiple). Si el
   recibo tiene asiento publicado, la retención queda *Contabilizada* y se vincula a ese asiento.
   **No se genera otro asiento.**
5. Volver a procesar un recibo no duplica. Cancelar o pasar a borrador un recibo cancela su retención (si no está
   declarada).

### 3.3 Período y F-14

1. **Declaración F-14 > Preparar F-14**: elija año y mes. Se crea o reutiliza el período, se incluyen las
   retenciones confirmadas o contabilizadas del mes (cada una solo puede estar en un período) y se calcula el
   anexo: una línea por beneficiario, código de ingreso, columnas S a V y período.
2. **Validar**: valida el período (datos del beneficiario, código de ingreso, vigencia y porcentaje del tipo,
   columnas S a V) y luego las líneas (largos, negativos, topes de AFP/ISSS, porcentajes máximos de INPEP,
   IPSFA, CEFAFA, Bienestar Magisterial e ISSS IVM, aguinaldo gravado). Los errores quedan en
   **Resultado de la validación** y no dejan generar el archivo.
3. **Generar archivo** y **Descargar archivo**: `F14_MMAAAA.csv`.
4. Cargue el archivo en el portal de Hacienda.
5. Adjunte el comprobante y marque **Presentada**: las retenciones quedan *Declaradas* y ya no se pueden
   modificar ni eliminar.
6. Al pagar, adjunte el comprobante de pago y marque **Pagada**.
7. **Resumen** muestra los totales por clasificación y código de ingreso. Las retenciones se pueden agrupar por
   tipo, beneficiario o código.

Para una declaración modificatoria: un **administrador** usa **Reabrir** en el período. Queda registrado en el
historial; el período y el F-14 vuelven a borrador y las retenciones a *Incluidas*.

### 3.4 F-910

1. **Informe anual F-910 > Preparar F-910**: elija el ejercicio.
2. Se agrupan las retenciones ya incluidas en los períodos del año por beneficiario y código de ingreso, con el
   detalle mensual. Los códigos 01 y 60 de un empleado se unen: se informa todo el año en 01 si hubo retención
   en al menos un mes y en 60 si no la hubo en ninguno, como pide el manual.
3. **Validar** cruza estos datos y marca como advertencia o error lo que no cuadre:
   - Recibos con ISR sin retención registrada.
   - Retenido distinto del ISR del recibo o del apunte de la factura.
   - Detalle mensual que no suma el total anual.
   - Retenido mensual distinto del F-14 de cada mes.
   - Retenciones del año sin declarar.
4. **Generar archivo** (`F910_AAAA.csv`), cárguelo en Hacienda y marque **Presentado**.

### 3.5 Reportes

**Retenciones Renta > Reportes**: mensual (detalle), anual por beneficiario (con desglose mensual) y contable
(apuntes de cada retención), en PDF o Excel. Se puede filtrar por compañías, período o fechas, tipo, beneficiario
y estado. Los mismos PDF se imprimen desde la lista de retenciones, el período y el F-910.

## 4. Ejemplos contables

**Compra de servicios de $1,000.00 con retención del 10 % (sin IVA, para simplificar).** El asiento lo hace la
factura:

| Cuenta | Debe | Haber |
|---|---:|---:|
| Gasto por servicios | 1,000.00 | |
| ISR retenido por pagar | | 100.00 |
| Proveedores | | 900.00 |

La retención se registra y se enlaza a la factura sin otro asiento. El pago de $900.00 es un pago normal:
debe Proveedores, haber Bancos.

**Retención manual de $100.00 sobre una compra ya publicada sin ISR.** El asiento lo genera la retención:

| Cuenta | Debe | Haber |
|---|---:|---:|
| Proveedores (con el contacto) | 100.00 | |
| ISR retenido por pagar | | 100.00 |

El apunte de Proveedores se concilia con la factura: su saldo pasa de $1,000.00 a $900.00. **Revertir asiento**
genera el asiento contrario y deshace la conciliación.

**Nómina.** El asiento del recibo (de `sv_rrhh`) ya acredita *ISR retenido por pagar* con la regla de renta. La
retención solo se vincula a ese asiento. El reporte contable muestra el apunte de la cuenta acreedora de la regla
(o la del departamento, si `sv_rrhh` la define así).

**Pago del F-14:** debe ISR retenido por pagar, haber Bancos. Se registra en contabilidad como cualquier pago
de impuestos; el módulo solo marca la declaración como pagada y guarda el comprobante.

## 5. Archivos para Hacienda

### F-14: anexo de retenciones

Fuente: *Manual de usuario para la carga de archivo del anexo de retenciones … F-14 V16*, Ministerio de
Hacienda, octubre de 2025.

- Archivo CSV separado por `;`, sin encabezados, una línea por beneficiario, código de ingreso, columnas S a V y
  período. Nombre de 25 caracteres como máximo.
- Montos con punto decimal y dos decimales, sin separador de miles.

| Col. | Dato | Largo |
|---|---|---|
| A | Domicilio (1 domiciliado, 2 no domiciliado) | 1 |
| B | Código de país (9300 El Salvador) | 4 |
| C | Apellidos, nombres o razón social, en mayúsculas | 100 |
| D | NIT/NIF sin guiones (vacío si se informa el DUI) | 14 |
| E | DUI sin guiones (personas naturales domiciliadas desde enero 2022) | 9 |
| F | Código de ingreso | 2 |
| G | Monto devengado | 12 |
| H | Monto devengado por bonificaciones y gratificaciones | 12 |
| I | Impuesto retenido | 12 |
| J | Aguinaldo exento | 6 |
| K | Aguinaldo gravado | 12 |
| L | AFP | 6 |
| M | ISSS | 5 |
| N | INPEP | 5 |
| O | IPSFA | 5 |
| P | CEFAFA | 5 |
| Q | Bienestar Magisterial | 5 |
| R | ISSS IVM | 5 |
| S | Tipo de operación | 1 |
| T | Clasificación | 1 |
| U | Sector | 1 |
| V | Tipo de costo/gasto | 1 |
| W | Período MMAAAA | 6 |

Antes de febrero de 2024, las columnas S a V van en 0.

### F-910: informe anual

Fuente: *Manual de usuario para carga de archivos en Informe Anual de Retenciones F910*, DGII
(700-DGII-MN-2019-20674, actualizado en enero de 2022).

- Archivo CSV separado por `;`, sin encabezados, 51 columnas.
- Montos sin punto decimal: se multiplican por 100, así que $12,546.25 va como `1254625`. Las casillas sin valor
  llevan 0.

| Col. | Dato | Largo |
|---|---|---|
| A | Apellidos, nombres o razón social: mayúsculas, sin coma ni tildes | 40 |
| B | NIT (14 ceros para no domiciliados sin NIT) | 14 |
| C | Código de ingreso | 2 |
| D–N | Devengado, bonificaciones, retenido, aguinaldo exento, aguinaldo gravado, ISSS, AFP, IPSFA, CEFAFA, INPEP/ISSS IVM y Bienestar Magisterial | 15 c/u |
| O–AX | Por mes (enero a diciembre): gravado declarado en el F-14, renta retenida y AFP | 15 c/u |
| AY | Año | 4 |

Reglas del detalle mensual que aplica el módulo:

- Códigos 60, 81 y 83: retenido mensual en cero.
- Códigos 80 y 81: AFP mensual en cero.

## 6. Limitaciones conocidas

1. **Versiones de los formularios.** No se encontró publicada la especificación del **F-14 v17** ni del
   **F-910 v9**. Los archivos siguen el manual F-14 **v16** (octubre de 2025) y el manual F-910 de 2022. La
   versión es un campo de la declaración: si Hacienda cambia la estructura, hay que agregar la nueva versión en
   `models/retention_f14.py` (`F14_LAYOUTS`) o en `models/retention_f910.py`.
2. **Codificación y fin de línea.** Los manuales no los indican. Se usa Windows-1252 (como el CSV que genera
   Excel), configurable, y CRLF sin línea en blanco al final.
3. **NIT en el F-910.** El manual pide NIT de 14 caracteres. Si el beneficiario solo tiene DUI, se informa el DUI
   (9 dígitos) con una advertencia; verifique que el portal lo acepte.
4. **Porcentajes.** El módulo no trae porcentajes de ley (salvo el tipo DEMO de los datos de demostración):
   los configura el contador con su base legal. La validación exige que el retenido sea el porcentaje vigente
   (±$0.01), porque el portal rechaza diferencias.
5. **Momento de la retención.** Se reconoce al publicar la factura (acreditación). La retención al pagar se
   maneja como retención manual con asiento conciliado. No se automatiza en el asistente de pagos.
6. **Nómina.**
   - La fecha de la retención es la fecha contable del recibo (o su fecha final).
   - El domicilio de los empleados se asume en El Salvador (se puede corregir en la retención).
   - Los códigos 80 a 85 no se asignan solos: se ajustan en la retención antes de confirmarla.
7. **Topes y porcentajes máximos de cotización.** Son los del manual v16. Los topes de AFP e ISSS se configuran;
   los porcentajes máximos de INPEP, IPSFA, CEFAFA, Bienestar Magisterial e ISSS IVM están en `F14_V16_CONTRIBUTION_LIMITS`.
8. **Catálogo de países.** Solo se carga El Salvador; los demás códigos se ingresan desde la tabla del manual
   cuando haya sujetos no domiciliados.
9. **Sin conexión con Hacienda.** Los archivos se cargan a mano en el portal; la presentación y el pago se
   registran a mano con su comprobante.

## 7. Pruebas

```
odoo-bin -d <base> -i stock,sv_retenciones_renta --test-tags /sv_retenciones_renta --stop-after-init
```

Hay 28 pruebas que cubren:

- Catálogos y vigencias.
- Validaciones de porcentaje y de las columnas S a V.
- Retenciones de factura: publicar, borrador, nueva publicación sin duplicar y notas de crédito.
- Retención manual con asiento, conciliación y reversión.
- Nómina: códigos 01, 60 y 11, aguinaldo exento y gravado, sin duplicados.
- Multiempresa.
- Protección de las retenciones declaradas.
- Estructura de los archivos F-14 y F-910.
- Reportes PDF y Excel.
