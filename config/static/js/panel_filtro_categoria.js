/* Filtro de categoría del panel (templates/panel/_filtro_categoria.html): busca mientras
 * se escribe y agrupa las subcategorías bajo su categoría, que se abre y se cierra.
 * Elegir una envía el formulario con los demás filtros puestos.
 *   node --test panel/tests_js/filtro_categoria.test.js
 */
(function () {
  'use strict';

  var enNode = typeof module !== 'undefined' && module.exports;
  var normalizar = (enNode ? require('./ryal_texto.js') : window.RyalTexto).normalizar;

  // ¿Están todas las palabras escritas? Sin acentos, en cualquier orden. Se compara
  // contra categoría + subcategoría: «gorra 03» encuentra «AA03» dentro de Gorra.
  function coincide(busqueda, categoria, subcategoria) {
    var texto = normalizar((categoria || '') + ' ' + (subcategoria || ''));
    return normalizar(busqueda).split(' ').every(function (p) { return texto.indexOf(p) !== -1; });
  }

  if (enNode) { module.exports = { coincide: coincide }; return; }

  function iniciar(caja) {
    var btn = caja.querySelector('.catf-btn');
    var panel = caja.querySelector('.catf-panel');
    var q = caja.querySelector('.catf-q');
    var campo = caja.querySelector('input[name=cat]');
    var vacio = caja.querySelector('.catf-vacio');
    var ops = Array.from(caja.querySelectorAll('.catf-op'));
    var grupos = Array.from(caja.querySelectorAll('.catf-grupo'));
    var abiertos = null;   // cuáles estaban abiertos antes de buscar

    var actual = caja.querySelector('.catf-op.on');
    if (actual) {
      if (actual.dataset.nombre) caja.querySelector('.catf-actual').textContent = actual.dataset.nombre;
      var suyo = actual.closest('.catf-grupo');
      if (suyo) suyo.open = true;
    }

    function filtrar() {
      var buscando = normalizar(q.value) !== '';
      if (buscando && !abiertos) abiertos = grupos.map(function (g) { return g.open; });
      var visibles = 0;
      ops.forEach(function (op) {
        var g = op.closest('.catf-grupo');
        var ok = !buscando;
        if (buscando && !op.classList.contains('js-todas')) {
          ok = coincide(q.value, g ? g.dataset.nombre : '',
                        op.classList.contains('js-todo') ? '' : op.dataset.nombre);
        }
        op.hidden = !ok;
        if (ok) visibles++;
      });
      grupos.forEach(function (g, i) {
        g.hidden = !g.querySelector('.catf-op:not([hidden])');
        if (buscando) g.open = !g.hidden;
        else if (abiertos) g.open = abiertos[i];
      });
      if (!buscando) abiertos = null;
      vacio.hidden = visibles > 0;
    }

    function abrir() {
      panel.hidden = false;
      btn.setAttribute('aria-expanded', 'true');
      // En el celular el botón puede quedar a la derecha: el menú no se sale de la pantalla.
      panel.style.left = '0px';
      var sobra = panel.getBoundingClientRect().right - (document.documentElement.clientWidth - 12);
      if (sobra > 0) panel.style.left = -sobra + 'px';
      q.focus();
      if (actual && actual.scrollIntoView) actual.scrollIntoView({ block: 'nearest' });
    }

    function cerrar(devolverFoco) {
      if (panel.hidden) return;
      panel.hidden = true;
      btn.setAttribute('aria-expanded', 'false');
      q.value = '';
      filtrar();
      if (devolverFoco) btn.focus();
    }

    function elegir(op) {
      campo.value = op.dataset.slug;
      campo.form.submit();
    }

    btn.addEventListener('click', function () { if (panel.hidden) abrir(); else cerrar(); });
    q.addEventListener('input', filtrar);
    ops.forEach(function (op) { op.addEventListener('click', function () { elegir(op); }); });
    document.addEventListener('click', function (e) { if (!caja.contains(e.target)) cerrar(); });

    panel.addEventListener('keydown', function (e) {
      if (e.key === 'Escape') { e.preventDefault(); cerrar(true); return; }
      if (e.key === 'Enter' && e.target === q) {
        // Enter elige la primera que coincide; sin búsqueda no hace nada.
        e.preventDefault();
        var primera = ops.find(function (op) { return !op.hidden; });
        if (normalizar(q.value) && primera) elegir(primera);
        return;
      }
      if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
      e.preventDefault();
      var foco = [q].concat(Array.from(panel.querySelectorAll('summary, .catf-op')).filter(function (el) {
        var g = el.closest('.catf-grupo');
        return !el.hidden && !(g && (g.hidden || (!g.open && el.tagName !== 'SUMMARY')));
      }));
      var i = foco.indexOf(document.activeElement) + (e.key === 'ArrowDown' ? 1 : -1);
      if (foco[i]) foco[i].focus();
    });
  }

  document.querySelectorAll('.js-catf').forEach(iniciar);
})();
