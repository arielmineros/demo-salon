# Prueba de regresión: regenera el JSON de DTE ya PROCESADOS por MH y lo compara con el aceptado.
# Uso: odoo shell -c <conf> -d <bd> --no-http --log-level=error < sv_fe/scripts/regresion_json.py
# No modifica nada: todo corre en savepoints y termina con rollback.
#
# Además de comparar el JSON, verifica que cada DTE histórico conserve su esquema
# (fe_esquema_id coincide con identificacion.version) y muestra con qué esquema de
# invalidación se anularía hoy, según la normativa de la empresa.
import json, collections
GEN = {
    'account.move': {'01': 'get_factura', '03': 'get_ccf', '05': 'get_nc', '06': 'get_nd',
                     '07': 'get_cr', '11': 'get_exp', '14': 'get_se', '15': 'get_donacion'},
    'stock.picking': {'04': 'get_nr'},
}
IGN = {'fecEmi', 'horEmi', 'ambiente', 'pagos'}


def diff(a, b, path=''):
    out = []
    if isinstance(a, dict) and isinstance(b, dict):
        for k in set(a) | set(b):
            if k in IGN:
                continue
            if k not in a:
                out.append(f"{path}/{k}: falta en regenerado")
            elif k not in b:
                out.append(f"{path}/{k}: extra en regenerado")
            else:
                out += diff(a[k], b[k], f"{path}/{k}")
    elif isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            out.append(f"{path}: {len(b)} items -> {len(a)}")
        for i, (x, y) in enumerate(zip(a, b)):
            out += diff(x, y, f"{path}[{i}]")
    elif isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool):
        if abs(a - b) > 0.005:
            out.append(f"{path}: {b} -> {a}")
    elif a != b:
        out.append(f"{path}: {b!r} -> {a!r}")
    return out


res = collections.defaultdict(lambda: [0, 0, collections.Counter()])
invalidacion = collections.Counter()
for modelo, metodos in GEN.items():
    for cod, meth in metodos.items():
        docs = env[modelo].search([('fe_codigo', '=', cod), ('sello', '!=', False), ('doc_json', '!=', False)],
                                  order='id desc', limit=60)
        for d in docs:
            orig = json.loads(d.doc_json)
            err = False
            try:
                with env.cr.savepoint(flush=False) as sp:
                    if 'proforma' in d._fields:
                        d.proforma = False
                    esquema = d._fe_esquema()
                    if esquema.version != int(orig.get('identificacion', {}).get('version') or 0):
                        err = f"esquema {esquema.display_name} != versión del JSON aceptado"
                    nuevo = json.loads(json.dumps(getattr(d, meth)()).replace('None', 'null')
                                       .replace('False', 'null').replace('false', 'null'))
                    invalidacion[f"{cod} {esquema.display_name} -> {d._fe_esquema_invalidacion().display_name}"] += 1
                    sp.rollback()
            except Exception as e:
                nuevo, err = {}, repr(e)
            dif = diff(nuevo, orig)
            r = res[cod]
            r[0] += 1
            if dif or err:
                r[1] += 1
                for x in dif:
                    r[2][x.split(':')[0]] += 1
                if err:
                    r[2]['ERROR ' + str(err).splitlines()[0][:120]] += 1

for cod, (n, bad, c) in sorted(res.items()):
    print(f"== Tipo {cod}: {n} probados, {n - bad} idénticos al aceptado por MH, {bad} con diferencias")
    for k, v in c.most_common(12):
        print(f"   {v:3d}x {k}")
print("== Esquema de invalidación que se usaría hoy")
for k, v in sorted(invalidacion.items()):
    print(f"   {v:3d}x {k}")
env.cr.rollback()
