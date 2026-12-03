/* Funciones de texto compartidas por Stock (inventario_stock.js) y Tipos de artículo
 * (negocio_tipos.js): normalizar, distancia de edición y sugerencias de "¿Buscas?".
 * Una sola copia de la regla: las dos pantallas cargan este archivo.
 *   node --test inventario/tests/js/ryal_texto.test.js
 */
(function () {
  'use strict';

  // Minúsculas, sin acentos, sin espacios repetidos ni en los extremos.
  function normalizar(s) {
    return String(s == null ? '' : s).normalize('NFD').replace(/[\u0300-\u036f]/g, '')
      .toLowerCase().split(/\s+/).filter(Boolean).join(' ');
  }

  // Distancia de edición entre dos palabras; cambiar dos letras vecinas de lugar cuenta 1.
  function distancia(a, b) {
    var d = [], i, j;
    for (i = 0; i <= a.length; i++) { d[i] = [i]; }
    for (j = 0; j <= b.length; j++) d[0][j] = j;
    for (i = 1; i <= a.length; i++) {
      for (j = 1; j <= b.length; j++) {
        var costo = a[i - 1] === b[j - 1] ? 0 : 1;
        d[i][j] = Math.min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + costo);
        if (i > 1 && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1]) {
          d[i][j] = Math.min(d[i][j], d[i - 2][j - 2] + 1);
        }
      }
    }
    return d[a.length][b.length];
  }

  function esNumero(p) { return /^\d+(?:\.\d+)?$/.test(p); }

  // Qué tanto se parece la palabra escrita `s` a la palabra del nombre `w`:
  // 3 igual · 2 prefijo (≥2 letras) · 1 error de dedo (≥4 letras) · 0 nada. Números: solo iguales.
  function parecido(s, w) {
    if (s === w) return 3;
    if (esNumero(s) || esNumero(w)) return 0;
    if (s.length >= 2 && w.indexOf(s) === 0) return 2;
    if (s.length >= 4 && distancia(s, w) <= (s.length >= 7 ? 2 : 1)) return 1;
    return 0;
  }

  // Modelos que podrían ser lo que no se entendió (`sobra`). Solo los que tienen pares
  // (`conPares`) y no están prendidos; máximo 5, los más parecidos y con más pares primero.
  // `usadas`: índices de `sobra` que aportaron, para reemplazarlos al elegir.
  function sugerir(sobra, modelos, conPares, prendidos) {
    var res = [];
    (modelos || []).forEach(function (m, idx) {
      if (!conPares[m.clave] || (prendidos && prendidos[m.clave])) return;
      var ws = normalizar(m.nombre).split(' ').filter(Boolean);
      var puntos = 0, usadas = [], conLetras = false;
      sobra.forEach(function (s, k) {
        var mejor = 0;
        ws.forEach(function (w) { mejor = Math.max(mejor, parecido(s, w)); });
        if (!mejor) return;
        puntos += mejor;
        usadas.push(k);
        if (!esNumero(s)) conLetras = true;
      });
      if (conLetras) res.push({ clave: m.clave, nombre: m.nombre, n: conPares[m.clave], usadas: usadas, p: puntos, i: idx });
    });
    res.sort(function (a, b) { return (b.p - a.p) || (b.n - a.n) || (a.i - b.i); });
    return res.slice(0, 5).map(function (r) { return { clave: r.clave, nombre: r.nombre, n: r.n, usadas: r.usadas }; });
  }

  var api = { normalizar: normalizar, distancia: distancia, esNumero: esNumero, parecido: parecido, sugerir: sugerir };
  if (typeof module !== 'undefined' && module.exports) { module.exports = api; return; }
  window.RyalTexto = api;
})();
