// Resurtido: recalcula totales y crea el lote mandando el pedido al alta manual.
(function () {
  var btn = document.getElementById('res-crear');
  if (!btn) return;
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };
  var flete = document.getElementById('f-flete');
  var errorBox = document.getElementById('res-error');
  // Un token por carga de página: un doble clic devuelve el mismo lote, no dos.
  var CLIENT_TOKEN = (window.crypto && crypto.randomUUID) ? crypto.randomUUID()
    : String(Date.now()) + Math.random().toString(16).slice(2);

  function num(v) { var n = parseFloat(String(v || '').replace(',', '.')); return isNaN(n) ? 0 : n; }
  function cant(input) { var n = parseInt(input.value, 10); return isNaN(n) || n < 0 ? 0 : n; }

  function totales() {
    var pares = 0, costo = 0, f = num(flete.value);
    $$('.res-modelo').forEach(function (m) {
      var precio = num(m.querySelector('.res-precio').value);
      $$('.res-cant', m).forEach(function (i) { var n = cant(i); pares += n; costo += n * (precio + f); });
    });
    document.getElementById('res-pares').textContent = pares;
    document.getElementById('res-costo').textContent = costo.toLocaleString('es-MX', {maximumFractionDigits: 2});
    return pares;
  }

  function error(msg) {
    errorBox.textContent = msg;
    errorBox.classList.toggle('d-none', !msg);
    if (msg) errorBox.scrollIntoView({behavior: 'smooth', block: 'center'});
  }

  document.addEventListener('input', function (e) {
    if (e.target.matches('.res-cant, .res-precio, #f-flete')) totales();
    if (e.target.matches('.res-cant')) e.target.closest('tr').classList.toggle('opacity-50', cant(e.target) === 0);
  });

  btn.addEventListener('click', function () {
    var lineas = [], faltaPrecio = false;
    $$('.res-modelo').forEach(function (m) {
      var precioInput = m.querySelector('.res-precio');
      var precio = precioInput.value.trim();
      var porColor = {};
      $$('.res-fila', m).forEach(function (tr) {
        var n = cant(tr.querySelector('.res-cant'));
        if (!n) return;
        var c = tr.dataset.color;
        (porColor[c] = porColor[c] || {})[tr.dataset.talla] = n;
      });
      var hayPares = Object.keys(porColor).length > 0;
      var sinPrecio = hayPares && !precio;
      m.querySelector('.res-precio-error').classList.toggle('d-none', !sinPrecio);
      if (sinPrecio) faltaPrecio = true;
      Object.keys(porColor).forEach(function (c) {
        lineas.push({tipo_id: m.dataset.base, color_id: c, cantidades: porColor[c], precio_proveedor: precio || null});
      });
    });
    if (faltaPrecio) { error('Falta el precio del proveedor en los modelos marcados.'); return; }
    if (!lineas.length) { error('No hay nada que pedir: todas las cantidades están en cero.'); return; }
    error('');
    btn.disabled = true;
    fetch(btn.dataset.url, {
      method: 'POST', credentials: 'same-origin',
      headers: {'Content-Type': 'application/json', 'X-CSRFToken': btn.dataset.csrf},
      body: JSON.stringify({
        via: btn.dataset.via, origen: 'manual', referencia: document.getElementById('f-ref').value,
        flete_por_par: flete.value.trim() || null, lineas: lineas, client_token: CLIENT_TOKEN})
    }).then(function (r) { return r.json(); }).then(function (d) {
      if (d.ok) window.location.href = d.url;
      else { error(d.error || 'No se pudo crear el lote.'); btn.disabled = false; }
    }).catch(function () { error('No hay conexión con el servidor. Revisa tu red e inténtalo de nuevo.'); btn.disabled = false; });
  });

  totales();
})();
