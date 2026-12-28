/**
 * RYAL — Ventana «Cómo comprar».
 * Sale sola una vez por visita en la tienda; los enlaces [data-como-comprar]
 * la abren siempre. Los pasos se iluminan siguiendo el video.
 */
(function () {
  const modalEl = document.getElementById('comoComprarModal');
  if (!modalEl || !window.bootstrap) return;

  const OCULTO  = 'ryal_como_comprar_oculto';   // localStorage: «No mostrar otra vez»
  const VISTO   = 'ryal_como_comprar_visto';    // sessionStorage: ya salió en esta visita
  const ESPERA  = 1500;

  const video   = document.getElementById('comoComprarVideo');
  const casilla = document.getElementById('comoComprarNoMostrar');
  const pasos   = Array.from(modalEl.querySelectorAll('[data-paso]'));
  const modal   = bootstrap.Modal.getOrCreateInstance(modalEl);

  // Hay navegadores (modo privado, los de Facebook/Instagram) donde el
  // almacenamiento lanza error: la ventana debe seguir sirviendo sin él.
  // `tipo` es un nombre porque hasta leer window.localStorage puede lanzar.
  function leer(tipo, clave) {
    try { return window[tipo].getItem(clave) === '1'; } catch (e) { return false; }
  }
  function guardar(tipo, clave, valor) {
    try {
      if (valor) window[tipo].setItem(clave, '1');
      else window[tipo].removeItem(clave);
      return true;
    } catch (e) { return false; }
  }

  function marcarPaso() {
    let actual = pasos[0];
    pasos.forEach(p => {
      if (Number(p.dataset.inicio) <= video.currentTime + 0.05) actual = p;
    });
    pasos.forEach(p => p.classList.toggle('activo', p === actual));
  }

  function reproducir() {
    const intento = video.play();
    if (intento) {
      intento.catch(err => {
        // AbortError = se cerró la ventana antes de arrancar; no es un bloqueo.
        if (err.name !== 'AbortError') video.controls = true;
      });
    }
  }

  function cargarVideo() {
    if (video.getAttribute('src')) return;
    video.poster = video.dataset.poster;
    video.src    = video.dataset.src;
  }

  modalEl.addEventListener('show.bs.modal', () => {
    casilla.checked = leer('localStorage', OCULTO);
    guardar('sessionStorage', VISTO, true);
    cargarVideo();
    marcarPaso();
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) video.controls = true;
    else reproducir();
  });

  modalEl.addEventListener('hide.bs.modal', () => {
    video.pause();
  });

  // Al marcarla y no al cerrar: «Ver catálogo» sale de la página sin cerrar.
  casilla.addEventListener('change', () => guardar('localStorage', OCULTO, casilla.checked));

  video.addEventListener('timeupdate', marcarPaso);
  video.addEventListener('seeked', marcarPaso);

  pasos.forEach(p => p.querySelector('button').addEventListener('click', () => {
    video.currentTime = Number(p.dataset.inicio);
    if (!video.controls) reproducir();
  }));

  document.querySelectorAll('[data-como-comprar]').forEach(a => {
    a.addEventListener('click', e => {
      e.preventDefault();
      modal.show();
    });
  });

  // ─── Apertura automática ───────────────────────────────────────────────────
  if (modalEl.dataset.auto !== '1') return;
  if (leer('localStorage', OCULTO) || leer('sessionStorage', VISTO)) return;

  // Si el cliente ya está haciendo algo no se le encima; saldrá en la siguiente
  // página. Se escucha `click` porque deslizar la pantalla no cuenta.
  let ocupado = false;
  const marcarOcupado = () => { ocupado = true; };
  document.addEventListener('click', marcarOcupado, { capture: true, once: true });
  document.addEventListener('keydown', marcarOcupado, { capture: true, once: true });

  setTimeout(() => {
    if (ocupado || document.querySelector('.offcanvas.show, .modal.show')) return;
    // Si no se puede recordar que ya salió, saldría en cada página: mejor no insistir.
    if (!guardar('sessionStorage', VISTO, true)) return;
    modal.show();
  }, ESPERA);
})();
