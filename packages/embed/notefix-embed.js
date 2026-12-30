/* ============================================================================
   Notefix, on a page rather than around one.

       <script src="/notefix/notefix-embed.js" data-project="Acme staging"></script>

   That is the whole installation. This file builds the few boxes the layer
   expects, loads the layer beside it, and mounts.

   WHY THIS EXISTS. The layer was written to sit around an iframe: the harness
   frames somebody's prototype and draws on the glass in front of it. That is a
   demo rig. It cannot review a real site, because a real site says
   `X-Frame-Options` and refuses to be framed at all, and because nobody is
   going to run a harness to look at their own staging build.

   So the same layer runs IN the page instead. It turns out to be a small
   change, because the layer barely touches its iframe: two reads of
   `contentDocument` and a `load` listener. Everything else is geometry inside
   boxes that this file can build just as well.

   WHAT IT DOES NOT DO. It does not edit, submit, message or wrap your page.
   Nothing here calls into the app and the app does not know it is there. That
   is the same promise the framed version makes and it is the reason a page you
   do not control works as well as one you do.

   SELF-HOST IT. Put this file, notefix.js, notefix.css and notefix-embed.css
   in one directory on your own site and point the tag at it. A serious site has a Content Security
   Policy that says `script-src 'self'`, and a tag pointing at somebody else's
   CDN is simply blocked, silently, with the page looking fine and the notes
   never appearing. Same origin also means the note store can be a path on your
   own server, which keeps `connect-src 'self'` true as well.
   ========================================================================== */
