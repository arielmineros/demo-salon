# Comparación de los reportes SV del visor antes y después de un cambio de código.
# Corre cada reporte (sin caché) con varias combinaciones de opciones, guarda
# las líneas y los tiempos, y en una segunda corrida compara contra lo guardado.
# No modifica nada: termina con rollback.
#
# Uso (odoo shell carga el código del disco en cada corrida, no hace falta
# reiniciar ni actualizar el módulo):
#   1. Con el código ANTERIOR:
#      SV_CMP_MODO=base odoo shell -c <conf> -d <bd> --no-http --log-level=error \
#          < sv_reportes_eh/scripts/comparar_reportes.py
#   2. Con el código NUEVO:
#      SV_CMP_MODO=comparar odoo shell -c <conf> -d <bd> --no-http --log-level=error \
#          < sv_reportes_eh/scripts/comparar_reportes.py
#
# Variables opcionales:
#   SV_CMP_ARCHIVO   archivo de la línea base (por defecto /tmp/sv_reportes_base.json)
#   SV_CMP_COMPANY   id de la compañía (por defecto la compañía del usuario admin)
#   SV_CMP_DESDE     fecha inicial AAAA-MM-DD (por defecto 1 de enero del año de SV_CMP_HASTA)
#   SV_CMP_HASTA     fecha final AAAA-MM-DD (por defecto hoy)
#   SV_CMP_CUENTAS   códigos de cuenta para Consulta de cuenta, separados por coma
#                    (por defecto las 3 cuentas con más apuntes en el período)
#   SV_CMP_REPORTES  códigos de reporte a correr, separados por coma (por defecto todos)
import json
import os
import time
from datetime import date

MODO = os.environ.get('SV_CMP_MODO', 'base')
ARCHIVO = os.environ.get('SV_CMP_ARCHIVO', '/tmp/sv_reportes_base.json')
HASTA = os.environ.get('SV_CMP_HASTA') or date.today().isoformat()
DESDE = os.environ.get('SV_CMP_DESDE') or HASTA[:4] + '-01-01'
COMPANY = int(os.environ.get('SV_CMP_COMPANY') or env.ref('base.user_admin').company_id.id)  # noqa: F821
SOLO = {c.strip() for c in os.environ.get('SV_CMP_REPORTES', '').split(',') if c.strip()}

env = env(context=dict(env.context, allowed_company_ids=[COMPANY]))  # noqa: F821


def cuentas_consulta():
    codigos = [c.strip() for c in os.environ.get('SV_CMP_CUENTAS', '').split(',') if c.strip()]
    Account = env['account.account'].with_company(COMPANY)
    if codigos:
        return Account.search([('code', 'in', codigos)]).ids
    grupos = env['account.move.line']._read_group(
        [('company_id', '=', COMPANY), ('date', '>=', DESDE), ('date', '<=', HASTA),
         ('parent_state', '=', 'posted')],
        ['account_id'], ['__count'], order='__count desc', limit=3)
    return [cuenta.id for cuenta, _n in grupos]


def variantes(code):
    """Combinaciones de opciones a probar por reporte."""
    base = {'date': {'mode': 'range', 'date_from': DESDE, 'date_to': HASTA},
            'company_ids': [COMPANY], 'posted_only': True}
    acum = [{'sv_acumulativo': False}, {'sv_acumulativo': True}]
    if code in ('sv_balance_general', 'sv_estado_resultados'):
        return [dict(base, sv_nivel_detalle=n, **a) for n in (2, 4, 6) for a in acum]
    if code == 'sv_libro_mayor':
        return [dict(base, sv_nivel_detalle=n, sv_mostrar_detalle=d, **a)
                for n in (2, 4) for d in (False, True) for a in acum]
    if code == 'sv_balance_comprobacion':
        return [dict(base, **a) for a in acum]
    if code in ('sv_consulta_cuenta', 'sv_mayor_auxiliar'):
        extra = {'account_ids': cuentas_consulta()} if code == 'sv_consulta_cuenta' else {}
        return [dict(base, sv_mostrar_detalle=d, **extra) for d in (False, True)]
    return [base]  # libro diario, anexos


def normalizar(valor):
    if isinstance(valor, float):
        return round(valor, 2)
    return valor


