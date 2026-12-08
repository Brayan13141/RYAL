// Memoria del carrito de Vender en el navegador. Correr: node --test inventario/tests/js/escaner_memoria.test.js
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');

const m = require(path.join(__dirname, '..', '..', '..', 'static', 'js', 'escaner_memoria.js'));

function storageFalso() {
  const d = new Map();
  return {
    getItem: (k) => (d.has(k) ? d.get(k) : null),
    setItem: (k, v) => { d.set(k, String(v)); },
    removeItem: (k) => { d.delete(k); },
  };
}

const ESTADO = {
  modo: 'vender', tipoVenta: 'mayoreo', metodo: 'tarjeta', cobroIncierto: false,
  carrito: [
    { codigo: 'JD4M-0001', nombre: 'JORDAN 4 M negro 26', precio: '750', auto: true,
      lista: { mayoreo: '750' }, precios: [], itemsBot: [], recibir: false, cantidad: false },
    { codigo: 'TIPO.5', nombre: 'Gorra', precio: '', auto: false, cantidad: true,
      precios: [], itemsBot: [{ id: 3 }], lista: {} },
  ],
};

test('ida y vuelta conserva el carrito', () => {
  const s = storageFalso();
  assert.equal(m.guardar(s, '7', ESTADO), true);
  assert.deepEqual(m.leer(s, '7'), ESTADO);
});

test('sin datos da null', () => {
  assert.equal(m.leer(storageFalso(), '7'), null);
});

test('json corrupto da null y borra la clave', () => {
  const s = storageFalso();
  s.setItem(m.clave('7'), '{no json');
  assert.equal(m.leer(s, '7'), null);
  assert.equal(s.getItem(m.clave('7')), null);
});

test('forma inválida da null y borra', () => {
  const malos = [
    { v: 2, modo: 'vender', carrito: [], tipoVenta: 'menudeo', metodo: '' },
    { v: 1, modo: 'vender', carrito: 'x', tipoVenta: 'menudeo', metodo: '' },
    { v: 1, modo: 'vender', carrito: [{ precio: '1' }], tipoVenta: 'menudeo', metodo: '' },
    { v: 1, modo: 'vender', carrito: [{ codigo: 'A', precio: 5 }], tipoVenta: 'menudeo', metodo: '' },
    // Línea parcial: sin `precios` (pintarCarrito haría l.precios.forEach y mataría el escáner).
    { v: 1, modo: 'vender', carrito: [{ codigo: 'A', precio: '1' }], tipoVenta: 'menudeo', metodo: '' },
    { v: 1, modo: 'vender', carrito: [{ codigo: 'A', precio: '1', precios: [], itemsBot: 'x' }], tipoVenta: 'menudeo', metodo: '' },
    { v: 1, modo: 'vender', carrito: [{ codigo: 'A', precio: '1', precios: [], lista: 'x' }], tipoVenta: 'menudeo', metodo: '' },
    null,
  ];
  malos.forEach((malo) => {
    const s = storageFalso();
    s.setItem(m.clave('7'), JSON.stringify(malo));
    assert.equal(m.leer(s, '7'), null, JSON.stringify(malo));
    assert.equal(s.getItem(m.clave('7')), null);
  });
});

test('modo y tipoVenta desconocidos caen al default', () => {
  const s = storageFalso();
  s.setItem(m.clave('7'), JSON.stringify({ v: 1, modo: 'hack', tipoVenta: 'x', metodo: 3, carrito: [] }));
  const e = m.leer(s, '7');
  assert.equal(e.modo, 'recibir');
  assert.equal(e.tipoVenta, 'menudeo');
  assert.equal(e.metodo, '');
});

test('usuarios distintos no se mezclan', () => {
  const s = storageFalso();
  m.guardar(s, '1', ESTADO);
  assert.equal(m.leer(s, '2'), null);
  assert.notEqual(m.clave('1'), m.clave('2'));
});

test('storage que lanza no rompe', () => {
  const malo = {
    getItem() { throw new Error('x'); },
    setItem() { throw new Error('x'); },
    removeItem() { throw new Error('x'); },
  };
  assert.equal(m.leer(malo, '7'), null);
  assert.equal(m.guardar(malo, '7', ESTADO), false);
  assert.doesNotThrow(() => m.borrar(malo, '7'));
  assert.equal(m.guardar(null, '7', ESTADO), false);
  assert.equal(m.leer(null, '7'), null);
});

test('borrar quita lo guardado', () => {
  const s = storageFalso();
  m.guardar(s, '7', ESTADO);
  m.borrar(s, '7');
  assert.equal(m.leer(s, '7'), null);
});

test('cobro incierto se conserva para avisar al restaurar', () => {
  const s = storageFalso();
  m.guardar(s, '7', Object.assign({}, ESTADO, { cobroIncierto: true }));
  assert.equal(m.leer(s, '7').cobroIncierto, true);
  s.setItem(m.clave('7'), JSON.stringify({ v: 1, modo: 'vender', carrito: [], tipoVenta: 'menudeo', metodo: '' }));
  assert.equal(m.leer(s, '7').cobroIncierto, false);
});