(function () {
  'use strict';

  /* The release this file belongs to. Written by the build, and used for two
     things: telling somebody what they are running when they report a problem,
     and stamping the files this loader pulls in.

     THE STAMP IS NOT COSMETIC. Self-hosted files sit behind whatever cache
     headers the host's server already has, and a browser holding last month's
     notefix.js against this month's page produces behaviour that looks exactly
     like a bug in the product. `?v=` makes the new release a different URL. */
  var VERSION = '0.1.0';

  var me = document.currentScript;
  if (!me) return;                                   // loaded some other way
  if (window.__notefixEmbed) return;                // twice on one page
  window.__notefixEmbed = true;
  window.NotefixVersion = VERSION;

  var d = me.dataset || {};

  /* ---- What a data attribute cannot carry --------------------------------
     A connector is a function, and `data-create-issue="..."` is not a thing.
     So a host that wants one sets this object BEFORE the tag:

         <script>
           window.NotefixConfig = {
             createIssue: function (note, api) {
               fetch('/api/file-it', { method: 'POST', body: JSON.stringify(note) })
                 .then(function (r) { return r.json(); })
                 .then(function (j) { api.done({ ref: j.key, url: j.url }); })
                 .catch(function () { api.fail('the tracker did not answer'); });
             },
             screen: function () { return myRouter.currentRouteName(); }
           };
         </script>
         <script src="/notefix/notefix-embed.js" data-project="Acme"></script>

     Everything on it is optional, and everything on it is a function the layer
     already understands. Nothing here is evaluated from a string, because a
     tag that runs strings off the page is a cross-site scripting hole wearing
     a product feature's clothes. */
  var HOST = window.NotefixConfig || {};

  /* Everything is resolved against THIS file's own address, so the three files
     travel together and a host only ever configures one path. */
  var BASE = me.src.replace(/[^/]*$/, '');

  /* "A path, not an origin" is written in the README, in the docs, and in the
     comment below -- and nothing enforced it, so `data-api="https://elsewhere/"`
     was accepted in silence and every note went there, with the reviewer's key
     in the header. Reaching the script tag means the page is already in somebody
     else's hands, so this is not a new way in; it is the difference between that
     going somewhere visible and going nowhere anyone would look. It also catches
     the likelier version by far, which is a tag copied with a full URL in it by
     somebody being helpful.

     Refused loudly and locally: the layer still mounts and keeps notes in this
     browser, because a review that carries on is better than a page with a
     missing toolbar and no reason given. */
  function localPath(said) {
    said = said || '';
    if (!said) return '';
    if (/^[a-z][a-z0-9+.-]*:/i.test(said) || said.slice(0, 2) === '//') {
      try {
        console.error('[Notefix] data-api must be a path on this site, like "/api/p/acme", ' +
                      'not a full address. Ignoring "' + said + '"; notes stay in this browser.');
      } catch (e) {}
      return '';
    }
    return said;
  }

  var CFG = {
    project: d.project || document.title || 'This page',
    /* Where the notes are kept for everyone. A path, not an origin, so it stays
       same-origin and survives `connect-src 'self'`. Without it the layer keeps
       notes in this browser only, which is a real mode and not a broken one. */
    api:     localPath(d.api),
    board:   d.board || '',
    /* Below this the layer lays itself out for a thumb: the toolbar along the
       bottom, All notes as a sheet coming up from it. */
    mobile:  parseInt(d.mobileBreakpoint || '560', 10),
    /* `data-phone="off"` for a site that wants Notefix on desks only. Then,
       and only then, a narrow screen gets nothing at all rather than the
       phone layout: no toolbar, no pins, the page to itself. */
    phone:   d.phone !== 'off',
    theme:   d.theme || '',
    /* Whether the toolbar starts out pinned on screen or tucked off the edge.
       Only a starting point: the reviewer's own choice, made with the pin at
       the top of the toolbar, is remembered and wins. `fixed` is on screen
       with no pin at all, for a page where the toolbar is the point. */
    rail:    d.rail === 'pinned' || d.rail === 'fixed' ? d.rail : 'auto',
    /* `queue`: Create an issue puts the note on the store's queue, for the
       connector running beside the store (packages/connectors/runner.py) to
       file. Only with `data-api`, because without a store there is no queue. */
    issues:  d.issues === 'queue' ? 'queue' : '',
    /* Where the setup guides are. Settings links each connection to its page.
       Unset means the public guides at docs.notefix.app; `off` means no links. */
    docs:    d.docs === 'off' ? false : (d.docs || ''),
    /* `off`: a new note does not get a picture of the page by itself. For a
       page that shows people's details. Pasting a screenshot still works. */
    pictures: d.pictures !== 'off'
  };

  /* ---- A project on a Notefix server --------------------------------------
     The tag the dashboard gives out:

         <script src="https://notefix.app/v1/notefix-embed.js" data-project="acme-website"></script>

     Loaded from a Notefix server's /v1/, with a project's address and no
     data-api, the notes live on that server under the project. The server
     answers only the project's own sites, and names the project. */
  var SERVER = '';
  if (!d.api && /\/v1\/$/.test(BASE) && /^[a-z0-9][a-z0-9-]{1,40}$/.test(d.project || '')) {
    SERVER = BASE.replace(/v1\/$/, '');
    CFG.api = SERVER + 'api/p/' + d.project;
    CFG.slug = d.project;
    CFG.issues = CFG.issues || 'queue';
  }

  /* Signed in on this site: a token from the server's sign-in window, kept in
     this site's storage for this project only. Absent, the reviewer is a guest
     who types a name, as always. */
  var AUTH_KEY = 'notefix_auth_' + (CFG.slug || '');
  var auth = null;
  function readAuth() {
    try { auth = JSON.parse(localStorage.getItem(AUTH_KEY) || 'null'); } catch (e) { auth = null; }
    if (!auth || typeof auth.token !== 'string') auth = null;
  }
  function writeAuth(a) {
    auth = a;
    try {
      if (a) localStorage.setItem(AUTH_KEY, JSON.stringify(a));
      else localStorage.removeItem(AUTH_KEY);
    } catch (e) { /* storage refused: signed in until the page is closed */ }
  }
  function authHeader() { return auth ? 'Bearer ' + auth.token : ''; }

  var signingIn = null;
  function signIn() {
    var url = SERVER + 'app/connect?project=' + encodeURIComponent(CFG.slug) +
              '&origin=' + encodeURIComponent(location.origin);
    var w = window.open(url, 'notefix-signin', 'popup,width=480,height=680');
    if (!w) return false;                            // blocked: the layer says so
    if (signingIn) window.removeEventListener('message', signingIn);
    signingIn = function (e) {
      /* From that server's window only, and about this project. */
      if (e.origin !== new URL(SERVER).origin || e.source !== w) return;
      var m = e.data || {};
      if (m.type !== 'notefix-signin' || m.project !== CFG.slug || typeof m.token !== 'string') return;
      window.removeEventListener('message', signingIn);
      signingIn = null;
      writeAuth({ token: m.token, id: m.id, name: m.name, email: m.email, member: !!m.member,
                  owner: !!m.owner });
      /* Who the owners are comes from the project, which only tells members. */
      project().catch(function () {}).then(show);
    };
    window.addEventListener('message', signingIn);
    return true;
  }
  function signOut() {
    var was = auth;
    writeAuth(null);
    if (was) {
      fetch(CFG.api + '/signout', { method: 'POST', headers: { Authorization: 'Bearer ' + was.token } })
        .catch(function () {});
    }
    show();
  }

  /* Mount, or bring the layer up to date with who is signed in, or, on a
     project for members only, the door instead of the notes. */
  var started = false;
  function show() {
    if (SERVER && CFG.guests === false && !(auth && auth.member)) {
      if (review) { try { review.destroy(); } catch (e) {} review = null; }
      return gate();
    }
    ungate();
    if (review && review.accountChanged) return review.accountChanged();
    mount();
    /* HERE, not in build(): this is the first moment we know there is anything
       for this person to do. build() runs before the project has answered, so
       a visitor to a members-only site was told "Leave a note on this page"
       and then handed a button that only signs in. It is once per browser, so
       spending it on the one page where it is wrong spent it for good. */
    /* A phone whose bar starts tucked keeps the hello for the first tap on
       its Notes button (phoneTuck), when the bar it explains is on screen. */
    var de = document.documentElement;
    if (!(de.classList.contains('sn-phone') && de.classList.contains('sn-tucked'))) hello(boxes.toolbar);
    if (!started) {
      started = true;
      followNoteLink();
      window.addEventListener('resize', onResize);
    }
  }

  /* ---- Members only ---------------------------------------------------------
     The owner turned guests off, so a visitor who is not signed in as a
     member sees no notes: the rail holds one button, to sign in, and says why. */
  var door = null;
  function gate() {
    if (door) door.parentNode.removeChild(door);
    door = document.createElement('div');
    door.className = 'sn-embed-gate';
    var b = document.createElement('button');
    b.type = 'button';
    b.className = 'sn-embed-gate-button';
    b.innerHTML = '<svg viewBox="0 0 20 20" width="18" height="18" fill="none" stroke="currentColor" ' +
      'stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><circle cx="10" cy="7" r="3.2"/>' +
      '<path d="M3.8 17c.8-3.2 3.3-5 6.2-5s5.4 1.8 6.2 5"/></svg>';
    var tip = document.createElement('div');
    tip.className = 'sn-embed-hello sn-embed-gate-tip';
    if (auth) {
      b.setAttribute('aria-label', 'Sign out of Notefix');
      tip.innerHTML = '<strong></strong><span></span>';
      tip.firstChild.textContent = 'Only members of ' + CFG.project + ' see its notes';
      tip.lastChild.textContent = 'You are signed in as ' + (auth.email || auth.name) +
        '. Ask the team to invite you, or press to sign out.';
      b.addEventListener('click', signOut);
    } else {
      b.setAttribute('aria-label', 'Sign in to see notes');
      tip.innerHTML = '<strong></strong><span>The notes on this page are for its team.</span>';
      tip.firstChild.textContent = 'Sign in to ' + CFG.project;
      b.addEventListener('click', function () {
        if (signIn() === false) {
          tip.lastChild.textContent = 'The sign-in window was blocked. Allow pop-ups for this site, then try again.';
        }
      });
    }
    door.appendChild(b);
    door.appendChild(tip);
    boxes.toolbar.appendChild(door);
  }
  function ungate() {
    if (door && door.parentNode) door.parentNode.removeChild(door);
    door = null;
  }

  /* Pull mode. Nothing here calls a tracker, and that is the design: this page
     is public, so a credential it held would be anybody's. The note is marked
     `requested`, the normal board push carries that to the store, and the
     connector, holding its credentials on the private side, files it and
     writes back the real reference. */
  function queueIssue(note, api) {
    api.done({ ref: 'QUEUED', state: 'requested',
               note: 'queued for the connector, nothing filed yet' });
  }
  /* So Settings knows a connector on the server is what finishes the job, and
     says whether one is running, rather than calling this the page's own. */
  queueIssue.queue = true;

  /* One board per document under review. Default it from the path so two pages
     on the same site do not share a notebook, which is almost never what
     somebody means. Strip the trailing slash, and give the root a name. */
  function boardFromPath() {
    /* Letters, digits, - and _, starting with a letter or digit: what the store
       accepts. `/index.html` was `index.html`, which it refused, so the page
       synced nowhere. */
    var p = location.pathname.replace(/\/+$/, '');
    var name = p.replace(/[^A-Za-z0-9_-]+/g, '-').replace(/^[-_]+|[-_]+$/g, '')
                .toLowerCase().slice(0, 60);
    if (!name) return 'home';
    return name === 'health' ? 'health-page' : name;
  }

  /* ---- The boxes the layer wants ------------------------------------------
     `stage` is positioned and holds everything. `viewport` is the box the app
     fills exactly, which in this mode is the window. `toolbar` is wherever the
     buttons go.

     The stage takes no clicks. The layer's own stylesheet is already built this
     way: `.rv-pin-layer` is `pointer-events: none` and only the pins opt back
     in, and only while arming does the whole thing take the pointer. So the
     page underneath stays fully usable, which is the entire point. */
  function build() {
    var stage = document.createElement('div');
    stage.className = 'sn-embed-stage';
    stage.setAttribute('aria-hidden', 'false');

    var viewport = document.createElement('div');
    viewport.className = 'sn-embed-viewport';

    var toolbar = document.createElement('div');
    toolbar.className = 'sn-embed-rail';
    if (CFG.rail === 'fixed') toolbar.classList.add('pinned');
    else toolbar.appendChild(pinButton(toolbar));

    stage.appendChild(viewport);
    stage.appendChild(toolbar);
    if (CFG.rail !== 'fixed') phoneTuck(stage, toolbar);
    document.body.appendChild(stage);
    return { stage: stage, viewport: viewport, toolbar: toolbar };
  }

  /* ---- The first visit ----------------------------------------------------
     Tucked off the edge, the toolbar is an orange sliver, and somebody who has
     never seen Notefix has no reason to reach for it. So the first time this
     browser meets it, it comes out on its own with one line beside it saying
     what it is for, and goes back after a few seconds, or as soon as it has
     been used. Once per browser, not once per page: after that the handle is
     something they know. */
  function hello(rail) {
    var KEY = 'sn_rail_seen';
    try { if (localStorage.getItem(KEY)) return; localStorage.setItem(KEY, '1'); }
    catch (e) { return; }   // no storage, so no way to show it only once: do not show it every time
    var tip = document.createElement('div');
    tip.className = 'sn-embed-hello';
    tip.setAttribute('role', 'status');
    /* "Tap", on a phone. Nobody clicks anything on one, and a first line that
       describes a mouse is a first line that was written for somebody else. */
    var touch = document.documentElement.classList.contains('sn-phone');
    tip.innerHTML = '<strong>Leave feedback on this site</strong>' +
                    '<span>Use these tools to mark up the page and leave a note: ' +
                    (touch ? 'tap' : 'press') + ' the pin, then ' + (touch ? 'tap' : 'click') +
                    ' what your note is about.</span>';
    rail.appendChild(tip);
    rail.classList.add('intro');
    var timer = 0;
    function done() {
      clearTimeout(timer);
      rail.classList.remove('intro');
      tip.classList.add('gone');
      setTimeout(function () { if (tip.parentNode) tip.parentNode.removeChild(tip); }, 400);
      document.removeEventListener('pointerdown', done, true);
    }
    // After the layer has put its buttons in, so the rail has something to show.
    setTimeout(function () {
      timer = setTimeout(done, 9000);
      document.addEventListener('pointerdown', done, true);
    }, 50);
  }

  /* ---- Auto-hide, and the pin that turns it off --------------------------
     The same toolbar the framed version has: tucked off the right edge with a
     handle to reach for, out while the pointer is on it, and a pin at the top
     for the reviewer who wants it to stay. Built here rather than by the
     layer, because where the toolbar lives and how it hides is the host's
     business, and in this package the host is us.

     The choice is stored under the same key the frames use, so on one origin
     it is one preference, not three. The layer appends its own buttons after
     this one and takes only those back on a remount, so the pin survives. */
  function pinButton(rail) {
    var KEY = 'sn_rail_pinned';
    var btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'sn-pin';
    btn.innerHTML =
      '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7" ' +
      'stroke-linecap="round" stroke-linejoin="round">' +
      '<path d="M12.4 2.6 17.4 7.6"/><path d="M13.7 3.9 10.5 7.1 6.2 8.2 11.8 13.8 12.9 9.5 16.1 6.3"/>' +
      '<path d="M8.4 11.6 3.5 16.5"/></svg>';

    var on = CFG.rail === 'pinned';
    try {
      var saved = localStorage.getItem(KEY);
      if (saved === '1' || saved === '0') on = saved === '1';
    } catch (e) { /* storage refused: the page's default stands */ }

    function paint() {
      rail.classList.toggle('pinned', on);
      btn.setAttribute('aria-pressed', on ? 'true' : 'false');
      // `data-tip`, not `title`: the layer draws the tooltip, beside the
      // button and in its own type, as it does for every other button here.
      btn.setAttribute('data-tip', on ? 'Pinned, click to let it hide itself again'
                                      : 'Auto-hide, click to keep it on screen');
      btn.setAttribute('aria-label', btn.getAttribute('data-tip'));
    }
    btn.addEventListener('click', function () {
      on = !on;
      try { localStorage.setItem(KEY, on ? '1' : '0'); } catch (e) {}
      paint();
    });
    paint();
    return btn;
  }

  /* ---- On a phone: tucked away, or out ------------------------------------
     A phone has no hover, so the desktop's auto-hide cannot work there and the
     bar used to sit across the bottom of the page for good, over whatever the
     site keeps there: a footer, a cookie button, the last line of a form.

     So on a phone it can be put away. The ⌄ at the end of the bar slides it
     down out of sight, and a round Notes button stays in the corner to bring it
     back. Which of the two this browser last chose is remembered, like the
     desktop pin; the first visit starts tucked, because a reviewer's first look
     at a page should be the page, and the hello waits for the first tap on
     Notes, when there is a bar to explain. The bar still shows while All notes is open
     (it is the top of that sheet) and while a note is being placed, whatever
     was chosen: there it is not in the way, it is the thing being used.

     A class on <html> rather than on the rail, because the rules that obey it
     also read the sheet's state from <body>. */
  function phoneTuck(stage, rail) {
    var KEY = 'sn_phone_bar';
    var tucked = true;
    try {
      var saved = localStorage.getItem(KEY);
      if (saved === 'open' || saved === 'tucked') tucked = saved === 'tucked';
    } catch (e) { /* storage refused: tucked, the default */ }

    var hide = document.createElement('button');
    hide.type = 'button';
    hide.className = 'sn-tuck';
    hide.setAttribute('aria-label', 'Hide the Notefix bar');
    hide.setAttribute('data-tip', 'Hide the bar (the Notes button brings it back)');
    hide.innerHTML =
      '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.8" ' +
      'stroke-linecap="round" stroke-linejoin="round"><path d="m5 8 5 5 5-5"/></svg>';

    var tab = document.createElement('button');
    tab.type = 'button';
    tab.className = 'sn-tab';
    tab.setAttribute('aria-label', 'Show the Notefix bar');
    tab.innerHTML =
      '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.7" ' +
      'stroke-linecap="round" stroke-linejoin="round">' +
      '<path d="M4 4.5h12a1 1 0 0 1 1 1v7a1 1 0 0 1-1 1H9l-3.5 3v-3H4a1 1 0 0 1-1-1v-7a1 1 0 0 1 1-1Z"/>' +
      '<path d="M7 8.2h6"/><path d="M7 10.8h4"/></svg>';

    function paint() {
      document.documentElement.classList.toggle('sn-tucked', tucked);
      tab.setAttribute('aria-expanded', tucked ? 'false' : 'true');
    }
    function set(v) {
      tucked = v;
      try { localStorage.setItem(KEY, v ? 'tucked' : 'open'); } catch (e) {}
      paint();
    }
    hide.addEventListener('click', function () { set(true); tab.focus({ preventScroll: true }); });
    /* The first tap is the first time this reviewer sees the bar, so that is
       when it says what it is for (once per browser, as on a desk). */
    tab.addEventListener('click', function () { set(false); hello(rail); });

    rail.appendChild(hide);
    stage.appendChild(tab);
    paint();
  }

  /* ---- The frame that is not a frame --------------------------------------
     The layer asks its frame for two things: the document to watch, and a
     `load` event. Here the document is this one and it has already loaded, so
     the shim answers the first honestly and swallows the second.

     A shim rather than a rewrite of the layer, on purpose. The layer is the
     part that is finished and in production, and the smallest seam that lets it
     run somewhere new is worth more than a tidier one that reopens it. */
  function frameShim() {
    return {
      contentDocument: document,
      contentWindow: window,
      addEventListener: function () {},
      removeEventListener: function () {},
      notefixInPage: true
    };
  }

  /* ---- What scrolls -------------------------------------------------------
     The layer's finder walks up from the middle of the screen looking for a box
     with its own scrollbar, and stops at the body. On an ordinary page there is
     no such box: the DOCUMENT scrolls. Left to itself the finder returns
     nothing and every note is stored as fixed, which looks like notes drifting
     off the thing they were about the moment anybody scrolls.

     So: hand it the page's own scroller, unless the page really does scroll in
     a box of its own, in which case let the finder do its job. */
  function scroller() {
    var de = document.scrollingElement || document.documentElement;
    if (de && de.scrollHeight - de.clientHeight > 4) return de;
    return null;                                     // fall back to the finder
  }

  function load(url, isCss) {
    return new Promise(function (ok, no) {
      var e;
      if (isCss) {
        e = document.createElement('link');
        e.rel = 'stylesheet';
        e.href = url;
      } else {
        e = document.createElement('script');
        e.src = url;
        e.async = false;
      }
      e.onload = function () { ok(); };
      e.onerror = function () { no(new Error('Notefix could not load ' + url)); };
      (document.head || document.documentElement).appendChild(e);
    });
  }

  var review = null;
  var boxes = null;
  var at = { w: 0, h: 0 };            // the canvas this mount was built against

  function mount() {
    if (!window.Notefix) return;
    if (review) { try { review.destroy(); } catch (e) {} review = null; }

    var opts = {
      docs:     CFG.docs,
      pictures: CFG.pictures,
      frame:    frameShim(),
      viewport: boxes.viewport,
      stage:    boxes.stage,
      device:   boxes.viewport,                      // leaders stop at the edge
      toolbar:  boxes.toolbar,

      /* The app's coordinate space. Read once at mount, which is why a resize
         remounts rather than reflows: a different window is a different canvas,
         the same way a different device is in the framed version. */
      size:     { w: window.innerWidth, h: window.innerHeight },

      /* BESIDE THE PIN, not in a gutter.

         The framed version parks cards in the margin next to the device, which
         is right when there IS a margin. In page, the device is the window, so
         there is no beside: a card anchored to the left of a pin near the left
         edge hangs half off the screen. Anchored mode puts it next to its own
         pin on whichever side it fits and keeps it on screen. */
      cards:    'anchor',

      project:  CFG.project,
      key:      'sn_notes_' + (CFG.board || boardFromPath()),
      mobileBreakpoint: CFG.mobile,
      phone:    CFG.phone,
      /* No seed file. A `notes.json` sitting next to somebody's real site is a
         surprise, and there is nothing to seed. */
      seedUrl:  null,

      adapter: {
        /* Which screen this is. The path, because on a real site that is what
           distinguishes one screen from another, and it is stable across
           everybody's browser in a way a heading or a title is not. */
        screen:   HOST.screen || function () { return location.pathname || '/'; },
        /* The page's own scroller, unless the host knows better. */
        scroller: HOST.scroller || scroller,
        context:  HOST.context,
        variant:  HOST.variant,
        goTo:     HOST.goTo,
        /* The seam. Absent, the note's own button says so plainly rather than
           pretending to have filed anything. */
        createIssue: HOST.createIssue ||
                     (CFG.issues === 'queue' && CFG.api ? queueIssue : undefined)
      }
    };

    /* Extra per-note buttons, if the host wants any. */
    if (HOST.actions) opts.actions = HOST.actions;

    if (CFG.api) {
      opts.sync = { url: CFG.api.replace(/\/+$/, '') + '/' + (CFG.board || boardFromPath()) };
    }
    if (SERVER) {
      opts.sync.auth = authHeader;
      /* Which browser this is, for the server's "only their own notes" rule,
         and one for the whole project, so every page's notes are theirs. */
      opts.sync.reviewer = true;
      opts.reviewerKey = 'sn_reviewer_' + CFG.slug;
      opts.account = {
        guestIssues: function () { return !!CFG.guestIssues; },
        me: function () {
          return auth ? { id: auth.id, name: auth.name, email: auth.email, member: !!auth.member,
                          owner: !!auth.owner, owners: auth.owners || [] } : null;
        },
        /* A member asks the owners to connect a tracker. Resolves to the reply. */
        askOwner: function (board) {
          return fetch(CFG.api + '/' + (board || CFG.board || boardFromPath()) + '/ask', {
            method: 'POST', headers: { Authorization: authHeader(), 'Content-Type': 'application/json' },
            body: '{}'
          }).then(function (r) { return r.json(); });
        },
        project: function () { return CFG.project; },
        manage: function (section) {
          return SERVER + 'app/p/' + CFG.slug + '/' + (section || 'connections');
        },
        signIn: signIn,
        signOut: signOut
      };
    }

    at = { w: opts.size.w, h: opts.size.h };
    review = window.Notefix.mount(opts);
    /* For the host to poke at -- but the host page is not the only thing that
       can read a global. This script is installed next to analytics, chat
       widgets, A/B tools and whatever a tag manager injected this morning, and
       `window.notefix = review` handed every one of them `notes()`: the whole
       private review board, the author names, the pictures, the markup captured
       from the page. The layer is already careful about exactly this elsewhere,
       keeping the reviewer key out of the exported JSON on purpose, so the
       runtime should not be the loose end.

       What is left is a control surface: open it, close it, jump to a note, take
       it away. Nothing that reads content. A host that genuinely wants the rest
       asks for it by name, once, in their own page. */
    window.notefix = HOST.expose === true ? review : {
      open:    function () { return review.open(); },
      close:   function () { return review.close(); },
      jumpTo:  function (id) { return review.jumpTo(id); },
      sync:    function () { return review.sync(); },
      destroy: function () { return review.destroy(); },
      version: VERSION
    };
  }

  /* ?note=<id>, the link in every ticket, Slack message and email, lands on
     that note. Retried for a while, because a note somebody else wrote only
     arrives with the first sync. Once, on the first mount, not on a resize. */
  function followNoteLink() {
    var want = new URLSearchParams(location.search).get('note');
    if (!want) return;
    var tries = 0;
    (function attempt() {
      if (review && review.jumpTo(want)) return;
      if (++tries < 40) setTimeout(attempt, 250);
    })();
  }

  /* A resize is a new canvas, so it is a remount. Debounced hard, because a
     drag of the window edge is a hundred resize events and a hundred remounts
     would take the notes off the screen for the whole drag.

     ON A PHONE, ONLY THE WIDTH COUNTS. Scrolling a phone collapses and restores
     the browser's address bar, and every time it does the window's height
     changes. Remounting for that rebuilt the toolbar mid-scroll, so it slid away
     and came back up from the bottom on every flick: a bar that bobs whenever
     the page moves. The keyboard is the other height-only change, and the layer
     already lifts the sheet over it from visualViewport (`--rv-kb`), so it
     needs no remount either. Turning the phone changes the width, and that
     still remounts. A desk keeps the old rule: there a height change is a
     window being resized. */
  var t = null;
  function touchScreen() {
    return document.documentElement.classList.contains('sn-phone') ||
           !!(window.matchMedia && window.matchMedia('(pointer: coarse)').matches);
  }
  function onResize() {
    clearTimeout(t);
    t = setTimeout(function () {
      if (!review) return;
      var w = window.innerWidth, h = window.innerHeight;
      var wide = Math.abs(w - at.w) >= 2, tall = Math.abs(h - at.h) >= 2;
      if (!wide && (!tall || touchScreen())) return;
      mount();
    }, 260);
  }

  /* Is this a phone? The LAYER answers this too, and puts `rv-phone` on
     <html> for its own pins and panel. This is the same question asked by the
     toolbar, which is ours and not the layer's, and it has to be asked
     separately for one case: a members-only site that a signed-out visitor
     opens never mounts the layer at all. All they get is the gate, one Sign in
     button in the rail, and without this that button parked itself off the
     right edge of their phone where no thumb can reach it. The one control on
     the page, hidden behind a hover.

     Same breakpoint as the layer's, from the same number, so the two cannot
     disagree. */
  function phoneWatch() {
    if (!CFG.phone || !window.matchMedia) return;
    var mq = window.matchMedia('(max-width: ' + CFG.mobile + 'px)');
    var mark = function () {
      document.documentElement.classList.toggle('sn-phone', mq.matches);
    };
    if (mq.addEventListener) mq.addEventListener('change', mark);
    else if (mq.addListener) mq.addListener(mark);
    mark();
  }

  function start() {
    boxes = build();
    phoneWatch();
    if (CFG.theme) document.documentElement.setAttribute('data-sn-theme', CFG.theme);
    var v = '?v=' + encodeURIComponent(VERSION);
    Promise.all([
      load(BASE + 'notefix.css' + v, true),
      /* After the layer's own sheet, so the handful of rules that have to win
         on a stranger's page (the stage, the rail, the z-indexes) are later in
         the cascade rather than relying on specificity. */
      load(BASE + 'notefix-embed.css' + v, true),
      load(BASE + 'notefix.js' + v, false)
    ]).then(function () {
      return SERVER ? project() : true;
    }).then(function (go) {
      if (go) show();
    }).catch(function (err) {
      /* Say it out loud. The failure mode this guards against is a Content
         Security Policy quietly refusing the files: the page looks perfect and
         the notes simply never appear, which reads as "this product does not
         work" rather than "this needs one header changed". */
      console.error('[Notefix] ' + err.message +
        '\nIf this site sends a Content-Security-Policy, serve these three files ' +
        'from your own origin so that script-src and style-src \'self\' cover them.');
    });
  }

  /* Ask the server about the project before showing anything: its name, and
     whether this browser is still signed in. A site that is not one of the
     project's sites gets nothing, and the console says why, for whoever is
     setting it up; a visitor sees the page as it was. */
  function project() {
    readAuth();
    var h = {};
    if (auth) h.Authorization = authHeader();
    return fetch(CFG.api, { headers: h, cache: 'no-store' }).catch(function () {
      console.error('[Notefix] Could not reach the Notefix server at ' + SERVER + '. Notes are ' +
        'not shown on this page until it answers.');
      return null;
    }).then(function (r) {
      if (!r) return false;
      if (r.status === 403) {
        console.error('[Notefix] ' + location.origin + ' is not one of the sites of the project "' +
          CFG.slug + '". Add it on the project\'s page in the Notefix dashboard: ' + SERVER + 'app');
        return false;
      }
      if (!r.ok) throw new Error('the Notefix server answered ' + r.status);
      return r.json().then(function (info) {
        /* The owner changed the project's address, and this browser knew it by
           an old one: bring its sign-in and guest key across, and ask again,
           now as whoever it was. */
        if (carryOver(info.was)) return project();
        CFG.project = info.project || CFG.project;
        CFG.guests = info.guests !== false;
        CFG.guestIssues = !!info.guestIssues;
        if (info.pictures === false) CFG.pictures = false;   // the owner's choice, for the whole project
        if (auth && !info.you) writeAuth(null);         // signed out elsewhere, or expired
        if (auth && info.you) writeAuth({ token: auth.token, id: info.you.id, name: info.you.name,
                                          email: info.you.email, member: !!info.you.member,
                                          owner: !!info.you.owner, owners: info.you.owners || [] });
        return true;
      });
    });
  }

  /* Copies, never moves: an owner can change the address back. Once per page,
     and only into a key this browser has nothing under yet. True if a sign-in
     came across, which the server has to be asked about. */
  var carried = false;
  function carryOver(was) {
    if (carried || !was || !was.length) return false;
    carried = true;
    var signedIn = false;
    try {
      ['notefix_auth_', 'sn_reviewer_'].forEach(function (prefix) {
        if (localStorage.getItem(prefix + CFG.slug)) return;
        for (var i = 0; i < was.length; i++) {
          var v = localStorage.getItem(prefix + was[i]);
          if (!v) continue;
          localStorage.setItem(prefix + CFG.slug, v);
          if (prefix === 'notefix_auth_') signedIn = true;
          return;
        }
      });
    } catch (e) { /* storage refused: nothing to carry */ }
    return signedIn;
  }

  if (document.body) start();
  else document.addEventListener('DOMContentLoaded', start);
})();
