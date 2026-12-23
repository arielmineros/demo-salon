# queue_job — Documentación de uso para Odoo 18

Módulo OCA que agrega una cola de jobs asíncronos a Odoo. Permite ejecutar métodos de modelos en background, con reintentos, prioridades, dependencias y control de concurrencia.

---

## Instalación y requisitos

- Módulo: `queue_job` (OCA/queue, rama 18.0)
- Dependencias Python: `requests`
- En `odoo.conf` debe existir: `server_wide_modules = web,queue_job`
- Requiere `--workers >= 1` para producción (en desarrollo funciona en modo threaded)
- Después de instalar, **reiniciar Odoo** obligatoriamente

---

## Concepto central

`with_delay()` convierte cualquier llamada a método en un job asíncrono:

```python
# Síncrono — bloquea al usuario
self.env['my.model'].browse(id).mi_metodo(arg1, arg2)

# Asíncrono — encola y retorna inmediatamente
self.env['my.model'].browse(id).with_delay().mi_metodo(arg1, arg2)
```

El job se guarda en la tabla `queue.job` de PostgreSQL. El Jobrunner lo despacha a un worker Odoo vía HTTP cuando hay capacidad disponible.

---

## API principal

### with_delay()

Disponible en todos los modelos Odoo. Retorna un `DelayableRecordset`.

```python
record.with_delay(
    priority=10,          # int. Menor = más urgente. Default: 10
    eta=None,             # int (segundos desde ahora), timedelta, o datetime. Cuándo ejecutar mínimo.
    max_retries=5,        # int. Reintentos antes de marcar failed. 0 = infinito. Default: 5
    description=None,     # str. Descripción legible del job. Default: docstring o nombre del método.
    channel="root",       # str. Canal de ejecución. Default: "root"
    identity_key=None,    # str o callable. Clave de deduplicación.
).nombre_metodo(args, kwargs)
```

**Importante:** el método llamado debe existir en el modelo del recordset. Los argumentos deben ser serializables a JSON (str, int, float, bool, list, dict, None) o recordsets de Odoo.

### delayable()

Versión explícita que requiere llamar `.delay()` al final. Permite el patrón builder:

```python
self.delayable()\
    .mi_metodo(arg1)\
    .set(priority=5)\
    .set(description="Descripción")\
    .delay()
```

---

## Parámetros detallados

### priority
```python
record.with_delay(priority=1).metodo()   # urgente
record.with_delay(priority=10).metodo()  # normal (default)
record.with_delay(priority=20).metodo()  # baja prioridad
```

### eta — tiempo mínimo de ejecución
```python
from datetime import timedelta, datetime

record.with_delay(eta=60).metodo()                        # en 60 segundos
record.with_delay(eta=timedelta(hours=2)).metodo()        # en 2 horas
record.with_delay(eta=datetime(2025, 6, 1, 8, 0)).metodo() # fecha exacta
```

### max_retries
```python
record.with_delay(max_retries=0).metodo()  # reintentar infinitamente
record.with_delay(max_retries=3).metodo()  # fallar después de 3 intentos
```

### identity_key — deduplicación
Evita crear un job si ya existe uno pendiente con la misma clave.

```python
# Clave estática
record.with_delay(identity_key="sync-productos").sincronizar()

# Clave dinámica (función que recibe el Job)
from odoo.addons.queue_job.job import identity_exact

record.with_delay(identity_key=identity_exact).mi_metodo()
# identity_exact usa: modelo + método + ids del recordset + todos los args

# Clave personalizada
def mi_clave(job):
    return f"factura-hacienda-{job.recordset.id}"

record.with_delay(identity_key=mi_clave).enviar_hacienda()
```

### channel
```python
record.with_delay(channel="root").metodo()            # canal raíz (default)
record.with_delay(channel="root.hacienda").metodo()   # subcanal hacienda
record.with_delay(channel="root.reportes").metodo()   # subcanal reportes
```

---

## Excepciones

```python
from odoo.addons.queue_job.exception import (
    RetryableJobError,   # error temporal, el job se reencola
    FailedJobError,      # error permanente, el job falla sin reintento
)
```

### RetryableJobError
Lanzar dentro del método del job para indicar que debe reintentarse:

```python
def enviar_a_hacienda(self):
    try:
        response = requests.post(URL, json=data, timeout=30)
        response.raise_for_status()
    except requests.Timeout:
        raise RetryableJobError("Timeout en Hacienda", seconds=60)
    except requests.HTTPError as e:
        if e.response.status_code == 429:
            raise RetryableJobError("Rate limit", seconds=300)
        if e.response.status_code >= 500:
            raise RetryableJobError("Error servidor Hacienda", seconds=120)
        raise  # 4xx = error permanente, no reintentar
```

Parámetros de `RetryableJobError`:
- `seconds`: segundos hasta el próximo intento (sobreescribe el retry_pattern)
- `ignore_retry`: si True, no incrementa el contador de reintentos

