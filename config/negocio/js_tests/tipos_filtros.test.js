// Buscador y filtros de /panel/negocio/tipos/. Correr: node --test negocio/js_tests/tipos_filtros.test.js
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');

const f = require(path.join(__dirname, '..', '..', 'static', 'js', 'negocio_tipos.js'));

const TIPOS = [
  { pk: '1', nombre: 'Jordan 4', buscar: 'jordan 4 jordan 4 jd4', keywords: ['jordan 4'], clase: 'base', via: '', stock: 'talla', pend: { sinfoto: true, costo0: false } },
  { pk: '2', nombre: 'Jordan 4 A', buscar: 'jordan 4 a jordan 4 aereo jd4a jordan 4', keywords: ['jordan 4 aereo'], clase: 'variante', via: 'aereo', stock: 'talla', pend: { sinfoto: false, costo0: false } },
  { pk: '3', nombre: 'Gorra Café', buscar: 'gorra cafe cafe', keywords: ['café'], clase: 'base', via: '', stock: 'cantidad', pend: { sinfoto: false, costo0: false } },
  { pk: '4', nombre: 'MODA IA', buscar: 'moda ia moda', keywords: ['moda'], clase: 'base', via: '', stock: 'costo', pend: { sinfoto: true, costo0: true } },
  { pk: '5', nombre: 'Tenis yeezy', buscar: 'tenis yeezy yeezy', keywords: ['yeezy'], clase: 'variante', via: '', stock: 'talla', pend: { sinfoto: false, costo0: false } },
];
const vacio = () => ({ clase: {}, via: {}, stock: {}, pend: {} });
const con = (extra) => Object.assign(vacio(), extra);
const pks = (sel, q = '') => TIPOS.filter((t) => f.pasa(t, sel, f.palabrasDe(q))).map((t) => t.pk);

test('busqueda vacia pasa todo', () => {
  assert.deepEqual(pks(vacio(), '   '), ['1', '2', '3', '4', '5']);
});

test('varias palabras son Y', () => {
  assert.deepEqual(pks(vacio(), 'jordan 4 aereo'), ['2']);
  assert.deepEqual(pks(vacio(), 'jordan'), ['1', '2']);
});

test('busqueda ignora acentos y mayusculas', () => {
  assert.deepEqual(pks(vacio(), 'CAFE'), ['3']);
  assert.deepEqual(pks(vacio(), 'café'), ['3']);
});

test('chips del mismo grupo son O', () => {
  assert.deepEqual(pks(con({ stock: { talla: true, cantidad: true } })), ['1', '2', '3', '5']);
});

test('grupos distintos son Y', () => {
  assert.deepEqual(pks(con({ clase: { base: true }, stock: { talla: true } })), ['1']);
});

test('pendientes es O', () => {
  assert.deepEqual(pks(con({ pend: { sinfoto: true, costo0: true } })), ['1', '4']);
  assert.deepEqual(pks(con({ pend: { costo0: true } })), ['4']);
});

test('variante sin via no pasa filtro de via', () => {
  assert.deepEqual(pks(con({ via: { aereo: true, maritimo: true, nacional: true } })), ['2']);
  assert.deepEqual(pks(con({ clase: { variante: true } })), ['2', '5']);
});

test('cuenta ignora su propio grupo', () => {
  const sel = con({ clase: { base: true } });
  assert.deepEqual(f.cuenta(TIPOS, sel, [], 'clase'), { base: 3, variante: 2 });
  assert.deepEqual(f.cuenta(TIPOS, sel, [], 'stock'), { talla: 1, cantidad: 1, costo: 1 });
});

test('keywords resaltadas', () => {
  assert.deepEqual(f.keywordsResaltadas(['jordan 4', 'jordan 4 aereo', 'j4'], 'Jordan 4'), ['jordan 4', 'jordan 4 aereo']);
  assert.deepEqual(f.keywordsResaltadas(['jordan 4'], ''), []);
});

test('query ida y vuelta', () => {
  const sel = con({ via: { aereo: true }, pend: { costo0: true } });
  assert.deepEqual(f.filtrosDeQuery(f.queryDeFiltros('jordan', sel)), { texto: 'jordan', sel: sel });
  assert.equal(f.queryDeFiltros('', vacio()), '');
});

test('filtros de query ignora valores desconocidos', () => {
  assert.deepEqual(f.filtrosDeQuery('?via=xxx&via=aereo&clase=&pend=nada').sel, con({ via: { aereo: true } }));
});

test('sugiere con error de dedo', () => {
  assert.ok(f.sugerirTipos(['yezzy'], TIPOS).map((s) => s.clave).includes('5'));
});

test('sugerencias respetan los chips prendidos', () => {
  const sel = con({ clase: { variante: true } });
  const c = f.sugerirVisibles(['jordn'], TIPOS, sel).map((s) => s.clave);
  assert.ok(c.includes('2'));
  assert.ok(!c.includes('1'), 'Jordan 4 es base: elegirla no la mostraría con el chip Variante');
});

test('al volver sin query se restauran los filtros guardados', () => {
  assert.equal(f.queryInicial('', '?q=jordan&via=aereo'), '?q=jordan&via=aereo');
  assert.equal(f.queryInicial('?q=gorra', '?q=jordan'), '?q=gorra');
  assert.equal(f.queryInicial('', null), '');
});
