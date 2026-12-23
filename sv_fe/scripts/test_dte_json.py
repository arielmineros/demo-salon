# Prueba offline (sin Odoo) de models/dte_json.py contra la limpieza anterior hecha con str.replace.
# Uso: python3 sv_fe/scripts/test_dte_json.py
import importlib.util, json, os, random
spec = importlib.util.spec_from_file_location(
    'dte_json', os.path.join(os.path.dirname(__file__), '..', 'models', 'dte_json.py'))
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)


def viejo_cliente(d):
    return json.dumps(d).replace('None', 'null').replace('False', 'null').replace('false', 'null')


def viejo_firma(d):
    return (json.dumps(d).replace('None', 'null').replace('False', 'null').replace('false', 'null')
            .replace('""', 'null').replace("''", 'null'))


def viejo_envio(d):
    return json.dumps(d).replace('None', 'null').replace('False', 'null')


random.seed(7)
ALFABETO = 'abcdefghijklmnopqrstuvwxyz ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.,-_/áéíóúñ\n\t'
PELIGROSAS = ('None', 'False', 'false')


def texto():
    t = ''.join(random.choice(ALFABETO) for _ in range(random.randint(0, 25)))
    return t if not any(p in t for p in PELIGROSAS) else texto()


def valor(prof=0):
    r = random.random()
    if r < .25: return texto()
    if r < .35: return None
    if r < .45: return False
    if r < .52: return True
    if r < .65: return random.randint(0, 10**6)
    if r < .8: return round(random.uniform(0, 10**5), random.choice([0, 2, 6]))
    if prof > 3: return texto()
    if r < .9: return [valor(prof + 1) for _ in range(random.randint(0, 4))]
    return {texto() or 'k': valor(prof + 1) for _ in range(random.randint(0, 5))}


N = 20000
for _ in range(N):
    d = {'identificacion': valor(), 'cuerpoDocumento': [valor() for _ in range(3)], 'resumen': valor()}
    assert m.dumps_dte(d) == viejo_cliente(d), d
    assert m.dumps_dte(d, vacios_a_null=True) == viejo_firma(d), d
    assert json.dumps(d) == viejo_envio(d)   # los replace de envío/reversión no tenían efecto
print(f"OK: {N} documentos sintéticos idénticos a la limpieza anterior")

# casos que la limpieza anterior corrompía y ahora se conservan
for t in ['False Alarm', 'None', 'texto false', 'dijo "hola"', "O''Brien", 'ABCNoneXYZ.sig']:
    d = {'descripcion': t, 'x': False, 'e': ''}
    assert json.loads(m.dumps_dte(d, vacios_a_null=True)) == {'descripcion': t, 'x': None, 'e': None}, t
    assert json.loads(m.dumps_dte(d)) == {'descripcion': t, 'x': None, 'e': ''}, t
    try:
        assert json.loads(viejo_firma(d))['descripcion'] == t
        corrompia = False
    except (ValueError, AssertionError):
        corrompia = True
    print(f"  {t!r}: {'la limpieza anterior lo corrompía' if corrompia else 'igual en ambas'}")