### FailedJobError
Para forzar fallo permanente sin consumir reintentos:

```python
def procesar(self):
    if not self.activo:
        raise FailedJobError("Registro inactivo, no procesar")
```

---

## Grafos de dependencia

### chain — ejecución secuencial
```python
from odoo.addons.queue_job.delay import chain

# job2 solo corre si job1 termina exitosamente
chain(
    record.delayable().paso_uno(),
    record.delayable().paso_dos(),
    record.delayable().paso_tres(),
).delay()
```

### group — ejecución paralela
```python
from odoo.addons.queue_job.delay import group

# los tres corren en paralelo
group(
    record.delayable().procesar_lote_a(),
    record.delayable().procesar_lote_b(),
    record.delayable().procesar_lote_c(),
).delay()
```

### Combinados
```python
from odoo.addons.queue_job.delay import chain, group

# A y B en paralelo → cuando ambos terminan → C
grupo_prep = group(
    record.delayable().preparar_datos_a(),
    record.delayable().preparar_datos_b(),
)
job_final = record.delayable().consolidar_resultado()

chain(grupo_prep, job_final).delay()
```

### on_done — dependencia simple
```python
job1 = record.delayable().metodo_uno()
job2 = record.delayable().metodo_dos()
job1.on_done(job2).delay()  # job2 corre cuando job1 termina
```

### Comportamiento ante fallos en grafos
- Si un job falla, los jobs que **dependen de él** quedan en `wait_dependencies`
- Los jobs que **no dependen** del fallido continúan ejecutándose
- Para desbloquear: reparar el job fallido y marcarlo como "done" manualmente, o reencolar

---

## split — dividir recordsets grandes

```python
# 1000 registros → 20 jobs de 50 registros
self.browse(range(1, 1001))\
    .delayable()\
    .procesar_registros()\
    .split(50)\
    .delay()

# Con chain=True: los jobs se encadenan (uno a la vez)
self.delayable().procesar().split(50, chain=True).delay()
```

---

## Estados de un job

| Estado | Descripción |
|---|---|
| `pending` | Listo para ejecutar, esperando turno |
| `enqueued` | Enviado a un worker, en tránsito |
| `started` | Worker ejecutando el método ahora |
| `done` | Terminó exitosamente |
| `failed` | Falló (agotó reintentos o FailedJobError) |
| `cancelled` | Cancelado manualmente |
| `wait_dependencies` | Esperando que jobs padre terminen |

---

## Configuración de canales

### Variables de entorno
```bash
ODOO_QUEUE_JOB_CHANNELS=root:4,root.hacienda:1:throttle=3
```

### odoo.conf
```ini
[queue_job]
channels = root:4,root.hacienda:1:throttle=3
```

### Formato del string de canales
```
nombre:capacidad[:opciones]

Opciones disponibles:
  sequential          → capacity=1 obligatorio; un fallo bloquea el canal
  throttle=N          → mínimo N segundos entre despachos
```

### Ejemplos de configuración
```
root:4                              # 4 jobs en total simultáneos
root:4,root.hacienda:1              # 4 totales, máx 1 de hacienda
root:6,root.reportes:2:throttle=5   # 6 totales, reportes máx 2 con 5s entre despachos
root:4,root.critico:1:sequential    # canal crítico en orden estricto
```

### Definir canales via XML (por módulo)
```xml
<record id="channel_hacienda" model="queue.job.channel">
    <field name="name">hacienda</field>
    <field name="parent_id" ref="queue_job.channel_root"/>
</record>
```

---

## Configuración por función (queue.job.function)

Permite definir canal, retry_pattern y related_action por método específico:

```xml
<record id="job_function_enviar_hacienda" model="queue.job.function">
    <field name="model_id" ref="account.model_account_move"/>
    <field name="method">enviar_a_hacienda</field>
    <field name="channel_id" ref="channel_hacienda"/>
    <field name="retry_pattern" eval="{1: 30, 3: 120, 5: 600}"/>
</record>
```

### retry_pattern
```python
# {número_de_intento: segundos_de_espera}
{1: 10, 5: 60, 10: 300}
# intentos 1-4: esperar 10s
# intentos 5-9: esperar 60s
# intento 10+:  esperar 300s
```

---

## Testing

### trap_jobs — forma recomendada
```python
from odoo.addons.queue_job.tests.common import trap_jobs

class TestMiModulo(TransactionCase):

    # Test 1: verificar que el job SE ENCOLA con los parámetros correctos
    def test_encola_correctamente(self):
        record = self.env['mi.modelo'].browse(1)
        with trap_jobs() as trap:
            record.accion_que_encola_job()

            trap.assert_jobs_count(1)
            trap.assert_jobs_count(1, only=record.mi_metodo_job)
            trap.assert_enqueued_job(
                record.mi_metodo_job,
                args=("arg1",),
                kwargs={"k": 2},
                properties=dict(priority=15, channel="root.hacienda"),
            )

    # Test 2: verificar que el método del job funciona correctamente
    def test_logica_del_job(self):
        record = self.env['mi.modelo'].browse(1)
        record.mi_metodo_job("arg1", k=2)  # llamada directa, síncrona
        self.assertEqual(record.estado, 'procesado')

    # Test 3: ejecutar los jobs encolados dentro del test
    def test_flujo_completo(self):
        record = self.env['mi.modelo'].browse(1)
        with trap_jobs() as trap:
            record.accion_que_encola_job()
            trap.perform_enqueued_jobs()  # ejecuta todos los jobs encolados
        self.assertEqual(record.estado, 'procesado')
```

