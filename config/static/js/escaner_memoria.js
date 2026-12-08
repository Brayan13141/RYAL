// Memoria del escáner en el navegador: el carrito de Vender (y la pestaña) sobreviven a
// recargar o cambiar de pantalla. Nunca lanza: sin storage, lleno o con basura, el escáner
// sigue como si no hubiera nada guardado.
(function () {
  const VERSION = 1;
  const MODOS = ['recibir', 'vender', 'contar', 'cambio'];
  const TIPOS = ['menudeo', 'mayoreo'];

  function clave(usuario) { return 'ryal.escaner.' + usuario; }

  function borrar(storage, usuario) {
    try { if (storage) storage.removeItem(clave(usuario)); } catch (e) { /* nada que hacer */ }
  }

  // pintarCarrito() recorre `precios` e `itemsBot` y lee `lista`: una línea a medias lo haría
  // lanzar y dejaría el escáner muerto en cada recarga.
  function lineaValida(l) {
    return !!l && typeof l === 'object' && typeof l.codigo === 'string' && typeof l.precio === 'string' &&
      Array.isArray(l.precios) &&
      (l.itemsBot === undefined || Array.isArray(l.itemsBot)) &&
      (l.lista === undefined || (!!l.lista && typeof l.lista === 'object'));
  }

  function leer(storage, usuario) {
    if (!storage) return null;
    let crudo;
    try { crudo = storage.getItem(clave(usuario)); } catch (e) { return null; }
    if (crudo === null || crudo === undefined) return null;
    let d;
    try { d = JSON.parse(crudo); } catch (e) { d = null; }
    if (!d || typeof d !== 'object' || d.v !== VERSION ||
        !Array.isArray(d.carrito) || !d.carrito.every(lineaValida)) {
      borrar(storage, usuario);
      return null;
    }
    return {
      modo: MODOS.includes(d.modo) ? d.modo : 'recibir',
      carrito: d.carrito,
      tipoVenta: TIPOS.includes(d.tipoVenta) ? d.tipoVenta : 'menudeo',
      metodo: typeof d.metodo === 'string' ? d.metodo : '',
      // El último cobro falló por red: pudo registrarse igual en el servidor.
      cobroIncierto: d.cobroIncierto === true,
    };
  }

  function guardar(storage, usuario, estado) {
    if (!storage) return false;
    try {
      storage.setItem(clave(usuario), JSON.stringify({
        v: VERSION, modo: estado.modo, carrito: estado.carrito,
        tipoVenta: estado.tipoVenta, metodo: estado.metodo, cobroIncierto: !!estado.cobroIncierto,
      }));
      return true;
    } catch (e) {
      return false;
    }
  }

  const api = { clave: clave, leer: leer, guardar: guardar, borrar: borrar };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else window.EscanerMemoria = api;
})();
