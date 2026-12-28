/* Resurtido: la matriz de Stock con la cantidad a pedir en cada celda. Filtra sin recargar,
 * suma lo que se pide y crea el lote mandando el pedido al alta manual.
 *
 * Filtrar solo oculta: el lote lleva todas las cantidades, también las que no se ven, y la
 * barra dice cuántas son. Usa las funciones puras de Stock (inventario_stock.js). Pruebas:
 *   node --test inventario/tests/js/resurtido.test.js
 */
(function () {
  'use strict';

  var enNode = typeof module !== 'undefined' && module.exports;
  var F = enNode ? require('./inventario_stock.js') : window.RyalFiltros;
  var T = enNode ? require('./ryal_texto.js') : window.RyalTexto;
  var DIMS = ['modelo', 'talla', 'color'];

  function hay(o) { return Object.keys(o).length > 0; }
  function num(v) { var n = parseFloat(String(v || '').replace(',', '.')); return isNaN(n) ? 0 : n; }
  function cantidad(v) { var n = parseInt(v, 10); return isNaN(n) || n < 0 ? 0 : n; }

  // Los filtros miran si la combinación existe, no cuánto se pide: una celda en cero también
  // se tiene que poder encontrar para subirla.
  function entradas(celdas) {
    return celdas.map(function (c) { return { modelo: c.modelo, color: c.color, talla: c.talla, n: 1 }; });
  }

  // Celdas → líneas del alta manual (una por modelo y color) y los modelos sin precio.
  function armar(celdas) {
    var lineas = [], indice = {}, sinPrecio = [];
    celdas.forEach(function (c) {
      if (!c.n) return;
      var precio = String(c.precio || '').trim(), k = c.modelo + '|' + c.colorId;
      if (!precio && sinPrecio.indexOf(c.modelo) === -1) sinPrecio.push(c.modelo);
      if (!indice[k]) {
        indice[k] = { tipo_id: c.modelo, color_id: c.colorId, cantidades: {}, precio_proveedor: precio || null };
        lineas.push(indice[k]);
      }
      indice[k].cantidades[c.talla] = c.n;
    });
    return { lineas: lineas, sinPrecio: sinPrecio };
  }

  function resumen(celdas, flete, sel) {
    var r = { pares: 0, ocultos: 0, costo: 0 }, f = num(flete);
    celdas.forEach(function (c) {
      r.pares += c.n;
      r.costo += c.n * (num(c.precio) + f);
      if (!F.pasa(c, sel)) r.ocultos += c.n;
    });
    return r;
  }

  if (enNode) {
    module.exports = { armar: armar, resumen: resumen, entradas: entradas, cantidad: cantidad };
    return;
  }

  // Borrar un borrador se confirma (también cuando no hay nada que sugerir).
  document.addEventListener('submit', function (e) {
    if (!e.target.matches('.js-borrar')) return;
    e.preventDefault();
    var msg = 'Se borra «' + e.target.dataset.nombre + '». No se puede deshacer.';
    var p = typeof window.ryalConfirm === 'function'
      ? window.ryalConfirm({ title: 'Borrar borrador', msg: msg, okLabel: 'Borrar', danger: true })
      : Promise.resolve(window.confirm(msg));
    p.then(function (ok) { if (ok) e.target.submit(); });
  });

  var btn = document.getElementById('res-crear');
  if (!btn) return;
  function $$(s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); }
  function id(x) { return document.getElementById(x); }
  function pares(n) { return n + (n === 1 ? ' par' : ' pares'); }
  function vacios() { return { modelo: {}, talla: {}, color: {}, via: {} }; }

  var flete = id('f-flete'), errorBox = id('res-error'), buscar = id('res-buscar');
  var entendi = id('res-entendi'), cajaSug = id('res-sugerencias');
  // Un token por carga de página: un doble clic devuelve el mismo lote, no dos.
  var CLIENT_TOKEN = (window.crypto && crypto.randomUUID) ? crypto.randomUUID()
    : String(Date.now()) + Math.random().toString(16).slice(2);

  var cards = $$('.res-modelo');
  var chips = { modelo: $$('.js-filtro'), talla: $$('.js-talla'), color: $$('.js-color') };
  var todos = { modelo: id('filtro-todos'), talla: id('talla-todas'), color: id('color-todos') };
  var celdas = [];
  cards.forEach(function (card) {
    var precio = card.querySelector('.res-precio');
    $$('.res-cant', card).forEach(function (input) {
      var td = input.closest('td'), fila = input.closest('tr');
      var c = { card: card, fila: fila, td: td, input: input, modelo: card.dataset.modelo,
                color: fila.dataset.color, colorId: fila.dataset.colorId, talla: td.dataset.talla,
                n: cantidad(input.value) };
      Object.defineProperty(c, 'precio', { get: function () { return precio.value; } });
      input._celda = c;
      celdas.push(c);
    });
  });
  var ENTRADAS = entradas(celdas);

  var manual = vacios(), busqueda = vacios(), sel = vacios(), ultima = null;

  function unir() {
    var s = vacios();
    DIMS.forEach(function (d) { Object.assign(s[d], manual[d], busqueda[d]); });
    return s;
  }

  function pintarChips(dim) {
    var existe = F.cuenta(ENTRADAS, sel, dim), pedir = {};
    celdas.forEach(function (c) { if (F.pasa(c, sel, dim)) pedir[c[dim]] = (pedir[c[dim]] || 0) + c.n; });
    chips[dim].forEach(function (chip) {
      var v = chip.dataset[dim], on = !!sel[dim][v];
      chip.classList.toggle('is-on', on);
      chip.setAttribute('aria-pressed', on ? 'true' : 'false');
      chip.hidden = !existe[v] && !on;
      chip.querySelector('.inv-filtro-n').textContent = pares(pedir[v] || 0);
    });
    if (todos[dim]) {
      todos[dim].classList.toggle('is-on', !hay(sel[dim]));
      todos[dim].setAttribute('aria-pressed', hay(sel[dim]) ? 'false' : 'true');
    }
  }

  // Números: celdas, totales de lo visible, chips y barra. No cambia qué se ve.
  function pintarNumeros() {
    cards.forEach(function (card) {
      var total = 0, porTalla = {};
      $$('.js-fila', card).forEach(function (fila) {
        var n = 0;
        $$('.res-cant', fila).forEach(function (input) {
          var c = input._celda, k = c.n;
          input.parentNode.className = 'inv-cell res-celda ' + (!k ? 'h0' : k >= 4 ? 'h3' : k >= 2 ? 'h2' : 'h1');
          if (!F.pasa(c, sel)) return;
          n += k;
          porTalla[c.talla] = (porTalla[c.talla] || 0) + k;
        });
        fila.querySelector('.js-fila-tot').textContent = n;
        total += n;
      });
      $$('tfoot [data-talla]', card).forEach(function (td) { td.textContent = porTalla[td.dataset.talla] || 0; });
      card.querySelector('.js-pie-tot').textContent = total;
      card.querySelector('.js-card-tot').textContent = pares(total);
    });
    DIMS.forEach(pintarChips);
    var r = resumen(celdas, flete.value, sel);
    id('res-pares').textContent = r.pares;
    id('res-costo').textContent = r.costo.toLocaleString('es-MX', { maximumFractionDigits: 2 });
    id('res-ocultos').hidden = !r.ocultos;
    id('res-ocultos').textContent = r.ocultos === 1
      ? '1 oculto por el filtro, también va en el pedido'
      : r.ocultos + ' ocultos por el filtro, también van en el pedido';
  }

  function aplicar() {
    sel = F.podar(ENTRADAS, unir());
    DIMS.forEach(function (d) {
      Object.keys(manual[d]).forEach(function (v) { if (!sel[d][v]) delete manual[d][v]; });
    });
    var alguna = false;
    cards.forEach(function (card) {
      var filas = {}, columnas = {}, ve = false;
      celdas.forEach(function (c) {
        if (c.card !== card || !F.pasa(c, sel)) return;
        ve = filas[c.colorId] = columnas[c.talla] = true;
      });
      card.hidden = !ve;
      alguna = alguna || ve;
      $$('.js-fila', card).forEach(function (f) { f.hidden = !filas[f.dataset.colorId]; });
      $$('[data-talla]', card).forEach(function (el) { el.hidden = !columnas[el.dataset.talla]; });
    });
    id('cards-vacio').hidden = alguna;
    pintarNumeros();
    pintarEntendi();
  }

  DIMS.forEach(function (dim) {
    chips[dim].forEach(function (chip) {
      chip.addEventListener('click', function () {
        var v = chip.dataset[dim], on = !!sel[dim][v];
        delete manual[dim][v];
        delete busqueda[dim][v];
        if (!on) manual[dim][v] = true;
        aplicar();
      });
    });
    if (todos[dim]) todos[dim].addEventListener('click', function () {
      manual[dim] = {};
      busqueda[dim] = {};
      aplicar();
    });
  });

  // ── Buscador: el texto prende los mismos chips (como en Stock) ──
  function catalogo(dim) {
    return chips[dim].map(function (c) { return { clave: c.dataset[dim], nombre: c.dataset.nombre }; });
  }
  var cat = { modelos: catalogo('modelo'), colores: catalogo('color'),
              tallas: chips.talla.map(function (c) { return c.dataset.talla; }) };

  function claveDe(h) {
    if (h.dim === 'talla') return h.nombre;
    var it = cat[h.dim === 'modelo' ? 'modelos' : 'colores'].filter(function (x) { return x.nombre === h.nombre; })[0];
    return it && it.clave;
  }

  function pintarEntendi() {
    entendi.hidden = !ultima;
    if (!ultima) return;
    function txt(h) { return h.dim === 'talla' ? 'talla ' + h.nombre : h.nombre; }
    var r = F.repartir(ultima.hallazgos, sel, {}, claveDe), partes = [];
    if (r.si.length) partes.push('Entendí: ' + r.si.map(txt).join(' · '));
    if (r.sinPares.length) partes.push('Sin aplicar: ' + r.sinPares.map(txt).join(' · '));
    if (ultima.via) partes.push('La vía se cambia arriba');
    if (ultima.sobra.length) partes.push('No entendí: ' + ultima.sobra.join(' '));
    entendi.textContent = partes.join(' — ');
  }

  function pintarSugerencias() {
    var lista = ultima && ultima.sobra.length
      ? T.sugerir(ultima.sobra, cat.modelos, F.cuenta(ENTRADAS, sel, 'modelo'), sel.modelo) : [];
    cajaSug.textContent = lista.length ? '¿Buscas? ' : '';
    cajaSug.hidden = !lista.length;
    lista.forEach(function (s) {
      var b = document.createElement('button');
      b.type = 'button';
      b.className = 'inv-filtro-chip';
      b.textContent = s.nombre;
      b.addEventListener('click', function () {
        var pos = F.ampliarPosiciones(buscar.value, s.usadas.map(function (k) { return ultima.sobraPos[k]; }), s.nombre);
        buscar.value = F.reemplazarPalabras(buscar.value, pos, s.nombre);
        buscarAhora();
        buscar.focus();
      });
      cajaSug.appendChild(b);
    });
  }

  function buscarAhora() {
    busqueda = vacios();
    ultima = null;
    if (T.normalizar(buscar.value)) {
      ultima = F.interpretar(buscar.value, cat);
      ultima.hallazgos = ultima.entendido.filter(function (h) { return h.dim !== 'via'; });
      ultima.via = ultima.hallazgos.length < ultima.entendido.length;
      var hs = ultima.hallazgos.map(function (h) { return { dim: h.dim, v: claveDe(h) }; });
      F.elegir(ENTRADAS, unir(), hs).forEach(function (i) { busqueda[hs[i].dim][hs[i].v] = true; });
    }
    aplicar();
    pintarSugerencias();
  }

  function quitarFiltros() {
    clearTimeout(pausa);
    buscar.value = '';
    manual = vacios();
    buscarAhora();
  }

  var pausa = null;
  buscar.addEventListener('input', function () {
    clearTimeout(pausa);
    pausa = setTimeout(buscarAhora, 150);
  });
  id('res-buscar-limpiar').addEventListener('click', function () { quitarFiltros(); buscar.focus(); });

  // ── Celdas ──
  document.addEventListener('focusin', function (e) {
    if (!e.target.matches('.res-cant')) return;
    var c = e.target._celda, d = c.td.dataset;
    e.target.select();
    $$('td.is-activa').forEach(function (td) { td.classList.remove('is-activa'); });
    c.td.classList.add('is-activa');
    c.card.querySelector('.res-detalle').textContent = c.fila.cells[0].textContent.trim() + ' ' + c.talla +
      ': hay ' + d.hay + ' · en camino ' + d.camino + ' · vendidos ' + d.vendidos + ' · por ritmo ' + d.ritmo + ' · sugerido ' + d.sugerido;
  });

  // Tocar «hay N» también enfoca la cantidad.
  document.addEventListener('click', function (e) {
    var span = e.target.closest('.res-celda');
    if (span && !e.target.matches('.res-cant')) span.querySelector('.res-cant').focus();
  });

  document.addEventListener('input', function (e) {
    if (e.target.matches('.res-cant')) e.target._celda.n = cantidad(e.target.value);
    if (e.target.matches('.res-cant, .res-precio, #f-flete')) pintarNumeros();
    if (e.target.matches('.res-precio')) e.target.closest('.res-modelo').querySelector('.res-precio-error').hidden = true;
  });

  // ── Crear el lote ──
  function error(msg) {
    errorBox.textContent = msg;
    errorBox.classList.toggle('d-none', !msg);
    if (msg) errorBox.scrollIntoView({ behavior: 'smooth', block: 'center' });
  }

  // El PDF es el borrador del pedido: sale de lo que hay en pantalla, sin crear el lote y sin
  // pedir los precios (no los lleva). Va en un formulario normal para que abra en otra pestaña.
  id('res-pdf').addEventListener('click', function () {
    var lineas = armar(celdas).lineas;
    if (!lineas.length) { error('No hay nada que pedir: todas las cantidades están en cero.'); return; }
    error('');
    var form = id('res-pdf-form');
    form.elements.datos.value = JSON.stringify({ referencia: id('f-ref').value, lineas: lineas.map(function (l) {
      return { tipo_id: l.tipo_id, color_id: l.color_id, cantidades: l.cantidades };
    }) });
    form.submit();
  });

  btn.addEventListener('click', function () {
    var d = armar(celdas), primera = null;
    cards.forEach(function (card) {
      var falta = d.sinPrecio.indexOf(card.dataset.modelo) !== -1;
      card.querySelector('.res-precio-error').hidden = !falta;
      if (falta && !primera) primera = card;
    });
    if (primera) {
      if (cards.some(function (c) { return c.hidden && d.sinPrecio.indexOf(c.dataset.modelo) !== -1; })) quitarFiltros();
      error('Falta el precio del proveedor en los modelos marcados.');
      primera.querySelector('.res-precio').focus({ preventScroll: true });
      primera.scrollIntoView({ behavior: 'smooth', block: 'center' });
      return;
    }
    if (!d.lineas.length) { error('No hay nada que pedir: todas las cantidades están en cero.'); return; }
    enviar(btn, d.lineas, { origen: 'manual', client_token: CLIENT_TOKEN }, 'No se pudo crear el lote.');
  });

  // El borrador se guarda aunque falten precios: se completan al crear el lote.
  var guardar = id('res-guardar');
  var guardarNuevo = id('res-guardar-nuevo');  // solo dentro de un borrador
  guardar.addEventListener('click', function () { guardarBorrador({}); });
  if (guardarNuevo) guardarNuevo.addEventListener('click', function () { guardarBorrador({ borrador_id: null }); });

  function guardarBorrador(extra) {
    var lineas = armar(celdas).lineas;
    if (!lineas.length) { error('No hay nada que guardar: todas las cantidades están en cero.'); return; }
    enviar(guardar, lineas, extra, 'No se pudo guardar el borrador.');
  }

  function enviar(boton, lineas, extra, fallo) {
    error('');
    function ocupado(si) { [btn, guardar, guardarNuevo].forEach(function (b) { if (b) b.disabled = si; }); }
    ocupado(true);
    function soltar(msg) { error(msg); ocupado(false); }
    fetch(boton.dataset.url, {
      method: 'POST', credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': btn.dataset.csrf },
      body: JSON.stringify(Object.assign({
        via: btn.dataset.via, borrador_id: btn.dataset.borrador || null, referencia: id('f-ref').value,
        flete_por_par: flete.value.trim() || null, lineas: lineas }, extra)),
    }).then(function (r) { return r.json(); }).then(function (r) {
      if (r.ok) window.location.href = r.url;
      else soltar(r.error || fallo);
    }).catch(function () { soltar('No hay conexión con el servidor. Revisa tu red e inténtalo de nuevo.'); });
  }

  buscarAhora();  // también lee el texto que el navegador devuelve al volver atrás
})();
