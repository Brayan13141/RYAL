// Pantalla Resurtido: qué va en el lote y qué cuenta la barra. Correr:
//   node --test inventario/tests/js/resurtido.test.js
const test = require('node:test');
const assert = require('node:assert');
const path = require('path');
const r = require(path.join(__dirname, '..', '..', '..', 'static', 'js', 'inventario_resurtido.js'));

const celda = (o) => Object.assign(
  { modelo: '1', color: 'negro', colorId: '7', talla: '26', n: 2, precio: '360' }, o);
const nada = { modelo: {}, talla: {}, color: {}, via: {} };

test('armar junta las tallas por modelo y color, sin los ceros', () => {
  const d = r.armar([celda({}), celda({ talla: '27', n: 1 }), celda({ talla: '28', n: 0 }),
                     celda({ color: 'gris', colorId: '8', n: 3 })]);
  assert.deepStrictEqual(d.sinPrecio, []);
  assert.deepStrictEqual(d.lineas, [
    { tipo_id: '1', color_id: '7', cantidades: { 26: 2, 27: 1 }, precio_proveedor: '360' },
    { tipo_id: '1', color_id: '8', cantidades: { 26: 3 }, precio_proveedor: '360' }]);
});

test('sin precio solo estorba si el modelo lleva pares', () => {
  const d = r.armar([celda({ precio: ' ' }), celda({ precio: ' ', talla: '27' }),
                     celda({ modelo: '2', n: 0, precio: '' })]);
  assert.deepStrictEqual(d.sinPrecio, ['1']);
});

test('el resumen suma todo y dice cuántos pares esconde el filtro', () => {
  const cs = [celda({}), celda({ modelo: '2', n: 5, precio: '100' })];
  assert.deepStrictEqual(r.resumen(cs, '40', nada), { pares: 7, ocultos: 0, costo: 2 * 400 + 5 * 140 });
  const sel = Object.assign({}, nada, { modelo: { 1: true } });
  assert.deepStrictEqual(r.resumen(cs, '40', sel), { pares: 7, ocultos: 5, costo: 1500 });
});

test('una celda en cero sigue contando para los filtros', () => {
  const e = r.entradas([celda({ n: 0 })]);
  assert.strictEqual(e.length, 1);
  assert.strictEqual(e[0].n, 1);
});

test('cantidad: vacío, negativo o texto son cero', () => {
  assert.deepStrictEqual(['', '-3', 'x', '4'].map(r.cantidad), [0, 0, 0, 4]);
});