### Ejecutar jobs síncronamente (alternativa para tests simples)
```python
class MiTest(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(
            cls.env.context,
            queue_job__no_delay=True,  # todos los jobs corren síncronos
        ))
```

### Variable de entorno para desarrollo
```bash
QUEUE_JOB__NO_DELAY=1 odoo-bin ...
# todos los with_delay() se ejecutan inmediatamente
```

---

## Patrones comunes

### Patrón 1: Job simple por registro
```python
class AccountMove(models.Model):
    _inherit = 'account.move'

    def action_enviar_lote_hacienda(self):
        for factura in self:
            factura.with_delay(
                channel="root.hacienda",
                description=f"Enviar factura {factura.name} a Hacienda",
                identity_key=f"hacienda-{factura.id}",
                max_retries=5,
            ).enviar_a_hacienda()

    def enviar_a_hacienda(self):
        """Envía esta factura a la API de Hacienda."""
        self.ensure_one()
        # lógica aquí
```

### Patrón 2: Validar relevancia al inicio del job
```python
def enviar_a_hacienda(self):
    self.ensure_one()
    # El job pudo haber sido creado hace tiempo — verificar que sigue vigente
    if self.state == 'cancel':
        return "Factura cancelada, omitir"
    if self.hacienda_state == 'aceptada':
        return "Ya fue enviada, omitir"
    # proceder...
```

### Patrón 3: Job en dos pasos (API externa → API Hacienda)
```python
def procesar_factura_completa(self):
    self.ensure_one()
    chain(
        self.delayable().validar_en_sistema_interno(),
        self.delayable(channel="root.hacienda").enviar_a_hacienda(),
    ).delay()

def validar_en_sistema_interno(self):
    self.ensure_one()
    # llama a tu API interna, actualiza campos
    response = requests.post(URL_INTERNO, ...)
    self.write({'estado_interno': 'validado', 'codigo_interno': response.json()['codigo']})

def enviar_a_hacienda(self):
    self.ensure_one()
    # usa el código_interno obtenido en el paso anterior
    response = requests.post(URL_HACIENDA, json={'codigo': self.codigo_interno})
```

### Patrón 4: Procesar lotes grandes
```python
def action_procesar_todos(self):
    # En lugar de un job por registro, lotes de 100
    facturas = self.search([('state', '=', 'posted'), ('hacienda_state', '=', 'pending')])
    facturas.delayable(
        channel="root.hacienda",
        description="Envío masivo a Hacienda",
    ).enviar_lote_a_hacienda().split(100).delay()

def enviar_lote_a_hacienda(self):
    # self es un recordset de hasta 100 facturas
    for factura in self:
        try:
            factura._enviar_una_factura()
        except Exception as e:
            _logger.error("Fallo factura %s: %s", factura.name, e)
```

---

## Acceso al modelo queue.job desde código

```python
# Buscar jobs de un modelo específico
jobs = self.env['queue.job'].search([
    ('model_name', '=', 'account.move'),
    ('method_name', '=', 'enviar_a_hacienda'),
    ('state', 'in', ['pending', 'enqueued', 'started']),
])

# Reencolar jobs fallidos
jobs_fallidos = self.env['queue.job'].search([('state', '=', 'failed')])
jobs_fallidos.requeue()

# Cancelar jobs pendientes
jobs_pendientes = self.env['queue.job'].search([('state', '=', 'pending')])
jobs_pendientes.button_cancelled()
```

---

## Troubleshooting

| Síntoma | Causa probable | Solución |
|---|---|---|
| Jobs en `pending` que nunca se ejecutan | Jobrunner no corre | Verificar logs; agregar `server_wide_modules = web,queue_job` |
| Jobs se quedan en `started` | Worker crasheó | El dead job requeuer los recupera en ~10s automáticamente |
| Jobs en `wait_dependencies` atascados | Job padre falló | Ir a Job Queue, abrir el job fallido padre, marcarlo como done o reencolar |
| `RetryableJobError` pero no reintenta | `max_retries` alcanzado | Revisar el valor de `max_retries` del job; reencolar manualmente |
| Jobrunner no detecta la BD | BD creada después de iniciar Odoo | Reiniciar Odoo |
| Jobs duplicados | Sin `identity_key` en job de larga duración | Agregar `identity_key` con clave que identifique unívocamente el trabajo |
