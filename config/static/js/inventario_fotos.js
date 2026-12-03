/* Pantalla Fotos: filtros (clase, estado de la foto, nombre) sin recargar y subida de la
 * foto del modelo o de cada color directo en la fila, por fetch.
 *
 * Las filas que se tocaron desde el último cambio de filtro siguen visibles aunque ya no
 * pasen el filtro, para que se vea el resultado de lo que se acaba de subir o quitar.
 */
(function () {
  'use strict';

  var CLASES = ['todos', 'tenis', 'gorras'];
  var ESTADOS = ['todos', 'sin', 'con', 'faltan'];

  function normalizar(s) {
    return String(s || '').normalize('NFD').replace(/[̀-ͯ]/g, '')
      .toLowerCase().replace(/\s+/g, ' ').trim();
  }

  function pasa(fila, filtro) {
    if (filtro.clase !== 'todos' && fila.clase !== filtro.clase) return false;
    if (filtro.estado === 'sin' && fila.tieneFoto) return false;
    if (filtro.estado === 'con' && !fila.tieneFoto) return false;
    if (filtro.estado === 'faltan' && !fila.faltan) return false;
    var q = normalizar(filtro.q);
    return !q || normalizar(fila.nombre).indexOf(q) !== -1;
  }

  // Cuántas filas daría cada chip si se eligiera, con el resto del filtro igual (la otra
  // familia de chips y la búsqueda). {clase: {todos, tenis, gorras}, estado: {...}}.
  function contar(filas, filtro) {
    var out = { clase: {}, estado: {} };
    [['clase', CLASES], ['estado', ESTADOS]].forEach(function (par) {
      par[1].forEach(function (valor) {
        var f = Object.assign({}, filtro);
        f[par[0]] = valor;
        out[par[0]][valor] = filas.filter(function (x) { return pasa(x, f); }).length;
      });
    });
    return out;
  }

  function leerFiltro(search) {
    var p = new URLSearchParams(search || '');
    var clase = p.get('clase'), estado = p.get('estado');
    return {
      clase: CLASES.indexOf(clase) !== -1 ? clase : 'todos',
      estado: ESTADOS.indexOf(estado) !== -1 ? estado : 'todos',
      q: p.get('q') || '',
    };
  }

  function escribirFiltro(filtro) {
    var p = new URLSearchParams();
    if (filtro.clase !== 'todos') p.set('clase', filtro.clase);
    if (filtro.estado !== 'todos') p.set('estado', filtro.estado);
    if (filtro.q) p.set('q', filtro.q);
    var s = p.toString();
    return s ? '?' + s : '';
  }

  // Respuesta que no es el JSON de la vista: el login (sesión vencida, fetch sigue el
  // redirect y recibe HTML con 200) o nginx (413 por tamaño).
  function errorDeRespuesta(r) {
    if (r.redirected) return 'Tu sesión expiró: recarga la página e inicia sesión';
    if (r.status === 413) return 'La foto pesa demasiado (máximo 20 MB)';
    return 'Error ' + r.status;
  }

  // La fila del modelo muestra su portada: su foto propia o, si no tiene, la del primer
  // color con foto (el servidor la elige). La leyenda dice de qué color viene.
  function estadoPrincipal(j) {
    return { mini: j.portada_url || null,
             leyenda: j.portada_color ? 'Usa la foto de ' + j.portada_color : '',
             propia: !!j.foto_propia };
  }

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = { normalizar: normalizar, pasa: pasa, contar: contar, leerFiltro: leerFiltro,
                       escribirFiltro: escribirFiltro, errorDeRespuesta: errorDeRespuesta,
                       estadoPrincipal: estadoPrincipal };
    return;
  }
  if (typeof document === 'undefined') return;

  var modelos = Array.prototype.slice.call(document.querySelectorAll('.js-foto-modelo'));
  if (!modelos.length) return;
  var buscar = document.querySelector('.js-buscar');
  var contador = document.querySelector('.js-contador');
  var visibles = document.querySelector('.js-visibles');
  var vacio = document.querySelector('.js-vacio');
  var barra = document.querySelector('.js-barra');
  var limpiar = document.querySelector('.js-limpiar');
  var csrf = (document.querySelector('[name=csrfmiddlewaretoken]') || {}).value || '';
  var filtro = leerFiltro(location.search);
  var tocadas = new Set();

  function datos(tb) {
    return { clase: tb.dataset.clase, nombre: tb.dataset.nombre,
             tieneFoto: tb.dataset.tieneFoto === '1', faltan: tb.dataset.faltan === '1' };
  }

  function pintarChips() {
    var n = contar(modelos.map(datos), filtro);
    document.querySelectorAll('[data-filtro]').forEach(function (b) {
      var on = filtro[b.dataset.filtro] === b.dataset.valor;
      b.classList.toggle('is-on', on);
      b.setAttribute('aria-pressed', on ? 'true' : 'false');
      var cifra = b.querySelector('.js-n');
      if (cifra) cifra.textContent = n[b.dataset.filtro][b.dataset.valor];
    });
    if (limpiar) limpiar.hidden = !escribirFiltro(filtro);
  }

  function aplicar() {
    var n = 0;
    modelos.forEach(function (tb) {
      var ver = tocadas.has(tb) || pasa(datos(tb), filtro);
      tb.hidden = !ver;
      if (ver) n++;
    });
    if (visibles) visibles.textContent = n + ' en la lista';
    if (vacio) vacio.hidden = n > 0;
  }

  function cambiarFiltro() {
    tocadas.clear();
    pintarChips();
    aplicar();
    history.replaceState(null, '', location.pathname + escribirFiltro(filtro) + location.hash);
  }

  function actualizarContador() {
    if (!contador) return;
    var con = modelos.filter(function (tb) { return tb.dataset.tieneFoto === '1'; }).length;
    var total = Number(contador.dataset.total) || 0;
    contador.textContent = con + ' de ' + total + ' modelos con foto';
    if (barra) barra.style.width = (total ? Math.round(con * 100 / total) : 0) + '%';
  }

  function pintarBloque(bloque, url, propia) {
    var mini = bloque.querySelector('.js-mini');
    mini.textContent = '';
    if (url) {
      var img = document.createElement('img');
      img.src = url; img.alt = ''; img.width = 56; img.height = 56;
      img.onerror = function () { mini.textContent = 'Sin foto'; };
      mini.appendChild(img);
    } else {
      mini.textContent = 'Sin foto';
    }
    var label = bloque.querySelector('.js-subir-label');
    bloque.querySelector('.js-subir-texto').textContent =
      propia ? 'Cambiar foto' : (label.dataset.subirTexto || 'Subir foto');
    bloque.querySelector('.js-quitar').hidden = !propia;
  }

  function aplicarRespuesta(tb, bloque, j) {
    if (bloque.dataset.color) pintarBloque(bloque, j.url, !!j.url);
    var principal = tb.querySelector('.js-foto-bloque:not([data-color])');
    var e = estadoPrincipal(j);
    pintarBloque(principal, e.mini, e.propia);
    var leyenda = tb.querySelector('.js-portada');
    leyenda.textContent = e.leyenda;
    leyenda.hidden = !e.leyenda;
    tb.dataset.tieneFoto = j.tiene_foto ? '1' : '0';
    tb.dataset.faltan = j.faltan_colores ? '1' : '0';
    var conteo = tb.querySelector('.js-conteo');
    if (conteo) conteo.textContent = j.colores_con_foto + '/' + j.colores_total + ' colores';
    tocadas.add(tb);
    actualizarContador();
    pintarChips();
    aplicar();
  }

  function enviar(tb, bloque, url, datosForm, textoEspera) {
    var error = bloque.querySelector('.js-error');
    var texto = bloque.querySelector('.js-subir-texto');
    var antes = texto.textContent;
    error.textContent = '';
    if (bloque.dataset.color) datosForm.append('color', bloque.dataset.color);
    bloque.classList.add('is-subiendo');
    bloque.querySelectorAll('button, input').forEach(function (el) { el.disabled = true; });
    texto.textContent = textoEspera;
    return fetch(url, { method: 'POST', body: datosForm, credentials: 'same-origin',
                        headers: { 'X-CSRFToken': csrf } })
      .then(function (r) {
        if (r.redirected) return { ok: false, error: errorDeRespuesta(r) };
        return r.json().catch(function () { return { ok: false, error: errorDeRespuesta(r) }; });
      })
      .then(function (j) {
        if (j.ok) {
          aplicarRespuesta(tb, bloque, j);
        } else {
          texto.textContent = antes;
          error.textContent = j.error || 'No se pudo guardar';
        }
      })
      .catch(function () {
        texto.textContent = antes;
        error.textContent = 'No se pudo subir, revisa tu conexión';
      })
      .then(function () {
        bloque.classList.remove('is-subiendo');
        bloque.querySelectorAll('button, input').forEach(function (el) { el.disabled = false; });
      });
  }

  modelos.forEach(function (tb) {
    tb.querySelectorAll('.js-foto-bloque').forEach(function (bloque) {
      var input = bloque.querySelector('.js-archivo');
      input.addEventListener('change', function () {
        if (!input.files.length) return;
        var fd = new FormData();
        fd.append('archivo', input.files[0]);
        enviar(tb, bloque, tb.dataset.subir, fd, 'Subiendo…').then(function () { input.value = ''; });
      });
      bloque.querySelector('.js-quitar').addEventListener('click', function () {
        if (!confirm('¿Quitar esta foto?')) return;
        enviar(tb, bloque, tb.dataset.quitar, new FormData(), 'Quitando…');
      });
    });
    var boton = tb.querySelector('.js-colores');
    if (boton) {
      boton.addEventListener('click', function () {
        var fila = tb.querySelector('.js-colores-fila');
        fila.hidden = !fila.hidden;
        boton.setAttribute('aria-expanded', fila.hidden ? 'false' : 'true');
      });
    }
  });

  document.querySelectorAll('[data-filtro]').forEach(function (b) {
    b.addEventListener('click', function () {
      filtro[b.dataset.filtro] = b.dataset.valor;
      cambiarFiltro();
    });
  });
  if (buscar) {
    buscar.value = filtro.q;
    buscar.addEventListener('input', function () {
      filtro.q = buscar.value;
      cambiarFiltro();
    });
  }
  if (limpiar) {
    limpiar.addEventListener('click', function () {
      filtro = { clase: 'todos', estado: 'todos', q: '' };
      if (buscar) { buscar.value = ''; buscar.focus(); }
      cambiarFiltro();
    });
  }
  pintarChips();
  aplicar();
})();
