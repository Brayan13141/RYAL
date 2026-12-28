// Filtro de categoría del panel. Correr: node --test panel/tests_js/filtro_categoria.test.js
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');

const { coincide } = require(path.join(__dirname, '..', '..', 'static', 'js', 'panel_filtro_categoria.js'));

test('ignora acentos y mayúsculas', () => {
  assert.ok(coincide('JOYERIA', 'Toda la línea de accesorios de joyería', 'Cartier'));
});
test('busca por parte del nombre de la subcategoría', () => {
  assert.ok(coincide('aa03', 'Gorra', 'Gorra ajustable AA03'));
  assert.ok(!coincide('aa04', 'Gorra', 'Gorra ajustable AA03'));
});
test('varias palabras, en cualquier orden, entre categoría y subcategoría', () => {
  assert.ok(coincide('nike deportiva', 'Ropa deportiva', 'Chamarra Nike01'));
  assert.ok(!coincide('nike gorra', 'Ropa deportiva', 'Chamarra Nike01'));
});
test('la búsqueda vacía coincide con todo', () => {
  assert.ok(coincide('  ', 'Gorra', 'AA'));
});
