/* Buscador y filtros de Tipos de artículo (/panel/negocio/tipos/), sin recargar.
 *
 * El buscador exige todas las palabras (Y) en nombre, keywords, prefijo, padre y alias,
 * sin distinguir acentos ni mayúsculas. Los chips: O dentro de un grupo, Y entre grupos,
 * igual que en Stock. Cada chip muestra cuántos tipos quedarían si fuera el único de su grupo.
 *
 * La lógica es pura y se prueba con node:
 *   node --test negocio/js_tests/tipos_filtros.test.js
 */
(function () {
  'use strict';

  var T = (typeof module !== 'undefined' && module.exports) ? require('./ryal_texto.js') : window.RyalTexto;
  var normalizar = T.normalizar;

  var GRUPOS = {
    clase: ['base', 'variante'],
    via: ['aereo', 'maritimo', 'nacional'],
    stock: ['talla', 'cantidad', 'costo'],
    pend: ['sinfoto', 'costo0'],
  };
  var NOMBRES_GRUPO = Object.keys(GRUPOS);

  function vacios() { return { clase: {}, via: {}, stock: {}, pend: {} }; }
  function hay(o) { return Object.keys(o || {}).length > 0; }

  function palabrasDe(q) { return normalizar(q).split(' ').filter(Boolean); }

  function valorDe(tipo, grupo) {
    return grupo === 'clase' ? tipo.clase : grupo === 'via' ? tipo.via : tipo.stock;
  }

  // ¿El tipo pasa la búsqueda y los chips? `excepto` ignora un grupo (para contar sus chips).
  function pasa(tipo, sel, palabras, excepto) {
    for (var i = 0; i < palabras.length; i++) {
      if (tipo.buscar.indexOf(palabras[i]) === -1) return false;
    }
    for (var g = 0; g < NOMBRES_GRUPO.length; g++) {
      var grupo = NOMBRES_GRUPO[g], on = sel[grupo];
      if (grupo === excepto || !hay(on)) continue;
      if (grupo === 'pend') {
        var alguno = Object.keys(on).some(function (v) { return tipo.pend && tipo.pend[v]; });
        if (!alguno) return false;
      } else if (!on[valorDe(tipo, grupo)]) {
        return false;
      }
    }
    return true;
  }

  // Para cada chip del grupo: cuántos tipos pasan si fuera el único prendido de su grupo.
  function cuenta(tipos, sel, palabras, grupo) {
    var res = {};
    GRUPOS[grupo].forEach(function (v) {
      var prueba = {};
      NOMBRES_GRUPO.forEach(function (g) { prueba[g] = sel[g] || {}; });
      prueba[grupo] = {};
      prueba[grupo][v] = true;
      res[v] = tipos.filter(function (t) { return pasa(t, prueba, palabras); }).length;
    });
    return res;
  }

  // Keywords que contienen todo lo tecleado: contesta "¿esta keyword ya existe?".
  function keywordsResaltadas(keywords, q) {
    var n = normalizar(q);
    if (!n) return [];
    return keywords.filter(function (kw) { return normalizar(kw).indexOf(n) !== -1; });
  }

  function queryDeFiltros(texto, sel) {
    var p = new URLSearchParams();
    var t = String(texto == null ? '' : texto).trim();
    if (t) p.set('q', t);
    NOMBRES_GRUPO.forEach(function (g) {
      GRUPOS[g].forEach(function (v) { if (sel[g] && sel[g][v]) p.append(g, v); });
    });
    var s = p.toString();
    return s ? '?' + s : '';
  }

  // Lo inverso. Valores que no existen en GRUPOS se descartan.
  function filtrosDeQuery(search) {
    var p = new URLSearchParams(search), sel = vacios();
    NOMBRES_GRUPO.forEach(function (g) {
      p.getAll(g).forEach(function (v) { if (GRUPOS[g].indexOf(v) !== -1) sel[g][v] = true; });
    });
    return { texto: p.get('q') || '', sel: sel };
  }

  // "¿Buscas?": hasta 5 tipos con nombre parecido a lo tecleado (errores de dedo, prefijos).
  function sugerirTipos(palabras, tipos) {
    var modelos = [], n = {};
    tipos.forEach(function (t) { modelos.push({ clave: t.pk, nombre: t.nombre }); n[t.pk] = 1; });
    return T.sugerir(palabras, modelos, n, {}).map(function (s) { return { clave: s.clave, nombre: s.nombre }; });
  }

  // Sugerencias solo entre los tipos que los chips dejan ver: elegir una debe mostrarla.
  function sugerirVisibles(palabras, tipos, sel) {
    return sugerirTipos(palabras, tipos.filter(function (t) { return pasa(t, sel, []); }));
  }

  // Al volver de editar un tipo la URL llega sin filtros: se restauran los últimos usados.
  function queryInicial(search, guardada) {
    return search ? search : (guardada || '');
  }

  var CLAVE_GUARDADA = 'tp-filtros';

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = { sugerirVisibles: sugerirVisibles, queryInicial: queryInicial, GRUPOS: GRUPOS, palabrasDe: palabrasDe, pasa: pasa, cuenta: cuenta,
                       keywordsResaltadas: keywordsResaltadas, queryDeFiltros: queryDeFiltros,
                       filtrosDeQuery: filtrosDeQuery, sugerirTipos: sugerirTipos };
    return;
  }

  // ── DOM ──────────────────────────────────────────────────────────────────────────────
  function iniciar() {
    var input = document.getElementById('tp-buscar');
    if (!input) return;
    var botonX = document.getElementById('tp-buscar-x');
    var contador = document.getElementById('tp-contador');
    var limpiar = document.getElementById('tp-limpiar');
    var vacio = document.getElementById('tp-vacio');
    var cajaSug = document.getElementById('tp-sugerencias-caja');
    var listaSug = document.getElementById('tp-sugerencias');
    var chips = Array.prototype.slice.call(document.querySelectorAll('.tp-chip'));

    var tipos = Array.prototype.map.call(document.querySelectorAll('.js-tipo'), function (el) {
      var kws = Array.prototype.slice.call(el.querySelectorAll('.tp-kw'));
      return {
        el: el, kwEls: kws,
        pk: el.dataset.pk, nombre: el.dataset.nombre, buscar: normalizar(el.dataset.buscar),
        keywords: kws.map(function (k) { return k.textContent; }),
        clase: el.dataset.clase, via: el.dataset.via, stock: el.dataset.stock,
        pend: { sinfoto: el.dataset.sinfoto === '1', costo0: el.dataset.costo0 === '1' },
      };
    });

    var guardada = null;
    try { guardada = window.sessionStorage.getItem(CLAVE_GUARDADA); } catch (e) { /* sin storage: no se recuerda */ }
    var inicial = filtrosDeQuery(queryInicial(window.location.search, guardada));
    var sel = inicial.sel, activa = -1, sugeridas = [];
    input.value = inicial.texto;

    function algoPrendido() {
      return !!input.value.trim() || NOMBRES_GRUPO.some(function (g) { return hay(sel[g]); });
    }

    function pintarSugerencias(lista) {
      sugeridas = lista; activa = -1;
      listaSug.innerHTML = '';
      lista.forEach(function (s, i) {
        var li = document.createElement('li');
        li.setAttribute('role', 'option');
        li.id = 'tp-sug-' + i;
        li.textContent = s.nombre;
        li.addEventListener('click', function () { elegir(i); });
        listaSug.appendChild(li);
      });
      cajaSug.hidden = lista.length === 0;
    }

    function marcarActiva(i) {
      activa = i;
      Array.prototype.forEach.call(listaSug.children, function (li, k) { li.classList.toggle('is-activa', k === i); });
    }

    function elegir(i) {
      if (!sugeridas[i]) return;
      input.value = sugeridas[i].nombre;
      render();
      input.focus();
    }

    function render() {
      var palabras = palabrasDe(input.value), visibles = 0;
      tipos.forEach(function (t) {
        var ok = pasa(t, sel, palabras);
        t.el.hidden = !ok;
        if (ok) visibles++;
        var hits = ok ? keywordsResaltadas(t.keywords, input.value) : [];
        t.kwEls.forEach(function (k, i) { k.classList.toggle('is-hit', hits.indexOf(t.keywords[i]) !== -1); });
      });
      var cuentas = {};
      NOMBRES_GRUPO.forEach(function (g) { cuentas[g] = cuenta(tipos, sel, palabras, g); });
      chips.forEach(function (c) {
        var g = c.dataset.grupo, v = c.dataset.valor, on = !!(sel[g] && sel[g][v]), n = cuentas[g][v];
        c.classList.toggle('is-on', on);
        c.classList.toggle('is-vacio', n === 0);
        c.setAttribute('aria-pressed', on ? 'true' : 'false');
        c.querySelector('.tp-chip-n').textContent = n;
      });
      contador.textContent = 'Mostrando ' + visibles + ' de ' + tipos.length + ' tipo' + (tipos.length === 1 ? '' : 's');
      limpiar.hidden = !algoPrendido();
      botonX.hidden = !input.value;
      vacio.hidden = visibles !== 0;
      pintarSugerencias(visibles === 0 && palabras.length ? sugerirVisibles(palabras, tipos, sel) : []);
      var query = queryDeFiltros(input.value, sel);
      if (window.history && history.replaceState) {
        history.replaceState(null, '', window.location.pathname + query + window.location.hash);
      }
      try { window.sessionStorage.setItem(CLAVE_GUARDADA, query); } catch (e) { /* sin storage */ }
    }

    function borrarTodo() {
      input.value = '';
      sel = vacios();
      render();
      input.focus();
    }

    input.addEventListener('input', render);
    input.addEventListener('keydown', function (e) {
      if (!sugeridas.length) return;
      if (e.key === 'ArrowDown') { e.preventDefault(); marcarActiva((activa + 1) % sugeridas.length); }
      else if (e.key === 'ArrowUp') { e.preventDefault(); marcarActiva((activa - 1 + sugeridas.length) % sugeridas.length); }
      else if (e.key === 'Enter' && activa >= 0) { e.preventDefault(); elegir(activa); }
      else if (e.key === 'Escape') { pintarSugerencias([]); }
    });
    botonX.addEventListener('click', function () { input.value = ''; render(); input.focus(); });
    limpiar.addEventListener('click', borrarTodo);
    chips.forEach(function (c) {
      c.addEventListener('click', function () {
        var g = c.dataset.grupo, v = c.dataset.valor;
        if (sel[g][v]) delete sel[g][v]; else sel[g][v] = true;
        render();
      });
    });

    render();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', iniciar);
  else iniciar();
})();
