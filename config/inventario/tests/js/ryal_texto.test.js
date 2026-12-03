// Funciones de texto compartidas por Stock y Tipos. Correr: node --test inventario/tests/js/ryal_texto.test.js
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');

const JS = path.join(__dirname, '..', '..', '..', 'static', 'js');
const t = require(path.join(JS, 'ryal_texto.js'));

test('exporta las cinco funciones', () => {
  ['normalizar', 'distancia', 'esNumero', 'parecido', 'sugerir'].forEach((n) => {
    assert.equal(typeof t[n], 'function', n);
  });
});

test('normalizar quita acentos, mayúsculas y espacios', () => {
  assert.equal(t.normalizar('  Gorra   CAFÉ '), 'gorra cafe');
});

test('es la misma función que usa Stock (una sola copia de la regla)', () => {
  const stock = require(path.join(JS, 'inventario_stock.js'));
  assert.equal(stock.sugerir, t.sugerir);
  assert.equal(stock.normalizar, t.normalizar);
  assert.equal(stock.distancia, t.distancia);
});
