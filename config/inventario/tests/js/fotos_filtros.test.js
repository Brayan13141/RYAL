// Filtros de la pantalla Fotos. Correr: node --test inventario/tests/js/
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');

const f = require(path.join(__dirname, '..', '..', '..', 'static', 'js', 'inventario_fotos.js'));

const DEF = { clase: 'todos', estado: 'todos', q: '' };
const filtro = (o = {}) => ({ ...DEF, ...o });
const SIN = { clase: 'tenis', nombre: 'Dunk Low', tieneFoto: false, faltan: true };
const CON_FALTAN = { clase: 'tenis', nombre: 'Jordan 4', tieneFoto: true, faltan: true };
const COMPLETA = { clase: 'gorras', nombre: 'Gorra NY', tieneFoto: true, faltan: false };
const BOTA = { clase: 'tenis', nombre: 'Bota Dior N', tieneFoto: false, faltan: false };
const TODAS = [SIN, CON_FALTAN, COMPLETA, BOTA];
const nombres = (fl) => TODAS.filter(x => f.pasa(x, fl)).map(x => x.nombre);

test('normalizar quita acentos, mayúsculas y espacios de sobra', () => {
  assert.equal(f.normalizar('  Dúnk  LOW '), 'dunk low');
});

test('el filtro por defecto deja pasar todo', () => {
  assert.deepEqual(nombres(filtro()), TODAS.map(x => x.nombre));
});

test('la clase gorras deja fuera los tenis', () => {
  assert.deepEqual(nombres(filtro({ clase: 'gorras' })), ['Gorra NY']);
  assert.equal(f.pasa(SIN, filtro({ clase: 'gorras' })), false);
});

test('estados sin, con y faltan', () => {
  assert.deepEqual(nombres(filtro({ estado: 'sin' })), ['Dunk Low', 'Bota Dior N']);
  assert.deepEqual(nombres(filtro({ estado: 'con' })), ['Jordan 4', 'Gorra NY']);
  assert.deepEqual(nombres(filtro({ estado: 'faltan' })), ['Dunk Low', 'Jordan 4']);
});

test('la búsqueda ignora acentos y mayúsculas', () => {
  assert.deepEqual(nombres(filtro({ q: 'dúnk' })), ['Dunk Low']);
  assert.deepEqual(nombres(filtro({ q: 'DIOR' })), ['Bota Dior N']);
  assert.equal(f.pasa(SIN, filtro({ q: 'jordan' })), false);
});

test('los filtros se combinan', () => {
  assert.deepEqual(nombres(filtro({ clase: 'tenis', estado: 'con' })), ['Jordan 4']);
});

test('errorDeRespuesta explica la sesión vencida y el archivo pesado', () => {
  assert.equal(f.errorDeRespuesta({ redirected: true, status: 200 }),
               'Tu sesión expiró: recarga la página e inicia sesión');
  assert.equal(f.errorDeRespuesta({ redirected: false, status: 413 }),
               'La foto pesa demasiado (máximo 20 MB)');
  assert.equal(f.errorDeRespuesta({ redirected: false, status: 502 }), 'Error 502');
});

test('leerFiltro valida y escribirFiltro omite los valores por defecto', () => {
  const l = f.leerFiltro('?clase=gorras&estado=xx&q=nike');
  assert.deepEqual(l, { clase: 'gorras', estado: 'todos', q: 'nike' });
  assert.equal(f.escribirFiltro(l), '?clase=gorras&q=nike');
  assert.equal(f.escribirFiltro(filtro()), '');
  assert.deepEqual(f.leerFiltro(''), DEF);
  assert.deepEqual(f.leerFiltro(f.escribirFiltro(filtro({ estado: 'faltan', q: 'dior n' }))),
                   filtro({ estado: 'faltan', q: 'dior n' }));
});

test('estadoPrincipal: la miniatura del modelo es su portada y explica de qué color viene', () => {
  assert.deepEqual(
    f.estadoPrincipal({ portada_url: '/m/n.jpg', portada_color: 'negro', foto_propia: false }),
    { mini: '/m/n.jpg', leyenda: 'Usa la foto de negro', propia: false });
  assert.deepEqual(
    f.estadoPrincipal({ portada_url: '/m/b.jpg', portada_color: null, foto_propia: true }),
    { mini: '/m/b.jpg', leyenda: '', propia: true });
  assert.deepEqual(
    f.estadoPrincipal({ portada_url: null, portada_color: null, foto_propia: false }),
    { mini: null, leyenda: '', propia: false });
});

test('contar: cada chip cuenta con el otro filtro y la búsqueda aplicados', () => {
  assert.deepEqual(f.contar(TODAS, filtro()), {
    clase: { todos: 4, tenis: 3, gorras: 1 },
    estado: { todos: 4, sin: 2, con: 2, faltan: 2 },
  });
  const n = f.contar(TODAS, filtro({ clase: 'tenis', estado: 'sin' }));
  assert.deepEqual(n.estado, { todos: 3, sin: 2, con: 1, faltan: 2 });
  assert.deepEqual(n.clase, { todos: 2, tenis: 2, gorras: 0 });
  assert.equal(f.contar(TODAS, filtro({ q: 'jordan' })).clase.todos, 1);
});