def huella(payload):
    """Lo que ve el usuario: nombre, nivel y valores de cada línea (sin ids internos)."""
    lineas = [[l.get('name'), l.get('level'),
               [[c.get('expression_label'), normalizar(c.get('value'))] for c in l.get('columns', [])]]
              for l in payload.get('lines', [])]
    totales = {k: normalizar(v) for k, v in (payload.get('totals') or {}).items()}
    return {'lineas': lineas, 'totales': totales}


resultados = {}
reportes = env['eh.account.dynamic.report'].search([('code', '=like', 'sv\\_%')], order='code')
for reporte in reportes:
    if SOLO and reporte.code not in SOLO:
        continue
    for i, opciones in enumerate(variantes(reporte.code)):
        clave = '%s#%s %s' % (reporte.code, i, json.dumps(
            {k: v for k, v in opciones.items() if k.startswith('sv_')}, sort_keys=True))
        inicio = time.perf_counter()
        try:
            # Mismo camino que el visor (dynamic_report._eh_render_result), sin la
            # caché ni el registro de ejecución, que se guarda en otro cursor.
            efectivas, company_ids = reporte._eh_effective_options(dict(opciones))
            handler = env[reporte.handler_model].with_context(
                eh_report_code=reporte.code, allowed_company_ids=company_ids)
            payload = handler.compute(handler.normalize_options(efectivas))
            res = huella(payload)
        except Exception as e:  # el error también es un resultado a comparar
            env.cr.rollback()
            res = {'error': '%s: %s' % (type(e).__name__, e)}
        res['segundos'] = round(time.perf_counter() - inicio, 2)
        resultados[clave] = res
        print('%-70s %7.2fs %s' % (clave[:70], res['segundos'],
                                   res.get('error') or '%d líneas' % len(res['lineas'])))

env.cr.rollback()

if MODO == 'base':
    with open(ARCHIVO, 'w') as f:
        json.dump({'desde': DESDE, 'hasta': HASTA, 'company': COMPANY, 'resultados': resultados}, f)
    print('\nLínea base guardada en %s (%d corridas)' % (ARCHIVO, len(resultados)))
else:
    with open(ARCHIVO) as f:
        base = json.load(f)
    if (base['desde'], base['hasta'], base['company']) != (DESDE, HASTA, COMPANY):
        print('AVISO: la línea base se hizo con otras fechas o compañía: %s' % base)
    diferentes = 0
    t_antes = t_despues = 0.0
    print('\n%-70s %9s %9s  %s' % ('Corrida', 'Antes', 'Después', 'Resultado'))
    for clave, nuevo in resultados.items():
        viejo = base['resultados'].get(clave)
        if viejo is None:
            print('%-70s %9s %8.2fs  sin línea base' % (clave[:70], '-', nuevo['segundos']))
            continue
        t_antes += viejo['segundos']
        t_despues += nuevo['segundos']
        iguales = {k: v for k, v in viejo.items() if k != 'segundos'} == \
                  {k: v for k, v in nuevo.items() if k != 'segundos'}
        diferentes += not iguales
        detalle = 'IGUAL'
        if not iguales:
            if 'error' in viejo or 'error' in nuevo:
                detalle = 'DIFERENTE: %s -> %s' % (viejo.get('error', 'ok'), nuevo.get('error', 'ok'))
            else:
                a, b = viejo['lineas'], nuevo['lineas']
                primera = next((n for n, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
                detalle = 'DIFERENTE: %d -> %d líneas; primera diferencia en la línea %d' % (
                    len(a), len(b), primera)
                if primera < max(len(a), len(b)):
                    print('    antes:   %s' % (a[primera] if primera < len(a) else '(no existe)'))
                    print('    después: %s' % (b[primera] if primera < len(b) else '(no existe)'))
                if viejo['totales'] != nuevo['totales']:
                    detalle += '; totales %s -> %s' % (viejo['totales'], nuevo['totales'])
        print('%-70s %8.2fs %8.2fs  %s' % (clave[:70], viejo['segundos'], nuevo['segundos'], detalle))
    print('\nTiempo total: %.2fs -> %.2fs' % (t_antes, t_despues))
    print('TODO IGUAL' if not diferentes else '%d corridas con diferencias' % diferentes)
