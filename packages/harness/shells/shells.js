/* ============================================================================
   Device shells, the DOM half. See shells.css for the shapes.

       var shell = Shells.mount(hostEl, { src: '/apps/x/', paper: '#F6F7F9' });
       shell.set({ kind: 'phone', w: 390, h: 844, status: 54 });

       shell.el         put this in your scaler
       shell.device     the outer shell, where leader lines should stop
       shell.viewport   the canvas: hand this to Notefix.mount
       shell.frame      the iframe. Created ONCE and never reparented
       shell.veil       the loading cover
       shell.canvas()   { w, h } of the canvas right now
       shell.title(s)   what the browser chrome says it is showing

   The iframe is created once and never moved, because moving an iframe in the
   DOM reloads it, and a device switch that throws away where the reviewer had
   navigated to is a device switch nobody uses twice.

   No dependencies, no build step, same as the layer.
   ========================================================================== */
(function (global) {
  'use strict';

  function el(tag, cls, html) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (html != null) e.innerHTML = html;
    return e;
  }

  /* Cellular, wi-fi, battery. Drawn rather than fetched: three inline shapes
     beat a webfont request for the same 40px. */
  var STATUS_ICONS =
    '<svg width="18" height="12" viewBox="0 0 18 12" fill="currentColor" aria-hidden="true">' +
      '<rect x="0" y="8" width="3" height="4" rx="1"/><rect x="5" y="5.5" width="3" height="6.5" rx="1"/>' +
      '<rect x="10" y="3" width="3" height="9" rx="1"/><rect x="15" y="0" width="3" height="12" rx="1"/></svg>' +
    '<svg width="17" height="13" viewBox="0 0 17 13" fill="none" stroke="currentColor" stroke-width="2" ' +
      'stroke-linecap="round" aria-hidden="true"><path d="M1.6 4.7a10.3 10.3 0 0 1 13.8 0"/>' +
      '<path d="M4.5 7.8a6.2 6.2 0 0 1 8 0"/><circle cx="8.5" cy="11.2" r="1.15" fill="currentColor" stroke="none"/></svg>' +
    '<svg width="27" height="13" viewBox="0 0 27 13" fill="none" aria-hidden="true">' +
      '<rect x=".5" y=".5" width="22" height="12" rx="3.6" stroke="currentColor" opacity=".35"/>' +
      '<rect x="2" y="2" width="17" height="9" rx="2.2" fill="currentColor"/>' +
      '<path d="M24.6 4.4v4.2a2.3 2.3 0 0 0 0-4.2Z" fill="currentColor" opacity=".4"/></svg>';

  var NAV = {
    back:   '<path d="M12.5 4 6.5 10l6 6"/>',
    fwd:    '<path d="M7.5 4l6 6-6 6"/>',
    reload: '<path d="M16.5 10a6.5 6.5 0 1 1-1.9-4.6"/><path d="M16.8 3.4v3.9h-3.9"/>'
  };
  function navBtn(name, label) {
    return '<button type="button" data-nav="' + name + '" title="' + label + '" aria-label="' + label + '">' +
      '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7" ' +
      'stroke-linecap="round" stroke-linejoin="round">' + NAV[name] + '</svg></button>';
  }

  function mount(host, opts) {
    opts = opts || {};

    var root = el('div', 'dv');
    root.dataset.kind = 'phone';
    if (opts.paper)  root.style.setProperty('--dv-paper', opts.paper);
    if (opts.accent) root.style.setProperty('--dv-accent', opts.accent);

    /* ---- Browser chrome (shown only for `desktop`) ---------------------- */
    var chrome = el('div', 'dv-chrome',
      '<div class="dv-bar">' +
        '<span class="dv-lights"><i></i><i></i><i></i></span>' +
        '<span class="dv-tab"><span class="dv-fav"></span><span data-dv="tab"></span></span>' +
      '</div>' +
      '<div class="dv-addr">' +
        '<span class="dv-nav">' + navBtn('back', 'Back') + navBtn('fwd', 'Forward') + navBtn('reload', 'Reload') + '</span>' +
        '<span class="dv-url">' +
          '<span class="lock" aria-hidden="true"><svg viewBox="0 0 20 20" fill="none" stroke="currentColor" ' +
            'stroke-width="1.8" stroke-linecap="round"><rect x="4.5" y="8.5" width="11" height="8" rx="2"/>' +
            '<path d="M7 8.5V6.4a3 3 0 0 1 6 0v2.1"/></svg></span>' +
          '<span data-dv="url"></span><span class="wh" data-dv="wh"></span>' +
        '</span>' +
      '</div>');

    /* ---- Screen --------------------------------------------------------- */
    var screen = el('div', 'dv-screen');
    var status = el('div', 'dv-status',
      '<span data-dv="clock">9:41</span><span class="ic">' + STATUS_ICONS + '</span>');
    var island = el('div', 'dv-island');
    var cam    = el('div', 'dv-cam');

    var view  = el('div', 'dv-view');
    var frame = document.createElement('iframe');
    frame.title = opts.title || 'Prototype';
    if (opts.src) frame.src = opts.src;
    var veil = el('div', 'dv-veil', opts.loading || 'Loading…');
    view.appendChild(frame);
    view.appendChild(veil);

    screen.appendChild(status);
    screen.appendChild(island);
    screen.appendChild(cam);
    screen.appendChild(view);

    root.appendChild(chrome);
    root.appendChild(screen);
    host.appendChild(root);

    var pick = function (k) { return root.querySelector('[data-dv="' + k + '"]'); };

    /* A status bar frozen at 9:41 is the one dishonest pixel on the page, and
       in a review that reads as a bug in the prototype rather than a choice in
       the frame. */
    (function clock() {
      var d = new Date();
      pick('clock').textContent = d.getHours() + ':' + String(d.getMinutes()).padStart(2, '0');
      setTimeout(clock, 60000 - (d.getSeconds() * 1000 + d.getMilliseconds()));
    })();

    root.addEventListener('click', function (ev) {
      var b = ev.target.closest && ev.target.closest('[data-nav]');
      if (!b) return;
      try {
        var w = frame.contentWindow;
        if (b.dataset.nav === 'back') w.history.back();
        else if (b.dataset.nav === 'fwd') w.history.forward();
        else w.location.reload();
      } catch (e) { /* still booting */ }
    });

    var spec = { kind: 'phone', w: 390, h: 844, status: 54 };

    return {
      el: root,
      device: root,
      viewport: view,
      frame: frame,
      veil: veil,

      set: function (s) {
        spec = {
          kind: s.kind,
          fill: !!s.fill,
          w: s.w, h: s.h,
          // The browser's chrome is a band ABOVE the canvas, not an overlay on
          // it, so it takes nothing off the app's own height.
          status: s.kind === 'desktop' ? 0 : (s.status || 0)
        };
        root.dataset.kind = spec.kind;
        // Full screen: no frame at all, the canvas IS the window.
        root.dataset.fill = s.fill ? '1' : '0';
        root.style.setProperty('--dv-w', spec.w + 'px');
        root.style.setProperty('--dv-h', spec.h + 'px');
        root.style.setProperty('--dv-status', spec.status + 'px');
        pick('wh').textContent = spec.w + ' × ' + spec.h;
      },

      /* What the layer measures everything against. Get this wrong and every
         mark drifts: the pin by a constant, and the drawing by a PROPORTION of
         however far the app has been scrolled, because the ink is one SVG whose
         viewBox is this box stretched over the real one.

         So MEASURE it rather than compute it from the spec. The spec is what we
         asked for, and on a real phone the shell's own media query overrides it
         to the window and hides the drawn status bar: we asked for 390 × (844 -
         54) and got 390 × 604. The subtraction was right for a drawn phone and
         nearly 200px wrong for a held one.

         offsetWidth/offsetHeight, not getBoundingClientRect: the frame CSS-
         scales the device to fit the window, and the coordinate space is the
         LAYOUT box, which a transform does not move. Fall back to the spec only
         before the first layout, when there is nothing to measure yet. */
      canvas: function () {
        var w = view.offsetWidth, h = view.offsetHeight;
        return (w && h) ? { w: w, h: h } : { w: spec.w, h: spec.h - spec.status };
      },

      title: function (name, url) {
        pick('tab').textContent = name;
        pick('url').textContent = url;
      }
    };
  }

  /* ---- The rail ----------------------------------------------------------
     Wire a host's toolbar element up as the right-edge rail: an auto-hide
     toggle at the top, and the choice remembered per browser. Shared so the
     two frames cannot drift into two different toolbars. */
  function rail(el, opts) {
    opts = opts || {};
    var key = opts.key || 'sn_rail_pinned';
    el.classList.add('sn-rail');


    var btn = el.ownerDocument.createElement('button');
    btn.type = 'button';
    btn.className = 'sn-pin';
    btn.innerHTML =
      '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7" ' +
      'stroke-linecap="round" stroke-linejoin="round">' +
      '<path d="M12.4 2.6 17.4 7.6"/><path d="M13.7 3.9 10.5 7.1 6.2 8.2 11.8 13.8 12.9 9.5 16.1 6.3"/>' +
      '<path d="M8.4 11.6 3.5 16.5"/></svg><span class="sn-label"></span>';
    var label = btn.lastElementChild;

    /* `pinned` is only where it starts, for a browser that has never chosen:
       a frame shown inside another page starts out, because a visitor there
       has no reason to guess the toolbar tucks away. The pin still works. */
    var on = !!opts.pinned;
    try {
      var saved = localStorage.getItem(key);
      if (saved === '1' || saved === '0') on = saved === '1';
    } catch (e) {}

    function paint() {
      el.classList.toggle('pinned', on);
      btn.setAttribute('aria-pressed', on ? 'true' : 'false');
      label.textContent = on ? 'Pinned' : 'Auto-hide';
      // `data-tip`, not `title`, the rail draws its own tooltips, for the same
      // reason the layer does: a native one arrives late, at the pointer, in a
      // typeface from somewhere else. See shells.css.
      btn.dataset.tip = on ? 'Pinned, click to let it hide itself again'
                           : 'Auto-hide, click to keep it on screen';
      btn.setAttribute('aria-label', btn.dataset.tip);
    }

    btn.addEventListener('click', function () {
      on = !on;
      try { localStorage.setItem(key, on ? '1' : '0'); } catch (e) {}
      paint();
    });

    el.insertBefore(btn, el.firstChild);
    paint();
    return { pinned: function () { return on; } };
  }

  global.Shells = { mount: mount, rail: rail };
})(window);
