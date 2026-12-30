/* ============================================================================
   review.js, the walkthrough layer
   ----------------------------------------------------------------------------
   Pins, freehand markup, cards in the gutters and an "All notes" drawer, for
   any prototype you can put in a same-origin iframe.

   The prototype is never edited and never messaged. Two things it already does
   are enough, and both are supplied by the host as a small adapter:

     1. Something tells you which screen is showing. Reading the app's own
        persisted state works; so does reading location.pathname of a routed
        SPA. Without it the layer still runs, on a single unnamed screen.
     2. The screen scrolls in a container, so a pin can be stored against
        CONTENT (y plus the scrollTop it was dropped at) rather than against the
        window. Scroll the app and the pins travel with it. The default finder
        picks the biggest scrollable box in the document, which is right far
        more often than not.

   Two different things can happen to a finished note. ARCHIVE (the tray) hides
   the pin and keeps the text, so it is still in All notes and still in an
   export. DELETE (the bin) is permanent, writes a tombstone, and takes the note
   off the server for everybody - so it asks first.

     Review.mount({ frame, viewport, stage, toolbar, … })

   See README.md for the full option list.
   ========================================================================== */

(function (global) {
  'use strict';

  var SVGNS = 'http://www.w3.org/2000/svg';

  var ICON = {
    pin:     '<path d="M10 2.5a5 5 0 0 0-5 5c0 3.6 5 10 5 10s5-6.4 5-10a5 5 0 0 0-5-5Z"/><circle cx="10" cy="7.5" r="1.8"/>',
    eye:     '<path d="M1.8 10S4.9 4.5 10 4.5 18.2 10 18.2 10 15.1 15.5 10 15.5 1.8 10 1.8 10Z"/><circle cx="10" cy="10" r="2.4"/>',
    eyeOff:  '<path d="M3 3l14 14"/><path d="M7.7 5.2A7.6 7.6 0 0 1 10 4.9c5.1 0 8.2 5.1 8.2 5.1a15 15 0 0 1-2.6 3.1"/><path d="M13 13.6a7.4 7.4 0 0 1-3 .6c-5.1 0-8.2-4.2-8.2-4.2a15 15 0 0 1 3.5-3.6"/>',
    list:    '<path d="M6.5 5.5h10M6.5 10h10M6.5 14.5h10"/><path d="M3.4 5.5h.01M3.4 10h.01M3.4 14.5h.01"/>',
    check:   '<path d="M4 10.5l4 4 8-9"/>',
    pencil:  '<path d="M13.5 3.5l3 3L7 16l-3.5.5L4 13Z"/>',
    swap:    '<path d="M6.5 5.5H16m0 0-2.5-2.5M16 5.5 13.5 8"/><path d="M13.5 14.5H4m0 0L6.5 12M4 14.5 6.5 17"/>',
    bin:     '<path d="M4 5.5h12M8 5.5V3.8h4v1.7M5.5 5.5l.8 10.2h7.4l.8-10.2"/>',
    /* Archive was drawn as a bin, which is why people kept expecting it to
       delete. A tray with a lid says "put away"; the bin says "gone". */
    archive: '<path d="M3 4.5h14v3H3z"/><path d="M4.3 7.5v8h11.4v-8"/><path d="M8 10.5h4"/>',
    undo:    '<path d="M4 9.5h8.5a3.5 3.5 0 1 1 0 7H8"/><path d="M4 9.5 7 6.5M4 9.5l3 3"/>',
    close:   '<path d="M5 5l10 10M15 5 5 15"/>',
    /* A gear with eight teeth, drawn rather than suggested. The first attempt
       was a circle with eight straight spokes, which is a sun, people read it
       as brightness, which is exactly the wrong thing for it to say. */
    gear:    '<path d="M8.4 2.2L11.6 2.2L11.2 4.2L13.2 5.1L14.4 3.3L16.7 5.6L14.9 6.8L15.8 8.8' +
             'L17.8 8.4L17.8 11.6L15.8 11.2L14.9 13.2L16.7 14.4L14.4 16.7L13.2 14.9L11.2 15.8' +
             'L11.6 17.8L8.4 17.8L8.8 15.8L6.8 14.9L5.6 16.7L3.3 14.4L5.1 13.2L4.2 11.2' +
             'L2.2 11.6L2.2 8.4L4.2 8.8L5.1 6.8L3.3 5.6L5.6 3.3L6.8 5.1L8.8 4.2Z"/>' +
             '<circle cx="10" cy="10" r="2.5"/>',
    search:  '<circle cx="8.8" cy="8.8" r="5.3"/><path d="M12.7 12.7 17 17"/>',
    smile:   '<circle cx="10" cy="10" r="7.4"/><path d="M7.2 11.8a3.4 3.4 0 0 0 5.6 0"/>' +
             '<path d="M7.6 7.8h.01M12.4 7.8h.01"/>',
    image:   '<rect x="2.8" y="4.2" width="14.4" height="11.6" rx="2.2"/>' +
             '<circle cx="7.4" cy="8.4" r="1.3"/><path d="M3.4 13.8 7.6 10l3.1 2.7 2.6-2.2 3.3 3"/>',
    // A screen with a shutter in it: this one takes the picture rather than
    // fetching one, and the two buttons sit next to each other.
    shoot:   '<rect x="2.4" y="3.6" width="15.2" height="10.4" rx="2"/>' +
             '<circle cx="10" cy="8.8" r="2.5"/><path d="M7 17h6"/>',
    label:   '<path d="M3.4 8.2V4.6a1.2 1.2 0 0 1 1.2-1.2h3.6l8 8-4.8 4.8-8-8Z"/>' +
             '<circle cx="6.6" cy="6.6" r="1.1"/>',
    send:    '<path d="M10 16V4.6"/><path d="M5.4 9.2 10 4.6l4.6 4.6"/>',
    again:   '<path d="M15.6 10.4A5.6 5.6 0 1 1 14 6.1"/><path d="M14.6 3.4v3.2h-3.2"/>',
    /* A ticket, not an arrow leaving: what this makes is a thing with an
       identity that comes back marked done. */
    issue:   '<rect x="2.8" y="5" width="14.4" height="10" rx="2.2"/><path d="M7.6 5v10"/>' +
             '<path d="M10.6 8.4h4M10.6 11.6h2.4"/>',
    plus:    '<path d="M10 4.5v11M4.5 10h11"/>',
    up:      '<path d="M10 15.5v-11M5.5 9 10 4.5 14.5 9"/>',
    down:    '<path d="M10 4.5v11M5.5 11 10 15.5 14.5 11"/>',
    plug:    '<path d="M7 2.8v4.4M13 2.8v4.4"/><path d="M4.6 7.2h10.8v3a5.4 5.4 0 0 1-10.8 0Z"/>' +
             '<path d="M10 15.6v2.6"/>',
    back:    '<path d="M15.5 10h-11"/><path d="M9 4.5 3.5 10 9 15.5"/>',
    goto:    '<path d="M8 4.5H4.5v11h11V12"/><path d="M11 4.5h4.5V9"/><path d="M15.5 4.5 9 11"/>',
    flag:    '<path d="M5 17V3.6h9.5l-1.9 3.2 1.9 3.2H5"/>',
    pen:     '<path d="M3.5 16.5c3-1 4-6 8-9.5 1.5-1.3 3.5.5 2 2-3 3-4.5 4-5 6.5"/>',
    arrow:   '<path d="M4 16 16 4M16 4h-6M16 4v6"/>',
    circle:  '<ellipse cx="10" cy="10" rx="7" ry="5.5"/>',
    chat:    '<path d="M4 4.5h12a1.5 1.5 0 0 1 1.5 1.5v6.5A1.5 1.5 0 0 1 16 14h-6.5L6 16.8V14H4a1.5 1.5 0 0 1-1.5-1.5V6A1.5 1.5 0 0 1 4 4.5Z"/>',
    mail:    '<rect x="2.8" y="4.5" width="14.4" height="11" rx="2"/><path d="m3.5 5.5 6.5 5 6.5-5"/>',
    pause:   '<path d="M7.5 5v10M12.5 5v10"/>',
    play:    '<path d="M6.5 4.8v10.4L15 10Z"/>'
  };

  /* `name` is a key of ICON, or a raw SVG path for a host-supplied action. Host
     config is authored, not user input, so injecting it is no worse than the
     literals above, but it is the reason this takes a path rather than markup. */
  function svg(name, cls) {
    return '<svg class="' + (cls || '') + '" viewBox="0 0 20 20" fill="none" stroke="currentColor" ' +
           'stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">' +
           (ICON[name] || name) + '</svg>';
  }

  /* Deliberately a short fixed list. Free-text tags drift ("copy", "Copy",
     "wording") and stop being groupable, which is the only reason to have them.
     Pass your own through `tags` if these are the wrong five for your project,
     but keep the shape and keep it short. */
  /* The review vocabulary. Adding to this is safe at any time - a tag is stored
     on a note as its id, so old notes keep whatever they were given and nothing
     needs migrating. Removing one is the risky direction: notes carrying that
     id would lose their label.

     Nine is about the ceiling. These render as chips both in the drawer filter
     and on a 268px note card, so a tenth starts costing a row of the card. */
  var DEFAULT_TAGS = [
    { id: 'copy',      name: 'Copy',      dot: '#C084FC' },   // the words themselves
    { id: 'layout',    name: 'Layout',    dot: '#38BDF8' },
    { id: 'visual',    name: 'Visual',    dot: '#F472B6' },
    { id: 'flow',      name: 'Flow',      dot: '#A3E635' },   // between screens, not on one
    { id: 'behaviour', name: 'Behaviour', dot: '#2DD4BF' },   // on one screen
    { id: 'content',   name: 'Content',   dot: '#FB923C' },   // the data and photos, not the words
    { id: 'bug',       name: 'Bug',       dot: '#F87171' },   // broken, as opposed to wrong
    { id: 'idea',      name: 'Idea',      dot: '#FCD34D' },   // a suggestion, not a defect
    { id: 'question',  name: 'Question',  dot: '#94A3B8' }
  ];

  /*
     The default scroll-container finder.

     It asks the document what is PAINTED at the centre of the viewport and
     walks up from there to the first vertically scrolling ancestor. Whatever
     the reviewer is looking at is, by definition, the thing that scrolls when
     they scroll. Area is only the fallback.

     That is not over-engineering. A ROUTER THAT KEEPS MORE THAN ONE SCREEN
     MOUNTED WILL DEFEAT A SIZE-BASED FINDER, expo-router does: navigate with
     the app's own tab bar and the screen you left stays in the DOM, same class,
     same dimensions, with a scrollTop frozen where you abandoned it. Ranked by
     area the two tie exactly, the first in DOM order wins, and the layer reads
     a box that will never move again. Every pin then sits perfectly still while
     the screen scrolls underneath it, which looks like the layer not supporting
     scroll at all, a symptom that points nowhere near its cause.

     If your app defeats even this, pass your own `scroller` in the adapter.
  */
  function scrollsVertically(el) {
    if (!el || el.nodeType !== 1) return false;
    if (el.scrollHeight - el.clientHeight < 4) return false;
    var ov;
    try { ov = getComputedStyle(el).overflowY; } catch (e) { return false; }
    return ov === 'auto' || ov === 'scroll' || ov === 'overlay';
  }

  /* Mounted but not on screen. A router that keeps old screens around marks
     them, and an element inside one is never what the reviewer is scrolling. */
  function offstage(el) {
    try { return !!(el.closest && el.closest('[aria-hidden="true"], [inert], [hidden]')); }
    catch (e) { return false; }
  }

  function biggestScroller(frame) {
    try {
      var doc = frame.contentDocument;
      if (!doc || !doc.body) return null;

      var de = doc.documentElement;
      var hit = doc.elementFromPoint(de.clientWidth / 2, de.clientHeight / 2);
      for (var el = hit; el && el !== doc.body; el = el.parentElement) {
        if (scrollsVertically(el)) return el;          // what is under the glass
      }

      /* Nothing painted there yet (still booting), or the centre sits in a box
         that does not scroll. Fall back to size, but never to an offstage box,
         and break an exact tie on how much there is to scroll, a live screen
         almost always has more than one abandoned mid-way.

         `*` rather than `div`: a scrolling body is as likely to be a <main> or
         a <section>, and a finder that only considers divs silently treats
         every mark in one as fixed. */
      var els = doc.body.querySelectorAll('*');
      var best = null, bestArea = 0, bestOver = 0;
      for (var i = 0; i < els.length; i++) {
        var e = els[i];
        if (e.clientHeight < 240) continue;
        if (!scrollsVertically(e) || offstage(e)) continue;
        var a = e.clientWidth * e.clientHeight, o = e.scrollHeight - e.clientHeight;
        if (a > bestArea || (a === bestArea && o > bestOver)) { bestArea = a; bestOver = o; best = e; }
      }
      return best;
    } catch (e) { return null; }   // cross-origin, or not painted yet
  }

  /* Read a token rather than repeating its value here, so the stylesheet and
     this file cannot disagree about how wide a card is or what colour a marker
     is, the second of which is a setting now. */
  function token(name, fallback) {
    var v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    return v || fallback;
  }

  function sizeToken(name, fallback) {
    var v = parseFloat(getComputedStyle(document.documentElement).getPropertyValue(name));
    return isNaN(v) ? fallback : v;
  }

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }

  /* ==========================================================================
     mount
     ========================================================================== */

  /* Whether All notes was open, kept outside mount() so that a device switch,
     which destroys this layer and builds a new one, hands the panel over
     rather than shutting it. Not persisted: a reload starts closed. */
  var drawerWasOpen = false;

  function mount(opts) {
    opts = opts || {};

    var frame    = opts.frame;
    // Page mode: the embed on a real site, where the layer's space is the window and the page
    // scrolls under it. Marks are kept against the page (see the helpers by anchorAt).
    var PAGE     = !!(frame && frame.notefixInPage);
    var viewport = opts.viewport || (frame && frame.parentNode);
    var stage    = opts.stage;
    var toolbar  = opts.toolbar;
    var device   = opts.device || viewport;
    var veilEl   = opts.veil || null;

    if (!frame || !viewport || !stage || !toolbar) {
      throw new Error('Review.mount needs frame, viewport, stage and toolbar.');
    }

    var APP_W = (opts.size && opts.size.w) || 430;
    var APP_H = (opts.size && opts.size.h) || 920;

    /* WHICH BUILD this note is about. A remark is made against one state of the
       code, and the fix lands in another. Without this stamp a note that comes
       back marked done cannot say whether the thing it asked for is what the
       reviewer is now looking at, and the loop quietly lies. The host knows its
       own deploy id; this file only carries it. */
    var BUILD = opts.build || '';

    var NOTES_KEY = opts.key || 'review_notes_v1';
    var NOTES_BAK = NOTES_KEY + '.bak';
    var PROJECT   = opts.project || 'Prototype';
    var SLUG      = PROJECT.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'notes';
    var SCREENS   = opts.screens || null;
    /* Who made this, for the About section. The host's, because the layer is
       the thing being dropped into somebody else's page and the page knows
       whose it is. */
    var ABOUT = {
      name: 'Notefix',
      /* NOT "on top of a prototype". A prototype is where this started and it
         is the obvious first use, but nothing in here knows what it is looking
         at: a staging build, the live product, a landing page, a document, a
         dashboard somebody wants three changes to. Saying "prototype" in the
         one sentence people read tells them it is not for the thing they were
         about to use it for. */
      line: 'A review layer you drop on top of a page: a prototype, a staging build, ' +
            'the live thing. Every remark stays pinned to the exact spot on the exact ' +
            'screen it was said about.',
      by: '', url: ''
    };
    /* Where the setup guides live. Every connection row in Settings links to
       its own page there. The public guides unless the host says otherwise, so
       a fresh install that never heard of the setting still has somewhere to
       send people; `docs: false` turns the links off. */
    var DOCS = opts.docs === false ? '' : (opts.docs || 'https://docs.notefix.app/').replace(/\/*$/, '/');
    /* This layer is being TRIED, not used. Only the host can know that -- a page
       with no sync url looks the same whether it is a demonstration or somebody
       deliberately keeping their notes to themselves -- so it is asked for by
       name rather than guessed. What it changes is what the layer says when
       something cannot work: on a demo, nothing being connected is the point and
       should be explained, and advice about connecting one is advice the reader
       has no way to take. */
    var DEMO = opts.demo === true;
    if (DOCS === '/') DOCS = '';

    if (opts.about) {
      Object.keys(opts.about).forEach(function (k) { ABOUT[k] = opts.about[k]; });
    }
    var TAGS      = opts.tags || DEFAULT_TAGS;
    var BTN_CLASS = opts.buttonClass ? ' ' + opts.buttonClass : '';
    /* `!= null`, not `||`. Zero is the one value a host is most likely to want
       here, it means "never stand down", and `0 || 560` silently hands back the
       default. Same for the two below: a falsy-guarded number cannot express
       the edge of its own range. */
    var MOBILE_Q  = '(max-width: ' +
                    (opts.mobileBreakpoint != null ? opts.mobileBreakpoint : 560) + 'px)';
    /* WHETHER THIS POINTER CAN HOVER, which is not the same question as
       whether the screen is small, and is the one that matters for the pins.

       A pin grows and highlights on `mouseenter`. On a touch screen there is
       no such thing as hovering over something, so Safari and Chrome do the
       next best thing: the FIRST tap on an element that reacts to hover is
       delivered as the hover and swallowed, and only a second tap is a click.
       So tapping a marker made it swell to show its number, and you had to tap
       it again to open the note. Two taps for one intention, and nothing on
       screen to say why.

       So on a touch screen the pins are not given hover behaviour at all, and
       the first tap is the tap. Asked of the pointer, not the width, because a
       touchscreen laptop is wide and a mouse plugged into a tablet is not. */
    var HOVER = !(window.matchMedia && window.matchMedia('(hover: none)').matches);
    /* Somebody who has asked their machine for less movement has asked this
       layer too. The stylesheet already answers for everything it draws; this
       is for the one movement made in script, scrolling the app to keep a
       marker in sight, which no stylesheet can turn off. */
    var REDUCED = !!(window.matchMedia &&
                     window.matchMedia('(prefers-reduced-motion: reduce)').matches);
    /* Where the notes are kept for everyone, if anywhere. Without it this
       layer behaves exactly as it always did: localStorage and Export. */
    var SYNC_URL   = (opts.sync && opts.sync.url) || null;
    var SYNC_POLL  = (opts.sync && opts.sync.poll) || 10000;
    var SYNC_DEBOUNCE = (opts.sync && opts.sync.debounce) || 1200;
    /* What proves who is writing, when the store asks: a function, because it
       changes when somebody signs in or out without the layer being rebuilt. */
    var SYNC_AUTH = (opts.sync && typeof opts.sync.auth === 'function') ? opts.sync.auth : null;
    /* Whether the store wants to know which browser this is: a project on a
       Notefix server, which lets a guest change only their own notes and so has
       to be able to tell whose they are. The key proves the id. */
    var SYNC_REVIEWER = !!(opts.sync && opts.sync.reviewer);
    function syncHeaders(h) {
      h = h || {};
      var a = SYNC_AUTH && SYNC_AUTH();
      if (a) h.Authorization = a;
      if (SYNC_REVIEWER && WHO) h['X-Notefix-Reviewer'] = WHO.id + '.' + WHO.key;
      return h;
    }
    /* Signing in, where the host offers it (a project on a Notefix server):
       { me() -> {id, name, email} or null, signIn() -> false if blocked, signOut() }.
       Signed in, the account's name is the name on notes and cannot be typed
       over; signed out, the reviewer is a guest with a typed name, as ever. */
    var ACCOUNT = (opts.account && typeof opts.account.me === 'function') ? opts.account : null;
    function signedIn() { return ACCOUNT ? ACCOUNT.me() : null; }
    /* Where connections are set up, when that is a dashboard rather than a
       server's config: the page links there instead of to the guides. */
    function manageUrl(section) { return ACCOUNT && ACCOUNT.manage ? ACCOUNT.manage(section) : ''; }

    /* A notes.json seed and a server are two answers to the same question, and
       running both means a file baked into a deploy quietly re-adding notes
       somebody deleted on the server. Syncing therefore turns the seed off
       unless the host asks for it by name. */
    var SEED_URL  = opts.seedUrl !== undefined ? opts.seedUrl
                  : (SYNC_URL ? null : 'notes.json');

    var CARD_W   = sizeToken('--rv-card-w', 268);
    var RAIL_GAP = sizeToken('--rv-rail-gap', 26);
    /* Below this the gutters cannot hold a card, so the cards live in the
       drawer and the glass keeps only its pins. */
    var CARDS_MIN_W = 2 * (CARD_W + RAIL_GAP) +
                      (opts.minAppWidth != null ? opts.minAppWidth : 480);

    /* Buttons the HOST adds to every note, in both the gutter card and the
       drawer row. This is how a connector ("raise this as an issue") exists
       without this file knowing anything about the tracker on the other end.
       [{icon, title, on, disabled, onClick}], each but `icon` may be a
       function of the note. */
    var ACTIONS  = opts.actions || [];

    /* Listeners this mount puts on `document`, `window` and the media query,
       everything outside the nodes destroy() removes, and therefore everything
       destroy() would otherwise leave behind.
       
       This matters as soon as a host mounts more than once in one page life.
       The desktop frame does: changing breakpoint changes the app's coordinate
       space, which is fixed at mount, so it destroys and remounts. Without this
       the second mount leaves the first still listening, every keyboard
       shortcut fires twice, and `pagehide` pushes the board twice. */
    var offs = [];
    function on(target, type, fn, opt) {
      target.addEventListener(type, fn, opt);
      offs.push(function () { target.removeEventListener(type, fn, opt); });
    }

    /* Where a card goes.

       'gutter' parks it beside the device, which is right when the device is an
       object in the middle of the page with hundreds of pixels of margin either
       side, a phone, a tablet. 'anchor' puts it next to its own pin, which is
       what a full-bleed desktop canvas needs: there is no beside, and a card
       flung to the edge of the screen is pointing at something a thousand
       pixels away. */
    var CARD_AT = opts.cards === 'anchor' ? 'anchor' : 'gutter';

    var adapter  = opts.adapter || {};
    var onLayout = opts.onLayout || function () {};

    function screenOf() {
      if (!adapter.screen) return '';
      try { return adapter.screen(frame) || ''; } catch (e) { return ''; }
    }
    function contextOf() {
      if (!adapter.context) return null;
      try { return adapter.context(frame) || null; } catch (e) { return null; }
    }

    /*
       A VARIANT is a different set of data behind the same screens: a demo
       scenario, a seeded account, a locale. Without one the layer behaves
       exactly as it always did, so an app with a single dataset needs to know
       nothing about any of this.

       It matters because a pin is anchored to a place on a screen, and a screen
       showing different records is a different picture. "This card is too tight"
       pinned against a full Archive is nonsense over an empty one. So a note
       remembers which variant it was written against, and only shows on the
       glass when that variant is loaded.

       The empty string means "applies to all of them", and it is what you get
       when the app has no dataset loaded at all, a note on a sign-in screen
       cannot be about data, so it should follow you everywhere.
    */
    function variantOf() {
      if (!adapter.variant) return '';
      try { return adapter.variant(frame) || ''; } catch (e) { return ''; }
    }
    function variantLabel(id) {
      if (!id) return '';
      if (adapter.variantName) {
        try { return adapter.variantName(id) || id; } catch (e) { return id; }
      }
      return id;
    }
    function inVariant(n) { return !n.variant || n.variant === variantNow; }
    function label(s) {
      if (SCREENS && SCREENS[s]) return SCREENS[s];
      return s || 'This screen';
    }

    /* The label set in force: this browser's, if it has edited them, else the
       host's. A note carries a label's ID, never its name, so renaming one is a
       relabelling of the same thing rather than a different label. */
    function tags() {
      var t = db.prefs && db.prefs.tags;
      return (t && t.length) ? t : TAGS;
    }

    function tagOf(id) {
      var t = tags();
      for (var i = 0; i < t.length; i++) if (t[i].id === id) return t[i];
      return null;
    }
    function tagChip(id, on) {
      var t = tagOf(id);
      if (!t) return null;
      var e = el('span', 'rv-tag' + (on ? ' on' : ''));
      var dot = document.createElement('i');
      dot.style.background = t.dot;
      e.appendChild(dot);
      e.appendChild(document.createTextNode(t.name));
      return e;
    }

    /* ---- Store ---------------------------------------------------------- */

    /* `deleted` is a map of id -> when, and it is what makes deleting work
       across two browsers. Merging alone can only ever ADD, so without a
       record that something was removed on purpose, the next sync pulls it
       straight back from whoever has not heard yet. */
    /* ---- Preferences -------------------------------------------------------
       What this browser likes: where the two panels are docked, which way round
       the theme is, which tools a note carries, and what the labels are called.

       They live in the same record as the notes, and therefore in localStorage,
       and NOT on the server, because syncPayload() sends notes and tombstones
       and nothing else. That line is deliberate: where your toolbar sits is
       yours, and a colleague opening the same board should not find it moved
       because you like it on the left.

       Labels are the arguable one. They are a shared vocabulary, two people
       filtering by "Copy" should mean the same thing, so renaming one here
       renames it only for you, and the ids that notes actually carry never
       change. That is the safe half of the feature; a board-wide label set
       needs the store to carry more than notes, which is a separate job. */
    var DEFAULT_TOOLS = ['check', 'pencil', 'flag', 'issue', 'archive', 'bin'];

    var DEFAULT_PREFS = {
      open: { where: true },// which settings sections are unfolded
      rail: 'right',        // top | right | bottom | left
      panel: 'right',       // left | right | bottom
      theme: 'dark',        // dark | light
      bg: 'default',
      bgOwn: '#2B3A55',     // the backdrop called "Your own"
      note: '',             // a marker with something outstanding on it
      done: '',             // and one that is settled. '' means the defaults
      tools: DEFAULT_TOOLS.slice(),
      tags: null            // null means "whatever the host shipped"
    };

    /* The backdrop is the HOST's to draw, it is the host's page. All this does
       is stamp a name on <html> and let the harness's stylesheet say what that
       name looks like, the same way the theme and the two dock positions work.
       A layer that wrote page backgrounds would be a layer that had opinions
       about somebody else's product. */
    var BACKDROPS = [
      { id: 'default',  label: 'As it came', swatch: 'linear-gradient(150deg,#2a3038,#1b1f24)' },
      { id: 'graphite', label: 'Graphite',   swatch: '#14171B' },
      { id: 'ink',      label: 'Ink',        swatch: 'linear-gradient(150deg,#16233c,#0c1220)' },
      { id: 'dusk',     label: 'Dusk',       swatch: 'linear-gradient(150deg,#3a2757,#1a1426)' },
      { id: 'moss',     label: 'Moss',       swatch: 'linear-gradient(150deg,#17392c,#0c1a15)' },
      { id: 'amber',    label: 'Amber',      swatch: 'linear-gradient(150deg,#4a2f13,#1c1209)' },
      { id: 'rust',     label: 'Rust',       swatch: 'linear-gradient(150deg,#4d1f1c,#1d0f0e)' },
      { id: 'paper',    label: 'Paper',      swatch: 'linear-gradient(150deg,#f2f3f5,#d9dce1)' },
      /* Not a preset. The swatch shows what has been chosen and clicking it
         opens the browser's own colour picker, which is a better colour picker
         than anything worth building here. */
      { id: 'custom',   label: 'Your own',   custom: true }
    ];

    /* The two colours that MEAN something on the glass: a marker with something
       outstanding on it, and one that is settled. They are a preference because
       amber on amber is a real prototype, a warning banner, a hazard stripe, a
       brand that got there first, and a marker that disappears into the thing
       it is marking is not a marker. */
    var MARKER_SWATCHES = ['#E9A13B', '#F2653B', '#E8476F', '#B667F0', '#4C8DF6',
                           '#16B8A6', '#57B33B', '#8C93A0'];
    var DONE_SWATCHES   = ['#0E8A47', '#177F6E', '#2E6FD8', '#6E7B8A', '#8A5CD8'];

    var db = { v: 1, visible: true, me: '', notes: [], deleted: {}, prefs: null };

    /* Who this browser is, beyond a typed name. Two random strings: `id` goes
       on every note and sign-off this browser makes, so "news about my notes"
       can find them without trusting a first name two people might share. `key`
       never goes on a note; it is what proves to the store that a sign-up for
       email came from the browser that owns the id, so an id copied off a note
       gets nobody anything.

       Kept under its own storage key rather than in `db`, because Export JSON
       writes `db` whole and a key in a file somebody mails around is not a key. */
    /* One per board, unless the host keeps one for a whole project, which is
       what lets a guest's notes on every page of a site be theirs at once. */
    var WHO_KEY = opts.reviewerKey || (NOTES_KEY + '.reviewer');
    var WHO = null;
    try { WHO = JSON.parse(localStorage.getItem(WHO_KEY) || 'null'); } catch (e) { WHO = null; }
    if (!WHO || !goodId(WHO.id) || !goodId(WHO.key)) {
      WHO = { id: randomId(), key: randomId(), email: '' };
      saveWho();
    }
    function goodId(v) { return typeof v === 'string' && /^[A-Za-z0-9_-]{16,64}$/.test(v); }
    function randomId() {
      var abc = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_';
      var out = '', bytes = null;
      try { bytes = crypto.getRandomValues(new Uint8Array(24)); } catch (e) { bytes = null; }
      /* This one is not an id, it is the key that proves a guest's notes are
         theirs to edit and delete. It used to fall back to Math.random(), which
         is seeded, predictable, and never intended for this -- 144 bits quietly
         becoming a number somebody else can work out. Every browser that can run
         this layer has getRandomValues (it predates everything else here uses),
         so the fallback was dead code carrying a real risk. Failing out loud is
         the honest version: the layer still runs, notes still get written, and
         nothing pretends to a security property it does not have. */
      if (!bytes) throw new Error('Notefix: this browser has no crypto.getRandomValues, ' +
                                  'so a reviewer key cannot be made safely.');
      for (var i = 0; i < 24; i++) {
        out += abc[bytes[i] & 63];
      }
      return out;
    }
    function saveWho() {
      try { localStorage.setItem(WHO_KEY, JSON.stringify(WHO)); } catch (e) { /* this session only */ }
    }

    /* A picture on a note is shown as `<img src>` on everybody else's screen,
       and a note can be written by anyone who can open the page. Nothing checked
       what was in there, so `shots: ["https://somewhere/px.gif"]` was a request
       that every teammate's browser would make: their address, and a Referer
       naming the customer's internal staging page, delivered to whoever asked
       for it. No script runs, which is why it is quiet rather than loud.

       The layer only ever WRITES data: URIs (canvas.toDataURL), so requiring one
       costs nothing real and there is no honest reading of an http:// one here.
       Checked on the way in rather than at each of the three places that render
       one, because a check you have to remember at every call site is a check
       that will be missing at the fourth. The server enforces the same rule; this
       is the half that protects a browser holding a note it has not sent yet.

       Defined here, above everything that uses it, because the first use is the
       migration a few lines down and `var` would still be undefined there. */
    var SHOT_OK = /^data:image\/(?:png|jpeg|webp|gif);base64,[A-Za-z0-9+/=]+$/;

    function safeShots(n) {
      if (!n || !n.shots) return n;
      if (!Array.isArray(n.shots)) { n.shots = []; return n; }
      n.shots = n.shots.filter(function (u) { return typeof u === 'string' && SHOT_OK.test(u); });
      return n;
    }

    try {
      var rawDb = localStorage.getItem(NOTES_KEY);
      if (rawDb) {
        var parsed = JSON.parse(rawDb);
        if (parsed && parsed.notes) db = parsed;
      }
    } catch (e) { /* first run, or storage refused, the defaults stand */ }

    // A pin is written the moment it is dropped, so that a crash mid-sentence
    // still leaves the spot. Notes written before drawings, decisions, labels,
    // names and the adapter context existed are still perfectly good notes;
    // fill in what they are missing rather than dropping them. Whatever this
    // changes is written straight back, so storage does not sit in the old
    // shape until some later edit happens to flush it.
    var migrated = false;
    db.notes.forEach(function (n) {
      if (!n) return;
      if (!n.kind)    { n.kind = 'note'; migrated = true; }
      if (!n.strokes) { n.strokes = [];  migrated = true; }
      if (!n.agreed)  { n.agreed = [];   migrated = true; }
      // Pictures are checked on the way in now (safeShots), but this browser may
      // be holding notes that arrived before that was true. A migration is the
      // one moment they are all in hand, so they are cleaned once and written
      // back rather than being re-checked on every render for ever.
      if (n.shots && (!Array.isArray(n.shots) || n.shots.some(function (u) {
        return typeof u !== 'string' || !SHOT_OK.test(u);
      }))) { safeShots(n); migrated = true; }
      // The old "should read" field was too narrow a thing to give a whole
      // field to. Anything already typed into one is folded into the note
      // itself so it is not lost, and the field goes.
      if ('fix' in n) {
        if (n.fix) n.text = (n.text ? n.text + '\n\n' : '') + 'Should read: ' + n.fix;
        delete n.fix;
        migrated = true;
      }
      // Per-app extras used to sit on the note itself, back when there was only
      // ever one app. They belong to the adapter now.
      if (!n.ctx) {
        var c = null;
        if ('tab' in n || 'jobId' in n) {
          c = {};
          if (n.tab != null)   c.tab = n.tab;
          if (n.jobId != null) c.jobId = n.jobId;
        }
        n.ctx = c;
        delete n.tab; delete n.jobId;
        migrated = true;
      }
      // Notes written before variants existed belong to no particular dataset,
      // which is exactly what the empty string means. They keep showing.
      if (typeof n.variant !== 'string') { n.variant = ''; migrated = true; }
      if (typeof n.tag !== 'string') { n.tag = ''; migrated = true; }
      if (typeof n.by  !== 'string') { n.by  = ''; migrated = true; }
    });
    if (typeof db.me !== 'string') { db.me = ''; migrated = true; }
    if (signedIn() && signedIn().name) db.me = String(signedIn().name).slice(0, 24);
    if (!db.deleted || typeof db.deleted !== 'object') { db.deleted = {}; migrated = true; }

    // A pin with neither words nor marks is an accident. One that carries a
    // drawing is not, even with nothing typed yet.
    /* Defaults for anything this browser has never set, including every
       preference added after it last wrote the record. */
    db.prefs = db.prefs || {};
    Object.keys(DEFAULT_PREFS).forEach(function (k) {
      if (db.prefs[k] === undefined) db.prefs[k] = DEFAULT_PREFS[k];
    });
    if (!Array.isArray(db.prefs.tools) || !db.prefs.tools.length) {
      db.prefs.tools = DEFAULT_TOOLS.slice();
    }
    /* Two tools were removed and one added after this browser last wrote its
       preferences. Dropping the dead ones is housekeeping; ADDING the new one
       is not, and it is done on purpose: `issue` is the point of the product,
       and a reviewer who set their tools last week should not have to go
       looking for it. */
    db.prefs.tools = db.prefs.tools.filter(function (id) {
      return id !== 'goto' && id !== 'swap';
    });
    if (db.prefs.tools.indexOf('issue') < 0) {
      db.prefs.tools.splice(Math.min(3, db.prefs.tools.length), 0, 'issue');
    }

    /* Whether this is a phone right now, and whether the mount has finished.
       Both are read by applyPrefs() below and written by standDown() at the
       foot of this file, where the media query is. */
    var PHONE_ON = false;
    var started  = false;

    /* Four words on <html>, and the two stylesheets do the rest: this file
       positions the panel and paints the glass, the harness positions its rail
       and paints the page. Neither has to call the other, and a host that wants
       a fifth backdrop adds a CSS rule and nothing else. */
    function applyPrefs() {
      var de = document.documentElement;
      /* On a phone both of them are the bottom, whatever this reviewer chose.
         Every other edge is a thumb's width from where the thumb is not, and
         a 380px panel coming in from the side of a 390px screen is a panel
         with a 10px strip of the page beside it.

         The CHOICE is not overwritten, only overruled: `db.prefs` still holds
         the left-hand rail they set up at their desk, and they get it back the
         moment they are at it. */
      de.dataset.snRail  = PHONE_ON ? 'bottom' : db.prefs.rail;
      de.dataset.snPanel = PHONE_ON ? 'bottom' : db.prefs.panel;
      de.dataset.snTheme = db.prefs.theme;
      de.dataset.snBg    = db.prefs.bg;
      de.style.setProperty('--sn-bg-own', db.prefs.bgOwn || '#2B3A55');

      /* The meaning colours, if this reviewer has chosen their own. Set on the
         root rather than swapped in the stylesheet, because every rule in this
         file is already written against the tokens, the pins, the ink, the
         card borders, the leader lines and the badge all follow from these two
         without knowing anybody changed anything.

         `--rv-note-ink` is what gets WRITTEN on the marker, and it has to be
         computed rather than picked: a numbered pin in white on a yellow dot is
         not a numbered pin. */
      if (db.prefs.note) {
        de.style.setProperty('--rv-note', db.prefs.note);
        de.style.setProperty('--rv-note-ink', readableOn(db.prefs.note));
      } else {
        de.style.removeProperty('--rv-note');
        de.style.removeProperty('--rv-note-ink');
      }
      if (db.prefs.done) de.style.setProperty('--rv-done', db.prefs.done);
      else de.style.removeProperty('--rv-done');

      onLayout();
      position();
    }

    /* Black or white, whichever can be read on that colour. The weights are the
       sRGB luminance ones, which is why a mid yellow counts as light and a mid
       blue does not. */
    function readableOn(hex) {
      var h = String(hex).replace('#', '');
      if (h.length === 3) h = h[0] + h[0] + h[1] + h[1] + h[2] + h[2];
      var r = parseInt(h.slice(0, 2), 16) / 255,
          g = parseInt(h.slice(2, 4), 16) / 255,
          b = parseInt(h.slice(4, 6), 16) / 255;
      var lin = function (c) { return c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4); };
      var L = 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
      return L > 0.45 ? '#2A1B06' : '#FFFFFF';
    }

    var kept = db.notes.filter(function (n) {
      return n && (((n.text || '').trim()) || (n.strokes && n.strokes.length));
    });
    if (kept.length !== db.notes.length) { db.notes = kept; migrated = true; }
    if (migrated) setTimeout(function () { save(); }, 0);

    /* Two things happen when a note changes: it is written to this browser,
       and it is queued for the server. They are separate functions because
       absorbing what the server just sent us must do the first without the
       second, or the two ends bounce the same notes back and forth forever. */
    function save() {
      writeLocal();
      pushSoon();
    }

    function writeLocal() {
      try {
        // One generation of history, so a bad import or a mis-click is never
        // the end of the notes.
        var prev = localStorage.getItem(NOTES_KEY);
        if (prev) localStorage.setItem(NOTES_BAK, prev);
        localStorage.setItem(NOTES_KEY, JSON.stringify(db));
      } catch (e) {
        // Full or blocked. The notes are still live in memory for this session
        // and Export is the way out, so say so once rather than silently losing.
        if (!save.warned) {
          save.warned = true;
          // Deferred: this can fire while the layer is still being built, and
          // the dialog it wants does not exist yet.
          setTimeout(function () {
            ask({ title: 'These notes are not being kept in this browser',
                  body: 'Storage is full or blocked. They are still here for this ' +
                        'session, and still going to the server if it is reachable. ' +
                        'Use Export in All notes if you want a copy that outlives the tab.',
                  cancel: false, yes: 'Understood' });
          }, 0);
        }
      }
    }

    /* Typing is mirrored into the note on every keystroke; this puts it in
       storage shortly after, so a closed tab costs at most the last moment of a
       sentence rather than the whole note. */
    var saveTimer = null;
    function saveSoon() {
      clearTimeout(saveTimer);
      saveTimer = setTimeout(save, 600);
    }

    /* Deleting is not splicing. The tombstone is the whole point: it is what
       one browser sends to tell another that a note is gone on purpose rather
       than merely absent. Six months later the server prunes it, by which time
       no copy of the note is still out there to come back. */
    function forget(ids) {
      var now = Date.now();
      var gone = {};
      (ids || []).forEach(function (id) { gone[id] = 1; db.deleted[id] = now; });
      db.notes = db.notes.filter(function (n) { return !gone[n.id]; });
    }

    /* The number on a pin is WHERE THE NOTE SITS IN THE NOTEBOOK, worked out
       from the notes that exist right now. It is not stored on the note and it
       is not a counter.
    
       It used to be `n: ++db.seq`, a tally that only ever went up. Delete
       fifteen notes and the one left over was still note 16, on a board whose
       badge said 1. Nothing ever looked a note up by that number - it is read
       out in four places and written in none - so there was no reason for it to
       be a stored fact rather than a derived one.
    
       Deriving it also removes a sync problem before it exists: renumbering a
       stored field would mean every delete rewriting every note and pushing the
       lot, and two browsers mid-sync disagreeing about the answer. Order by
       when each note was written and both ends reach the same numbering on
       their own, with nothing to send. */
    var numbers = {};

    function renumber() {
      numbers = {};
      db.notes.slice().sort(function (a, b) {
        // created, then id, so the order is total and identical everywhere.
        return (a.created || 0) - (b.created || 0) ||
               (a.id < b.id ? -1 : a.id > b.id ? 1 : 0);
      }).forEach(function (x, i) { numbers[x.id] = i + 1; });
    }

    function numberOf(x) {
      if (!x) return 0;
      if (!(x.id in numbers)) renumber();      // asked outside a render pass
      return numbers[x.id] || 0;
    }

    function byId(id) {
      for (var i = 0; i < db.notes.length; i++) if (db.notes[i].id === id) return db.notes[i];
      return null;
    }

    /* ---- The layer's own DOM --------------------------------------------- */
    /*
       Built here rather than asked for in the host's markup. The host supplies
       four hooks and nothing else, which is the difference between "copy this
       folder" and "copy this folder and also these sixty lines of drawer".
    */

    /* THE TOOLBAR IS ICONS.

       It was words: "Add note", "Notes", "All notes", a tool strip and the
       reviewer's name, in a 212px column down the side of the screen, the
       second largest thing on the page after the prototype it was there to
       annotate, and every one of those words was read once and thereafter
       recognised by its shape. So each button is a 40px square with a tooltip,
       and the toolbar is 56px wide.

       The one label that genuinely changes as you work, what the NEXT CLICK is
       going to do, is not in here at all. It moved onto the glass, where the
       click is going to happen. See the arming bar below. */

    /* `data-tip`, not `title`. A native tooltip belongs to the browser rather
       than to this thing: it arrives a beat late, in the OS's font, at the
       pointer instead of beside the button, and there is no styling it. */
    function tipFor(b, tip) {
      b.dataset.tip = tip;
      b.setAttribute('aria-label', tip.replace(/\s*·\s*\S+$/, ''));
    }

    /* ---- Where tooltips are drawn -------------------------------------------
       ONE FLOATING ELEMENT, NOT A PSEUDO-ELEMENT PER BUTTON.

       `::after` was simpler and it was wrong, for a reason that only shows up
       once the panels grew furniture of their own: a pseudo-element is painted
       INSIDE its element's box, so anything that clips or scrolls clips the
       tooltip with it. All notes is `overflow: clip` (a panel that can be
       shoved sideways is a panel that looks broken), the settings sheet
       scrolls, and a card is 268px wide. Every tooltip in any of them was cut
       off at the nearest edge.

       So the tip lives on <body>, above everything, and is placed against the
       thing it names: beside it when that thing is against an edge of the
       window (a rail button, anything in a docked panel), above it otherwise,
       flipping and clamping so it is always wholly on screen. */
    var tipEl = el('div', 'rv-tip');
    tipEl.setAttribute('role', 'tooltip');
    document.body.appendChild(tipEl);
    var tipTimer = null, tipOn = null;

    function placeTip(target) {
      var r = target.getBoundingClientRect();
      var t = tipEl.getBoundingClientRect();
      var gap = 10, vw = window.innerWidth, vh = window.innerHeight;
      var x, y;
      if (vw - r.right < 130) {            // against the right edge: point left
        x = r.left - t.width - gap;
        y = r.top + r.height / 2 - t.height / 2;
      } else if (r.left < 130) {           // against the left edge: point right
        x = r.right + gap;
        y = r.top + r.height / 2 - t.height / 2;
      } else if (r.top > t.height + gap + 8) {
        x = r.left + r.width / 2 - t.width / 2;
        y = r.top - t.height - gap;
      } else {
        x = r.left + r.width / 2 - t.width / 2;
        y = r.bottom + gap;
      }
      tipEl.style.left = Math.max(8, Math.min(x, vw - t.width - 8)) + 'px';
      tipEl.style.top  = Math.max(8, Math.min(y, vh - t.height - 8)) + 'px';
    }

    function showTip(target) {
      tipOn = target;
      tipEl.textContent = target.dataset.tip;
      tipEl.style.left = '-9999px';
      tipEl.style.top = '0';
      tipEl.classList.add('on');           // measured with its real text in it
      placeTip(target);
    }

    function hideTip() {
      clearTimeout(tipTimer);
      tipOn = null;
      tipEl.classList.remove('on');
    }

    /* Delegated, because the things that want one are rebuilt constantly. A
       quarter-second of intent first, or a pointer crossing the rail on its way
       somewhere else sets off five of them in a row. */
    on(document, 'pointerover', function (e) {
      var t = e.target && e.target.closest && e.target.closest('[data-tip]');
      if (!t || t === tipOn) return;
      clearTimeout(tipTimer);
      tipTimer = setTimeout(function () { if (t.isConnected) showTip(t); }, 260);
    });
    on(document, 'pointerout', function (e) {
      var t = e.target && e.target.closest && e.target.closest('[data-tip]');
      if (t && t === tipOn && e.relatedTarget && t.contains(e.relatedTarget)) return;
      if (t) hideTip();
    });
    on(document, 'focusin', function (e) {
      var t = e.target && e.target.closest && e.target.closest('[data-tip]');
      if (t) showTip(t); else hideTip();
    });
    on(document, 'focusout', hideTip);
    // A tooltip is about where something IS. Anything that moves it takes the
    // tooltip away rather than dragging it along.
    on(document, 'pointerdown', hideTip);
    on(window, 'scroll', hideTip, true);
    on(window, 'resize', hideTip);

    function railBtn(icon, tip) {
      var b = el('button', 'rv-btn' + BTN_CLASS);
      b.type = 'button';
      b.innerHTML = svg(icon);
      tipFor(b, tip);
      return b;
    }

    var btnAdd  = railBtn('pin', 'Add note · N');
    var btnDraw = railBtn('pencil', 'Draw on it · 2');
    var btnShow = railBtn('eye', 'Hide markup · H');
    var btnList = railBtn('list', 'All notes · A');
    var countEl = el('span', 'rv-count', '0');
    btnList.appendChild(countEl);

    /* The arming bar, the tools, and what the next click will do, on the stage
       rather than in the rail.

       They used to live in the toolbar, which cannot work: the toolbar takes
       ITSELF away the moment you arm, because a click aimed at the prototype
       must not be caught by a rail still sliding out. The tool strip was
       therefore inside something nobody could reach for exactly as long as it
       was the thing being used. Here it is in front of the reviewer, beside the
       screen they are about to mark, and it goes when they are done. */
    var armBar  = el('div', 'rv-armbar');
    var toolBar = el('div', 'rv-toolset');
    [['pin', 'Pin a note · 1'], ['pen', 'Draw freehand · 2'],
     ['arrow', 'Point at something · 3'], ['circle', 'Circle something · 4']]
      .forEach(function (t) {
        var b = el('button', 'rv-tool' + (t[0] === 'pin' ? ' on' : ''));
        b.type = 'button';
        b.dataset.tool = t[0];
        tipFor(b, t[1]);
        b.innerHTML = svg(t[0]);
        toolBar.appendChild(b);
      });
    var armHint = el('span', 'rv-arm-hint', '');
    /* Only on a phone, and only once something has been drawn. See heldStrokes
       below: a drawing there is as many strokes as it takes, and this is how
       the reviewer says which one was the last. */
    var armDone = el('button', 'rv-arm-done', 'Done');
    armDone.type = 'button';
    armDone.hidden = true;
    var armStop = el('button', 'rv-arm-stop', 'Cancel');
    armStop.type = 'button';
    tipFor(armStop, 'Stop marking up · Esc');
    armBar.appendChild(toolBar);
    armBar.appendChild(armHint);
    armBar.appendChild(armDone);
    armBar.appendChild(armStop);

    /* Where the notes are being kept, said out loud. This is not decoration:
       the entire reason for syncing is that somebody needs to trust the notes
       are not trapped in one browser, and an indicator they can point at is
       the difference between believing that and hoping it. */
    var syncEl = null;
    if (SYNC_URL) {
      syncEl = el('div', 'rv-sync');
      syncEl.innerHTML = '<i></i>';
    }

    /* NO NAME FIELD IN THE RAIL.
       It used to live here as well as in the drawer, on the argument that the
       name goes on every note and should be visible. In a 212px column that is
       a label and a box taking two rows of the toolbar to say something the
       reviewer types once and never looks at again, and every remount left
       another copy behind, which is how the rail came to read "You are" four
       times over. It is asked for in the note itself the first time (see
       editor()) and lives in the drawer's foot after that, which are the two
       moments it is actually wanted. */

    var mine = [btnAdd, btnDraw, el('div', 'rv-sep'), btnShow, btnList];
    if (syncEl) mine.push(syncEl);
    mine.forEach(function (n) { toolbar.appendChild(n); });
    mine.push(armBar);

    // Drawings, in the app's own coordinates so they scale with the device and
    // travel with the content.
    var ink = document.createElementNS(SVGNS, 'svg');
    ink.setAttribute('class', 'rv-ink');
    ink.setAttribute('viewBox', '0 0 ' + APP_W + ' ' + APP_H);
    ink.setAttribute('preserveAspectRatio', 'none');
    ink.setAttribute('aria-hidden', 'true');

    // Pins are clipped by the screen's radius because they live inside it, and
    // they scale with the device because they are inside the transform. The
    // layer is click-through unless a mark is being placed.
    var layer = el('div', 'rv-pin-layer');
    var edgeUp = el('button', 'rv-edge up');
    edgeUp.type = 'button';
    edgeUp.title = 'Notes further up this screen. Click to scroll to them.';
    edgeUp.innerHTML = '▲<span>0</span>';
    var edgeDown = el('button', 'rv-edge down');
    edgeDown.type = 'button';
    edgeDown.title = 'Notes further down this screen. Click to scroll to them.';
    edgeDown.innerHTML = '▼<span>0</span>';
    layer.appendChild(edgeUp);
    layer.appendChild(edgeDown);

    viewport.appendChild(ink);
    viewport.appendChild(layer);

    var leaders = document.createElementNS(SVGNS, 'svg');
    leaders.setAttribute('class', 'rv-leaders');
    leaders.setAttribute('aria-hidden', 'true');
    var cardsEl = el('div', 'rv-cards');
    stage.insertBefore(cardsEl, stage.firstChild);
    stage.insertBefore(leaders, stage.firstChild);
    stage.appendChild(armBar);

    /* NO SCRIM.
       All notes used to darken the page behind it and swallow every pointer
       event that was not aimed at the drawer, which made the prototype
       unreachable for exactly as long as the list of notes about it was open,
       you could not scroll to the thing a note was describing without closing
       the note. It is a side panel, not a modal: the app keeps working beside
       it, and the panel closes when it is asked to (the toolbar button, the X,
       or Escape). */

    var drawer = el('aside', 'rv-drawer');
    drawer.setAttribute('aria-label', 'All review notes');
    /* THE FOOT OF THE PANEL IS NOT A HOME FOR EVERYTHING ELSE.

       It had grown into one: the reviewer's name, four buttons and a paragraph
       explaining what the row icons did, a hundred and twenty words under a
       list you are trying to read, every time you open it, forever. None of it
       is the list. The icons say what they do in their own tooltips now, and
       the rest has moved behind the gear in the head: things you set once and
       things you do to the notebook rather than to a note. */
    drawer.innerHTML =
      '<div class="rv-drawer-head">' +
        '<h2>All notes</h2>' +
        '<button class="rv-icon" type="button" data-rv="settings" data-tip="Settings" aria-label="Settings">' +
          svg('gear') +
        '</button>' +
        '<button class="rv-icon" type="button" data-rv="close" data-tip="Close · Esc" aria-label="Close">' +
          svg('close') +
        '</button>' +
      '</div>' +
      '<button class="rv-conn-notice" type="button" hidden></button>' +
      '<div class="rv-filters">' +
        '<button class="rv-chip on" data-f="open" type="button">Open</button>' +
        '<button class="rv-chip" data-f="done" type="button">Done</button>' +
        '<button class="rv-chip" data-f="archived" type="button">Archived</button>' +
        '<button class="rv-chip" data-f="decision" type="button">Decisions</button>' +
        '<button class="rv-chip" data-f="all" type="button">All</button>' +
      '</div>' +
      '<div class="rv-search">' +
        svg('search') +
        '<input type="text" placeholder="Search these notes" aria-label="Search notes">' +
        '<button class="rv-icon" type="button" data-rv="unsearch" aria-label="Clear the search">' +
          svg('close') +
        '</button>' +
      '</div>' +
      '<div class="rv-filters-tags"></div>' +
      '<div class="rv-drawer-body"></div>' +
      '<div class="rv-sheet" aria-hidden="true">' +
        '<div class="rv-drawer-head">' +
          '<button class="rv-icon" type="button" data-rv="sheet-back" data-tip="Back to the notes" aria-label="Back to the notes">' +
            svg('back') +
          '</button>' +
          '<h2>Settings</h2>' +
          /* Back goes to the list; this closes the lot. Both, because "I am
             done with settings" and "I am done with this panel" are different
             sentences and the second one was only sayable by going back first. */
          '<button class="rv-icon" type="button" data-rv="sheet-close" data-tip="Close · Esc" aria-label="Close">' +
            svg('close') +
          '</button>' +
        '</div>' +
        '<div class="rv-sheet-body">' +
          /* The name is the one control that has to exist before the sheet is
             ever opened: nagForName() reaches for it the first time somebody
             writes a note. Everything else is built by buildSettings(). */
          '<div class="rv-name-row">' +
            '<label>You are</label>' +
            '<input type="text" placeholder="First name, goes on your notes" maxlength="24" autocomplete="off">' +
          '</div>' +
          '<p class="rv-hint" data-rv="me-hint">Every note you write is signed with this.</p>' +
          '<div class="rv-account" hidden></div>' +
          '<input type="file" data-rv="file" accept="application/json.json" hidden>' +
          '<div class="rv-settings"></div>' +
        '</div>' +
      '</div>';

    document.body.appendChild(drawer);

    /* ---- Asking, and saying ------------------------------------------------
       `confirm()` and `alert()` are the BROWSER's, not this thing's: a grey OS
       slab pinned to the top of the window, in a typeface from somewhere else,
       that freezes the whole page, this layer's sync timer included, until it
       is dismissed. Deleting a note for everyone deserves a better sentence
       than that, and the sentence deserves to be in the same room as the note.

       This one is deliberately modal, unlike All notes: it is a question, and
       there is nothing else to do until it is answered. */
    var modal = el('div', 'rv-modal');
    var dialog = el('div', 'rv-dialog');
    dialog.setAttribute('role', 'dialog');
    dialog.setAttribute('aria-modal', 'true');
    modal.appendChild(dialog);
    document.body.appendChild(modal);

    var askYes = null;

    function ask(o) {
      dialog.innerHTML = '';
      dialog.classList.remove('rv-lightbox');
      var h = el('h3', null, o.title);
      h.id = NOTES_KEY + '-ask';
      dialog.setAttribute('aria-labelledby', h.id);
      dialog.appendChild(h);
      /* A picture of the thing, above the words about it. Some questions are
         better shown than described -- three trackers is a row of three, not a
         sentence listing them -- and the caller builds the node because only the
         caller knows what the picture is of. */
      if (o.art) dialog.appendChild(o.art);
      if (o.body) dialog.appendChild(el('p', null, o.body));
      if (o.rows) {
        var tbl = el('div', 'rv-keys');
        o.rows.forEach(function (r) {
          tbl.appendChild(el('kbd', null, r[0]));
          tbl.appendChild(el('span', null, r[1]));
        });
        dialog.appendChild(tbl);
      }
      var row = el('div', 'rv-dialog-actions');
      if (o.choices) {
        /* One button per answer, for a question that is not yes or no. Enter
           takes the first, the way it takes yes. */
        if (o.cancel !== false) {
          var skip = el('button', 'rv-mini', o.cancel || 'Cancel');
          skip.type = 'button';
          skip.addEventListener('click', function () { closeAsk(false); });
          row.appendChild(skip);
        }
        var first = null;
        o.choices.forEach(function (c, i) {
          var b = el('button', 'rv-mini' + (i === 0 ? ' primary' : ''), c.label);
          b.type = 'button';
          b.addEventListener('click', function () { askYes = c.onPick; closeAsk(true); });
          row.appendChild(b);
          if (!first) first = b;
        });
        dialog.appendChild(row);
        askYes = o.choices[0].onPick;
        modal.classList.add('open');
        setTimeout(function () { first.focus(); }, 60);
        return;
      }
      if (o.cancel !== false) {
        var no = el('button', 'rv-mini', o.cancel || 'Cancel');
        no.type = 'button';
        no.addEventListener('click', function () { closeAsk(false); });
        row.appendChild(no);
      }
      var yes = el('button', 'rv-mini ' + (o.danger ? 'solid-danger' : 'primary'), o.yes || 'OK');
      yes.type = 'button';
      yes.addEventListener('click', function () { closeAsk(true); });
      row.appendChild(yes);
      dialog.appendChild(row);
      askYes = o.onYes || null;
      modal.classList.add('open');
      // After the frame that adds the class, or the focus ring paints before
      // the dialog it belongs to has arrived.
      setTimeout(function () { yes.focus(); }, 60);
    }

    function asking() { return modal.classList.contains('open'); }

    function closeAsk(yes) {
      var fn = askYes;
      askYes = null;
      modal.classList.remove('open');
      if (yes && fn) fn();
    }

    modal.addEventListener('click', function (e) { if (e.target === modal) closeAsk(false); });
    modal.addEventListener('keydown', function (e) {
      if (e.key === 'Escape') { e.stopPropagation(); closeAsk(false); }
      if (e.key === 'Enter') { e.preventDefault(); closeAsk(true); }
    });

    /* One line at the foot of the screen: what just happened, and, where there
       is one, the way to take it back. It is how a thing that removes itself
       from view (a note marked done leaving an Open list) can still be seen to
       have happened. */
    var toastEl = el('div', 'rv-toast');
    document.body.appendChild(toastEl);
    var toastTimer = null;

    function toast(text, action) {
      clearTimeout(toastTimer);
      toastEl.innerHTML = '';
      toastEl.appendChild(el('span', 'rv-toast-text', text));
      if (action) {
        var b = el('button', 'rv-toast-do', action.label);
        b.type = 'button';
        b.addEventListener('click', function () { hideToast(); action.fn(); });
        toastEl.appendChild(b);
      }
      toastEl.classList.add('open');
      // An undo is only an offer if it is still there when you reach for it.
      toastTimer = setTimeout(hideToast, action ? 6500 : 3400);
    }

    function hideToast() {
      clearTimeout(toastTimer);
      toastEl.classList.remove('open');
    }

    function pick(sel) { return drawer.querySelector(sel); }
    var drawerBody = pick('.rv-drawer-body');
    var tagFilters = pick('.rv-filters-tags');
    var meInput    = pick('.rv-name-row input');
    var fileIn     = pick('[data-rv="file"]');

    var sheet = pick('.rv-sheet');
    var searchBox = pick('.rv-search');
    var searchIn = searchBox.querySelector('input');
    var nameLabel = pick('.rv-name-row label');
    /* Built once and moved into the Notifications section each time Settings
       is rebuilt, so what is being typed in it survives a rebuild. */
    var mailEl = el('div', 'rv-mail');
    meInput.id = NOTES_KEY + '-me';           // unique per mount, so the label binds
    nameLabel.setAttribute('for', meInput.id);

    /* ---- Session state --------------------------------------------------- */

    var arming  = false;   // next click on the glass drops a mark
    var tool    = 'pin';   // pin | pen | arrow | circle
    var drawing = null;    // the stroke being drawn right now
    var inkEls  = {};      // note id -> <g> holding that note's marks
    var editing = null;    // id of the note whose card is a textarea
    var openId  = null;    // id of the note whose card is SHOWING. One at a time.
    var active  = null;    // id of the note being hovered or focused
    var filter  = 'open';
    var query   = '';      // what the search box is narrowing the list to
    var tagPick = {};      // active label ids; empty means every label
    var lastSig = '';
    var screenNow = '';
    var variantNow = '';
    var pinEls = {}, cardEls = {};
    var offAbove = [], offBelow = [];
    var draftG = null;
    /* Strokes drawn and kept on the glass, not yet a note. See endDraw. */
    var heldStrokes = [];

    function shown() { return db.visible !== false; }
    function cardsMode() {
      return shown() && window.innerWidth >= CARDS_MIN_W && !window.matchMedia(MOBILE_Q).matches;
    }
    /* What the host should subtract from the width available to the phone. */
    function railWidth() { return cardsMode() ? 2 * (CARD_W + RAIL_GAP) : 0; }

    /* ---- Reading the app -------------------------------------------------- */

    var scrollEl = null;

    function scroller() {
      if (scrollEl && scrollEl.isConnected && scrollEl.clientHeight > 240 &&
          scrollEl.scrollHeight - scrollEl.clientHeight > 4) return scrollEl;
      scrollEl = (adapter.scroller || biggestScroller)(frame) || null;
      return scrollEl;
    }

    function scrollTopNow() { var s = scroller(); return s ? s.scrollTop : 0; }

    /* A note's y in the app's own coordinate space, right now. Notes dropped on
       a header or a tab bar are `fixed` and do not move with the content. */
    function projectY(note, top) {
      if (PAGE && note.page) return pinView(note).y;
      return note.y * APP_H + (note.fixed ? 0 : (note.sy - top));
    }

    /* ---- Creating --------------------------------------------------------- */

    var TOOL_HINT = { pin: 'Click the screen to pin a note',
                      pen: 'Draw on the screen',
                      arrow: 'Drag an arrow at something',
                      circle: 'Drag a circle round something' };
    /* Nobody clicks anything on a phone. One word, and it is the word for the
       action the line is asking for. */
    var TOOL_HINT_TOUCH = { pin: 'Tap the screen to pin a note' };

    /* Which drawing tool to come back to. The pin and the pencil are two
       separate buttons in the rail now, and a reviewer who picked the arrow
       once means the arrow the next time they press Draw. */
    var lastDraw = 'pen';

    function arm(on) {
      arming = on;
      if (on && !shown()) { db.visible = true; save(); syncShowBtn(); onLayout(); }
      /* Disarmed with strokes in hand: they were never a note, so they go with
         the arming, the same as a half-drawn one always has. Cancel means
         cancel. */
      if (!on && heldStrokes.length) {
        heldStrokes = [];
        if (draftG) { draftG.remove(); draftG = null; }
      }
      /* On a phone, All notes is most of the screen, and what you are about to
         point at is behind it. On a desk it is a panel down one side and the
         page is still there, which is why this is not simply how arming works.
         It comes back by itself: placing a mark with no gutters to put a card
         in opens the sheet again on the new note. */
      if (on && PHONE_ON) closeDrawer();
      layer.classList.toggle('arming', arming);
      armBar.classList.toggle('on', arming);
      paintArmed();
      render();
    }

    function paintArmed() {
      btnAdd.classList.toggle('rv-armed', arming && tool === 'pin');
      btnDraw.classList.toggle('rv-armed', arming && tool !== 'pin');
      /* Which the glass needs to know, because a stroke is the one gesture a
         touch browser must not read as a scroll. See notefix.css. Here rather
         than in arm(), because the tool can change while armed. */
      layer.classList.toggle('drawing', arming && tool !== 'pin');
      var held = PHONE_ON && heldStrokes.length;
      armDone.hidden = !held;
      armHint.textContent = held
        ? (heldStrokes.length === 1 ? 'One mark. Keep drawing, or press Done'
                                    : heldStrokes.length + ' marks. Keep drawing, or press Done')
        : ((PHONE_ON && TOOL_HINT_TOUCH[tool]) || TOOL_HINT[tool]);
      syncTools();
    }

    function syncTools() {
      Array.prototype.forEach.call(toolBar.querySelectorAll('.rv-tool'), function (b) {
        b.classList.toggle('on', b.dataset.tool === tool);
      });
    }

    function setTool(t) {
      tool = t;
      if (t !== 'pin') lastDraw = t;
      paintArmed();
    }

    /* Press the button for the tool you are already holding and you put it
       down. Anything else picks that tool up, arming if it was not already. */
    function armWith(t) {
      if (arming && (t === 'pin') === (tool === 'pin')) { arm(false); return; }
      setTool(t);
      arm(true);
    }

    Array.prototype.forEach.call(toolBar.querySelectorAll('.rv-tool'), function (b) {
      b.addEventListener('click', function () { setTool(b.dataset.tool); });
    });
    armStop.addEventListener('click', function () { arm(false); });

    /* Fractions, not pixels: the device is transform-scaled to fit the window,
       and a mark must not care what the scale was when it was made. */
    function ptOf(e) {
      var r = layer.getBoundingClientRect();
      if (!r.width || !r.height) return null;
      return [(e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height];
    }

    /* ---- What the mark is pointing at ---------------------------------------

       `anchorAt` below decides where a mark SITS. This decides what it is ABOUT,
       which is a different question and the more valuable one: the element under
       the pointer is both the thing that has to be found again after a redeploy
       and the thing an agent has to find in the source. One resolution, two
       payoffs, which is why it is worth doing properly rather than storing a
       single brittle selector.

       So: every way of finding it again, best first, because which one still
       resolves next week is not knowable today. */

    var TARGET_HTML_MAX = 700;

    /* SHAPE, NOT CONTENTS.

       `outerHTML` was stored whole, up to 700 characters of it, and that goes
       where the note goes: into the store, into the GitHub or Jira ticket, into
       the Slack message. On a marketing page that is harmless. On the page
       people actually review -- a staging build of an admin screen, signed in,
       with real data in it -- 700 characters of live markup is a customer's
       name and address, an order total, a `data-user-id`, or the hidden input
       holding a CSRF token, pasted into a ticket that a wider group can read
       than could ever open the page it came from.

       Nobody chose that. It came from wanting the element back later, and the
       element can be found again from its shape: what tag it is, which
       attributes it carries, what the tree around it looks like. The VALUES are
       the part that identifies a person, and the part re-anchoring never needs.

       So the values go, except for the handful that are anchors rather than
       data -- the test hooks, which is exactly what a `data-testid` is for --
       and `class`, which is layout. Everything else keeps its name and loses
       its contents: `<input type="hidden" name="csrf_token" value="…">`
       becomes `<input type hidden name value>`, which still says what the thing
       is and no longer says what it holds. */
    var KEEP_VALUE = /^(?:data-testid|data-test|data-test-id|data-qa|data-cy|class|type|role|aria-label)$/i;

    function shapeOf(e, depth) {
        if (!e || e.nodeType !== 1) return '';
        var out = '<' + e.tagName.toLowerCase(), i, a;
        for (i = 0; i < e.attributes.length; i++) {
            a = e.attributes[i];
            /* `id` is kept only when it looks authored, on the same reasoning
               hookSel uses below: a framework-generated one is noise, and a
               hand-written one is occasionally a name rather than a handle. */
            if (KEEP_VALUE.test(a.name) && (a.value || '').length <= 120) {
                out += ' ' + a.name + '="' + String(a.value).replace(/[<>"&]/g, '') + '"';
            } else {
                out += ' ' + a.name;
            }
        }
        out += '>';
        /* One level of children, by shape only, so a row still looks like a row
           with four cells in it. No text nodes: text is what says who. */
        if (depth > 0) {
            for (i = 0; i < e.children.length && i < 8; i++) {
                out += shapeOf(e.children[i], depth - 1);
            }
        }
        return out + '</' + e.tagName.toLowerCase() + '>';
    }

    /* A hook somebody put there on purpose. Survives a redeploy, a rename and a
       reflow, which is why it is asked for first.

       An `id` counts only if it looks authored. A framework-generated one
       (`:r3h:`, `radix-1742`) changes on every render, so anchoring to it is
       worse than useless: it resolves today and silently misses tomorrow. */
    var HOOKS = ['data-testid', 'data-test-id', 'data-test', 'data-qa', 'data-sn-id'];

    function hookSel(e) {
      if (!e || !e.getAttribute) return '';
      for (var i = 0; i < HOOKS.length; i++) {
        var v = e.getAttribute(HOOKS[i]);
        if (v) return '[' + HOOKS[i] + '="' + v + '"]';
      }
      var id = e.id;
      if (id && !/^[0-9]/.test(id) && !/\d{4,}/.test(id) && !/^:.*:$/.test(id)) return '#' + id;
      return '';
    }

    /* tag + nth-of-type up to the nearest hook, or to the body. Deliberately no
       class names: on anything built this decade half of them are content hashes
       that change on the very redeploy this path exists to survive. */
    function pathSel(e, doc) {
      var parts = [], hops = 0;
      for (var n = e; n && n.nodeType === 1 && n !== doc.body && hops < 12;
           n = n.parentElement, hops++) {
        var h = hookSel(n);
        if (h) { parts.unshift(h); return parts.join(' > '); }
        var i = 1, s = n;
        while ((s = s.previousElementSibling)) { if (s.tagName === n.tagName) i++; }
        parts.unshift(n.tagName.toLowerCase() + ':nth-of-type(' + i + ')');
      }
      parts.unshift('body');
      return parts.join(' > ');
    }

    function targetAt(fx, fy) {
      try {
        var doc = frame.contentDocument;
        if (!doc || !doc.body) return null;
        /* elementsFROMPoint, plural, and then walk down out of our own
           furniture.

           Mounted around an iframe the first hit is already the app, because
           this document contains nothing but the app. Mounted ON a page the
           layer's own glass is BETWEEN the pointer and the thing being pointed
           at, so the top hit is always `.rv-pin-layer` and every note would
           record the overlay it was drawn on rather than the element it was
           about. */
        var x = fx * APP_W, y = fy * APP_H;
        var stack = doc.elementsFromPoint ? doc.elementsFromPoint(x, y)
                                          : [doc.elementFromPoint(x, y)];
        var e = null;
        for (var i = 0; i < stack.length; i++) {
          var c = stack[i];
          if (!c || c.nodeType !== 1) continue;
          if (stage.contains(c) || toolbar.contains(c)) continue;
          if (c.closest('.rv-drawer, .rv-modal, .rv-toast, .rv-tip')) continue;
          e = c;
          break;
        }
        if (!e || e === doc.body || e === doc.documentElement) return null;

        var r = e.getBoundingClientRect();
        /* The line this draws is between what the reviewer could SEE and what
           they could not. `text` stays: it is the words they were looking at
           when they pointed at them, it is what makes the ticket legible to
           whoever picks it up, and it is the best fallback for finding the
           element again. Attribute values go: nobody reviewing a page has read
           its hidden inputs, so nothing is lost from the note and a whole class
           of accident is closed. */
        var html = shapeOf(e, 1);
        return {
          hook: hookSel(e),
          path: pathSel(e, doc),
          tag:  e.tagName.toLowerCase(),
          cls:  (typeof e.className === 'string' ? e.className : '').trim().slice(0, 160),
          text: (e.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 120),
          html: html.length > TARGET_HTML_MAX ? html.slice(0, TARGET_HTML_MAX) + '\u2026' : html,
          w: Math.round(r.width), h: Math.round(r.height),
          /* Where in the element, so the pin goes back on the right corner of a
             big box rather than its middle. This is the half of re-anchoring
             that the selector cannot do. */
          ox: r.width  ? +(((fx * APP_W) - r.left) / r.width).toFixed(4)  : 0,
          oy: r.height ? +(((fy * APP_H) - r.top)  / r.height).toFixed(4) : 0
        };
      } catch (err) { return null; }   // cross-origin, or nothing painted there
    }

    /* ---- Page mode -------------------------------------------------------
       On a real site a window is not the same canvas on the next visit: a resize
       remounts the layer with new dimensions, and a fraction of the old window lands
       somewhere else on the new one. So in page mode a mark is kept against the PAGE:
       the element it was dropped on, found again by its path and placed at the same
       offset inside it, or, where there was none, the page's own coordinates. Strokes
       follow the same rule. Framed mode keeps the fractions it always had.           */
    function pageEl(t) {
      if (!t || !t.path) return null;
      try {
        var e = frame.contentDocument.querySelector(t.path);
        if (!e) return null;
        var r = e.getBoundingClientRect();
        return (r.width || r.height) ? r : null;
      } catch (err) { return null; }
    }

    function pinView(n) {
      if (n.target && n.target.ox !== undefined) {
        var r = pageEl(n.target);
        if (r) return { x: r.left + n.target.ox * r.width, y: r.top + n.target.oy * r.height };
      }
      return { x: n.dx - (window.scrollX || 0), y: n.dy - (window.scrollY || 0) };
    }

    /* Where a note's strokes are, in the layer's space right now, as [x, y] pairs. */
    function pointsOf(n, st) {
      if (PAGE && n && n.page && st.dp) {
        var r = (st.ep && n.target) ? pageEl(n.target) : null;
        var sx = window.scrollX || 0, sy = window.scrollY || 0;
        return st.dp.map(function (q, i) {
          if (r && st.ep[i]) return [r.left + st.ep[i][0] * r.width, r.top + st.ep[i][1] * r.height];
          return [q[0] - sx, q[1] - sy];
        });
      }
      return st.pts.map(function (p) { return [p[0] * APP_W, p[1] * APP_H]; });
    }

    /* A note's place in the page's own y, for scrolling a note into view. */
    function noteDocY(n) {
      return (PAGE && n.page) ? n.dy : n.y * APP_H + n.sy;
    }

    /* Stamp a new note with its page coordinates, and its strokes with both forms. */
    function keepOnPage(nn, fx, fy) {
      var sx = window.scrollX || 0, sy = window.scrollY || 0;
      nn.page = true;
      nn.dx = fx * APP_W + sx;
      nn.dy = fy * APP_H + sy;
      var r = nn.target ? pageEl(nn.target) : null;
      nn.strokes.forEach(function (st) {
        st.dp = st.pts.map(function (p) { return [p[0] * APP_W + sx, p[1] * APP_H + sy]; });
        if (r) st.ep = st.pts.map(function (p) {
          return [(p[0] * APP_W - r.left) / r.width, (p[1] * APP_H - r.top) / r.height];
        });
      });
    }

    /* Whether a mark belongs to the content or to the chrome. A note dropped on
       a header or a tab bar is 'fixed' and does not move when the screen
       scrolls; anything inside the scroller records the scrollTop it was made
       at and travels with the content from then on. */
    function anchorAt(fx, fy) {
      if (PAGE) return { sy: window.scrollY || 0, fixed: false };
      var sc = scroller();
      if (!sc) return { sy: 0, fixed: true };
      var b = sc.getBoundingClientRect();        // inside the iframe: unscaled
      var px = fx * APP_W, py = fy * APP_H;
      if (px >= b.left && px <= b.right && py >= b.top && py <= b.bottom) {
        return { sy: sc.scrollTop, fixed: false };
      }
      return { sy: 0, fixed: true };
    }

    function newNote(fx, fy, strokes) {
      var a = anchorAt(fx, fy);
      var nn = {
        id: 'n' + Date.now().toString(36) + Math.random().toString(36).slice(2, 6),
        screen: screenNow,
        variant: variantNow,
        /* The names a person saw, as they were when the note was written, for
           whatever reads the note without this layer's labels: a ticket says
           "Overview" rather than the route id `index`. */
        screenName: (SCREENS && SCREENS[screenNow]) || '',
        variantName: variantNow ? variantLabel(variantNow) : '',
        ctx: contextOf(),
        x: fx, y: fy, sy: a.sy, fixed: a.fixed,
        target: targetAt(fx, fy),
        build: BUILD,
        side: fx < 0.5 ? 'left' : 'right',
        text: '', tag: '',
        kind: 'note', by: db.me || '', byId: WHO.id, agreed: [],
        account: signedIn() ? { id: signedIn().id } : undefined,
        strokes: strokes || [],
        status: 'open',
        created: Date.now(), updated: Date.now()
      };
      if (PAGE) keepOnPage(nn, fx, fy);
      return nn;
    }

    /* The marker dropped a moment ago and not yet written. It is the one note a
       reviewer is likely to want GONE rather than filed: the click landed two
       rows too low, or on the header instead of the card under it. Everything
       else is deleted from its own tools, behind a confirm, because by then it
       is somebody's work, this one is not yet anybody's. */
    var justPlaced = null;

    /* THE SHEET THAT CAME UP TO HOLD A NOTE.

       With no gutters there is nowhere to put a card, so the note is written
       in the panel and the panel has to open for it. On a desk that is a strip
       down one side and nothing is in the way. On a phone it is most of the
       screen, and opening ALL of the notes because somebody wants to write ONE
       is the wrong answer to "where do I type": they pointed at something and
       got a filing cabinet.

       So on a phone it comes up as the note itself, and goes away again when
       the note is sent or taken back. This holds the id of the note it came up
       for; null means the panel is the reviewer's own and nothing here touches
       it. */
    var sheetForNote = null;

    function startEditing(note) {
      db.notes.push(note);
      save();
      // A moment later, so the layer has drawn the new note's pin and marks before the picture is taken.
      // `pictures: false` is the owner's: on a page with people's details nothing is taken by itself.
      if (PAGE && opts.pictures !== false && !(note.shots && note.shots.length)) setTimeout(function () { autoShot(note); }, 400);
      justPlaced = note.id;
      editing = note.id;
      openId  = note.id;          // a note you have just dropped is a note you
      arm(false);                 // are about to write, so its card is open
      if (!cardsMode()) {
        /* Already open means they opened it, and it stays theirs: it was the
           list before this note and it is the list after it. */
        if (PHONE_ON && !drawer.classList.contains('open')) sheetForNote = note.id;
        markSheet();
        openDrawer(true);
        /* After the panel is up and has its height, which is what says how much
           screen is left to keep the new marker in. */
        keepClear(note.id);
      }
      focusEditor();
    }

    /* The note is finished, one way or the other. */
    function sheetDone(id) {
      if (sheetForNote !== id) return;
      sheetForNote = null;
      markSheet();
      closeDrawer();
    }

    /* What the panel is, said on the panel: the note being written, or the
       list. The class hides everything that belongs to the list and the
       heading stops claiming to be all of them. */
    /* Which marker is currently lit for the sheet, so it can be put out again
       when the sheet moves to another note or closes. */
    var litPin = null;

    function markSheet() {
      /* The note can go while its sheet is still up: deleted here, buried empty
         by commit(), cleared in bulk, or deleted in somebody else's browser and
         arrived by sync. A sheet IS its note, so once the note is gone the
         sheet has nothing left to be - it stayed up over the page with an empty
         body and the dead note's name still on the front, and no marker
         anywhere to match it.

         Here rather than at each of the places that can remove a note, because
         this runs at the end of every drawer render and so catches the ones
         nobody thought of, sync above all. Nulling BEFORE closing is what stops
         openDrawer() calling this straight back. */
      if (sheetForNote && !byId(sheetForNote)) {
        sheetForNote = null;
        closeDrawer();
      }
      var one = !!sheetForNote;
      drawer.classList.toggle('rv-one', one);
      var n = one && byId(sheetForNote);
      var h = drawer.querySelector('.rv-drawer-head h2');
      if (h) {
        h.textContent = !one ? 'All notes'
                      : (editing === sheetForNote ? 'Your note'
                                                  : 'Note ' + (n ? numberOf(n) : ''));
      }
      /* Which row the sheet is. The list is still rendered underneath, filters
         and all, because the reviewer is one press of All notes away from
         wanting it; this says which single row of it to show. */
      Array.prototype.forEach.call(drawerBody.querySelectorAll('.rv-row'), function (r) {
        r.classList.toggle('rv-only', one && r.dataset.id === sheetForNote);
      });
      /* And on the page, the marker it is about: grown, so it shows its number,
         and active, so it is ringed. Whatever was lit before is put out. */
      if (litPin && litPin !== sheetForNote) shrinkPin(litPin);
      litPin = sheetForNote;
      if (one) { growPin(sheetForNote); setActive(sheetForNote); }
      else if (!openId) setActive(null);
    }

    /* Put the one-note sheet away. Anything typed into it is kept, the same as
       pressing Escape on a card: closing a note is not throwing it away, and
       commit() buries one that was never written in. */
    function sheetAway() {
      if (!sheetForNote) return;
      var n = byId(sheetForNote);
      if (n && editing === n.id) { commit(n); return; }   // commit() closes it
      sheetForNote = null;
      markSheet();
      closeDrawer();
    }

    layer.addEventListener('click', function (e) {
      if (!arming || tool !== 'pin') return;
      e.preventDefault();
      e.stopPropagation();
      var p = ptOf(e);
      if (p) startEditing(newNote(p[0], p[1], null));
    });

    /* ---- Drawing -----------------------------------------------------------
       A drawing is not a separate kind of thing from a note: the stroke IS the
       note, and the pin that lands beside it is its handle. Everything already
       built, jump-to, done, the drawer, export, the leader line to the card,
       therefore works on a drawing without knowing it is one. */

    layer.addEventListener('pointerdown', function (e) {
      if (!arming || tool === 'pin') return;
      e.preventDefault();
      var p = ptOf(e);
      if (!p) return;
      try { layer.setPointerCapture(e.pointerId); } catch (err) { /* fine */ }
      drawing = { tool: tool, pts: [p, p.slice()] };
      paintDraft();
    });

    layer.addEventListener('pointermove', function (e) {
      if (!drawing) return;
      var p = ptOf(e);
      if (!p) return;
      if (drawing.tool === 'pen') {
        var last = drawing.pts[drawing.pts.length - 1];
        // Thin the samples: a raw pointer stream is far more detail than a
        // 430px-wide drawing can show, and it all has to be stored.
        if (Math.abs(p[0] - last[0]) + Math.abs(p[1] - last[1]) > 0.005) drawing.pts.push(p);
      } else {
        drawing.pts[1] = p;
      }
      paintDraft();
    });

    /* Ending a stroke fires a `click` after the `pointerup`, and by then the
       drawing has become a note with its card open, so the click-away listener
       on the document saw an open card, a target that was not a card, and put
       the thing away again. An empty note being put away is BURIED, so the
       drawing vanished the instant it was finished. The pin tool never hit this
       because that path stops its own click from going anywhere.

       Swallowed for one turn of the event loop, which is as long as the click
       takes to arrive. */
    var swallowClick = false;

    /* STROKES IN HAND, on a phone: drawn, kept on the glass, not yet a note.

       A stroke used to become a note the moment it ended, which is right on a
       desk, where the card it opens sits in the gutter beside the mark. On a
       phone the note is written in a panel at the bottom of the screen, so
       circling something and then wanting an arrow next to it meant drawing
       one stroke and watching the panel cover the half of the page the second
       stroke was going in.

       So on a phone the strokes gather. Everything drawn stays on the glass,
       the toolbar stays armed, and the panel does not come up until Done. All
       of it is one note, which is what a circle and the arrow pointing into it
       always were. (`heldStrokes` is declared with the other drawing state,
       above, because arm() clears it and arm() is defined before this.) */
    function endDraw() {
      if (!drawing) return;
      var d = drawing;
      drawing = null;
      var bb = bbox(d);
      // A tap with a drawing tool is a slip, not a mark.
      var slip = bb.w + bb.h < 0.03 || (d.tool === 'pen' && d.pts.length < 3);
      if (slip) {
        if (draftG && !heldStrokes.length) { draftG.remove(); draftG = null; }
        else paintDraft();
        return;
      }
      if (PHONE_ON) {
        heldStrokes.push(d);
        paintDraft();
        paintArmed();
        return;
      }
      if (draftG) { draftG.remove(); draftG = null; }
      keepDrawing([d]);
    }

    /* What the strokes become: one note, with its pin just off the top-right of
       everything drawn, so it labels the mark without sitting on top of it. */
    function keepDrawing(strokes) {
      var all = { tool: 'pen', pts: [] };
      strokes.forEach(function (st) { all.pts = all.pts.concat(st.pts); });
      var bb = bbox(all);
      var fx = Math.min(0.95, bb.x + bb.w + 0.035);
      var fy = Math.max(0.035, bb.y - 0.015);
      swallowClick = true;
      setTimeout(function () { swallowClick = false; }, 0);
      startEditing(newNote(fx, fy, strokes));
    }

    /* Done. Nothing drawn yet means Done is not offered, so this is only ever
       reached with something in hand. */
    function finishDrawing() {
      if (!heldStrokes.length) return;
      var strokes = heldStrokes;
      heldStrokes = [];
      if (draftG) { draftG.remove(); draftG = null; }
      keepDrawing(strokes);
    }
    armDone.addEventListener('click', function (e) {
      e.stopPropagation();
      finishDrawing();
    });
    layer.addEventListener('pointerup', endDraw);
    layer.addEventListener('pointercancel', endDraw);

    function bbox(s) {
      var xs = s.pts.map(function (p) { return p[0]; });
      var ys = s.pts.map(function (p) { return p[1]; });
      var x1 = Math.min.apply(null, xs), x2 = Math.max.apply(null, xs);
      var y1 = Math.min.apply(null, ys), y2 = Math.max.apply(null, ys);
      return { x: x1, y: y1, w: x2 - x1, h: y2 - y1 };
    }

    /* Every stroke is one SVG path in the app's own coordinates. */
    function strokePath(s, n) {
      var p = pointsOf(n, s);
      var X = function (i) { return p[i][0].toFixed(1); };
      var Y = function (i) { return p[i][1].toFixed(1); };

      if (s.tool === 'pen') {
        var d = '';
        for (var i = 0; i < p.length; i++) d += (i ? 'L' : 'M') + X(i) + ' ' + Y(i);
        return d;
      }

      var ax = p[0][0], ay = p[0][1];
      var bx = p[1][0], by = p[1][1];

      if (s.tool === 'circle') {
        var cx = (ax + bx) / 2, cy = (ay + by) / 2;
        var rx = Math.max(6, Math.abs(bx - ax) / 2), ry = Math.max(6, Math.abs(by - ay) / 2);
        return 'M' + (cx - rx).toFixed(1) + ' ' + cy.toFixed(1) +
               'a' + rx.toFixed(1) + ' ' + ry.toFixed(1) + ' 0 1 0 ' + (rx * 2).toFixed(1) + ' 0' +
               'a' + rx.toFixed(1) + ' ' + ry.toFixed(1) + ' 0 1 0 ' + (-rx * 2).toFixed(1) + ' 0';
      }

      var ang = Math.atan2(by - ay, bx - ax), h = 17;
      return 'M' + ax.toFixed(1) + ' ' + ay.toFixed(1) + 'L' + bx.toFixed(1) + ' ' + by.toFixed(1) +
             'M' + bx.toFixed(1) + ' ' + by.toFixed(1) +
             'L' + (bx - h * Math.cos(ang - 0.42)).toFixed(1) + ' ' + (by - h * Math.sin(ang - 0.42)).toFixed(1) +
             'M' + bx.toFixed(1) + ' ' + by.toFixed(1) +
             'L' + (bx - h * Math.cos(ang + 0.42)).toFixed(1) + ' ' + (by - h * Math.sin(ang + 0.42)).toFixed(1);
    }

    function paintDraft() {
      if (!draftG) {
        draftG = document.createElementNS(SVGNS, 'g');
        draftG.setAttribute('class', 'rv-draft');
        ink.appendChild(draftG);
      }
      draftG.textContent = '';
      /* Everything in hand, then whatever is under the finger right now. */
      heldStrokes.concat(drawing ? [drawing] : []).forEach(function (st) {
        var halo = document.createElementNS(SVGNS, 'path');
        halo.setAttribute('class', 'rv-halo');
        halo.setAttribute('d', strokePath(st));
        var path = document.createElementNS(SVGNS, 'path');
        path.setAttribute('d', strokePath(st));
        draftG.appendChild(halo);
        draftG.appendChild(path);
      });
    }

    function focusName() {
      var i = document.querySelector('.rv-who input');
      if (i) { i.focus(); i.classList.add('want'); }
      else nagForName();
    }

    function focusEditor() {
      setTimeout(function () {
        // A first-time reviewer is asked who they are before what they think.
        var who = cardsEl.querySelector('.rv-who input') || drawer.querySelector('.rv-who input');
        if (who) { who.focus(); return; }
        var ta = cardsEl.querySelector('textarea');
        if (ta) { ta.focus(); ta.setSelectionRange(ta.value.length, ta.value.length); }
        else {
          var rowTa = drawer.querySelector('textarea');
          if (rowTa) rowTa.focus();
        }
      }, 30);
    }

    /* ---- Mutations -------------------------------------------------------- */

    function commit(note) {
      // A pin dropped and then abandoned is not a note. Nothing that was ever
      // typed, or pasted, is discarded here, only the empty placeholder: a
      // screenshot with no sentence under it is still somebody saying "look at
      // this".
      if (!note.text.trim() && !(note.shots && note.shots.length)) {
        // It may already have reached the server: a pin is written the moment
        // it is dropped. So it needs burying, not just removing.
        forget([note.id]);
      } else {
        /* The author is stamped HERE, not when the pin was dropped. A
           first-time reviewer types their name and their note in the same
           breath, and at drop time db.me was still empty, which is how notes
           came to be saved with nobody's name on them. */
        if (!note.by) {
          note.by = (db.me || '').trim();
          note.byId = WHO.id;
          if (signedIn()) note.account = { id: signedIn().id };
        }
        note.updated = Date.now();
      }
      editing = null;
      if (justPlaced === note.id) justPlaced = null;
      save();
      render();
      sheetDone(note.id);
    }

    /* Take the marker back. Same burial as a delete, the pin was pushed to the
       store the moment it landed, so removing it here is not enough, but no
       confirm: there is nothing to lose, and a dialog asking whether you meant
       to undo a misplaced click is the second mistake in a row. */
    function discard(note) {
      if (editing === note.id) editing = null;
      if (openId === note.id) openId = null;
      if (justPlaced === note.id) justPlaced = null;
      forget([note.id]);
      save();
      render();
      sheetDone(note.id);
    }

    /* ---- Raising an issue ---------------------------------------------------
       The host does the work; this owns the seam and the record of it.

         adapter.createIssue(note, {
           done:  function ({ ref, url }) { ... },   // it worked
           fail:  function (why) { ... },            // it did not
           label, screen, variant                    // the words this layer uses
         })

       The note keeps `{ ref, url, at, by }` and nothing else: a reference is
       small, travels with the note through the store, and means the button can
       become the way back to the thing it made. What the issue SAYS is the
       connector's business, not this file's. */
    function raiseIssue(n) {
      if (typeof adapter.createIssue !== 'function') {
        ask({
          title: 'Nothing is connected yet',
          body: 'This is the button that turns a note into a real ticket: in a tracker, ' +
                'or through an agent that reads the note and opens the code. The harness ' +
                'supplies the connector, and until one is wired up there is nowhere to ' +
                'send it.',
          cancel: 'Close', yes: 'Show me where',
          onYes: function () { openDrawer(true); openSheet(true); }
        });
        return;
      }
      if (n.issue && n.issue.busy) return;
      /* Where there are accounts, a ticket in the team's tracker is the team's
         to raise: the server ignores one asked for by anybody else. So say it
         here, with the way in, rather than let the button seem to work. */
      if (ACCOUNT && !(signedIn() && signedIn().member) && !(ACCOUNT.guestIssues && ACCOUNT.guestIssues())) {
        var me = signedIn();
        var proj = (ACCOUNT.project && ACCOUNT.project()) || 'this project';
        if (me) {
          ask({ title: 'Only the team can create issues',
                body: 'You are signed in as ' + (me.email || me.name) + ', who is not a member of ' + proj +
                      '. Your note is saved and the team can see it; ask whoever runs ' + proj +
                      ' to invite you if you should be raising issues too.',
                cancel: false, yes: 'Close' });
        } else {
          ask({ title: 'Sign in to create an issue',
                body: 'Create issue sends a note to the team\u2019s tracker, so it is for members of ' + proj +
                      '. Your note is saved either way and the team can see it.',
                cancel: 'Not now', choices: [{ label: 'Sign in', onPick: startSignIn }] });
        }
        return;
      }
      if (adapter.createIssue.queue) {
        pickTracker(function (to) { sendIssue(n, to); });
        return;
      }
      sendIssue(n, '');
    }

    /* Nothing would file it. A queued note used to go on the board anyway, say
       "raised", and then read "Sending…" for ever, which on a fresh install is
       the first thing anybody tries and the first thing that silently does not
       work. So it says so before sending: nothing connected is a dead end with
       the way out on it; a tracker that is only paused or not running can still
       be waited for, because it files the note the moment it is back. */
    function noTracker(trackers, cb) {
      var me = signedIn();
      if (!trackers.length && me && me.member && !me.owner && ACCOUNT.askOwner) {
        /* On the team, but connecting is the owner's to do: the one useful
           button is the one that asks them, with the link that does it. */
        var owner = (me.owners && me.owners.length) ? me.owners[0] : 'The owner';
        ask({
          title: 'No tracker is connected yet',
          body: owner + ' has not connected GitHub, Jira or Trello to ' +
                ((ACCOUNT.project && ACCOUNT.project()) || 'this project') + ', so there is nowhere ' +
                'to send this note. It stays here meanwhile. Ask, and ' + owner + ' gets one email ' +
                'with the link to connect one.',
          cancel: 'Not now',
          choices: [{ label: 'Ask ' + owner, onPick: function () {
            ACCOUNT.askOwner().then(function (d) {
              toast(!d.ok ? 'That did not go through: ' + (d.error || 'try again later')
                          : d.already ? 'Already asked. ' + owner + ' has the email'
                                      : 'Asked. ' + owner + ' gets an email with the link');
            }).catch(function () { toast('Could not reach the server. Try again in a moment.'); });
          } }]
        });
        return;
      }
      if (!trackers.length) {
        /* Which page depends on who is asking. An owner with a dashboard gets
           their own Connections tab. Somebody trying the demo is a prospect, and
           sending them to connections.html -- the page about running a connector
           process yourself, with a section titled "Why it runs on your server"
           -- makes four clicks look like a weekend of work. They want the
           dashboard version. Anything else is the store on its own, without
           accounts, where connections.html is genuinely the right page. */
        var doc = manageUrl() ||
                  (DOCS ? DOCS + (DEMO ? 'connect.html' : 'connections.html') : '');
        ask({
          /* Two audiences, and the same words cannot serve both. Somebody on
             their own install is being told about a job they can go and do, and
             "it takes a few minutes" is useful. Somebody trying the demo has no
             board to connect anything to, so the same sentence reads as an
             excuse for something broken rather than a description of something
             that was never set up. The heading is the part that gets read, so
             that is where it has to say which one this is. */
          title: DEMO ? 'This is a demo, so nothing gets filed'
                      : 'No tracker is connected yet',
          /* The question behind this button is "where would my note go", and
             three names in a paragraph is a worse answer than three tiles. What
             is left in words is only what a picture cannot say: that the
             screenshot goes with it, and that closing the ticket closes the
             note. The details of connecting live behind the link, for the
             person who wants them, instead of in front of everyone who does not. */
          art: trackerTiles(),
          /* No third sentence about nothing leaving the browser. It repeated the
             heading, and it was a non-sequitur besides: notes stay here because
             the demo has no sync url, not because no tracker is connected. The
             two facts are unrelated and "so" claimed otherwise. Where it belongs
             is on the page above the demo, next to the decision to type
             something real, and it is already there. */
          /* ANY images, not "the screenshot". The old wording promised one on
             every ticket and a note may have none: the reviewer can take the
             automatic picture off, and a strict security policy can stop it.
             Promising a picture that is not there sends a developer looking
             for it, which is the opposite of the help it was claiming. */
          body: DEMO
            ? 'Your note would become a ticket in one of these, carrying its words, ' +
              'any images on it and the page it is about. Close it there and the note ' +
              'is done here.'
            : 'Create issue turns this note into a ticket, with its words, any images ' +
              'on it and a link back to this spot on the page. Close the ticket and the ' +
              'note is done for everyone. None is connected to this board yet.',
          cancel: DEMO ? 'Close' : 'Not now',
          choices: [
            { label: DEMO ? 'How this connects'
                          : (manageUrl() ? 'Connect a tracker' : 'How to connect'),
              onPick: function () {
                if (doc) window.open(doc, '_blank', 'noopener'); else showConnections();
              } }
          ]
        });
        return;
      }
      var names = trackers.map(function (c) { return CONN_NAME[c.kind] || c.kind; });
      var paused = trackers.every(function (c) { return c.state === 'paused'; });
      ask({
        title: names.join(' and ') + (paused ? (names.length > 1 ? ' are paused' : ' is paused')
                                             : (names.length > 1 ? ' are not running' : ' is not running')),
        body: (paused ? 'Somebody paused it for this board. '
                      : 'It has stopped, so nothing is being filed right now. ') +
              'The note can wait here and is filed as soon as it is ' + (paused ? 'resumed' : 'back') + '.',
        cancel: 'Not now',
        choices: [
          { label: 'Send when ' + (paused ? 'resumed' : 'back'),
            onPick: function () { cb(trackers.length === 1 ? trackers[0].kind : ''); } },
          { label: 'Connected tools', onPick: showConnections }
        ]
      });
    }

    /* Which tracker a queued note is for. Every tracker running on the board
       takes only the notes meant for it, so with more than one this asks, unless
       this browser has a choice saved in Settings. `cb('')` means whichever. */
    function pickTracker(cb) {
      var decide = function () {
        var trackers = (conns.list || []).filter(function (c) { return c.role === 'issues'; });
        var running = trackers.filter(function (c) {
          return c.state !== 'stopped' && c.state !== 'paused';
        }).map(function (c) { return c.kind; });
        /* Could not ask the store: send it as before rather than stop somebody
           on a guess. Asked, and nothing could file it: say so. */
        if (!running.length && (!SYNC_URL || conns.list)) { noTracker(trackers, cb); return; }
        if (running.length < 2) { cb(running[0] || ''); return; }
        if (running.indexOf(db.prefs.issueTo) >= 0) { cb(db.prefs.issueTo); return; }
        var told = (conns.list || []).filter(function (c) {
          return c.role === 'messages' && c.state !== 'stopped' && c.state !== 'paused';
        }).map(function (c) { return CONN_NAME[c.kind] || c.kind; });
        var broken = (conns.list || []).filter(function (c) {
          return c.role === 'issues' && c.state === 'problem';
        }).map(function (c) { return c.kind; });
        ask({
          title: 'Where should this issue go?',
          body: (broken.length ? broken.map(function (k) { return CONN_NAME[k] || k; }).join(' and ') +
                  (broken.length === 1 ? ' is' : ' are') + ' not working right now, so a note sent ' +
                  'there waits until it is fixed. ' : '') +
                (told.length ? told.join(' and ') + ' will hear about it either way. ' : '') +
                'Settings can remember your choice.',
          choices: running.map(function (kind) {
            return { label: (CONN_NAME[kind] || kind) + (broken.indexOf(kind) >= 0 ? ' ⚠' : ''),
                     onPick: function () { cb(kind); } };
          })
        });
      };
      // A recent answer will do, unless it was "nothing": that is asked again,
      // since somebody may have just started a tracker to try exactly this.
      if (conns.list && Date.now() - conns.at < 30000 && canFile('')) decide();
      else checkConnections(decide);
    }

    function sendIssue(n, to) {
      n.issue = { busy: true };
      render();
      var settle = function (issue) {
        n.issue = issue;
        n.updated = Date.now();
        save();
        render();
      };
      try {
        adapter.createIssue(n, {
          label: label, screen: n.screen, variant: n.variant,
          done: function (r) {
            r = r || {};
            /* `state` is what the queue is read by, and what the return leg
               sets to 'done'. A connector that files immediately says so; one
               that only queues leaves it 'requested' and something on the
               private side of the network picks it up. */
            var issue = { ref: r.ref || 'raised', url: r.url || '', at: Date.now(),
                          by: db.me || '', state: r.state || 'requested' };
            if (to) issue.to = to;
            settle(issue);
            toast(to && issue.state === 'requested'
              ? 'Note ' + numberOf(n) + ' is on its way to ' + (CONN_NAME[to] || to) +
                ', it takes a few seconds'
              : 'Note ' + numberOf(n) + ' raised as ' + (r.ref || 'an issue') +
                (r.note ? ', ' + r.note : ''));
          },
          fail: function (why) {
            settle(null);
            toast(why || 'That could not be raised just now');
          }
        });
      } catch (e) {
        settle(null);
        toast('The connector refused: ' + (e && e.message ? e.message : 'no reason given'));
      }
    }

    function openIssue(n) {
      var href = n.issue && safeHref(n.issue.url);
      if (href) { window.open(href, '_blank', 'noopener'); return; }
      ask({
        title: 'Raised as ' + n.issue.ref,
        body: 'This note has already been sent. The connector did not hand back a link to ' +
              'follow, so the reference is all there is.',
        cancel: false, yes: 'Close'
      });
    }

    function setStatus(note, status) {
      note.status = status;
      note.updated = Date.now();
      save();
      render();
    }

    /* A decision is not a to-do. It records a call the two of you made, it never
       shows as outstanding work, and Clear done will not touch it, that is the
       whole point of tagging one. */
    function toggleDecision(note) {
      note.kind = note.kind === 'decision' ? 'note' : 'decision';
      if (note.kind === 'decision' && note.status === 'archived') note.status = 'open';
      note.updated = Date.now();
      save();
      render();
    }

    function agree(note) {
      var me = (db.me || '').trim();
      if (!me) { nagForName(); return; }
      if (note.agreed.some(function (a) { return a.by === me; })) return;
      note.agreed.push({ by: me, id: WHO.id, at: Date.now() });
      note.updated = Date.now();
      save();
      render();
    }

    function nameMissing() { return !(db.me || '').trim(); }

    /* Signed in or a guest, under the name in Settings. Only where the host
       offers accounts; everywhere else the name is simply typed, as it was. */
    function renderAccount() {
      var box = pick('.rv-account'), hint = pick('[data-rv="me-hint"]');
      if (!box || !ACCOUNT) return;
      var me = signedIn();
      box.hidden = false;
      box.innerHTML = '';
      meInput.readOnly = !!me;
      meInput.classList.toggle('rv-locked', !!me);
      if (hint) hint.textContent = me ? 'Your notes are signed with your Notefix account.'
                                      : 'Every note you write is signed with this.';
      box.appendChild(el('span', 'rv-account-said', me ? 'Signed in as ' + (me.email || me.name)
                                                       : 'Sign in, so the team knows it is really you.'));
      var b = el('button', 'rv-mini' + (me ? '' : ' primary'), me ? 'Sign out' : 'Sign in');
      b.type = 'button';
      b.addEventListener('click', function () { if (me) ACCOUNT.signOut(); else startSignIn(); });
      box.appendChild(b);
    }

    /* Just signed in, in a browser that left notes here as a guest: offer to
       keep them under the account, so they carry its name and can be changed
       from anywhere. Asked once per sign-in, and only if there are any. */
    function offerClaim() {
      if (!SYNC_URL || !SYNC_REVIEWER) return;
      var url = SYNC_URL.split('?')[0].replace(/\/+$/, '') + '/claim';
      var call = function (dry) {
        return fetch(url, { method: 'POST', cache: 'no-store',
                            headers: syncHeaders({ 'Content-Type': 'application/json' }),
                            /* Not the note being written right now: it is signed by
                               whoever finishes it, and a question mid-sentence is rude. */
                            body: JSON.stringify({ dry: dry, skip: editing ? [editing] : [] }) })
          .then(function (r) { return r.json(); });
      };
      call(true).then(function (d) {
        if (!d || !d.ok || !d.count) return;
        var many = d.count === 1 ? 'a note' : d.count + ' notes';
        ask({
          title: 'Keep your notes?',
          body: 'You left ' + many + ' on ' + ((ACCOUNT.project && ACCOUNT.project()) || 'this site') +
                ' as a guest, from this browser. Keep ' + (d.count === 1 ? 'it' : 'them') +
                ' under your account, with your name on ' + (d.count === 1 ? 'it' : 'them') + '?',
          cancel: 'Leave as they are',
          choices: [{ label: 'Keep ' + (d.count === 1 ? 'it' : 'them'), onPick: function () {
            call(false).then(function (r) {
              if (r && r.claimed) {
                toast(r.count === 1 ? 'That note is yours now' : r.count + ' notes are yours now');
                doPull();
              }
            }).catch(function () { toast('Could not reach the server. Try again in a moment.'); });
          } }]
        });
      }).catch(function () {});
    }

    function startSignIn() {
      if (ACCOUNT && ACCOUNT.signIn() === false) {
        toast('The sign-in window was blocked. Allow pop-ups for this site, then try again.');
      }
    }

    /* Two editors can be open on the same note at once - the card in the gutter
       and the row in the drawer - so the name field can exist twice. Rather than
       re-render on every keystroke and lose the caret, mirror the value into the
       other copies and flip the Save buttons by hand. */
    function syncNameUi(except) {
      var me = db.me || '';
      if (meInput !== except) meInput.value = me;
      Array.prototype.forEach.call(document.querySelectorAll('.rv-who input'), function (i) {
        if (i !== except) i.value = me;
      });
      var missing = nameMissing();
      Array.prototype.forEach.call(document.querySelectorAll('.rv-send'), function (b) {
        b.disabled = missing || b.classList.contains('rv-empty-send');
        b.classList.toggle('rv-waiting', missing);
      });
    }

    function nagForName() {
      openDrawer(true);
      openSheet(true);
      meInput.classList.add('want');
      meInput.focus();
      setTimeout(function () { meInput.classList.remove('want'); }, 2600);
    }

    function agreedLine(note) {
      var names = note.agreed.map(function (a) { return a.by; });
      if (!names.length) return '';
      if (names.length === 1) return names[0] + ' agreed';
      return names.slice(0, -1).join(', ') + ' and ' + names[names.length - 1] + ' agreed';
    }

    function iAgreed(note) {
      var me = (db.me || '').trim();
      return !!me && note.agreed.some(function (a) { return a.by === me; });
    }

    /* Permanent, and shared. forget() writes the tombstone that carries the
       deletion to everyone else's copy, which is why this asks first and why
       the wording says "for everyone" rather than "are you sure".

       A decision is deliberately still deletable one at a time - it is only the
       BULK clear that refuses to touch decisions, because that is where a
       mis-click costs something you meant to keep. */
    function destroy(n) {
      var what = (n.text || '').trim().replace(/\s+/g, ' ');
      if (what.length > 60) what = what.slice(0, 60) + '…';
      ask({
        title: 'Delete note ' + numberOf(n) + '?',
        body: (what ? '“' + what + '” ' : 'This note ') +
              'goes for everyone, not just here, and cannot be brought back.',
        yes: 'Delete', danger: true,
        onYes: function () {
          /* Read BEFORE it goes. Numbers are positions in the list, not
             properties of a note, renumber() rebuilds them from what is left,
             so asking afterwards is asking about a note that is not there, and
             the answer was "Note 0 deleted". */
          var was = numberOf(n);
          /* Everything holding this note has to let go of it, the same as
             discard() does. A panel still pointing at a deleted note is a panel
             with nothing in it and its name still on the front, and on a phone
             the note IS the panel: the sheet stayed up over the page, empty,
             headed "Note 1", with no marker left anywhere to match it. */
          if (editing === n.id) editing = null;
          if (openId === n.id) openId = null;
          if (justPlaced === n.id) justPlaced = null;
          forget([n.id]);
          save();
          render();               // and markSheet() puts the sheet away with it
          toast('Note ' + was + ' deleted');
        }
      });
    }

    /* Everything you are finished with. Archived counts: it used to not, which
       meant an archived note could never be removed by anything - the row had
       only Restore, and this only ever looked at `done`. They accumulated for
       ever. Decisions are still never included; that is the whole point of
       tagging one. */
    function clearable() {
      return db.notes.filter(function (n) {
        return (n.status === 'done' || n.status === 'archived') && n.kind !== 'decision';
      });
    }

    function clearDone() {
      var gone = clearable();
      if (!gone.length) { toast('Nothing finished to clear'); return; }
      var nDone = gone.filter(function (n) { return n.status === 'done'; }).length;
      var nArch = gone.length - nDone;
      var made = [];
      if (nDone) made.push(nDone + ' done');
      if (nArch) made.push(nArch + ' archived');
      ask({
        title: 'Delete ' + gone.length + ' finished note' + (gone.length > 1 ? 's' : '') + '?',
        body: made.join(' and ') + '. They go for everyone, not just here, and cannot be ' +
              'brought back. Export first if you want the record. Decisions are never included.',
        yes: 'Delete ' + gone.length, danger: true,
        onYes: function () {
          forget(gone.map(function (n) { return n.id; }));
          save();
          render();
          toast(gone.length + ' note' + (gone.length > 1 ? 's' : '') + ' deleted');
        }
      });
    }

    function canGo() { return typeof adapter.goTo === 'function'; }

    /* Hand the note back to the host, which knows how to put its own prototype
       on a given screen. Reloading the frame is a perfectly good way to do it,
       which is why the reveal waits for the app to come back, see pendingJump. */
    function goToScreen(note) {
      if (!canGo()) return false;
      try {
        adapter.goTo(note, {
          frame: frame,
          label: label,
          veil: function (text) {
            if (!veilEl) return;
            veilEl.classList.remove('gone');
            if (text) veilEl.textContent = text;
          }
        });
        return true;
      } catch (e) { return false; }
    }

    /* ---- Render ----------------------------------------------------------- */

    function onScreen() {
      return db.notes.filter(function (n) {
        return n.screen === screenNow && n.status !== 'archived' && inVariant(n);
      }).sort(function (a, b) { return a.y - b.y; });
    }

    function sig() {
      var parts = [screenNow, variantNow, shown() ? 1 : 0, cardsMode() ? 1 : 0,
                   editing || '', openId || '',
                   arming ? 1 : 0, filter, drawer.classList.contains('open') ? 1 : 0];
      db.notes.forEach(function (n) {
        parts.push(n.id + n.status + n.side + numberOf(n) + n.kind +
                   (n.strokes ? n.strokes.length : 0) + (n.agreed ? n.agreed.length : 0) +
                   (n.tag || '-'));
      });
      return parts.join('|');
    }

    function render() {
      lastSig = sig();
      renumber();
      renderInk();
      renderPins();
      renderCards();
      renderDrawer();
      // Decisions are a record, not a job list, so they do not add to the badge.
      var open = db.notes.filter(function (n) {
        return n.status === 'open' && n.kind !== 'decision';
      }).length;
      countEl.textContent = open;
      countEl.classList.toggle('none', open === 0);
      // Which note is highlighted is confirmed against where the pointer
      // actually is, see settleHover().
      settleHover();
      position();
    }

    function renderInk() {
      Object.keys(inkEls).forEach(function (k) { inkEls[k].remove(); });
      inkEls = {};
      ink.style.display = shown() ? '' : 'none';
      if (!shown()) return;

      onScreen().forEach(function (n) {
        if (!n.strokes || !n.strokes.length) return;
        var g = document.createElementNS(SVGNS, 'g');
        g.setAttribute('class', n.kind === 'decision' ? 'decision' : (n.status === 'done' ? 'done' : ''));
        n.strokes.forEach(function (st) {
          var d = strokePath(st, n);
          var halo = document.createElementNS(SVGNS, 'path');
          halo.setAttribute('class', 'rv-halo');
          halo.setAttribute('d', d);
          g.appendChild(halo);
          var path = document.createElementNS(SVGNS, 'path');
          path.setAttribute('d', d);
          path.addEventListener('click', function (e) {
            e.stopPropagation();
            if (cardsMode()) setActive(n.id); else revealInDrawer(n.id);
          });
          if (HOVER) {
            path.addEventListener('mouseenter', function () { setActive(n.id); });
            path.addEventListener('mouseleave', function () { setActive(null); });
          }
          g.appendChild(path);
          (g.rvPaths = g.rvPaths || []).push([halo, st, n], [path, st, n]);
        });
        ink.appendChild(g);
        inkEls[n.id] = g;
      });
    }

    /* Which pins were on the glass a moment ago, so the ones that were not can
       fade in rather than materialise. Only opacity: the transform is spoken
       for twice over (the counter-scale and the pin's own size) and a keyframe
       on it would fight both. */
    var wasOnGlass = {};

    function renderPins() {
      Object.keys(pinEls).forEach(function (k) { pinEls[k].remove(); });
      var before = wasOnGlass;
      wasOnGlass = {};
      pinEls = {};
      layer.style.display = shown() ? '' : 'none';
      if (!shown()) return;

      onScreen().forEach(function (n) {
        var b = el('button', 'rv-pin' + (n.kind === 'decision' ? ' decision' : (n.status === 'done' ? ' done' : '')));
        b.type = 'button';
        b.textContent = numberOf(n);
        b.title = n.text || 'Untitled note';
        b.setAttribute('aria-label', 'Note ' + numberOf(n) + ': ' + (n.text || 'untitled'));
        b.addEventListener('click', function (e) {
          e.stopPropagation();
          if (cardsMode()) openCard(n.id === openId ? null : n.id);
          else revealInDrawer(n.id);
        });
        if (HOVER) {
          b.addEventListener('mouseenter', function () { setActive(n.id, true); growPin(n.id); });
          b.addEventListener('mouseleave', function () { setActive(null); shrinkPin(n.id); });
        }
        if (!before[n.id]) b.classList.add('rv-in');
        wasOnGlass[n.id] = 1;
        layer.appendChild(b);
        pinEls[n.id] = b;
      });
    }

    /* ---- The pin's two sizes ----------------------------------------------
       A pin sits ON the prototype, over the very thing it is asking about, so
       at rest it is a dot: enough to say "something is here", little enough to
       leave the screen readable. Point at it and it grows to a numbered marker
       you can read and aim at.

       Then it HANDS OFF. Once its card is on the stage the card is carrying the
       note, the number, the text, the tools, so the pin has done its job and
       gets out of the way again while you read it. If there is no card in view
       (the window is too narrow for gutters and the drawer is the only list)
       the pin stays big, because then it is the only handle there is.

       The paint changes; the TARGET does not. `.rv-pin::before` is inset by
       exactly enough that the hit area stays around 27px in both states,
       which keeps the pin as easy to click as it was when it was always big,
       and keeps the pointer inside it when it shrinks under the cursor. */
    /* Which pin is grown is STATE, not just a class on a node. The layer polls
       the app and re-renders whenever what it sees changes, and renderPins
       rebuilds every pin element, so a class put on by `mouseenter` is thrown
       away a few hundred milliseconds later, with no second mouseenter coming
       because the pointer never moved. Anything that must survive a render has
       to be re-applied from state by the render. */
    var grownId = null;
    var growTimer = null;

    /* Where the pointer is, because a render cannot ask an event.

       renderPins and renderCards build fresh nodes. A pointer that has not
       moved sends no mouseenter to the replacement and no mouseleave to the
       node that has gone, so hover state put on by an event is both lost when
       it should persist and kept when it should have cleared. Neither is
       fixable with more listeners: the events genuinely do not happen. So
       after every render the hover is settled by asking what is under the
       pointer, which is the one question that is always answerable. */
    var ptr = { x: -1, y: -1 };
    on(document, 'pointermove', function (e) { ptr.x = e.clientX; ptr.y = e.clientY; });

    /* Which note the pointer is over, by asking the document rather than
       remembering an event: a pin or its card, whichever is under it. */
    function underPointer() {
      var e = (ptr.x < 0) ? null : document.elementFromPoint(ptr.x, ptr.y);
      if (!e || !e.closest) return { id: null, onPin: false };
      var pinEl  = e.closest('.rv-pin');
      var cardEl = e.closest('.rv-card');
      var id = null;
      if (pinEl)         Object.keys(pinEls).forEach(function (k) { if (pinEls[k] === pinEl) id = k; });
      if (!id && cardEl) Object.keys(cardEls).forEach(function (k) { if (cardEls[k] === cardEl) id = k; });
      return { id: id, onPin: !!pinEl };
    }

    function settleHover() {
      var u = underPointer();

      // A grown pin the pointer has left is not grown any more, whatever the
      // events did or did not say. One it is still on stays grown until the
      // handoff decides otherwise.
      if (grownId && grownId !== sheetForNote && !(u.onPin && u.id === grownId)) {
        clearTimeout(growTimer); grownId = null;
      }
      if (grownId && pinEls[grownId]) pinEls[grownId].classList.add('grow');
      /* THE PIN THE SHEET IS ABOUT. On a phone the note is read in a panel at
         the bottom of the screen, and the marker it belongs to is somewhere up
         on the page: without this it shrank back to an anonymous dot the moment
         the panel opened, so the answer was on screen and the question was not.
         Re-applied here rather than set once, because renderPins builds new
         elements and a class put on the old one goes with it. */
      if (sheetForNote && pinEls[sheetForNote]) {
        pinEls[sheetForNote].classList.add('grow');
      }

      /* Hovering is not the only way to be active, clicking a pin, a drawer
         row or a deep link all set it, and those must survive a render. So only
         a highlight that CAME from hovering is second-guessed here, and only
         against where the pointer now is. */
      if (activeFromHover) { if (active !== u.id) setActive(u.id, u.id != null); else setActive(active, true); }
      else if (active) setActive(active, false);
    }

    function growPin(id) {
      clearTimeout(growTimer);
      grownId = id;
      var e = pinEls[id];
      if (e) e.classList.add('grow');
      growTimer = setTimeout(function () {
        // Hand off only if there is a card to hand off TO.
        var c = cardEls[id];
        if (c && c.style.display !== 'none') shrinkPin(id);
      }, 520);
    }

    function shrinkPin(id) {
      clearTimeout(growTimer);
      if (grownId === id) grownId = null;
      var e = pinEls[id];
      if (e) e.classList.remove('grow');
    }

    var activeFromHover = false;

    /* Open a note's card, or close whatever is open. The pin is the control:
       click it to read the note, click it again to put it away. */
    function openCard(id) {
      if (id === openId) return;
      // Moving on mid-sentence must not lose it, and must not leave an empty
      // pin behind either, commit() buries an abandoned one.
      if (editing && id !== editing) {
        var ed = byId(editing);
        if (ed) commit(ed);
      }
      openId = id;
      // The card is in view now, so the pin has handed off and can get out of
      // the way, the same handoff that happens when a card is already showing.
      if (id) shrinkPin(id);
      render();
    }

    function setActive(id, fromHover) {
      active = id;
      activeFromHover = !!fromHover;
      Object.keys(pinEls).forEach(function (k) { pinEls[k].classList.toggle('active', k === id); });
      Object.keys(cardEls).forEach(function (k) { cardEls[k].classList.toggle('active', k === id); });
      Object.keys(inkEls).forEach(function (k) { inkEls[k].classList.toggle('active', k === id); });
      drawLeaders();
    }

    function renderCards() {
      Object.keys(cardEls).forEach(function (k) { cardEls[k].remove(); });
      cardEls = {};
      if (!cardsMode()) { leaders.innerHTML = ''; return; }

      /* ONE CARD, THE ONE THAT WAS ASKED FOR.
         Every note on the screen used to get a card, which turns a walkthrough
         with twenty notes on it into twenty paragraphs of somebody else's
         opinion stacked down both sides of the prototype, and the prototype is
         the thing you came to look at. Showing the markers is what the Notes
         button is FOR; a card is the answer to clicking one. */
      onScreen().filter(function (n) { return n.id === openId || n.id === editing; })
        .forEach(function (n) {
        var c = el('div', 'rv-card' + (n.status === 'done' ? ' done' : '') +
                           (n.kind === 'decision' ? ' decision' : '') +
                           (n.size ? ' rv-sized' : ''));
        if (HOVER) {
          c.addEventListener('mouseenter', function () { setActive(n.id, true); });
          c.addEventListener('mouseleave', function () { setActive(null); });
        }

        // Pulled bigger by hand. Width and height both, so a long note can be
        // read without opening the drawer and a long one can be WRITTEN in a
        // box that is not four lines tall.
        if (n.size) {
          c.style.width  = n.size.w + 'px';
          c.style.height = n.size.h + 'px';
        }

        var head = el('div', 'rv-card-head');
        head.title = (n.pos || n.size)
          ? 'Drag to move · double-click to put it back'
          : 'Drag to move · drag the corner to resize';
        // No 'Decision' chip up here: two chips plus five tools do not fit the
        // card, and the blue number and blue border already say it. The word
        // itself goes on the byline, where there is room for it.
        head.appendChild(el('span', 'rv-num', numberOf(n)));
        var chip = n.tag ? tagChip(n.tag) : null;
        if (chip) head.appendChild(chip);
        /* The tools live on the head, in both places. What a note IS sits on
           one line with what you can do to it; the note itself gets the width
           below, and the byline is left to say who and when. */
        if (editing !== n.id) head.appendChild(toolRow(n, 'card'));
        c.appendChild(head);

        if (editing === n.id) {
          c.appendChild(editor(n, 'card'));
        } else {
          var t = el('div', 'rv-card-text', n.text);
          t.addEventListener('click', function () { c.classList.toggle('open'); position(); });
          c.appendChild(t);
          if (n.shots && n.shots.length) c.appendChild(shotStrip(n));
          if (replyOf(n)) c.appendChild(replyLine(n));
          c.appendChild(stampRow(n));
          if (n.kind === 'decision') c.appendChild(agreeRow(n));
        }

        wireCard(n, c);
        // It arrives with a 200ms move on it, and a leader line drawn to where
        // it was on the way is a leader line pointing at nothing. Redraw when
        // it lands.
        c.addEventListener('animationend', drawLeaders);
        cardsEl.appendChild(c);
        cardEls[n.id] = c;
      });
    }

    /* One editor for both the card and the drawer row, since the drawer is the
       ONLY editor when the window is too narrow for cards: a pin dropped there
       would otherwise have nowhere to be written. */
    /* ---- Writing a note ----------------------------------------------------
       A COMPOSER, NOT A FORM.

       It was a form: a labelled name field, a textarea, nine label chips and a
       row of buttons, all on screen the instant a marker landed. Four of those
       five things are about filing the note, and none of them is the note, so
       the moment that matters most, the one where somebody has just pointed at
       something and is about to say why, opened with the paperwork.

       What is left is a box to type in and a line of quiet icons under it.
       Emoji, an image, a label: each one opens in the same tray under the text
       and closes again, so the composer is one row taller than a textarea until
       you ask it for something. The reference for this is every comment box
       anybody has used in the last ten years, which is the point, there is
       nothing to learn here. */
    var EMOJI = ['👍','👎','🎉','🔥','✅','❌','⚠️','❓','💡','👀','🙂','😅',
                 '😕','😍','🤔','🙏','💬','📝','🐛','🚧','⏱️','📱','💻','🎨',
                 '✨','🧭','🔍','📊','🔗','⬆️','⬇️','➡️'];

    function composer(n, where) {
      var wrap = el('div', 'rv-compose');

      /* The name, asked for once, as one quiet line. It used to be a labelled
         field with a hint under it, "YOU ARE", a box, and "Your name, then the
         note", which is three lines of housekeeping on top of a note somebody
         is trying to write. Why it is asked at all is behind the (?), where a
         question belongs. */
      var whoIn = null;
      if (nameMissing()) {
        var who = el('div', 'rv-who rv-who-inline');
        whoIn = document.createElement('input');
        whoIn.type = 'text';
        whoIn.placeholder = 'Your name';
        whoIn.maxLength = 24;
        whoIn.autocomplete = 'off';
        whoIn.className = 'want';
        whoIn.setAttribute('aria-label', 'Your name');
        whoIn.addEventListener('input', function () {
          db.me = whoIn.value.slice(0, 24);
          saveSoon();
          syncNameUi(whoIn);
        });
        whoIn.addEventListener('keydown', function (e) {
          // Enter moves on to the note rather than submitting a one-field form.
          if (e.key === 'Enter') { e.preventDefault(); ta.focus(); }
        });
        who.appendChild(whoIn);
        var why = el('button', 'rv-why', '?');
        why.type = 'button';
        tipFor(why, 'Notes are signed, so the two of you can tell who asked for what');
        who.appendChild(why);
        if (ACCOUNT) {
          var sin = el('button', 'rv-who-signin', 'Sign in');
          sin.type = 'button';
          tipFor(sin, 'Sign in with Notefix instead of typing a name');
          sin.addEventListener('click', function (e) { e.stopPropagation(); startSignIn(); });
          who.appendChild(sin);
        }
        wrap.appendChild(who);
      }

      var ta = document.createElement('textarea');
      ta.value = n.text;
      ta.placeholder = 'Add a note…';
      ta.setAttribute('aria-label', 'The note');
      // Mirrored on every keystroke so a re-render, the app changing screen
      // mid-sentence, say, can never lose what was typed.
      ta.addEventListener('input', function () { n.text = ta.value; saveSoon(); syncSend(); });
      ta.addEventListener('keydown', function (e) {
        if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
          e.preventDefault();
          send();
        }
        if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); commit(n); }
      });
      /* A screenshot is the most useful thing a reviewer can add after the
         sentence, and the way people add one is to paste it. */
      ta.addEventListener('paste', function (e) {
        var items = (e.clipboardData && e.clipboardData.items) || [];
        for (var i = 0; i < items.length; i++) {
          if (items[i].type.indexOf('image/') !== 0) continue;
          e.preventDefault();
          takeImage(n, items[i].getAsFile(), redraw);
          return;
        }
      });
      wrap.appendChild(ta);

      var shots = el('div', 'rv-shots');
      wrap.appendChild(shots);

      // The tray: one thing at a time, under the text, or nothing at all.
      var tray = el('div', 'rv-tray');
      wrap.appendChild(tray);

      var bar = el('div', 'rv-compose-bar');
      wrap.appendChild(bar);

      function trayOpen(name) { return tray.dataset.on === name; }
      function openTray(name) {
        if (trayOpen(name)) { tray.dataset.on = ''; tray.innerHTML = ''; paintBar(); position(); return; }
        tray.dataset.on = name;
        tray.innerHTML = '';
        if (name === 'emoji') {
          var grid = el('div', 'rv-emoji');
          EMOJI.forEach(function (ch) {
            var b = el('button', 'rv-emoji-btn', ch);
            b.type = 'button';
            b.addEventListener('click', function (e) { e.stopPropagation(); insert(ch); });
            grid.appendChild(b);
          });
          tray.appendChild(grid);
        } else if (name === 'tag') {
          tray.appendChild(tagPicker(n, function () { paintBar(); }));
        }
        paintBar();
        position();
      }

      /* At the caret, not at the end: somebody who has gone back to add a 🤔
         mid-sentence meant it mid-sentence. */
      function insert(ch) {
        var at = ta.selectionStart, to = ta.selectionEnd;
        ta.value = ta.value.slice(0, at) + ch + ta.value.slice(to);
        n.text = ta.value;
        saveSoon();
        ta.focus();
        ta.selectionStart = ta.selectionEnd = at + ch.length;
        syncSend();
      }

      function redraw() {
        shots.innerHTML = '';
        (n.shots || []).forEach(function (src, i) {
          var t = el('button', 'rv-shot');
          t.type = 'button';
          tipFor(t, 'Open this image');
          var img = document.createElement('img');
          img.src = src;
          img.alt = 'Attached image';
          t.appendChild(img);
          t.addEventListener('click', function (e) { e.stopPropagation(); showImage(src); });
          var x = el('button', 'rv-shot-x', '×');
          x.type = 'button';
          tipFor(x, 'Take it off the note');
          x.addEventListener('click', function (e) {
            e.stopPropagation();
            n.shots.splice(i, 1);
            n.updated = Date.now();
            save();
            redraw();
            syncSend();
            position();
          });
          var box = el('div', 'rv-shot-box');
          box.appendChild(t);
          box.appendChild(x);
          shots.appendChild(box);
        });
        position();
      }

      function send() {
        if (nameMissing()) { if (whoIn) { whoIn.classList.add('want'); whoIn.focus(); } else focusName(); return; }
        commit(n);
      }

      var ok, pickers = {};

      function paintBar() {
        bar.innerHTML = '';
        pickers = {};
        // Capture only where the browser has the API. A button that opens a
        // picker on one machine and apologises on another is worse than a
        // button that is not there, and the file picker beside it already
        // covers the same need for anybody holding a screenshot.
        var tools = [['emoji', 'smile', 'Emoji'], ['image', 'image', 'Add an image']];
        if (canShoot()) tools.push(['shoot', 'shoot', 'Capture the screen']);
        tools.push(['tag', 'label', 'Label this note']);
        tools.forEach(function (t) {
          var b = el('button', 'rv-compose-ic' + (trayOpen(t[0]) ? ' on' : ''));
          b.type = 'button';
          b.innerHTML = svg(t[1]);
          tipFor(b, t[2]);
          b.addEventListener('click', function (e) {
            e.stopPropagation();
            if (t[0] === 'image') { pickImage(n, redraw); return; }
            if (t[0] === 'shoot') { shootScreen(n, redraw); return; }
            openTray(t[0]);
          });
          bar.appendChild(b);
          pickers[t[0]] = b;
        });

        // The label, if there is one, said out loud beside the buttons, it is
        // the one piece of filing that is worth seeing without opening a tray.
        var chip = n.tag ? tagChip(n.tag) : null;
        if (chip) { chip.classList.add('rv-compose-chip'); bar.appendChild(chip); }

        var sp = el('span', 'rv-spacer');
        bar.appendChild(sp);

        /* Only while it is a draft. On a note that already exists this row's
           job is to save an edit, and a button that threw the whole note away
           beside the one that keeps it is a bin beside a save. */
        if (justPlaced === n.id) {
          var no = el('button', 'rv-compose-ic rv-discard-ic');
          no.type = 'button';
          no.innerHTML = svg('bin');
          tipFor(no, 'Discard: this marker is in the wrong place');
          no.addEventListener('click', function (e) { e.stopPropagation(); discard(n); });
          bar.appendChild(no);
        }

        ok = el('button', 'rv-send');
        ok.type = 'button';
        ok.innerHTML = svg('send');
        tipFor(ok, 'Save · ⌘⏎');
        ok.addEventListener('click', function (e) { e.stopPropagation(); send(); });
        bar.appendChild(ok);
        syncSend();
      }

      function syncSend() {
        if (!ok) return;
        var empty = !ta.value.trim() && !(n.shots && n.shots.length);
        ok.disabled = empty || nameMissing();
        ok.classList.toggle('rv-waiting', nameMissing());
      }

      paintBar();
      redraw();
      wrap.rvFocus = function () { (nameMissing() && whoIn ? whoIn : ta).focus(); };
      return wrap;
    }

    /* Kept as `editor` because the drawer row and the card both ask for one, and
       because a name that says what it is beats a name that says what it was. */
    function editor(n, where) { return composer(n, where); }

    /* ---- Images -------------------------------------------------------------
       A screenshot is the most useful thing a reviewer can add after the
       sentence, "this is what I saw", and the reason it was not here already
       is that everything in this layer travels: through localStorage, through a
       whole-board POST, into everyone else's browser. So an image is downscaled
       to something a note can carry rather than stored as it arrived: a 4MB
       phone screenshot becomes about 120KB, which is a note with a picture in
       it rather than a picture with a note attached. */
    var SHOT_MAX_EDGE = 1200;
    var SHOT_QUALITY  = 0.72;
    var SHOTS_PER_NOTE = 3;
    var BOARD_CEILING = 3.2 * 1024 * 1024;   // where localStorage starts refusing

    function pickImage(n, then) {
      var inp = document.createElement('input');
      inp.type = 'file';
      inp.accept = 'image/*';
      inp.addEventListener('change', function () {
        if (inp.files && inp.files[0]) takeImage(n, inp.files[0], then);
      });
      inp.click();
    }

    function takeImage(n, file, then) {
      if (!file) return;
      n.shots = n.shots || [];
      if (n.shots.length >= SHOTS_PER_NOTE) {
        toast('Three images is as many as a note carries');
        return;
      }
      if (JSON.stringify(db).length > BOARD_CEILING) {
        toast('This board is full of images already. Clear some finished notes first');
        return;
      }
      var reader = new FileReader();
      reader.onload = function () {
        var img = new Image();
        img.onload = function () { keepShot(n, img, img.width, img.height, then); };
        img.onerror = function () { toast('That does not look like an image'); };
        img.src = reader.result;
      };
      reader.readAsDataURL(file);
    }

    /* The page itself as a picture, with the layer's own parts left out. A browser cannot photograph
       a page without asking to share the screen, so the page is drawn into an SVG instead: its
       stylesheets and fonts are copied in, so it looks as it does, and the SVG is read back as an
       image. Fails quietly (cb(null)): the note is kept without a picture rather than blocked. */
    function snapPage(cb, only) {
      var done = false;
      function finish(img, w, h) { if (!done) { done = true; cb(img, w, h); } }
      setTimeout(function () { finish(null); }, 9000);
      try {
        var w = window.innerWidth, h = window.innerHeight;
        // The marks (the drawing and the pins) go in too, so the picture shows what was marked. Their
        // positions are in the window's own coordinates, so they go over the page un-scrolled. The
        // cards, the toolbar and the tips are the layer's chrome and stay out.
        // Each pin goes where it is on screen now, not where its inline style says: the picture is of
        // what the reviewer sees, and the layer's own positions are relative to its stage.
        // Only the note being saved goes in: its own pin and marks, not every note on the page.
        var livePins = layer ? Array.prototype.slice.call(layer.querySelectorAll('.rv-pin')) : [];
        var pinAt = livePins.map(function (p) {
          if (only && p !== pinEls[only]) return null;
          var r = p.getBoundingClientRect();
          // Its middle, whatever size it is now: the stylesheet centres a pin on its left and top.
          return [r.left + r.width / 2, r.top + r.height / 2];
        });
        var marks = document.createElement('div');
        marks.setAttribute('style', 'position:absolute;left:0;top:0;width:' + w + 'px;height:' + h +
                           'px;pointer-events:none;overflow:hidden');
        var inkCopy = ink.cloneNode(true);
        // The drawing's own coordinates are the window's pixels in page mode, so its viewBox is the window.
        inkCopy.setAttribute('viewBox', '0 0 ' + w + ' ' + h);
        if (only) Array.prototype.slice.call(inkCopy.children).forEach(function (g, i) {
          if (ink.children[i] !== inkEls[only]) g.parentNode.removeChild(g);
        });
        inkCopy.setAttribute('style', 'position:absolute;left:0;top:0;width:' + w + 'px;height:' + h + 'px;overflow:visible');
        marks.appendChild(inkCopy);
        if (typeof layer !== 'undefined' && layer) {
          var pinCopy = layer.cloneNode(true);
          Array.prototype.slice.call(pinCopy.querySelectorAll('.rv-card, .rv-edge, .rv-tip, .rv-armbar, .rv-leader, .rv-drawer'))
            .forEach(function (x) { x.parentNode && x.parentNode.removeChild(x); });
          pinCopy.setAttribute('style', 'position:absolute;left:0;top:0;width:' + w + 'px;height:' + h + 'px;');
          Array.prototype.slice.call(pinCopy.querySelectorAll('.rv-pin')).forEach(function (p, i) {
            if (!pinAt[i]) { if (only) p.parentNode.removeChild(p); return; }
            // The entrance animation would start again inside the picture, at zero opacity: keep the pin as it is.
            p.classList.remove('rv-in');
            p.style.position = 'absolute';
            p.style.left = pinAt[i][0] + 'px';
            p.style.top = pinAt[i][1] + 'px';
            p.style.right = 'auto';
            p.style.bottom = 'auto';
          });
          marks.appendChild(pinCopy);
        }
        pictureOf(document, 0, marks).then(function (r) {
          if (r) finish(r.img, r.w, r.h); else finish(null);
        });
      } catch (e) { finish(null); }
    }

    /* One document as a picture: resolves {img, w, h}, or null when it cannot be drawn. `marks`, if
       given, goes over the page un-scrolled. Used for the page, and again for each frame inside it.

       FRAMES. An SVG drawn as an image loads nothing, so an <iframe> in it is an empty box: on a
       review site that shows its app inside a phone frame, that was the whole phone screen, and the
       picture showed everything but the thing the note was about. So each frame whose document this
       page can read (same origin) is drawn the same way, flattened to a PNG, and put in the frame's
       place as an <img> carrying the frame's own class, id and style, so the page's CSS puts it
       exactly where the frame was. A frame from another origin cannot be read and stays empty. */
    var FRAME_DEPTH = 3;

    /* ANIMATIONS, AT THEIR END. In the copy every animation starts again from its first frame, and
       the picture is that first frame. A screen that comes in the usual way, `animation: fade .3s
       both` from opacity 0, was drawn as nothing: one real app came out as a blank phone. So in
       the copy each animation takes no time and holds its last frame, which is what has been on
       screen since it finished. `none` would be wrong: a page that animates something to visible
       and leaves it there (`forwards`, from a hidden base style) would lose it. Transitions too. */
    var FROZEN = '\n*,*::before,*::after{animation-duration:0s!important;animation-delay:0s!important;' +
                 'animation-iteration-count:1!important;animation-fill-mode:both!important;' +
                 'transition:none!important}';
    function pictureOf(doc, depth, marks) {
      try {
        var win = doc.defaultView || window;
        var w = win.innerWidth, h = win.innerHeight;
        var sx = win.scrollX || 0, sy = win.scrollY || 0;
        var clone = doc.documentElement.cloneNode(true);
        // Before anything is taken out of the copy, while its frames still line up with the page's.
        var frames = depth < FRAME_DEPTH ? framesInto(doc, clone, depth) : Promise.resolve();
        Array.prototype.slice.call(clone.querySelectorAll(
          'script, [class*="sn-embed"], [class*="rv-"], link[rel="stylesheet"], style')).forEach(function (e) {
          e.parentNode && e.parentNode.removeChild(e);
        });
        // Comments out too. The copy is read back as XML, where a comment may not contain "--", and
        // HTML is happy to: one `<!-- run it with --frame phone -->` on the page and the whole picture
        // failed to load, quietly, every time.
        var tw = doc.createTreeWalker(clone, 128 /* NodeFilter.SHOW_COMMENT */, null, false);
        var comments = [];
        while (tw.nextNode()) comments.push(tw.currentNode);
        comments.forEach(function (c) { c.parentNode && c.parentNode.removeChild(c); });
        return Promise.all([cssOf(doc), frames]).then(function (got) {
          var style = doc.createElement('style');
          style.textContent = got[0] + FROZEN;
          var head = clone.querySelector('head');
          if (head) head.appendChild(style);
          clone.style.width = w + 'px';
          clone.style.height = h + 'px';
          clone.style.overflow = 'hidden';
          // On screen a body's background fills the window; in the copy it stops where the body
          // does. So the root gets the colour the window was painted with.
          var paint = bgOf(doc.documentElement, win) || (doc.body && bgOf(doc.body, win));
          if (paint) clone.style.backgroundColor = paint;
          // Only when the page is scrolled: a transform makes the body the box that fixed and
          // absolute things are placed in, and a body holding nothing but those is 0px tall, so an
          // app drawn as `position:fixed; inset:0` shrank to nothing.
          if ((sx || sy) && clone.querySelector('body')) clone.querySelector('body').style.transform =
            'translate(' + (-sx) + 'px,' + (-sy) + 'px)';
          if (marks) clone.appendChild(marks);
          var xhtml = new XMLSerializer().serializeToString(clone);
          var svg = '<svg xmlns="http://www.w3.org/2000/svg" width="' + w + '" height="' + h + '">' +
                    '<foreignObject width="100%" height="100%">' + xhtml + '</foreignObject></svg>';
          return new Promise(function (ok) {
            var img = new Image();
            img.onload = function () { ok({ img: img, w: w, h: h }); };
            img.onerror = function () { ok(null); };
            img.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg);
          });
        }).catch(function () { return null; });
      } catch (e) { return Promise.resolve(null); }
    }

    /* Every frame in `doc` that this page may read, drawn into its place in `clone`. Never rejects:
       a frame that cannot be drawn is left as it was. */
    function framesInto(doc, clone, depth) {
      var live = doc.querySelectorAll('iframe'), copies = clone.querySelectorAll('iframe');
      if (!live.length || live.length !== copies.length) return Promise.resolve();
      return Promise.all(Array.prototype.map.call(live, function (f, i) {
        var inner = null;
        try { inner = f.contentDocument; } catch (e) { /* another origin */ }
        if (!inner || !inner.documentElement || !f.clientWidth || !f.clientHeight) return null;
        return pictureOf(inner, depth + 1, null).then(function (r) {
          if (!r) return;
          var cv = doc.createElement('canvas');
          cv.width = r.w;
          cv.height = r.h;
          cv.getContext('2d').drawImage(r.img, 0, 0, r.w, r.h);
          var png = cv.toDataURL('image/png');          // throws where the browser taints it: left empty
          var copy = copies[i];
          var img = doc.createElement('img');
          ['class', 'id', 'style', 'width', 'height'].forEach(function (a) {
            if (copy.hasAttribute(a)) img.setAttribute(a, copy.getAttribute(a));
          });
          img.setAttribute('src', png);
          img.setAttribute('alt', '');
          // The frame's own size, whatever the page's CSS says about images.
          img.style.width = f.clientWidth + 'px';
          img.style.height = f.clientHeight + 'px';
          img.style.objectFit = 'fill';
          img.style.maxWidth = 'none';
          if (copy.parentNode) copy.parentNode.replaceChild(img, copy);
        }).catch(function () {});
      }));
    }

    function bgOf(e, win) {
      try {
        var c = win.getComputedStyle(e).backgroundColor;
        return (!c || c === 'transparent' || /rgba\(.*,\s*0\)$/.test(c)) ? '' : c;
      } catch (x) { return ''; }
    }

    /* The page's stylesheets as one piece of CSS, fonts inlined. */
    function cssOf(doc) {
      var sheets = Array.prototype.slice.call(doc.querySelectorAll('link[rel="stylesheet"]'));
      var inline = Array.prototype.map.call(doc.querySelectorAll('style'), function (x) { return x.textContent; });
      return Promise.all(sheets.map(function (l) {
        return fetch(l.href).then(function (r) { return r.text(); }).then(function (t) {
          return inlineFonts(t, l.href);
        }).catch(function () { return ''; });
      })).then(function (texts) { return texts.concat(inline).join('\n'); });
    }

    /* Fonts a picture needs, read once and kept as data: URLs (an SVG image cannot fetch them). */
    var fontCache = {};
    function inlineFonts(css, base) {
      var urls = [];
      css.replace(/url\((['"]?)([^'")]+\.woff2?)\1\)/g, function (m, q, u) { urls.push(u); return m; });
      return Promise.all(urls.map(function (u) {
        var abs = new URL(u, base).href;
        if (!fontCache[abs]) {
          fontCache[abs] = fetch(abs).then(function (r) { return r.blob(); }).then(function (b) {
            return new Promise(function (ok) {
              var fr = new FileReader();
              fr.onload = function () { ok(fr.result); };
              fr.readAsDataURL(b);
            });
          }).catch(function () { return null; });
        }
        return fontCache[abs].then(function (d) { return [u, d]; });
      })).then(function (pairs) {
        pairs.forEach(function (p) {
          if (p[1]) css = css.split("url(" + p[0] + ")").join("url(" + p[1] + ")");
          if (p[1]) css = css.split("url('" + p[0] + "')").join("url(" + p[1] + ")");
          if (p[1]) css = css.split('url("' + p[0] + '")').join("url(" + p[1] + ")");
        });
        return css;
      });
    }

    /* A new note in page mode gets the picture by itself. */
    function autoShot(n) {
      snapPage(function (img, w, h) {
        if (img) keepShot(n, img, w, h);
      }, n.id);
    }

    /* Downscale, flatten, encode, keep. Shared by the file picker, the paste
       handler and the screen capture, because `drawImage` does not care whether
       it is handed an <img> or a <video> and neither should this. */
    function keepShot(n, source, w, h, then) {
      var scale = Math.min(1, SHOT_MAX_EDGE / Math.max(w, h));
      var cv = document.createElement('canvas');
      cv.width = Math.max(1, Math.round(w * scale));
      cv.height = Math.max(1, Math.round(h * scale));
      var cx = cv.getContext('2d');
      // On white: a screenshot with transparency in it turns black as a JPEG.
      cx.fillStyle = '#fff';
      cx.fillRect(0, 0, cv.width, cv.height);
      cx.drawImage(source, 0, 0, cv.width, cv.height);
      var data;
      try { data = cv.toDataURL('image/jpeg', SHOT_QUALITY); }
      catch (e) { toast('That image could not be read'); return; }
      n.shots = n.shots || [];
      n.shots.push(data);
      n.updated = Date.now();
      save();
      if (then) then();
      render();
    }

    /* ---- taking the picture, rather than being handed one -------------------

       WHY THE BROWSER HAS TO ASK. A page cannot screenshot itself: there is no
       API for it, and that is deliberate, because a page that could would read
       every other tab you have open. `getDisplayMedia` is the only real route
       and it always shows the browser's own picker. So this is a BUTTON and
       never automatic.

       That is the framed harness. On a real page (PAGE) a new note gets its
       picture from pictureOf() instead, by itself, and this button is not
       offered. site/privacy.html and the guides describe that one.

       The alternative rejected HERE was a DOM re-render (html2canvas and friends).
       It needs a dependency this layer does not have, and worse, it re-renders
       rather than captures: fonts, shadows, <canvas>, video and cross-origin
       frames all come out wrong. On a tool whose whole job is "look at what I
       am seeing", a picture that quietly disagrees with the screen is more
       dangerous than no picture, because it can show the bug as absent. */

    function canShoot() {
      // In page mode every new note already has its picture (autoShot), so the screen-share prompt is
      // not offered: it asked to share the whole screen, which is not what anyone meant.
      if (PAGE) return false;
      return !!(navigator.mediaDevices && navigator.mediaDevices.getDisplayMedia);
    }

    /* The layer's own furniture, hidden while the frame is grabbed. The MARKS
       stay: a screenshot with the pin still on it says where to look, which is
       the entire point. It is the composer sitting over the page that nobody
       wants in the picture. */
    function shootingChrome(on) {
      var root = document.documentElement;
      if (on) root.classList.add('rv-shooting');
      else root.classList.remove('rv-shooting');
    }

    function shootScreen(n, then) {
      if (!canShoot()) return;
      n.shots = n.shots || [];
      if (n.shots.length >= SHOTS_PER_NOTE) {
        toast('Three images is as many as a note carries');
        return;
      }
      if (JSON.stringify(db).length > BOARD_CEILING) {
        toast('This board is full of images already. Clear some finished notes first');
        return;
      }
      navigator.mediaDevices.getDisplayMedia({
        audio: false,
        // Chrome puts this tab at the top of the picker, which is nearly always
        // what somebody reviewing this page meant. Everywhere else it is an
        // unknown key in an options object, which is ignored.
        preferCurrentTab: true,
        video: { displaySurface: 'browser' }
      }).then(function (stream) { grabFrame(stream, n, then); },
              function (err) {
        // Cancelling the picker is an answer, not a fault. Saying "that failed"
        // to somebody who just pressed Cancel is how a tool feels broken.
        if (err && (err.name === 'NotAllowedError' || err.name === 'AbortError')) return;
        toast('This browser would not share the screen');
      });
    }

    function grabFrame(stream, n, then) {
      var v = document.createElement('video');
      v.muted = true;
      v.playsInline = true;
      var over = false;
      function stop() { (stream.getTracks() || []).forEach(function (t) { t.stop(); }); }
      function give(msg) {
        if (over) return;
        over = true;
        shootingChrome(false);
        stop();
        if (msg) toast(msg);
      }
      // Whatever happens, the camera goes off and the furniture comes back. A
      // capture that half fails must not leave the reviewer looking at a page
      // with no toolbar and a browser still saying it is being shared.
      setTimeout(function () { give('The screen could not be captured'); }, 8000);
      v.onerror = function () { give('The screen could not be captured'); };
      v.onloadedmetadata = function () {
        var playing = v.play();
        (playing && playing.then ? playing : { then: function (f) { f(); } }).then(function () {
          shootingChrome(true);
          // Two frames and a tick: hiding our own furniture is a repaint, and
          // the capture stream is a frame or two behind the page. Grabbing
          // immediately gets the composer we just hid.
          var soon = window.requestAnimationFrame ||
                     function (f) { return setTimeout(f, 16); };
          soon(function () { soon(function () { setTimeout(function () {
            if (over) return;
            var w = v.videoWidth, h = v.videoHeight;
            if (!w || !h) { give('The screen could not be captured'); return; }
            var frame = v;
            over = true;
            // Draw BEFORE the tracks stop, restore after: a stopped track
            // blanks the element on some browsers.
            try { keepShot(n, frame, w, h, then); }
            finally { shootingChrome(false); stop(); }
          }, 140); }); });
        }, function () { give('The screen could not be captured'); });
      };
      try { v.srcObject = stream; }
      catch (e) { give('The screen could not be captured'); }
    }

    /* Full size, over everything, on the same modal the questions use. */
    function showImage(src) {
      dialog.innerHTML = '';
      dialog.classList.add('rv-lightbox');
      var img = document.createElement('img');
      img.src = src;
      img.alt = 'Attached image';
      dialog.appendChild(img);
      var row = el('div', 'rv-dialog-actions');
      var close = el('button', 'rv-mini', 'Close');
      close.type = 'button';
      close.addEventListener('click', function () { closeAsk(false); });
      row.appendChild(close);
      dialog.appendChild(row);
      askYes = null;
      modal.classList.add('open');
      setTimeout(function () { close.focus(); }, 60);
    }

    function tagPicker(n, onChange) {
      var wrap = el('div', 'rv-tag-pick');
      var list = tags();
      list.forEach(function (t) {
        var chip = tagChip(t.id, n.tag === t.id);
        chip.setAttribute('role', 'button');
        chip.title = 'Label this ' + t.name.toLowerCase();
        chip.addEventListener('click', function () {
          // Clicking the one already on takes it off: a label is optional.
          n.tag = (n.tag === t.id) ? '' : t.id;
          n.updated = Date.now();
          saveSoon();
          Array.prototype.forEach.call(wrap.children, function (c, i) {
            c.classList.toggle('on', list[i].id === n.tag);
          });
          if (onChange) onChange();
        });
        wrap.appendChild(chip);
      });
      return wrap;
    }

    /* What is attached, at a size you can tell one screenshot from another at.
       Clicking one opens it properly, a 60px thumbnail is a reminder that
       there is a picture, not the picture. */
    function shotStrip(n) {
      var strip = el('div', 'rv-shots rv-shots-read');
      (n.shots || []).forEach(function (src) {
        var b = el('button', 'rv-shot');
        b.type = 'button';
        tipFor(b, 'Open this image');
        var img = document.createElement('img');
        img.src = src;
        img.alt = 'Attached image';
        b.appendChild(img);
        b.addEventListener('click', function (e) { e.stopPropagation(); showImage(src); });
        strip.appendChild(b);
      });
      return strip;
    }

    /* ---- Who said it ---------------------------------------------------------
       A name in a byline is read; a face is recognised. There are no accounts
       here and there is not going to be an avatar upload, so the picture is
       made out of the only thing we have, the name itself: initials, and a hue
       taken from the letters, so the same person is the same colour on every
       note, in everybody's browser, with nothing stored and nothing fetched.

       Two reviewers whose names collide on the hue is a thing that can happen
       and costs nothing: the initials are still different, and the name is
       still written beside it wherever there is room. */
    var AVATAR_HUES = [262, 210, 152, 28, 340, 190, 46, 108, 320, 8];

    function avatar(name, size) {
      var who = (name || '').trim();
      var a = el('span', 'rv-avatar' + (size ? ' ' + size : ''));
      if (!who) {
        a.classList.add('nobody');
        a.textContent = '?';
        a.setAttribute('aria-hidden', 'true');
        return a;
      }
      var sum = 0;
      for (var i = 0; i < who.length; i++) sum = (sum * 31 + who.charCodeAt(i)) % 9973;
      var hue = AVATAR_HUES[sum % AVATAR_HUES.length];
      a.style.background = 'linear-gradient(150deg, hsl(' + hue + ' 62% 58%), hsl(' +
                           ((hue + 24) % 360) + ' 58% 44%))';
      var bits = who.split(/[\s-]+/).filter(Boolean);
      a.textContent = (bits.length > 1 ? bits[0][0] + bits[1][0] : who.slice(0, 2)).toUpperCase();
      a.title = who;
      return a;
    }

    /* The face OR the name, not both. They were side by side, which is the same
       information twice in a row that has ten words of room, the initials are
       the name, and the whole name is on the avatar's tooltip for the times two
       people in a review share them. */
    function stampRow(n) {
      var d = el('div', 'rv-stamp');
      d.appendChild(avatar(n.by));
      /* Where there are accounts, a name nobody signed in to is only a name
         somebody typed, and the team should be able to tell. */
      if (ACCOUNT && n.by && !n.account) {
        var g = el('span', 'rv-guest', 'guest');
        g.title = n.by + ' was not signed in';
        d.appendChild(g);
        d.appendChild(document.createTextNode(' · '));
      }
      if (n.kind === 'decision') {
        var dk = el('b', null, 'Decision');
        dk.style.color = 'var(--rv-decision)';
        d.appendChild(dk);
        d.appendChild(document.createTextNode(' · '));
      }
      d.appendChild(document.createTextNode(new Date(n.created)
        .toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })));
      if (n.issue && n.issue.ref) {
        d.appendChild(issueChip(n));
      } else if (typeof adapter.createIssue === 'function' && n.kind !== 'decision' &&
                 n.status !== 'done' && n.status !== 'archived') {
        d.appendChild(issueButton(n));
      }
      return d;
    }

    /* The button that turns a note into a ticket. Labelled, and where a
       thumb or a pointer finishes reading the card, not one icon among six. */
    function issueButton(n) {
      var busy = !!(n.issue && n.issue.busy);
      var b = el('button', 'rv-issue-go');
      b.type = 'button';
      b.innerHTML = svg('issue');
      b.appendChild(el('span', null, busy ? 'Sending…' : 'Create issue'));
      b.disabled = busy;
      b.setAttribute('aria-label', 'Create an issue from this note');
      var open = (conns.list || []).filter(function (c) {
        return c.role === 'issues' && c.state !== 'stopped' && c.state !== 'paused';
      });
      var to = open.length === 1 ? open[0].kind
             : open.some(function (c) { return c.kind === db.prefs.issueTo; }) ? db.prefs.issueTo : '';
      tipFor(b, to ? 'Create an issue in ' + (CONN_NAME[to] || to)
                   : open.length > 1 ? 'Create an issue, and pick where' : 'Create an issue from this note');
      b.addEventListener('click', function (e) { e.stopPropagation(); raiseIssue(n); });
      return b;
    }

    /* The reference, once a note has become a ticket somewhere. Small, and a
       link when the connector gave one, because the next question after "did
       this get raised?" is always "where is it?". */
    /* A ticket link arrives from whatever filed the work, through the store, and
       lands as an href on everybody's screen. The store checks it against its
       own list of trackers; this is the second half, so an older store still
       cannot put a `javascript:` URL under the reviewer's cursor. */
    function safeHref(u) {
      return (typeof u === 'string' && /^https:\/\/[^\s]+$/i.test(u)) ? u : '';
    }

    /* Whether anything is there to file a waiting note: a tracker that is
       working, and is the one the note is for if it names one. Unknown (not
       asked yet, or the store did not answer) counts as yes, so a chip does not
       cry wolf on a guess. */
    function canFile(to) {
      if (!conns.list) return !!SYNC_URL;
      return conns.list.some(function (c) {
        return c.role === 'issues' && (!to || c.kind === to) &&
               c.state !== 'stopped' && c.state !== 'paused';
      });
    }

    /* What whoever closed the note said they did, sent with the done leg
       (`reply` on POST …/notes/<id>/done), so a reviewer reads the answer
       where they asked the question. Text only, never HTML. Only while the
       note is done: a reopened note's reply is no longer true. */
    function replyOf(n) {
      var iss = n.issue;
      if (!iss || iss.state !== 'done' || typeof iss.reply !== 'string') return '';
      return iss.reply.trim();
    }

    function replyLine(n) {
      var d = el('div', 'rv-reply');
      var who = n.issue.closedBy;
      d.appendChild(el('b', null, 'Done' + (who && who !== 'connector' ? ', ' + who + ' says' : '')));
      d.appendChild(el('span', null, replyOf(n)));
      return d;
    }

    function issueChip(n) {
      var href = safeHref(n.issue.url);
      var waiting = n.issue.state === 'requested' || n.issue.state === 'claimed';
      var stuck = waiting && !canFile(n.issue.to);
      var c = el(href ? 'a' : (stuck ? 'button' : 'span'), 'rv-issue-chip');
      c.innerHTML = svg('issue');
      c.setAttribute('data-ref', n.issue.ref);
      var name = n.issue.to ? (CONN_NAME[n.issue.to] || n.issue.to) : '';
      c.appendChild(document.createTextNode(!waiting ? n.issue.ref
        : stuck ? (name ? 'Waiting for ' + name : 'Not sent yet')
        : (name ? 'Sending to ' + name : 'Sending…')));
      if (stuck) {
        /* Nothing will file it, so the chip is the way out: what is going on,
           where to fix it, and taking the request back. */
        c.type = 'button';
        c.classList.add('waiting', 'stuck');
        tipFor(c, (name || 'No tracker') + ' is not taking notes right now. Click for what to do.');
        c.addEventListener('click', function (e) {
          e.stopPropagation();
          ask({
            title: 'This note has not been sent',
            body: (name ? name + ' is not running or is paused' : 'No tracker is connected to this board') +
                  ', so nothing has filed it. It is filed as soon as one is, or you can take the ' +
                  'request back.',
            cancel: 'Close',
            choices: [
              { label: 'Connected tools', onPick: showConnections },
              { label: 'Take it back', onPick: function () {
                  if (!n.issue || n.issue.state !== 'requested') { toast('Too late, it is being filed'); return; }
                  n.issue = null;
                  n.updated = Date.now();
                  save();
                  render();
                  toast('Note ' + numberOf(n) + ' is no longer waiting to be sent');
                } }
            ]
          });
        });
      } else if (waiting) {
        c.classList.add('waiting');
        tipFor(c, 'Waiting for the tracker to file it. If this stays, see Settings, Connected tools.');
      }
      if (href) {
        c.href = href;
        c.target = '_blank';
        c.rel = 'noopener';
        tipFor(c, 'Open ' + n.issue.ref);
      }
      return c;
    }

    function agreeRow(n) {
      if (n.agreed.length) {
        var done = el('div', 'rv-agreed', '✓ ' + agreedLine(n));
        if (!iAgreed(n)) {
          var add = el('button', 'rv-mini', 'Agree too');
          add.type = 'button';
          add.style.marginLeft = 'auto';
          add.addEventListener('click', function (e) { e.stopPropagation(); agree(n); });
          done.appendChild(add);
        }
        return done;
      }
      var row = el('div', 'rv-actions');
      row.appendChild(el('span', 'rv-hint', 'Not signed off yet'));
      var btn = el('button', 'rv-mini', 'Agree');
      btn.type = 'button';
      btn.addEventListener('click', function (e) { e.stopPropagation(); agree(n); });
      row.appendChild(btn);
      return row;
    }

    /* ---- The tools on a note -----------------------------------------------
       One registry, used by the card and by the drawer row, in the order the
       reviewer asked for. It used to be two hand-written lists that had to be
       kept in step, they had already drifted: the row could jump to a note and
       the card could flip sides, and neither could do the other's trick.

       `where` is not decoration. Jumping to a note from the card you are
       already reading it on does nothing, and flipping a card to the other side
       means nothing in a list, so each tool says where it makes sense, and the
       settings only offer it there.

       `swap` is off by default now. Cards can be dragged anywhere on the stage
       and the drag is remembered on the note, so a button that mirrors it to
       the other gutter is a worse version of something better, but it is still
       here, for anyone who liked it. */
    var TOOL_SPECS = [
      { id: 'check', label: 'Done', where: 'card row', icon: 'check',
        build: function (n, where, row) {
          return iconBtn('check', n.status === 'done' ? 'Reopen' : 'Mark done',
            function () {
              if (where === 'row') setStatusFromRow(n, row, n.status === 'done' ? 'open' : 'done');
              else setStatus(n, n.status === 'done' ? 'open' : 'done');
            }, n.status === 'done');
        } },
      { id: 'pencil', label: 'Edit', where: 'card row', icon: 'pencil',
        build: function (n) {
          return iconBtn('pencil', 'Edit', function () { editing = n.id; render(); focusEditor(); });
        } },
      { id: 'flag', label: 'Log as a decision', where: 'card row', icon: 'flag',
        build: function (n) {
          return iconBtn('flag',
            n.kind === 'decision' ? 'Back to an ordinary note' : 'Log as a decision (never cleared)',
            function () { toggleDecision(n); }, false, n.kind === 'decision');
        } },
      /* THE POINT OF ALL OF THIS.
         A note is worth writing because somebody is going to fix the thing it
         is about, and the gap between the two is where review notes go to die,
         a screenshot in a thread, a list nobody opens again. This button is the
         seam: the host supplies `createIssue` and a note becomes a real ticket
         in whatever the work is actually tracked in.

         With nothing wired up it says so rather than pretending. Once a note
         has been raised it carries the reference, and the button becomes the
         way back to it. */
      /* On the card it is the labelled button at the bottom right (stampRow),
         because it is the point of the whole thing; here it is for the list. */
      { id: 'issue', label: 'Create an issue', where: 'row', icon: 'issue',
        build: function (n) {
          if (n.issue && n.issue.ref) {
            return iconBtn('issue', 'Raised as ' + n.issue.ref +
                           (n.issue.url ? ', open it' : ''),
              function () { openIssue(n); }, true);
          }
          return iconBtn('issue', 'Create an issue from this note', function () { raiseIssue(n); });
        } },
      { id: 'archive', label: 'Archive', where: 'card row', icon: 'archive',
        build: function (n, where, row) {
          if (n.kind === 'decision') return null;     // the one kind meant to last
          return iconBtn('archive', 'Archive, hides the pin, keeps the note',
            function () {
              if (where === 'row') setStatusFromRow(n, row, 'archived');
              else setStatus(n, 'archived');
            });
        } },
      { id: 'bin', label: 'Delete for good', where: 'card row', icon: 'bin',
        build: function (n) {
          return iconBtn('bin', 'Delete for good', function () { destroy(n); }, false, false, true);
        } }
    ];

    function toolSpec(id) {
      for (var i = 0; i < TOOL_SPECS.length; i++) if (TOOL_SPECS[i].id === id) return TOOL_SPECS[i];
      return null;
    }

    /* The row of icons on a note, wherever it is being shown. Host `actions`
       come after the built-in ones: they are the connector hook, they are not
       this layer's to reorder, and a host that added one meant it to be there. */
    function toolRow(n, where, row) {
      var tools = el('div', 'rv-card-tools');
      (db.prefs.tools || DEFAULT_TOOLS).forEach(function (id) {
        var spec = toolSpec(id);
        if (!spec || spec.where.indexOf(where) < 0) return;
        var b = spec.build(n, where, row);
        if (b) tools.appendChild(b);
      });
      if (where === 'row') {
        // The archived have two verbs and neither is in the list: put it back,
        // or be rid of it. Everything else would act on a note nobody can see.
        if (n.status === 'archived') {
          tools.innerHTML = '';
          tools.appendChild(iconBtn('undo', 'Restore', function () { setStatusFromRow(n, row, 'open'); }));
          tools.appendChild(iconBtn('bin', 'Delete for good', function () { destroy(n); }, false, false, true));
          return tools;
        }
      }
      actionBtns(n, tools);
      return tools;
    }

    function actionBtns(note, tools) {
      ACTIONS.forEach(function (a) {
        var pick = function (v) { return typeof v === 'function' ? v(note) : v; };
        var b = iconBtn(a.icon, pick(a.title) || '', function () { a.onClick(note); }, !!pick(a.on));
        if (pick(a.disabled)) b.disabled = true;
        tools.appendChild(b);
      });
    }

    function iconBtn(name, title, fn, on, dec, danger) {
      var b = el('button', 'rv-icon' + (on ? ' on' : '') + (dec ? ' dec' : '') +
                           (danger ? ' danger' : ''));
      b.type = 'button';
      // The layer's own tooltip, for the same reason the rail has one: a native
      // one arrives late, at the pointer, in a font from somewhere else.
      tipFor(b, title);
      b.innerHTML = svg(name);
      b.addEventListener('click', function (e) { e.stopPropagation(); fn(); });
      return b;
    }

    /* ---- Moving and resizing a card ----------------------------------------
       A card is parked beside its pin automatically, which is right up until it
       is sitting over the one thing the reviewer is trying to look at. So a card
       can be dragged out of the way, and pulled bigger when a note outgrows the
       five lines it is clamped to.

       BOTH ARE STORED ON THE NOTE, and therefore shared, exactly as `side`
       already is. A reviewer who drags a card off the thing it obscures is
       saying something about the note, not about their own window.

       What is stored is a NUDGE, not a position. The offset is measured from the
       device edge on the card's own side and from the pin's own height, so a
       moved card still follows its pin when the app scrolls, and still lands
       correctly when the phone is drawn at a different scale or the window is a
       different size. An absolute position would be right once and wrong on
       every other screen it was opened on.
    */

    var dragId = null;                 // the card the pointer owns right now
    var MIN_CARD = { w: 190, h: 110 };
    /* A card stays WHOLLY on the stage, dragged or resized. Letting it hang
       off the edge buys nothing, "move it out of the way" means put it
       somewhere else on the page, not off the page, and it costs two things:
       a card you cannot read, and a card whose head you cannot reach to
       double-click back. The stage is the whole page width, so there is always
       somewhere to put it. */
    function fitLeft(x, w, b) { return clamp(x, b.x0, Math.max(b.x0, b.x1 - w)); }

    /* WHERE A CARD IS ALLOWED TO BE.

       All notes does not close itself when a note is clicked, so a card clamped
       to the stage alone would be parked underneath it, which is the same as
       not showing it. The panel can be docked to any of three edges now, so
       this is measured rather than assumed: whichever edge it is on, that much
       of the stage is spoken for.

       If obeying it would leave less room than a card is wide, a narrow window
       with the panel open, the whole stage is handed back. Half a card in the
       clear beats no card at all, and the panel is one keypress from closed. */
    function cardBounds(stageR) {
      var b = { x0: 0, x1: stageR.width, y1: stageR.height };

      /* The toolbar's strip, wherever the host has put it. Measured off this
         layer's OWN buttons rather than off the rail, because the rail is the
         harness's furniture and this file does not know it exists, but the
         buttons in it are ours, and where they are is where it is. Parked
         off-screen it costs nothing, which is exactly right: a toolbar that is
         not there is not in the way. */
      var t = btnAdd.getBoundingClientRect();
      var t2 = btnList.getBoundingClientRect();
      if (t.width) {
        var tl = Math.min(t.left, t2.left) - stageR.left - 10;
        var tr = Math.max(t.right, t2.right) - stageR.left + 10;
        var tt = Math.min(t.top, t2.top) - stageR.top - 10;
        var tb = Math.max(t.bottom, t2.bottom) - stageR.top + 10;
        // Only the edge it is actually against: a toolbar along the top does
        // not narrow the page, and one down the side does not shorten it.
        if (tr > 0 && tl < stageR.width) {
          if (tl <= 0) b.x0 = Math.max(b.x0, tr);
          else if (tr >= stageR.width) b.x1 = Math.min(b.x1, tl);
          else if (tb >= stageR.height) b.y1 = Math.min(b.y1, tt);
        }
      }

      if (drawer.classList.contains('open')) {
        var d = drawer.getBoundingClientRect();
        var dock = db.prefs.panel;
        if (dock === 'left')        b.x0 = Math.max(b.x0, d.right - stageR.left);
        else if (dock === 'bottom') b.y1 = Math.min(b.y1, d.top - stageR.top);
        else                        b.x1 = Math.min(b.x1, d.left - stageR.left);
      }

      /* Obeying all of that can leave less room than a card is wide, a narrow
         window with the panel open. Half a card in the clear beats no card at
         all, and both panels are one keypress from gone. */
      if (b.x1 - b.x0 < CARD_W + 24) { b.x0 = 0; b.x1 = stageR.width; }
      if (b.y1 < 200) b.y1 = stageR.height;
      return b;
    }

    function clamp(v, lo, hi) { return v < lo ? lo : (v > hi ? hi : v); }

    /* The edge a card's offset is measured from: the near side of the device. */
    function cardAnchorX(n, devR, stageR) {
      return (n.side === 'left' ? devR.left : devR.right) - stageR.left;
    }

    function wireCard(n, c) {
      /* Drag from anywhere on the card that is not a control and is not the
         note's own text, because "press and hold it and move it" should not
         require hunting for a handle first.

         THE TEXT IS EXCLUDED ON PURPOSE. Dragging and selecting are the same
         gesture, and a card whose words cannot be selected is a card whose
         words cannot be copied into the thing you are about to go and fix. The
         head is the advertised grip, it wears `cursor: grab` and it always has
         the number and the gap beside it, whatever else is on the card. */
      c.addEventListener('pointerdown', function (ev) {
        if (ev.button !== 0) return;
        var t = ev.target;
        if (t.closest && t.closest('button, textarea, input, select, a, .rv-grip, .rv-card-text')) return;
        beginDrag(n, c, ev, 'move');
      });

      /* Put it back. Discoverable because the head says so, and it is the only
         way out of a card dragged somewhere silly. */
      c.addEventListener('dblclick', function (ev) {
        if (ev.target.closest && ev.target.closest('button, textarea, input')) return;
        if (!n.pos && !n.size) return;
        n.pos = null;
        n.size = null;
        n.updated = Date.now();
        save();
        render();
      });

      var grip = el('div', 'rv-grip');
      grip.title = 'Drag to resize';
      grip.addEventListener('pointerdown', function (ev) {
        if (ev.button !== 0) return;
        beginDrag(n, c, ev, 'size');
      });
      c.appendChild(grip);
    }

    function beginDrag(n, c, ev, mode) {
      var stageR = stage.getBoundingClientRect();
      var startX = ev.clientX, startY = ev.clientY;
      var startL = parseFloat(c.style.left || '0');
      var startT = parseFloat(c.style.top  || '0');
      var startW = c.offsetWidth, startH = c.offsetHeight;
      var live = false;

      function move(e2) {
        var dx = e2.clientX - startX, dy = e2.clientY - startY;
        if (!live) {
          // Under the threshold this is still a click, and letting it through
          // is what keeps every button and the text toggle working.
          if (Math.abs(dx) < 4 && Math.abs(dy) < 4) return;
          live = true;
          dragId = n.id;
          c.classList.add('rv-busy');
          // Captured only now, so a plain click never has its target changed
          // out from under it.
          try { c.setPointerCapture(ev.pointerId); } catch (e) {}
        }
        e2.preventDefault();
        if (mode === 'move') {
          // By the card's own width, not just its left edge: a 420px card whose
          // LEFT is on the stage can still be three quarters off it.
          c.style.left = fitLeft(startL + dx, startW, cardBounds(stageR)) + 'px';
          c.style.top  = clamp(startT + dy, 0, Math.max(0, stageR.height - 44)) + 'px';
        } else {
          c.classList.add('rv-sized');
          // The corner stops at the edge of the stage rather than dragging the
          // card off it. Grow it from further left if you want it wider still.
          var room = Math.max(MIN_CARD.w, cardBounds(stageR).x1 - startL - 12);
          c.style.width  = clamp(startW + dx, MIN_CARD.w, room) + 'px';
          c.style.height = Math.max(MIN_CARD.h, startH + dy) + 'px';
        }
        drawLeaders();
      }

      function up() {
        document.removeEventListener('pointermove', move);
        document.removeEventListener('pointerup', up);
        document.removeEventListener('pointercancel', up);
        if (!live) return;                       // it was a click after all
        c.classList.remove('rv-busy');
        dragId = null;
        var devR = device.getBoundingClientRect();
        var sR   = stage.getBoundingClientRect();
        if (mode === 'move') {
          n.pos = {
            dx: Math.round(parseFloat(c.style.left || '0') - cardAnchorX(n, devR, sR)),
            dy: Math.round(parseFloat(c.style.top  || '0') - parseFloat(c.dataset.anchor || '0'))
          };
        } else {
          n.size = { w: Math.round(c.offsetWidth), h: Math.round(c.offsetHeight) };
        }
        n.updated = Date.now();
        save();
        position();
      }

      document.addEventListener('pointermove', move);
      document.addEventListener('pointerup', up);
      document.addEventListener('pointercancel', up);
    }

    /* ---- Placing ---------------------------------------------------------- */
    /*
       Pins are placed in the app's own coordinate space (the layer is a child of
       the scaled device, so px in = px on the glass). Cards are NOT: they are
       plain unscaled DOM in the stage, positioned from measured rectangles, so
       text in a card is always 12.5px however small the phone has been drawn.
    */

    function position() {
      if (!shown()) { leaders.innerHTML = ''; return; }

      // Pins live inside the host's transform, so they need its inverse to stay
      // legible when the phone is drawn small. Measured rather than agreed, so
      // the host can scale however it likes without telling this layer.
      var vpR = viewport.getBoundingClientRect();
      if (vpR.width) {
        document.documentElement.style.setProperty('--rv-pin-scale', (APP_W / vpR.width).toFixed(4));
      }

      var top = scrollTopNow();
      var list = onScreen();
      offAbove = []; offBelow = [];

      // One transform per note moves its whole drawing with the content, using
      // the very same offset the pin uses, so a mark and its pin can never
      // drift apart.
      list.forEach(function (n) {
        var g = inkEls[n.id];
        if (!g) return;
        if (PAGE && n.page) {
          g.removeAttribute('transform');
          (g.rvPaths || []).forEach(function (pr) { pr[0].setAttribute('d', strokePath(pr[1], n)); });
          return;
        }
        var dy = n.fixed ? 0 : (n.sy - top);
        g.setAttribute('transform', 'translate(0,' + dy.toFixed(1) + ')');
      });

      list.forEach(function (n) {
        var e = pinEls[n.id];
        if (!e) return;
        var y = projectY(n, top);
        if (y < 10 || y > APP_H - 10) {
          e.style.display = 'none';
          (y < 10 ? offAbove : offBelow).push(n);
        } else {
          e.style.display = '';
          e.style.left = ((PAGE && n.page) ? pinView(n).x : n.x * APP_W) + 'px';
          e.style.top  = y + 'px';
        }
      });

      edgeUp.classList.toggle('on', offAbove.length > 0);
      edgeDown.classList.toggle('on', offBelow.length > 0);
      edgeUp.lastElementChild.textContent   = offAbove.length;
      edgeDown.lastElementChild.textContent = offBelow.length;

      if (!cardsMode()) { leaders.innerHTML = ''; return; }

      var stageR = stage.getBoundingClientRect();
      var devR   = device.getBoundingClientRect();
      var bounds = cardBounds(stageR);
      var lastB  = { left: 12, right: 12 };
      var maxB   = 0;

      // Sorted by where the pin actually is now, so the cards read top to bottom
      // in the order the eye meets them.
      list.slice().sort(function (a, b) { return projectY(a, top) - projectY(b, top); })
        .forEach(function (n) {
          var e = cardEls[n.id];
          if (!e) return;
          var y = projectY(n, top);
          if (y < 10 || y > APP_H - 10) { e.style.display = 'none'; return; }
          e.style.display = '';

          var anchorY = (vpR.top - stageR.top) + (y / APP_H) * vpR.height;
          e.dataset.anchor = anchorY;
          // Where the pin actually is, in the stage's coordinates.
          var pinX = (vpR.left - stageR.left) +
                     ((PAGE && n.page) ? pinView(n).x * (vpR.width / APP_W) : n.x * vpR.width);
          e.dataset.anchorX = pinX;

          // Being dragged: the pointer owns where it is, not this.
          if (dragId === n.id) { maxB = Math.max(maxB, e.offsetTop + e.offsetHeight + 10); return; }

          if (n.pos) {
            /* Placed by hand, so it leaves the automatic column entirely: it
               is neither pushed down by the cards above it nor pushes the ones
               below. Moving one card must not shuffle the rest.

               Clamped again here, not only while dragging: the offset was
               chosen on somebody's window and is being applied to yours, which
               may be narrower. Off the stage it would be unreachable. */
            var mw = e.offsetWidth || CARD_W;
            var mx = fitLeft(cardAnchorX(n, devR, stageR) + n.pos.dx, mw, bounds);
            var my = clamp(anchorY + n.pos.dy, 0, Math.max(0, bounds.y1 - e.offsetHeight - 8));
            e.style.left = Math.round(mx) + 'px';
            e.style.top  = Math.round(my) + 'px';
            maxB = Math.max(maxB, my + e.offsetHeight + 10);
            return;
          }

          // Measured, not CARD_W: a card pulled wider must still sit flush to
          // the rail on the left-hand side rather than hanging off it.
          var cw = e.offsetWidth || CARD_W;
          var x;

          if (CARD_AT === 'anchor') {
            /* Beside its own pin, on whichever side it fits. Only one card is
               open at a time, so there is no column to keep tidy, it just has
               to be next to the thing it is about.

               BESIDE THE DRAWING, not only the pin. A drawing's pin sits off
               its top-right corner, so a card with no room on the right used
               to flip to 22px left of the pin, which is squarely on top of the
               circle it was about. It clears the whole mark instead, and only
               falls back to the pin when there is no room on that side either. */
            var mx0 = pinX, mx1 = pinX;
            (n.strokes || []).forEach(function (s) {
              var b = bbox(s);
              mx0 = Math.min(mx0, (vpR.left - stageR.left) + b.x * vpR.width);
              mx1 = Math.max(mx1, (vpR.left - stageR.left) + (b.x + b.w) * vpR.width);
            });
            /* BESIDE THE ELEMENT, too, not only the pin. On a real page the pin
               is usually in the middle of a paragraph or a headline, and a card
               22px to its right was sitting on the rest of the sentence it was
               about. The note remembers the element's size and where in it the
               pin went, which is enough to find its edges again: the card goes
               past the right edge, else the left, else under it, else over it,
               and only if none of those fit does it fall back to the pin. */
            var ch = e.offsetHeight || 120;
            var t = n.target, s = vpR.width / APP_W;
            if (t && t.w && t.h) {
              var ex0 = pinX - (t.ox || 0) * t.w * s, ey0 = anchorY - (t.oy || 0) * t.h * s;
              var ex1 = ex0 + t.w * s, ey1 = ey0 + t.h * s;
              mx0 = Math.min(mx0, ex0); mx1 = Math.max(mx1, ex1);
            }
            var fitsX = function (v) { return v >= bounds.x0 + 12 && v + cw <= bounds.x1 - 12; };
            var fitsY = function (v) { return v >= 8 && v + ch <= bounds.y1 - 8; };
            var ty = clamp(anchorY - 16, 8, Math.max(8, bounds.y1 - ch - 8));
            var at = 'right';
            if (fitsX(mx1 + 22)) x = mx1 + 22;
            else if (fitsX(mx0 - 22 - cw)) { x = mx0 - 22 - cw; at = 'left'; }
            else if (t && t.h && fitsY(ey1 + 12)) { x = pinX - 24; ty = ey1 + 12; at = 'below'; }
            else if (t && t.h && fitsY(ey0 - 12 - ch)) { x = pinX - 24; ty = ey0 - 12 - ch; at = 'above'; }
            else { at = fitsX(pinX + 22) ? 'pin-right' : 'pin-left'; x = at === 'pin-right' ? pinX + 22 : pinX - 22 - cw; }
            /* For the leader: which side the card went, and the box it went
               round, so the line can stop at the element's edge instead of
               striking through its words to reach the pin. */
            e.dataset.at = at;
            e.dataset.box = (t && t.w && t.h && at.indexOf('pin') < 0 && !(n.strokes && n.strokes.length))
              ? [ex0, ey0, ex1, ey1].map(Math.round).join(',') : '';
            e.style.left = Math.round(fitLeft(x, cw, bounds)) + 'px';
            e.style.top  = Math.round(ty) + 'px';
            maxB = Math.max(maxB, ty + ch + 10);
            return;
          }

          x = n.side === 'left'
            ? (devR.left  - stageR.left) - RAIL_GAP - cw
            : (devR.right - stageR.left) + RAIL_GAP;

          /* Clamped, the same as a card placed by hand. The gutters used to be
             guaranteed, the host subtracted them from the device's width, so
             there was always room beside it, and now they are not: the
             prototype takes the window and the cards use what is left. Where
             that is nothing, a card floats over the edge of the canvas rather
             than off the edge of the page, because half a card hanging into the
             void is not a card. */
          x = fitLeft(x, cw, bounds);

          var ty = Math.max(anchorY - 18, lastB[n.side]);
          ty = Math.min(ty, Math.max(8, bounds.y1 - e.offsetHeight - 8));
          e.style.left = Math.round(x) + 'px';
          e.style.top  = Math.round(ty) + 'px';

          lastB[n.side] = ty + e.offsetHeight + 10;
          maxB = Math.max(maxB, lastB[n.side]);
        });

      // The host sizes the stage for the phone alone; a long column of cards has
      // to be able to push the page taller. baseH is the host's number, left
      // alone if it does not keep one.
      var base = parseFloat(stage.dataset.baseH || '0');
      if (base) stage.style.height = Math.max(base, maxB + 24) + 'px';

      drawLeaders();
    }

    /* A leader runs from the card TO ITS MARKER, wherever that is.

       It used to stop at the edge of the device whenever the cards were parked
       in the gutters, on a phone or a tablet, that is, on the argument that
       the pin marks the exact spot and the line only has to say which card
       belongs to it. That argument does not survive a screen with four markers
       on it: a line ending at the bezel at roughly the right height points at
       a band of the prototype, not at a dot, and the reviewer is left reading
       the y-coordinate by eye. A desktop canvas has no bezel to stop at, so the
       line already went all the way there, and that is the one everybody said
       was obvious. Same rule for all three now.

       It crosses the glass to get there, which is the cost, and it is a 1.5px
       curve at 45% over a prototype that has one card open at a time. */
    function drawLeaders() {
      if (!cardsMode()) { leaders.innerHTML = ''; return; }
      var stageR = stage.getBoundingClientRect();
      var devR   = device.getBoundingClientRect();
      var out = '';
      leaders.setAttribute('width', stageR.width);
      leaders.setAttribute('height', stageR.height);
      leaders.setAttribute('viewBox', '0 0 ' + stageR.width + ' ' + stageR.height);

      Object.keys(cardEls).forEach(function (id) {
        var e = cardEls[id], n = byId(id);
        if (!e || !n || e.style.display === 'none') return;
        var anchorY = parseFloat(e.dataset.anchor || '0');
        var cl = parseFloat(e.style.left || '0'), ct = parseFloat(e.style.top || '0');
        var cy = ct + 18;
        var at = e.dataset.at || '';
        var cx = (at ? at === 'left' || at === 'pin-left' : n.side === 'left') ? cl + e.offsetWidth : cl;
        var ex = parseFloat(e.dataset.anchorX || '0');
        var mid = (cx + ex) / 2;
        /* Read from the stylesheet, not written in here. The three meaning
           colours are tokens, two of them are settings now, and a leader line
           painted from a copy of one of them is a leader line that stops
           matching its own marker the moment somebody changes it. */
        var col = n.kind === 'decision' ? token('--rv-decision', '#1F5FBF')
                : (n.status === 'done' ? token('--rv-done', '#0E8A47')
                                       : token('--rv-note', '#E9A13B'));
        /* Beside a page element rather than on it (see position()): a soft
           outline says which element, the pin still says where in it, and the
           line only has to reach the outline. Through the element it would
           cross out the very words the note is about. */
        var box = (e.dataset.box || '').split(',').map(Number);
        if (box.length === 4 && box.every(isFinite) && e.dataset.box) {
          var op = active === id ? '.9' : '.45';
          var edgeX = at === 'left' ? box[0] - 4 : box[2] + 4;
          if (at === 'below' || at === 'above') {
            var ey = at === 'below' ? box[3] + 4 : box[1] - 4;
            var cyv = at === 'below' ? ct : ct + e.offsetHeight;
            var ax = Math.min(Math.max(ex, cl + 14), cl + e.offsetWidth - 14);
            out += '<path d="M' + ax + ' ' + cyv + ' L' + ax + ' ' + ey + '" fill="none" stroke="' + col +
                   '" stroke-width="1.5" stroke-opacity="' + op + '"/>';
          } else {
            var mx = (cx + edgeX) / 2;
            out += '<path d="M' + cx + ' ' + cy + ' C' + mx + ' ' + cy + ' ' + mx + ' ' + anchorY +
                   ' ' + edgeX + ' ' + anchorY + '" fill="none" stroke="' + col + '" stroke-width="1.5" ' +
                   'stroke-opacity="' + op + '"/>';
          }
          out += '<rect x="' + (box[0] - 4) + '" y="' + (box[1] - 4) + '" width="' + (box[2] - box[0] + 8) +
                 '" height="' + (box[3] - box[1] + 8) + '" rx="6" fill="none" stroke="' + col +
                 '" stroke-width="1.5" stroke-opacity="' + op + '"/>';
          return;
        }
        out += '<path d="M' + cx + ' ' + cy + ' C' + mid + ' ' + cy + ' ' + mid + ' ' + anchorY +
               ' ' + ex + ' ' + anchorY + '" fill="none" stroke="' + col + '" stroke-width="1.5" ' +
               'stroke-opacity="' + (active === id ? '.95' : '.45') + '"' +
               (n.status === 'done' ? ' stroke-dasharray="4 4"' : '') + '/>' +
               '<circle cx="' + ex + '" cy="' + anchorY + '" r="2.6" fill="' + col + '" fill-opacity="' +
               (active === id ? '1' : '.6') + '"/>';
      });
      leaders.innerHTML = out;
    }

    /* Bring the nearest off-screen note into view by scrolling the app itself. */
    function scrollToNotes(list) {
      var sc = scroller();
      if (!sc || !list.length) return;
      var n = list[0];
      for (var i = 1; i < list.length; i++) if (Math.abs(list[i].y) < Math.abs(n.y)) n = list[i];
      sc.scrollTop = noteDocY(n) - APP_H * 0.4;
      setActive(n.id);
      position();
    }
    edgeUp.addEventListener('click',   function (e) { e.stopPropagation(); scrollToNotes(offAbove); });
    edgeDown.addEventListener('click', function (e) { e.stopPropagation(); scrollToNotes(offBelow); });

    /* ---- Drawer ----------------------------------------------------------- */

    /* HOW TALL THE SHEET ACTUALLY IS, for the toolbar sitting on top of it.

       There is a token for this, --rv-sheet-h, and it is only ever the MOST it
       can be. On a phone the panel is three different heights: the list is 70%
       of the screen, one note is as tall as that note, and Settings is as tall
       as Settings. A bar positioned from the token floated in the middle of the
       screen for the last two, with the panel it is supposed to be the top of
       somewhere below it.

       So the measurement goes on <html> and the two toolbars read it, falling
       back to the token where nothing has measured anything.

       MEASURED WHETHER IT IS SHOWING OR NOT. `open` only decides where the
       panel is, not how big: shut, it is the same height, parked off the bottom
       edge by a transform. And the toolbar needs the height of a panel that is
       away even more than it needs the height of one that is here, because that
       is exactly how far down it has to dock itself to sit on the bottom of the
       screen. Clearing it on close meant the first open had nothing to read: the
       bar jumped the height of the sheet in one frame instead of riding up
       with it. */
    function sheetHeight() {
      var de = document.documentElement;
      if (!PHONE_ON) { de.style.removeProperty('--rv-sheet-now'); return; }
      var h = Math.round(drawer.getBoundingClientRect().height);
      if (h > 0) de.style.setProperty('--rv-sheet-now', h + 'px');
    }

    function openDrawer(open) {
      open = open !== false;
      drawer.classList.toggle('open', open);
      /* Closed by hand is closed for good: the note being written keeps its
         pin and its words, but the panel is not going to come back with the
         list in it the moment that note is sent. */
      if (!open && sheetForNote) { sheetForNote = null; markSheet(); }
      if (!open) openSheet(false);
      /* Remembered across mounts, in this page's memory rather than on disk.
         Switching device destroys this layer and builds another one, and a
         panel that shut itself every time the reviewer changed device is the
         same "it closed on me" as clicking a note used to be. A reload starts
         closed, which is right: the panel is a thing you opened, not a
         setting. */
      drawerWasOpen = open;
      if (open) renderDrawer();
      /* The cards give the drawer its edge back - see cardBounds(). Twice,
         because the panel slides: once for the intent and once for where it
         actually ended up. */
      position();
      sheetHeight();
      setTimeout(function () { position(); sheetHeight(); }, 280);
    }
    function closeDrawer() { openDrawer(false); }

    /* Settings slides over the list rather than sitting under it. Over, because
       it is a different job, what you have written is one thing, what this
       notebook is is another, and covering the list is how the panel says so
       without a second panel. */
    function openSheet(open) {
      open = open !== false;
      sheet.classList.toggle('open', open);
      sheet.setAttribute('aria-hidden', open ? 'false' : 'true');
      if (open) { buildSettings(); checkMail(); checkConnections(); setTimeout(function () { meInput.focus(); }, 260); }
    }

    /* ---- Email about your notes ---------------------------------------------
       The notifier on the private side does the sending; this only asks for it.
       Four states, all decided by the store rather than remembered here, so a
       confirmation clicked on a phone shows up on the laptop too:

         off        no store, or no notifier reading sign-ups: nothing is shown,
                    because a box that takes an address and never sends is worse
                    than no box
         none       the field
         pending    a link has gone to the address; nothing is sent until it is used
         confirmed  on, and every email carries its own way to change it or stop

       The address itself stays in this browser only so "Send again" does not
       make somebody type it twice. The store shows it back masked. */
    var mail = { state: 'off', to: '', busy: false, error: '', draft: null,
                 every: 'batch', about: 'mine' };

    function mailCall(path, body) {
      var url = SYNC_URL.split('?')[0].replace(/\/+$/, '') + '/signup' + path;
      return fetch(url, {
        method: 'POST', cache: 'no-store',
        headers: syncHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify(body)
      }).then(function (r) {
        var type = r.headers.get('content-type') || '';
        if (type.indexOf('json') < 0) return { ok: false, off: true };
        return r.json().then(function (d) { return d || {}; });
      });
    }

    /* ---- What this board is connected to ---------------------------------------
       Read from the store, which hears from each connector and notifier on the
       server: what it is, where it sends things, and whether its last try
       worked. Only a category of problem ever reaches this page, never the
       error, which stays in that process's log. Read when Settings opens and
       again while the section is open, never remembered here. */
    var conns = { list: null, failed: false, at: 0 };
    var connBox = null;
    var CONN_NAME = { github: 'GitHub Issues', jira: 'Jira', trello: 'Trello', agent: 'Agent',
                      slack: 'Slack', email: 'Email' };

    /* The three trackers, drawn. Not their logos: reproducing somebody else's
       mark means their permission, their colours and their asset files, and a
       hand-drawn approximation of a brand is worse than no brand at all. These
       are the same neutral shapes the marketing site already uses for the same
       three things (site/index.html), so the layer and the site agree -- a
       ticket circle, a card, a board with columns. */
    var CONN_ART = {
      github: '<circle cx="10" cy="10" r="7"/><circle cx="10" cy="10" r="1.4" fill="currentColor"/>',
      jira:   '<path d="M3 6.5a1.5 1.5 0 0 1 1.5-1.5h11A1.5 1.5 0 0 1 17 6.5V8a2 2 0 0 0 0 4v1.5' +
              'a1.5 1.5 0 0 1-1.5 1.5h-11A1.5 1.5 0 0 1 3 13.5V12a2 2 0 0 0 0-4Z"/>',
      trello: '<rect x="2.8" y="3.5" width="14.4" height="13" rx="2"/>' +
              '<path d="M6.5 6.5v6M10 6.5v3.5M13.5 6.5v5"/>',
      /* A channel's hash, which is what Slack looks like to the person reading
         it, and an envelope. Same two the site uses. */
      slack:  '<path d="M7 3.5v13M13 3.5v13M3.5 7h13M3.5 13h13"/>',
      email:  '<rect x="2.8" y="4.5" width="14.4" height="11" rx="2"/><path d="m3.5 5.5 6.5 5 6.5-5"/>'
    };

    /* Tiles instead of a sentence listing names. The question behind Create an
       issue is "where would this go", and that is a picture.

       TWO ROWS, BECAUSE THEY ARE TWO DIFFERENT THINGS. A tracker is where the
       work goes and where the answer comes back from: file a ticket, close the
       ticket, the note goes done by itself. Slack and email are how people HEAR
       about it -- they carry no ticket and close nothing. Putting Slack in the
       same row as the three would say it is a fourth tracker, which is the
       confusion this product already chose against: trackers live on
       Connections, Slack and email on Notifications. A picture that contradicts
       the dashboard is worse than one sentence too many. */
    function conn(kind, label) {
      var tile = el('div', 'rv-conn-tile');
      var art = document.createElementNS(SVGNS, 'svg');
      art.setAttribute('viewBox', '0 0 20 20');
      art.setAttribute('aria-hidden', 'true');
      art.innerHTML = CONN_ART[kind];
      tile.appendChild(art);
      tile.appendChild(el('span', null, label));
      return tile;
    }

    function trackerTiles() {
      var wrap = el('div', 'rv-conn-art');
      var row = el('div', 'rv-conns');
      row.appendChild(conn('github', 'GitHub'));
      row.appendChild(conn('jira', 'Jira'));
      row.appendChild(conn('trello', 'Trello'));
      wrap.appendChild(row);

      wrap.appendChild(el('p', 'rv-conn-and', 'and the team hears about it in'));
      var heard = el('div', 'rv-conns rv-conns-2');
      heard.appendChild(conn('slack', 'Slack'));
      heard.appendChild(conn('email', 'Email'));
      wrap.appendChild(heard);
      return wrap;
    }
    var CONN_PROBLEM = {
      key:     'The key it uses has stopped working, most likely expired or revoked.',
      missing: 'It cannot find where it sends things. Renamed, deleted, or access taken away?',
      offline: 'The service is not answering. Nothing is lost, it keeps trying.',
      setup:   'It could not start: its settings on the server need a look.',
      other:   'Something went wrong. Its log on the server says what.'
    };

    /* Settings, opened on Connected tools, from anywhere that has just had to
       say something is not connected. */
    function showConnections() {
      db.prefs.open = db.prefs.open || {};
      db.prefs.open.connect = true;
      save();
      openDrawer(true);
      openSheet(true);
      setTimeout(function () {
        if (connBox && connBox.scrollIntoView) connBox.scrollIntoView({ block: 'center', behavior: 'smooth' });
      }, 280);
    }

    function checkConnections(then) {
      if (!SYNC_URL) { if (then) then(); return; }
      conns.at = Date.now();
      fetch(SYNC_URL.split('?')[0].replace(/\/+$/, '') + '/connections',
            { cache: 'no-store', headers: syncHeaders() })
        .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
        .then(function (d) { conns.list = (d && d.connections) || []; conns.failed = false; })
        .catch(function () { conns.failed = true; })
        .then(function () {
          renderConnections();
          paintConnAlert();
          /* A waiting note's chip says whether anything can file it, so when
             that changes the chips are redrawn; not while somebody is typing. */
          var filers = (conns.list || []).filter(function (c) {
            return c.role === 'issues' && c.state !== 'stopped' && c.state !== 'paused';
          }).map(function (c) { return c.kind; }).sort().join(',') + (conns.list ? '' : '?');
          if (filers !== conns.filers) {
            conns.filers = filers;
            if (!editing && db.notes.some(function (n) {
              return n.issue && (n.issue.state === 'requested' || n.issue.state === 'claimed');
            })) render();
          }
          if (then) then();
        });
    }

    /* Telling somebody who never opens Settings. An amber dot on the gear, and
       one line above the list naming what is broken, which opens Settings on
       Connected tools. Only while it is broken; there is nothing to dismiss. */
    function paintConnAlert() {
      var bad = (conns.list || []).filter(function (c) {
        return c.state === 'problem' || c.state === 'stopped';
      });
      var gear = pick('[data-rv="settings"]');
      var notice = pick('.rv-conn-notice');
      if (!gear || !notice) return;
      gear.classList.toggle('rv-has-alert', bad.length > 0);
      gear.setAttribute('data-tip', bad.length ? 'Settings · a connection needs attention' : 'Settings');
      notice.hidden = !bad.length;
      if (!bad.length) return;
      var names = bad.map(function (c) { return CONN_NAME[c.kind] || c.kind; });
      var said = names.length === 1
        ? names[0] + (bad[0].state === 'stopped' ? ' is not running' : ' is not working')
        : names.slice(0, -1).join(', ') + ' and ' + names[names.length - 1] + ' are not working';
      notice.innerHTML = '';
      notice.appendChild(el('span', 'rv-conn-notice-dot'));
      notice.appendChild(el('span', 'rv-conn-notice-text', said));
      notice.appendChild(el('span', 'rv-conn-notice-more', 'Details'));
    }

    function agoText(s) {
      if (s < 20) return 'just now';
      if (s < 90) return 'a minute ago';
      if (s < 3600) return Math.round(s / 60) + ' minutes ago';
      if (s < 5400) return 'an hour ago';
      if (s < 86400) return Math.round(s / 3600) + ' hours ago';
      return Math.round(s / 86400) + ' days ago';
    }

    var CONN_DOCS = { github: 'github.html', jira: 'jira.html', trello: 'trello.html',
                      slack: 'notifications.html#slack', email: 'notifications.html#email' };
    var CONN_FIX = 'troubleshooting.html#settings-says-problem-or-stopped';

    function connRow(icon, name, where, state, tip, doc, docTip, extra) {
      var r = el('div', 'rv-list-row rv-conn' + (state ? '' : ' off'));
      var ic = el('span', 'rv-list-icon');
      ic.innerHTML = svg(icon);
      r.appendChild(ic);
      r.appendChild(el('span', 'rv-list-name', name));
      r.appendChild(el('span', 'rv-list-where', where || ''));
      if (state) {
        r.appendChild(el('span', 'rv-conn-state ' + state,
          { working: 'Working', problem: 'Problem', stopped: 'Stopped', paused: 'Paused' }[state]));
      }
      if (tip) tipFor(r, tip);
      (extra || []).forEach(function (b) { b.classList.add('rv-conn-doc'); r.appendChild(b); });
      /* A full address goes where it says; a docs page goes under DOCS. */
      var href = /^https?:\/\//.test(doc || '') ? doc : (DOCS && doc ? DOCS + doc : '');
      if (href) {
        var go = iconBtn('goto', docTip || 'How to set it up', function () {
          window.open(href, '_blank', 'noopener');
        });
        go.classList.add('rv-conn-doc');
        r.appendChild(go);
      } else if (extra && extra.length) {
        r.appendChild(el('span', 'rv-conn-gap'));   // so the buttons line up with the rows that have a link
      }
      return r;
    }

    function recordRow(c) {
      var icon = c.role === 'issues' ? 'issue' : (c.kind === 'email' ? 'mail' : 'chat');
      var where = c.target || (c.kind === 'slack' ? 'a channel' : '');
      var said = CONN_PROBLEM[c.problem] || CONN_PROBLEM.other;
      var tip = c.state === 'paused'
        ? 'Paused' + (c.pausedBy ? ' by ' + c.pausedBy : '') + ' ' + agoText(c.pausedAgo || 0) + '. ' +
          (c.role === 'issues'
            ? 'Notes sent to it wait on the board until it is resumed; tickets already filed still close their notes.'
            : 'Nothing is sent to it until it is resumed, and nothing is saved up meanwhile.')
        : c.state === 'working'
        ? 'Working. Last heard from ' + agoText(c.seenAgo) + '.'
        : c.state === 'problem'
          ? said + ' Whoever runs the server can fix it' +
            (c.role === 'issues' ? '; notes wait on the board meanwhile.' : '.')
          : 'Not running. Last heard from ' + agoText(c.seenAgo) +
            (c.problem ? '. Before it stopped: ' + said : '.') +
            (c.role === 'issues' ? ' Notes raised meanwhile wait until it is back.' : '');
      var name = CONN_NAME[c.kind] || c.kind;
      var extra = [];
      if (c.state !== 'stopped') {
        extra.push(c.paused
          ? iconBtn('play', 'Resume ' + name, function () { setPaused(c, false); })
          : iconBtn('pause', 'Pause ' + name + ' for everyone', function () { setPaused(c, true); }));
      }
      /* Connected, the useful link is the thing itself: the repository, the
         project, the board. Broken, it is how to fix it. */
      var healthy = c.state === 'working' || c.state === 'paused';
      return connRow(icon, name, where, c.state, tip,
        healthy ? (c.url || '') : (manageUrl(c.role === 'messages' ? 'notifications' : 'connections') || CONN_FIX),
        healthy ? 'Open ' + (c.target || name) : 'How to fix it', extra);
    }

    function setPaused(c, pause) {
      var name = CONN_NAME[c.kind] || c.kind;
      var go = function () {
        fetch(SYNC_URL.split('?')[0].replace(/\/+$/, '') + '/connections/' +
              encodeURIComponent(c.kind) + '/pause', {
          method: 'POST', cache: 'no-store', headers: syncHeaders({ 'Content-Type': 'application/json' }),
          body: JSON.stringify({ paused: pause, by: (db.me || '').trim() })
        }).then(function (r) {
          toast(r.ok ? name + (pause ? ' is paused for everyone on this board' : ' is running again')
                     : 'That did not work just now');
        }).catch(function () { toast('That did not work just now'); })
          .then(function () { checkConnections(); });
      };
      if (!pause) { go(); return; }
      ask({
        title: 'Pause ' + name + '?',
        body: c.role === 'issues'
          ? 'For everyone on this board. New notes are not filed in ' + name + ' until somebody ' +
            'resumes it: they wait on the board, nothing is lost. Tickets already filed still close ' +
            'their notes.'
          : 'For everyone on this board. Nothing is sent to ' + name + ' until somebody resumes it, ' +
            'and what happens meanwhile is not saved up for later.',
        yes: 'Pause', onYes: go
      });
    }

    function renderConnections() {
      if (!connBox) return;
      connBox.innerHTML = '';
      function group(label) {
        connBox.appendChild(fieldLabel(label));
        var list = el('div', 'rv-list');
        connBox.appendChild(list);
        return list;
      }
      if (!SYNC_URL) {
        group('Nothing to connect').appendChild(connRow('plug', 'This browser only', '', null,
          'Notes on this page are kept in this browser, not on a server, so there is ' +
          'nothing for a tracker, Slack or email to read.'));
        return;
      }
      if (conns.list === null && !conns.failed) {
        group('Connections').appendChild(connRow('plug', 'Checking…', '', null));
        return;
      }
      if (conns.failed) {
        group('Connections').appendChild(connRow('plug', 'Could not check', 'the store did not say', null,
          'The server this board syncs to did not answer the question. Notes still sync; ' +
          'this only affects what is shown here.'));
        return;
      }
      var all = conns.list;

      /* Nothing connected at all, which is where every install starts. Five
         grey "Off" rows say what is missing without saying that it is fine,
         what it would get you, or where to begin; this does, once, above them. */
      if (!all.length) {
        var empty = el('div', 'rv-conn-empty');
        empty.appendChild(el('strong', null, 'Nothing is connected yet'));
        empty.appendChild(el('p', null,
          'Notes work without it. Connect GitHub, Jira or Trello and Create issue turns a ' +
          'note into a real ticket, closed here when it is closed there. Connect Slack or ' +
          'email and your team hears about new notes.'));
        if (manageUrl() || DOCS) {
          var how = el('button', 'rv-mini primary', manageUrl() ? 'Connect in the dashboard' : 'How to connect');
          how.type = 'button';
          how.addEventListener('click', function () {
            window.open(manageUrl() || DOCS + 'connections.html', '_blank', 'noopener');
          });
          empty.appendChild(how);
        }
        connBox.appendChild(empty);
      }

      var issues = group('Issues go to');
      var trackers = all.filter(function (c) { return c.role === 'issues'; });
      if (typeof adapter.createIssue === 'function' && !adapter.createIssue.queue && !trackers.length) {
        issues.appendChild(connRow('issue', 'This page’s own connector', '', null,
          'Create an issue is handled by code on this page rather than a connector on ' +
          'the server, so there is nothing to report here.'));
      } else {
        ['github', 'jira', 'trello'].forEach(function (kind) {
          var c = trackers.filter(function (x) { return x.kind === kind; })[0];
          issues.appendChild(c ? recordRow(c)
            : connRow('issue', CONN_NAME[kind], 'Off', null,
                manageUrl() ? 'Not connected. The project\u2019s owner connects it in the Notefix dashboard.'
                            : 'Not running. Its connector runs on the server beside the store; once it ' +
                              'starts it shows here by itself.',
                manageUrl() || CONN_DOCS[kind], (manageUrl() ? 'Connect ' : 'How to connect ') + CONN_NAME[kind]));
        });
        trackers.filter(function (c) { return !CONN_DOCS[c.kind]; })
          .forEach(function (c) { issues.appendChild(recordRow(c)); });
      }

      /* More than one running: each note asks, unless this browser has a choice.
         Kept in this browser like every other setting here, so choosing never
         changes where anybody else's issues go. */
      var running = trackers.filter(function (c) { return c.state !== 'stopped' && c.state !== 'paused'; });
      if (running.length > 1) {
        connBox.appendChild(fieldLabel('Create issues in'));
        chooser(connBox, [{ id: '', label: 'Ask each time' }].concat(running.map(function (c) {
          return { id: c.kind, label: CONN_NAME[c.kind] || c.kind };
        })), running.some(function (c) { return c.kind === db.prefs.issueTo; }) ? db.prefs.issueTo : '',
        function (id) { db.prefs.issueTo = id || null; save(); renderConnections(); });
      }

      var messages = group('Messages go to');
      ['slack', 'email'].forEach(function (kind) {
        var c = all.filter(function (x) { return x.kind === kind; })[0];
        messages.appendChild(c ? recordRow(c)
          : connRow(kind === 'email' ? 'mail' : 'chat', CONN_NAME[kind], 'Off', null,
              manageUrl()
                ? (kind === 'slack'
                    ? 'Not connected. The project\u2019s owner connects a Slack channel in the Notefix dashboard.'
                    : 'Nobody gets email yet. Each member turns it on for themselves in the Notefix dashboard.')
                : kind === 'slack'
                ? 'Not set up. A Slack channel hears about new notes, decisions and closed ' +
                  'ones once the notifier on the server has a Slack webhook.'
                : 'Not set up. People hear by email once the notifier on the server has a ' +
                  'mail server to send through.',
              manageUrl('notifications') || CONN_DOCS[kind],
              (manageUrl() ? (kind === 'slack' ? 'Connect ' : 'Set up ') : 'How to connect ') + CONN_NAME[kind]));
      });
      all.filter(function (c) { return c.role === 'messages' && c.kind !== 'slack' && c.kind !== 'email'; })
        .forEach(function (c) { messages.appendChild(recordRow(c)); });
    }

    function checkMail() {
      if (!SYNC_URL) return;
      mailCall('/status', { id: WHO.id, key: WHO.key })
        .then(function (d) {
          var was = mail.state;
          mail.state = d.ok && d.enabled ? (d.state || 'none') : 'off';
          mail.to = d.to || '';
          if (d.every) mail.every = d.every;
          if (d.about) mail.about = d.about;
          // The section exists only when email can work, so appearing or
          // disappearing is a rebuild; anything else is just this block.
          if ((was === 'off') !== (mail.state === 'off')) buildSettings();
          else renderMail();
        })
        .catch(function () {
          var was = mail.state;
          mail.state = 'off';
          if (was !== 'off') buildSettings();
        });
    }

    function signUp(address) {
      address = (address || '').trim();
      if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(address)) {
        mail.error = 'That does not look like an email address.';
        renderMail();
        return;
      }
      mail.busy = true; mail.error = '';
      renderMail();
      mailCall('', { id: WHO.id, key: WHO.key, email: address })
        .then(function (d) {
          mail.busy = false;
          if (d.ok) {
            WHO.email = address;
            saveWho();
            mail.draft = null;
            mail.state = d.state; mail.to = d.to || '';
            toast(d.state === 'confirmed' ? 'That address is already confirmed'
                                          : 'Sent. Confirm from your inbox');
          } else if (d.off) {
            mail.state = 'off';
          } else {
            mail.error = d.error ? d.error.charAt(0).toUpperCase() + d.error.slice(1) + '.'
                                 : 'That did not go through. Try again in a moment.';
          }
          renderMail();
        })
        .catch(function () {
          mail.busy = false;
          mail.error = 'Could not reach the server. Try again in a moment.';
          renderMail();
        });
    }

    function stopMail(then) {
      mail.busy = true; mail.error = '';
      renderMail();
      mailCall('/forget', { id: WHO.id, key: WHO.key })
        .then(function (d) {
          mail.busy = false;
          if (d.ok) {
            WHO.email = '';
            saveWho();
            mail.state = 'none'; mail.to = '';
            if (then) then();
          } else {
            mail.error = 'That did not go through. Try again in a moment.';
          }
          renderMail();
        })
        .catch(function () {
          mail.busy = false;
          mail.error = 'Could not reach the server. Try again in a moment.';
          renderMail();
        });
    }

    function renderMail() {
      mailEl.innerHTML = '';
      if (mail.state === 'off') return;

      /* The address first, in one field-shaped box whatever state it is in:
         something to type, waiting to be confirmed, or on. The choices only
         appear once it is on, because until then there is nobody to send to. */
      mailEl.appendChild(fieldLabel('Email'));
      var box = el('div', 'rv-mail-box' + (mail.busy ? ' busy' : ''));

      if (mail.state === 'none') {
        var inp = document.createElement('input');
        inp.type = 'email';
        inp.placeholder = 'you@company.com';
        inp.setAttribute('aria-label', 'Your email address');
        inp.autocomplete = 'email';
        inp.maxLength = 254;
        inp.value = mail.draft != null ? mail.draft : (WHO.email || '');
        inp.disabled = mail.busy;
        var go = iconBtn('send', 'Email me when my notes are answered. You confirm from your inbox first',
                         function () { signUp(inp.value); });
        go.classList.add('rv-mail-go');
        var ready = function () {
          go.classList.toggle('ready', /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(inp.value.trim()));
        };
        inp.addEventListener('input', function () {
          mail.draft = inp.value;
          if (mail.error) {
            mail.error = '';
            var err = mailEl.querySelector('.rv-mail-error');
            if (err) err.parentNode.removeChild(err);
          }
          ready();
        });
        inp.addEventListener('keydown', function (e) {
          if (e.key === 'Enter') { e.preventDefault(); signUp(inp.value); }
        });
        box.appendChild(inp);
        box.appendChild(go);
        ready();
      } else {
        box.appendChild(el('span', 'rv-mail-to', mail.to));
        if (mail.state === 'confirmed') {
          box.appendChild(mail.every === 'off' ? el('span', 'rv-mail-state paused', 'Paused')
                                               : el('span', 'rv-mail-state on', 'On'));
          box.appendChild(iconBtn('close', 'Stop emails and remove this address', function () {
            ask({
              title: 'Stop emails?',
              body: 'Nothing more is sent to ' + mail.to + ' from this board, and the address ' +
                    'is removed from the server. To stop for a while and keep it, choose Paused.',
              cancel: 'Keep them', yes: 'Stop emails',
              onYes: function () {
                stopMail(function () { toast('Emails stopped, and the address removed'); });
              }
            });
          }));
        } else {
          var waiting = el('span', 'rv-mail-state', 'Waiting');
          tipFor(waiting, 'Check your inbox for a link to confirm. Nothing is sent until you use it');
          box.appendChild(waiting);
          if (WHO.email) {
            box.appendChild(iconBtn('again', 'Send the confirmation link again',
                                    function () { signUp(WHO.email); }));
          }
          box.appendChild(iconBtn('close', 'Use another address', function () { stopMail(); }));
        }
      }
      mailEl.appendChild(box);
      if (mail.error) mailEl.appendChild(el('p', 'rv-mail-note rv-mail-error', mail.error));

      if (mail.state !== 'confirmed') return;

      mailEl.appendChild(fieldLabel('How often'));
      chooser(mailEl, [
        { id: 'batch', label: 'As it happens', tip: 'A few minutes after something changes' },
        { id: 'daily', label: 'Daily', tip: 'One summary each morning' },
        { id: 'off',   label: 'Paused', tip: 'Keep the address, send nothing for now' }
      ], mail.every, function (v) { setMailPref('every', v); });

      mailEl.appendChild(fieldLabel('About'));
      chooser(mailEl, [
        { id: 'mine', label: 'My notes', tip: 'When a note you wrote is answered, filed, reopened or signed off' },
        { id: 'all',  label: 'Everything', tip: 'Every new note and change on this board' }
      ], mail.about, function (v) { setMailPref('about', v); });
    }

    /* Saved straight away, and shown straight away: a choice that waits for the
       server before it lights up feels broken on a slow connection. If the
       server says no, it goes back to what it was and says why. */
    function setMailPref(k, v) {
      if (mail[k] === v || mail.busy) return;
      var was = mail[k];
      mail[k] = v;
      mail.error = '';
      renderMail();
      mailCall('/prefs', { id: WHO.id, key: WHO.key, every: mail.every, about: mail.about })
        .then(function (d) {
          if (d.ok) return;
          mail[k] = was;
          mail.error = 'That did not save. Try again in a moment.';
          renderMail();
        })
        .catch(function () {
          mail[k] = was;
          mail.error = 'Could not reach the server. Try again in a moment.';
          renderMail();
        });
    }

    /* ---- What is in the settings sheet -------------------------------------
       Built rather than written out, because most of it is live: a row of
       choices that has to show which one is current, a list of tools that can
       be reordered, a list of labels that can be renamed. Rebuilt whole on
       every change, which at this size is both simpler and faster than working
       out what moved. */
    var settingsEl = pick('.rv-settings');

    /* SECTIONS THAT FOLD AWAY.

       Eight headings and everything under all of them at once is a wall, and a
       wall is what people scroll past rather than read. Each section is a
       button now, and what it was open last time is remembered, so the two
       anybody actually changes are the two that are open, and the rest is a
       tidy list of what exists. */
    var openSec = null;      // the section body being filled, for into()
    // Folded until somebody opens them, except the one people would otherwise
    // never find: notifications are new, and nobody goes looking for them.
    var OPEN_AT_FIRST = { notify: true };

    /* Which preferences each section owns, so that "put this back" can mean the
       section you are looking at rather than the whole sheet. Per-section
       rather than one big reset at the bottom: somebody who has spent a minute
       arranging their toolbar and then makes a mess of the colours should be
       able to undo the colours. */
    var SECTION_KEYS = {
      where:   ['rail', 'panel'],
      look:    ['theme', 'bg', 'bgOwn'],
      markers: ['note', 'done'],
      tools:   ['tools'],
      labels:  ['tags']
    };

    function sectionChanged(id) {
      var keys = SECTION_KEYS[id];
      if (!keys) return false;
      return keys.some(function (k) {
        /* Labels are the one preference whose default is "whatever the host
           shipped" rather than a value, so editing one back to what it said
           leaves a local copy that is identical to it. Comparing by VALUE is
           what stops Reset appearing against a set nobody has really changed. */
        if (k === 'tags') {
          return !!db.prefs.tags && JSON.stringify(db.prefs.tags) !== JSON.stringify(TAGS);
        }
        return JSON.stringify(db.prefs[k]) !== JSON.stringify(DEFAULT_PREFS[k]);
      });
    }

    function resetSection(id) {
      (SECTION_KEYS[id] || []).forEach(function (k) {
        db.prefs[k] = Array.isArray(DEFAULT_PREFS[k]) ? DEFAULT_PREFS[k].slice() : DEFAULT_PREFS[k];
      });
      save();
      applyPrefs();
      buildSettings();
      render();
    }

    function sec(title, id, why) {
      var isOpen = db.prefs.open && id in db.prefs.open ? !!db.prefs.open[id] : !!OPEN_AT_FIRST[id];
      var wrap = el('div', 'rv-sec' + (isOpen ? ' open' : ''));
      var head = el('button', 'rv-sec-head');
      head.type = 'button';
      head.setAttribute('aria-expanded', wrap.classList.contains('open') ? 'true' : 'false');
      var chev = el('span', 'rv-chev');
      chev.innerHTML = svg('down');
      head.appendChild(chev);
      head.appendChild(el('span', 'rv-sec-title', title));

      /* The reason this section exists, behind a (?). Built here, appended
         LAST, so that the far right of every heading is the same thing in every
         section: a reset, where there is one, sits inboard of it. */
      var q = null;
      if (why) {
        q = el('span', 'rv-why', '?');
        tipFor(q, why);
        q.setAttribute('role', 'img');
      }

      head.addEventListener('click', function () {
        db.prefs.open = db.prefs.open || {};
        db.prefs.open[id] = !isOpen;
        save();
        buildSettings();
      });
      wrap.appendChild(head);

      /* Only where something has actually been changed. A row of Reset buttons
         against settings nobody has touched is a row of buttons that do
         nothing, and it says "this is complicated" on a sheet whose whole job
         this round was to stop saying that. */
      if (sectionChanged(id)) {
        var undo = el('button', 'rv-sec-reset', 'Reset');
        undo.type = 'button';
        tipFor(undo, 'Put this section back to how it came');
        undo.addEventListener('click', function (e) {
          e.stopPropagation();          // the header is a fold; this is not
          resetSection(id);
        });
        head.appendChild(undo);
      }
      if (q) head.appendChild(q);
      var body = el('div', 'rv-sec-body');
      wrap.appendChild(body);
      settingsEl.appendChild(wrap);
      openSec = body;
      var row = el('div', 'rv-sheet-row');
      body.appendChild(row);
      return row;
    }
    /* A field's name, and, where the reason it exists takes a paragraph, the
       paragraph behind a (?). Below the control it was four lines of grey text
       that everybody reads once; beside it, it is there the moment somebody
       wonders. */
    function fieldLabel(text) { return el('div', 'rv-field-label', text); }
    function into(node) { (openSec || settingsEl).appendChild(node); }

    /* A row of mutually exclusive choices. Buttons rather than a <select>: four
       words in a row that shows which one is on beats a dropdown that has to be
       opened to answer the same question. */
    function chooser(into, options, current, onPick) {
      var swatches = options.length && options.every(function (o) { return o.swatch || o.custom; });
      var g = el('div', 'rv-choice' + (swatches ? ' rv-swatches' : ''));
      if (swatches) g.style.setProperty('--rv-cols', options.length);
      options.forEach(function (o) {
        var b = el('button', 'rv-choice-btn' + (o.id === current ? ' on' : ''), o.label);
        b.type = 'button';
        b.setAttribute('aria-pressed', o.id === current ? 'true' : 'false');
        if (o.tip) tipFor(b, o.tip);
        if (o.swatch || o.custom) {
          b.classList.add('rv-swatch');
          b.style.background = o.swatch || ownBackdrop();
          b.textContent = '';
          b.setAttribute('aria-label', o.label);
          if (!o.tip) tipFor(b, o.custom ? o.label + ' · click again to change it' : o.label);
        }
        b.addEventListener('click', function () {
          /* A second press on the one already chosen opens the colour picker.
             The first press is "use this", which is what a swatch means
             everywhere else; only the custom one has a second meaning. */
          if (o.custom && o.id === current) { pickOwnBackdrop(); return; }
          onPick(o.id);
          if (o.custom) pickOwnBackdrop();
        });
        g.appendChild(b);
      });
      into.appendChild(g);
      return g;
    }

    function setPref(k, v) {
      db.prefs[k] = v;
      save();
      applyPrefs();
      buildSettings();
      render();
    }

    function ownBackdrop() {
      var c = db.prefs.bgOwn || '#2B3A55';
      return 'linear-gradient(150deg, ' + c + ', ' + shade(c, -0.55) + ')';
    }

    /* Darker or lighter by a fraction, so one chosen colour can make a gradient
       that looks deliberate rather than flat. */
    function shade(hex, by) {
      var h = String(hex).replace('#', '');
      if (h.length === 3) h = h[0] + h[0] + h[1] + h[1] + h[2] + h[2];
      var out = '#';
      for (var i = 0; i < 3; i++) {
        var v = parseInt(h.slice(i * 2, i * 2 + 2), 16);
        v = Math.round(by < 0 ? v * (1 + by) : v + (255 - v) * by);
        out += ('0' + Math.max(0, Math.min(255, v)).toString(16)).slice(-2);
      }
      return out;
    }

    /* The browser's own colour picker, which is a better one than anything
       worth building in here. */
    function pickOwnBackdrop() {
      var inp = document.createElement('input');
      inp.type = 'color';
      inp.value = db.prefs.bgOwn || '#2B3A55';
      inp.style.cssText = 'position:fixed;left:-9999px';
      document.body.appendChild(inp);
      inp.addEventListener('input', function () {
        db.prefs.bgOwn = inp.value;
        db.prefs.bg = 'custom';
        saveSoon();
        applyPrefs();
      });
      inp.addEventListener('change', function () {
        save();
        buildSettings();
        inp.remove();
      });
      inp.click();
    }

    function buildSettings() {
      settingsEl.innerHTML = '';

      /* WHAT SETTINGS IS ON A PHONE.

         Almost none of it. The name you sign notes with, and where news about
         them reaches you: both are about the person, and both are things they
         will actually want to change from a phone.

         The rest is a workshop. Which colour a marker is, which four tools are
         in the toolbar, what the labels are called, exporting a JSON file,
         whether Jira is connected, clearing everybody's finished notes. They
         belong to somebody setting a board up at a desk, and on a phone they
         are a list to scroll past on the way to the one field that is not.
         None of them is lost: the same browser at a desk has all of it, and
         the project's own settings live in the dashboard.

         Keyboard shortcuts goes too, for the obvious reason. */
      var workshop = !PHONE_ON;

      /* --- Notifications --- */
      if (mail.state !== 'off') {
        sec('Notifications', 'notify',
          'Email when there is news on your notes: answered, filed, reopened, or signed off ' +
          'by somebody else. You confirm the address from your inbox first, and every email ' +
          'has a link to change this or stop. Only here when the server this board syncs to ' +
          'can send email.').appendChild(mailEl);
        renderMail();
      }

      /* --- Where things sit ---
         Not on a phone, where both of them are the bottom and neither choice
         does anything (applyPrefs overrules them). The setting is still THERE,
         in the sense that the preference is untouched and comes back at a
         desk; what is gone is four buttons that look like they move something
         and do not. */
      var lay = PHONE_ON ? null : sec('Where things sit', 'where',
        'The toolbar can live on any of the four edges and All notes on three of ' +
        'them, independently: toolbar one side, the notes on another. Kept in this ' +
        'browser, so moving yours does not move anybody else\'s.');
      if (lay) {
        var labels = el('div', 'rv-field-label', 'Toolbar');
        lay.appendChild(labels);
        chooser(lay, [
          { id: 'top', label: 'Top' }, { id: 'right', label: 'Right' },
          { id: 'bottom', label: 'Bottom' }, { id: 'left', label: 'Left' }
        ], db.prefs.rail, function (v) { setPref('rail', v); });
        lay.appendChild(el('div', 'rv-field-label', 'All notes'));
        chooser(lay, [
          { id: 'left', label: 'Left' }, { id: 'right', label: 'Right' },
          { id: 'bottom', label: 'Bottom' }
        ], db.prefs.panel, function (v) { setPref('panel', v); });
      }
      /* --- Look --- */
      if (workshop) {
      var look = sec('Look', 'look',
        'Dark or light, and what the page behind the prototype looks like. The last ' +
        'swatch is yours: press it again to pick the colour. The panels stay glass ' +
        'either way, because being able to see a little of the work through them is ' +
        'what keeps them reading as something laid over it.');
      look.appendChild(el('div', 'rv-field-label', 'Theme'));
      chooser(look, [{ id: 'dark', label: 'Dark' }, { id: 'light', label: 'Light' }],
        db.prefs.theme, function (v) { setPref('theme', v); });
      look.appendChild(el('div', 'rv-field-label', 'Backdrop'));
      chooser(look, BACKDROPS, db.prefs.bg, function (v) { setPref('bg', v); });
      var marks = sec('Markers', 'markers',
        'What a marker is coloured: one with something outstanding on it, and one ' +
        'whose note is settled. Worth changing when the page is already this colour ' +
        '(a warning banner, a hazard stripe, a brand that got there first) because a ' +
        'marker that vanishes into the thing it is marking is not a marker. The ' +
        'number on it picks black or white to suit. These are the MARKS only: the ' +
        'toolbar and the panel keep their own colour whatever you choose here.');
      marks.appendChild(fieldLabel('Something to look at'));
      chooser(marks, MARKER_SWATCHES.map(function (c) {
        return { id: c, label: c, swatch: c };
      }), db.prefs.note || MARKER_SWATCHES[0], function (v) {
        setPref('note', v === MARKER_SWATCHES[0] ? '' : v);
      });
      marks.appendChild(fieldLabel('Settled'));
      chooser(marks, DONE_SWATCHES.map(function (c) {
        return { id: c, label: c, swatch: c };
      }), db.prefs.done || DONE_SWATCHES[0], function (v) {
        setPref('done', v === DONE_SWATCHES[0] ? '' : v);
      });

      /* --- The tools on a note --- */
      sec('Note tools', 'tools',
        'The icons a note carries, in the order they appear. A tool marked "on the ' +
        'card" or "in the list" only makes sense in one of the two, so it is only ' +
        'drawn there.');
      var picked = db.prefs.tools || DEFAULT_TOOLS;
      var list = el('div', 'rv-list');
      // The chosen ones first, in their order, then everything left over.
      var order = picked.filter(toolSpec).concat(
        TOOL_SPECS.map(function (t) { return t.id; })
          .filter(function (id) { return picked.indexOf(id) < 0; }));
      order.forEach(function (id, i) {
        var spec = toolSpec(id);
        var on = picked.indexOf(id) >= 0;
        var r = el('div', 'rv-list-row' + (on ? '' : ' off'));
        var ic = el('span', 'rv-list-icon');
        ic.innerHTML = svg(spec.icon);
        r.appendChild(ic);
        r.appendChild(el('span', 'rv-list-name', spec.label));
        r.appendChild(el('span', 'rv-list-where',
          spec.where === 'card row' ? '' : (spec.where === 'row' ? 'in the list' : 'on the card')));
        var up = iconBtn('up', 'Move up', function () { moveTool(id, -1); });
        var dn = iconBtn('down', 'Move down', function () { moveTool(id, 1); });
        up.disabled = !on || i === 0;
        dn.disabled = !on || i >= picked.length - 1;
        r.appendChild(up);
        r.appendChild(dn);
        var tog = el('button', 'rv-toggle' + (on ? ' on' : ''));
        tog.type = 'button';
        tog.setAttribute('aria-pressed', on ? 'true' : 'false');
        tipFor(tog, on ? 'Take it off a note' : 'Put it on a note');
        tog.addEventListener('click', function () { toggleTool(id); });
        r.appendChild(tog);
        list.appendChild(r);
      });
      into(list);
      /* --- Labels --- */
      var labs = sec('Labels', 'labels',
        'Renaming one relabels every note carrying it, because a note holds the ' +
        'label rather than its name. Labels are kept in this browser rather than on ' +
        'the board, so renaming one does not rename it for anybody else.');
      labs.appendChild(fieldLabel('What a note can be about'));
      var ll = el('div', 'rv-list');
      tags().forEach(function (t, i) {
        var r = el('div', 'rv-list-row');
        var dot = el('button', 'rv-dot');
        dot.type = 'button';
        dot.style.background = t.dot;
        tipFor(dot, 'Change the colour');
        dot.addEventListener('click', function () { cycleTagColour(i); });
        r.appendChild(dot);
        var inp = document.createElement('input');
        inp.type = 'text';
        inp.className = 'rv-list-input';
        inp.value = t.name;
        inp.maxLength = 20;
        inp.setAttribute('aria-label', 'Label name');
        inp.addEventListener('input', function () { renameTag(i, inp.value); });
        r.appendChild(inp);
        r.appendChild(iconBtn('bin', 'Remove this label', function () { removeTag(i); },
                              false, false, true));
        ll.appendChild(r);
      });
      into(ll);
      var add = el('div', 'rv-sheet-row');
      var addBtn = el('button', 'rv-mini', 'Add a label');
      addBtn.type = 'button';
      addBtn.addEventListener('click', addTag);
      add.appendChild(addBtn);
      if (db.prefs.tags) {
        var rst = el('button', 'rv-mini', 'Reset to the defaults');
        rst.type = 'button';
        rst.addEventListener('click', function () {
          db.prefs.tags = null; save(); buildSettings(); render();
        });
        add.appendChild(rst);
      }
      into(add);

      /* --- This notebook --- */
      var nb = sec('This notebook', 'data',
        'Export writes the copy that outlives the deploy: JSON to bring back in ' +
        'here, Markdown to paste where the work is tracked. Import merges rather ' +
        'than replaces, so two people can swap files without a server.');
      [['Export JSON', exportJson], ['Export Markdown', exportMd],
       ['Import…', function () { fileIn.click(); }]].forEach(function (pair) {
        var b = el('button', 'rv-mini', pair[0]);
        b.type = 'button';
        b.addEventListener('click', pair[1]);
        nb.appendChild(b);
      });
      /* --- Connected tools --- */
      sec('Connected tools', 'connect',
        'Where notes go from this board. Any of GitHub, Jira and Trello can be running at ' +
        'once: each note is sent to the one you pick. Messages go to Slack, email, or both. ' +
        (manageUrl() ? 'They are set up in the Notefix dashboard by the project\u2019s owner; ' +
                       'this shows what is connected and whether it works. Point at a row for more.'
                     : 'Each runs on the server beside the store, so that is where one is started or ' +
                       'stopped; this shows what is running and whether it works. Point at a row for more.'));
      connBox = el('div', 'rv-conns');
      into(connBox);
      renderConnections();
      if (db.prefs.open && db.prefs.open.connect) checkConnections();

      }
      /* --- About ---
         Always. "Where these notes live" is the question somebody's client
         asks, and it does not become less fair on a phone. */
      sec('About', 'about', workshop
        ? 'What this is, who made it, and the two questions worth a straight answer: ' +
          'what the keys do, and where what you write actually ends up.'
        : 'What this is, who made it, and where what you write actually ends up.');
      var ab = el('div', 'rv-about');
      ab.appendChild(el('strong', null, ABOUT.name));
      ab.appendChild(el('p', null, ABOUT.line));
      if (ABOUT.by) {
        var byline = el('p', 'rv-about-by');
        byline.appendChild(document.createTextNode('Made by '));
        if (ABOUT.url) {
          var a = document.createElement('a');
          a.href = ABOUT.url;
          a.target = '_blank';
          a.rel = 'noopener';
          a.textContent = ABOUT.by;
          byline.appendChild(a);
        } else {
          byline.appendChild(el('b', null, ABOUT.by));
        }
        ab.appendChild(byline);
      }
      into(ab);

      var abRow = el('div', 'rv-sheet-row');
      if (workshop) {
        var keys = el('button', 'rv-mini', 'Keyboard shortcuts');
        keys.type = 'button';
        keys.addEventListener('click', showKeys);
        abRow.appendChild(keys);
      }
      var priv = el('button', 'rv-mini', 'Where these notes live');
      priv.type = 'button';
      priv.addEventListener('click', showPrivacy);
      abRow.appendChild(priv);
      into(abRow);

      /* --- Tidying up --- */
      if (workshop) {
      var tidy = sec('Tidying up', 'tidy',
        'Clear finished deletes everything done or archived, here and on the server, ' +
        'for everyone. Never a decision: that is the one kind meant to outlast the ' +
        'work. Export first if you want the record.');
      var cd = el('button', 'rv-mini danger', 'Clear finished');
      cd.type = 'button';
      cd.addEventListener('click', clearDone);
      tidy.appendChild(cd);
      }
    }

    /* Two questions worth answering properly rather than in a tooltip: what the
       keys do, and where what you write ends up. The second one is the one
       somebody's client will ask, and the honest answer is short. */
    function showKeys() {
      var rows = [
        ['N', 'Mark up the screen'],
        ['1 – 4', 'Pin, pen, arrow, circle'],
        ['H', 'Hide or show the markup'],
        ['A', 'All notes'],
        ['⌘ ⏎', 'Save the note you are writing'],
        ['Esc', 'Put away whatever is open, the tools, then the panel, then the card']
      ];
      ask({
        title: 'Keyboard',
        rows: rows,
        cancel: false, yes: 'Close'
      });
    }

    function showPrivacy() {
      ask({
        title: 'Where these notes live',
        body: (SYNC_URL
          ? 'In this browser, and on the board this page is pointed at (' + SYNC_URL + '), ' +
            'which is whatever server the harness was deployed to. That is what lets two ' +
            'people see the same marks. '
          : 'In this browser only. Nothing is being synced anywhere. ') +
          'Images you attach are downscaled and stored inside the note itself, so they ' +
          'travel with it. Nothing is sent anywhere else: the layer has no analytics, no ' +
          'third-party requests and no account. The page in the frame is never messaged ' +
          'and never modified. ' +
          /* Said plainly because it was not said at all, and "nothing is sent
             anywhere else" was doing the work of a promise it could not keep. A
             note carries more than the sentence somebody typed, and the person
             typing it is the one who should know that before they pin it to a
             page with real data on it. */
          'A note also records what you pointed at: the address of the page, the words ' +
          'visible in that part of it, and the shape of the element -- its tag and ' +
          'attribute names, never their values, so nothing hidden in the page travels ' +
          'with the note. ' +
          'Export from this sheet takes a copy you keep.' +
          (mail.state === 'pending' || mail.state === 'confirmed'
            ? ' The email address you gave is kept on that server, off the board, so it ' +
              'can write to you. Stop emails removes it.'
            : ''),
        cancel: false, yes: 'Close'
      });
    }

    /* --- the settings' own verbs --- */

    function toggleTool(id) {
      var t = (db.prefs.tools || DEFAULT_TOOLS).slice();
      var at = t.indexOf(id);
      if (at >= 0) { t.splice(at, 1); setPref('tools', t); return; }
      /* Back where it belongs, not on the end. A tool turned off and on again
         had been landing last, which reads as the list rearranging itself
         behind your back, so it goes in at the place the registry's own order
         puts it relative to whatever is already there. */
      var rank = function (x) {
        for (var i = 0; i < TOOL_SPECS.length; i++) if (TOOL_SPECS[i].id === x) return i;
        return 99;
      };
      var into = 0;
      while (into < t.length && rank(t[into]) < rank(id)) into++;
      t.splice(into, 0, id);
      setPref('tools', t);
    }

    function moveTool(id, by) {
      var t = (db.prefs.tools || DEFAULT_TOOLS).slice();
      var at = t.indexOf(id);
      if (at < 0) return;
      var to = at + by;
      if (to < 0 || to >= t.length) return;
      t.splice(to, 0, t.splice(at, 1)[0]);
      setPref('tools', t);
    }

    /* Editing a label copies the whole set into this browser's preferences
       first. Until then `tags` is null and the host's set is in force, which is
       what lets a host ship a new default and have it actually arrive. */
    function ownTags() {
      if (!db.prefs.tags) {
        db.prefs.tags = tags().map(function (t) {
          return { id: t.id, name: t.name, dot: t.dot };
        });
      }
      return db.prefs.tags;
    }

    function renameTag(i, name) {
      var t = ownTags();
      if (!t[i]) return;
      t[i].name = name.slice(0, 20);
      saveSoon();
      render();               // the chips on every card and row say it too
    }

    var TAG_COLOURS = ['#C084FC', '#38BDF8', '#F472B6', '#A3E635', '#2DD4BF',
                       '#FB923C', '#F87171', '#FCD34D', '#94A3B8'];

    function cycleTagColour(i) {
      var t = ownTags();
      if (!t[i]) return;
      var at = TAG_COLOURS.indexOf(t[i].dot);
      t[i].dot = TAG_COLOURS[(at + 1) % TAG_COLOURS.length];
      save();
      buildSettings();
      render();
    }

    function addTag() {
      var t = ownTags();
      /* Nine is about the ceiling, they render as chips on a 268px card and as
         a filter row in the panel, so a tenth costs a line of both. */
      if (t.length >= 12) { toast('Twelve labels is already more than anyone filters by'); return; }
      var id = 'tag' + Date.now().toString(36);
      t.push({ id: id, name: 'New label', dot: TAG_COLOURS[t.length % TAG_COLOURS.length] });
      save();
      buildSettings();
      render();
      var inputs = settingsEl.querySelectorAll('.rv-list-input');
      var last = inputs[inputs.length - 1];
      if (last) { last.focus(); last.select(); }
    }

    function removeTag(i) {
      var t = ownTags();
      var gone = t[i];
      if (!gone) return;
      var used = db.notes.filter(function (n) { return n.tag === gone.id; }).length;
      var go = function () {
        db.notes.forEach(function (n) {
          if (n.tag === gone.id) { n.tag = ''; n.updated = Date.now(); }
        });
        t.splice(i, 1);
        if (!t.length) db.prefs.tags = null;
        delete tagPick[gone.id];
        save();
        buildSettings();
        render();
      };
      if (!used) { go(); return; }
      ask({
        title: 'Remove the ' + gone.name + ' label?',
        body: used + ' note' + (used > 1 ? 's carry' : ' carries') + ' it. They are not ' +
              'deleted: they lose the label, and that change goes to everyone.',
        yes: 'Remove', danger: true, onYes: go
      });
    }

    function matchesStatus(n) {
      if (filter === 'all') return true;
      if (filter === 'decision') return n.kind === 'decision';
      if (filter === 'archived') return n.status === 'archived';
      // A decision is a record, not outstanding work, so it stays out of the
      // open list where it would read as something still to do.
      if (filter === 'open') return n.status === 'open' && n.kind !== 'decision';
      return n.status === filter;
    }

    /* Everything a person might remember about a note: what it says, who wrote
       it, what it is labelled, and which screen it is on. Not the id, not the
       date, nobody searches for those, and matching them turns a search for
       "1" into every note written in January. */
    function matchesQuery(n) {
      if (!query) return true;
      var t = tagOf(n.tag);
      var hay = (n.text || '') + ' ' + (n.by || '') + ' ' +
                (t ? t.name : '') + ' ' + label(n.screen);
      return hay.toLowerCase().indexOf(query) >= 0;
    }

    function anyTagPicked() {
      for (var k in tagPick) if (tagPick[k]) return true;
      return false;
    }

    function matchesTag(n) {
      return anyTagPicked() ? !!tagPick[n.tag] : true;
    }

    /* Counts are taken AFTER the status filter and BEFORE the label one, so each
       chip answers "how many more would this show me", not "how many exist". */
    function renderTagFilters(byStatus) {
      tagFilters.innerHTML = '';
      var counts = {};
      byStatus.forEach(function (n) { if (n.tag) counts[n.tag] = (counts[n.tag] || 0) + 1; });

      /* ONLY THE LABELS THAT ARE ON SOMETHING.

         Every label used to be here, greyed out at nought, which is a row of
         nine chips answering a question nobody asked, you cannot filter to a
         label nothing carries, so a chip for one is a button that does nothing
         placed where the buttons that do something live. What is left is what
         is actually in this list, plus anything currently picked, so a filter
         never disappears out from under the person using it. */
      tags().forEach(function (t) {
        var c = counts[t.id] || 0;
        if (!c && !tagPick[t.id]) return;
        var chip = tagChip(t.id, !!tagPick[t.id]);
        chip.appendChild(el('b', null, c));
        chip.setAttribute('role', 'button');
        tipFor(chip, c ? ('Show only ' + t.name.toLowerCase() + ' notes')
                       : 'Nothing here carries this any more');
        chip.addEventListener('click', function () {
          tagPick[t.id] = !tagPick[t.id];
          renderDrawer();
        });
        tagFilters.appendChild(chip);
      });

      if (anyTagPicked()) {
        var clr = el('button', 'rv-clear', 'Clear');
        clr.type = 'button';
        clr.addEventListener('click', function () { tagPick = {}; renderDrawer(); });
        tagFilters.appendChild(clr);
      }
    }

    /* Marking a note done in All notes used to be invisible. The status changed,
       the list rebuilt, and the row was simply NOT THERE, the only evidence
       that anything had happened being a number in a badge going down, and the
       next note having quietly moved under the pointer. So the row shows it
       first and leaves afterwards: the tick fills in, the text strikes through,
       the row collapses out of the list. The undo rides on the toast, because
       by then the row it would belong to has gone.

       `holdDrawer` is what buys the time. Everything else re-renders at once,
       the pin changes colour immediately, but the list holds still while the
       row it is about is on its way out, or the rebuild would take the row out
       from under its own animation. */
    var holdDrawer = false;
    var holdTimer = null;

    function setStatusFromRow(n, row, status) {
      var was = n.status;
      n.status = status;
      n.updated = Date.now();
      save();

      row.classList.remove('open', 'done', 'archived');
      row.classList.add(status, 'rv-row-changed');
      var tick = row.querySelector('.rv-card-tools .rv-icon');
      if (tick) tick.classList.toggle('on', status === 'done');

      clearTimeout(holdTimer);
      holdDrawer = true;
      render();                       // pins, cards, the badge, but not this list

      var leaving = !matchesStatus(n) || !matchesTag(n);
      if (leaving) setTimeout(function () { row.classList.add('rv-row-leaving'); }, 380);
      holdTimer = setTimeout(function () {
        holdDrawer = false;
        renderDrawer();
      }, leaving ? 880 : 440);

      toast('Note ' + numberOf(n) + ' ' +
            (status === 'done' ? 'marked done' : status === 'archived' ? 'archived' : 'reopened'),
            { label: 'Undo', fn: function () {
              clearTimeout(holdTimer);
              holdDrawer = false;
              setStatus(n, was);
            } });
    }

    function renderDrawer() {
      // A row is playing its exit, see setStatusFromRow.
      if (holdDrawer) return;
      if (!drawer.classList.contains('open')) return;
      drawerBody.innerHTML = '';

      var byStatus = db.notes.filter(matchesStatus);
      renderTagFilters(byStatus);
      var list = byStatus.filter(matchesTag).filter(matchesQuery);

      searchBox.classList.toggle('on', !!query);

      if (!list.length) {
        drawerBody.appendChild(el('p', 'rv-empty', query
          ? 'Nothing here matches “' + searchIn.value.trim() + '”. It may be under another ' +
            'status, the search only looks at what the filters above have already let through.'
          : (anyTagPicked()
          ? 'Nothing with that label here. Clear the label filter, or try another status.'
          : (filter === 'open'
              ? 'No open notes. Press “Add note”, then mark up the spot you want to talk about: a pin, or draw straight on it.'
              : (filter === 'decision'
                  ? 'No decisions logged. Flag a note as a decision when it settles something you will both want to point back to.'
                  : 'Nothing here.')))));
        return;
      }

      // Whatever is on screen right now goes first, that is what the two of you
      // are looking at. A screen under a DIFFERENT dataset is a separate group,
      // because it is a separate picture: same Archive, nothing in it.
      var order = {};
      list.forEach(function (n) {
        var k = n.screen + '\u0001' + (n.variant || '');
        (order[k] = order[k] || []).push(n);
      });
      var here = function (k) {
        var p = k.split('\u0001');
        return p[0] === screenNow && (!p[1] || p[1] === variantNow);
      };
      var keys = Object.keys(order).sort(function (a, b) {
        if (here(a) && !here(b)) return -1;
        if (here(b) && !here(a)) return 1;
        return groupTitle(a).localeCompare(groupTitle(b));
      });

      // With no screen adapter there is only ever one group, and a heading that
      // says "This screen · 6" over every note in the list is furniture.
      var grouped = keys.length > 1 || keys[0] !== '\u0001';

      /* The list comes in from the top rather than all at once. Capped, and
         tiny, 16ms a row, eight rows deep, because the point is that the eye
         has somewhere to start, not that anybody waits for it. */
      var nth = 0;
      keys.forEach(function (k) {
        var screenKey = k.split('\u0001')[0];
        if (grouped) {
          drawerBody.appendChild(el('div', 'rv-group', groupTitle(k) + ' · ' + order[k].length +
            (here(k) ? ' · on screen' : '')));
        }
        order[k].sort(function (a, b) { return a.n - b.n; }).forEach(function (n) {
          var row = drawerRow(n, screenKey);
          row.style.animationDelay = (Math.min(nth++, 8) * 16) + 'ms';
          drawerBody.appendChild(row);
        });
      });
      /* The rows were just rebuilt, so which one the sheet is has to be said
         again. */
      markSheet();
    }

    /* "Archive" here, "Archive · Brand new" when the notes under it were written
       against data you are not currently looking at. */
    function groupTitle(k) {
      var p = k.split('\u0001');
      var name = label(p[0]);
      if (p[1] && p[1] !== variantNow) name += ' · ' + variantLabel(p[1]);
      return name;
    }

    function drawerRow(n, screenKey) {
      var row = el('div', 'rv-row ' + n.status + (n.kind === 'decision' ? ' decision' : ''));

      /* WHO AND WHAT IT IS, AS ONE MARK.

         The number with the face tucked under its corner, the way a marker and
         the person who dropped it belong together, rather than two circles in
         a row eating the width of the sentence. */
      var id = el('span', 'rv-id');
      var num = el('span', 'rv-num', numberOf(n));
      if (n.kind === 'decision') { num.style.background = 'var(--rv-decision)'; num.style.color = '#fff'; }
      id.appendChild(num);
      id.appendChild(avatar(n.by, 'sm'));

      var body = el('div', 'rv-row-text');
      row.dataset.id = n.id;
      if (editing !== n.id) {
        /* The head: what this note is, and what can be done to it, on one line.
           Same as a card. The note then gets the full width underneath rather
           than sharing it with six buttons. */
        var rhead = el('div', 'rv-row-head');
        rhead.appendChild(id);
        rhead.appendChild(toolRow(n, 'row', row));
        row.appendChild(rhead);
      } else {
        row.appendChild(id);
      }

      if (editing === n.id) {
        row.classList.add('editing');
        body.appendChild(editor(n, 'row'));
        row.appendChild(body);
        return row;
      }

      // The whole row is the target, not just the little arrow: going to the
      // thing you are reading about is the main verb in this list. Unless the
      // host gave us no way to navigate, in which case it is a plain row.
      var here = n.screen === screenNow && inVariant(n);
      var away = !inVariant(n) ? variantLabel(n.variant) : '';
      if (here || canGo()) {
        row.classList.add('jumpable');
        row.title = here ? 'Show me this one'
                  : (away ? 'Go to ' + label(n.screen) + ' in ' + away
                          : 'Go to ' + label(n.screen));
        row.addEventListener('click', function (e) {
          // The row is the jump target, but it also CONTAINS controls: the tool
          // icons, and Agree on a decision. Without this, clicking Agree also
          // jumped, which closed the drawer, and every later filter click then
          // rendered into a closed drawer and silently did nothing, leaving a
          // stale list on screen. Anything interactive keeps its own click.
          if (e.target.closest('button, a, textarea, input, label')) return;
          jumpToNote(n);
        });
      }

      // The label leads the line rather than trailing it: in a long list the
      // point of a label is to be scannable down the left, not found per row.
      if (n.tag) {
        var rc = tagChip(n.tag);
        rc.style.marginRight = '6px';
        rc.style.transform = 'translateY(1px)';
        body.appendChild(rc);
      }
      // Written against data that is not loaded. Say so on the row rather than
      // only in the group heading, because a filtered list loses its headings.
      if (away) {
        var vc = el('span', 'rv-tag rv-variant', away);
        vc.style.marginRight = '6px';
        vc.style.transform = 'translateY(1px)';
        vc.title = 'Written against the ' + away + ' data';
        body.appendChild(vc);
      }
      body.appendChild(document.createTextNode(n.text));
      if (n.shots && n.shots.length) body.appendChild(shotStrip(n));
      if (replyOf(n)) body.appendChild(replyLine(n));
      if (n.issue && n.issue.ref) body.appendChild(issueChip(n));
      /* THE TOOLS SHARE THE DATE'S LINE.

         They used to be a column beside the text, which on a 380px panel cost
         150px of it: every note wrapped at about half the width it had, three
         ragged lines beside six buttons nobody was reaching for. The date is
         eleven characters and then nothing, so the icons go on the end of it
         and the sentence gets the whole width. */
      body.appendChild(el('span', 'rv-row-when',
        (ACCOUNT && n.by && !n.account ? n.by + ' (guest) · ' : '') +
        new Date(n.created).toLocaleString('en-GB',
          { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) +
        ((n.strokes && n.strokes.length) ? ' · marked up' : '') +
        ((n.shots && n.shots.length) ? ' · ' + n.shots.length + ' image' +
          (n.shots.length > 1 ? 's' : '') : '')));
      if (n.kind === 'decision') body.appendChild(agreeRow(n));
      row.appendChild(body);
      return row;
    }

    /* Go to a note: put the app on its screen, scroll that screen to the spot the
       pin was dropped on, and flash the pin. Crossing to another screen may mean
       reloading the frame, so the reveal has to wait for the app to come back:
       see pendingJump in tick(). */
    var pendingJump = null;
    var settleH = -1;   // last seen scrollHeight, to tell "still painting" from "done"

    function jumpToNote(n) {
      if (!n || n.status === 'archived') return;
      if (!shown()) { db.visible = true; save(); syncShowBtn(); onLayout(); }
      openId = n.id;              // asked for by name, so show what it says
      /* All notes STAYS OPEN. It is a list you work from, read one, look at
         the prototype, come back to the next, and a panel that shut itself
         the moment you used it made that a fight. Nothing needs it out of the
         way either: the cards now lay out inside what the panel leaves. */
      settleH = -1;
      if (n.screen === screenNow && inVariant(n)) { revealNote(n); return; }
      pendingJump = n.id;
      if (!goToScreen(n)) pendingJump = null;
    }

    function revealNote(n, tries) {
      tries = tries || 0;
      var sc = scroller();
      var again = function () { setTimeout(function () { revealNote(n, tries + 1); }, 110); };

      if (!n.fixed && tries < 40) {
        // Straight after a reload the app has not painted, so there is nothing to
        // scroll; and while it IS painting its scroller keeps getting taller, so a
        // scroll set too early is clamped to a height that no longer applies.
        // Wait for a scroller whose height has stopped changing.
        if (!sc) { again(); return; }
        if (sc.scrollHeight !== settleH) { settleH = sc.scrollHeight; again(); return; }
      }
      settleH = -1;

      if (sc && !n.fixed) {
        var hereY = projectY(n, sc.scrollTop);
        // Leave it alone if the pin is already comfortably on the glass: jumping
        // to something you can already see should not shove the screen about.
        if (hereY < APP_H * 0.10 || hereY > APP_H * 0.86) {
          var want = Math.max(0, noteDocY(n) - APP_H * 0.4);
          sc.scrollTop = Math.min(want, Math.max(0, sc.scrollHeight - sc.clientHeight));
        }
      }
      render();
      setActive(n.id);
      var e = pinEls[n.id];
      if (!e) return;
      /* Grown for the whole flash. A deep link that lands on a 12px dot has
         not really answered "which one?", however hard the dot is pulsing. */
      clearTimeout(growTimer);
      grownId = n.id;
      e.classList.remove('pulse');
      void e.offsetWidth;                 // restart the animation
      e.classList.add('pulse');
      e.classList.add('grow');
      setTimeout(function () { e.classList.remove('pulse'); shrinkPin(n.id); }, 3600);
    }

    /* Bring a note's row into view in the drawer, widening the filter if the
       note is hidden by it: clicking a pin must always land somewhere. */
    /* KEEP THE MARK IN SIGHT WHILE ITS NOTE IS OPEN.

       On a phone the sheet rises out of the bottom of the screen and takes a
       third of it, so a marker placed anywhere down there is behind the note
       being written about it - at the one moment it has to be visible. You
       tapped a row, and now you cannot see which row you tapped.

       Same judgement as revealNote(): if it is already comfortably on the glass
       the page is left where it is, because shoving the screen about to show
       somebody something they are already looking at is its own annoyance. The
       only difference is where "the glass" ends, which on a phone is where the
       sheet begins.

       Content-anchored marks only. A mark on a fixed header or tab bar does not
       move when the page scrolls, so there is nothing scrolling could do for it
       except move everything else. */
    function keepClear(id) {
      if (!PHONE_ON) return;
      var n = byId(id), sc = scroller();
      if (!n || !sc || n.fixed) return;

      var sheet = drawer.classList.contains('open')
                ? drawer.getBoundingClientRect().height : 0;
      var top   = APP_H * 0.10;               // clear of the app's own header
      var floor = APP_H - sheet - 28;         // and of the sheet, with room for the pin
      if (floor <= top) return;               // nothing left to aim at

      var y = projectY(n, sc.scrollTop);
      if (y >= top && y <= floor) return;     // already in sight

      /* A third of the way down what is left, so there is room above it for
         whatever the note is about as well as for the marker itself. */
      var want = noteDocY(n) - (top + (floor - top) * 0.34);
      want = Math.min(Math.max(0, want), Math.max(0, sc.scrollHeight - sc.clientHeight));
      if (Math.abs(want - sc.scrollTop) < 2) return;

      /* Glides, so that it reads as the page making room rather than as the
         page jumping, and so that it travels alongside the sheet coming up
         rather than in a separate movement before or after it. */
      if (REDUCED || !sc.scrollTo) sc.scrollTop = want;
      else try { sc.scrollTo({ top: want, behavior: 'smooth' }); }
           catch (e) { sc.scrollTop = want; }
    }

    function revealInDrawer(id) {
      /* ON A PHONE, ONE NOTE. Tapping a pin is a question about that pin, and
         the answer used to be the whole list with its row scrolled into the
         middle: the note you asked about, surrounded by every other note, on
         top of the page you were pointing at.

         Not when the list is already open, which means the reviewer asked for
         it and is reading down it; then this still just brings the row to
         where they can see it. */
      if (PHONE_ON && (!drawer.classList.contains('open') || sheetForNote)) {
        sheetForNote = id;
      }
      openDrawer(true);
      var row = drawerBody.querySelector('[data-id="' + id + '"]');
      if (!row) {
        filter = 'all';
        tagPick = {};
        Array.prototype.forEach.call(drawer.querySelectorAll('.rv-chip'), function (o) {
          o.classList.toggle('on', o.dataset.f === 'all');
        });
        renderDrawer();
        row = drawerBody.querySelector('[data-id="' + id + '"]');
      }
      if (row) {
        row.classList.add('active');
        row.scrollIntoView({ block: 'center' });
      }
      markSheet();
      /* After markSheet(), which is what decides whether this is the one-note
         sheet or the whole list, and so how tall the panel is about to be. */
      keepClear(id);
    }

    /* ---- Export / import -------------------------------------------------- */

    function stamp() {
      var d = new Date();
      return d.getFullYear() + '-' + ('0' + (d.getMonth() + 1)).slice(-2) + '-' + ('0' + d.getDate()).slice(-2);
    }

    function download(name, mime, text) {
      var url = URL.createObjectURL(new Blob([text], { type: mime }));
      var a = document.createElement('a');
      a.href = url; a.download = name;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(function () { URL.revokeObjectURL(url); }, 2000);
    }

    function exportJson() {
      download(SLUG + '-notes-' + stamp() + '.json', 'application/json', JSON.stringify(db, null, 2));
    }

    /* Grouped by what you do with it rather than by screen: the decisions are
       the part worth keeping, the open notes are the work, and the done ones are
       just proof it happened. */
    function exportMd() {
      var out = ['# ' + PROJECT + ' review notes', '',
                 '_' + db.notes.length + ' notes · exported ' + new Date().toLocaleString('en-GB') + '_', ''];

      var decisions = db.notes.filter(function (n) { return n.kind === 'decision'; });
      var open      = db.notes.filter(function (n) { return n.kind !== 'decision' && n.status === 'open'; });
      var done      = db.notes.filter(function (n) { return n.kind !== 'decision' && n.status === 'done'; });
      var archived  = db.notes.filter(function (n) { return n.kind !== 'decision' && n.status === 'archived'; });

      var line = function (n, box) {
        var bits = ['- ' + box + ' **' + numberOf(n) + '.** ' + n.text.replace(/\n/g, '\n      ')];
        bits.push('      _' + label(n.screen) +
          (n.variant ? ' · ' + variantLabel(n.variant) : '') +
          (n.by ? ' · ' + n.by : '') +
          ' · ' + new Date(n.created).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' }) +
          ((n.strokes && n.strokes.length) ? ' · marked up' : '') + '_');
        if (n.tag) bits.push('      Label: ' + (tagOf(n.tag) || {}).name);
        if (n.agreed && n.agreed.length) bits.push('      ✓ ' + agreedLine(n));
        return bits.join('  \n');
      };

      var section = function (title, rows, box) {
        if (!rows.length) return;
        out.push('## ' + title + '  \n');
        rows.sort(function (a, b) { return a.n - b.n; }).forEach(function (n) { out.push(line(n, box)); });
        out.push('');
      };

      section('Decisions', decisions, '◆');
      section('To fix', open, '[ ]');
      section('Done', done, '[x]');
      section('Archived', archived, '[-]');

      download(SLUG + '-notes-' + stamp() + '.md', 'text/markdown', out.join('\n'));
    }

    /* Merge, never replace: an import adds what this browser has not seen and
       keeps whichever copy of a shared id was edited last. */
    /* Fold somebody else's copy into this one. The server runs this same rule
       on its side, which is what lets both ends push whatever they have and
       still agree afterwards without either being the authority:

         - for a given id, the higher `updated` wins;
         - a tombstone beats any note stamped at or before it.

       Returns how many arrived that this browser had never seen, and whether
       anything at all moved, the caller needs the second to know whether a
       re-render is worth it on a ten-second poll that is usually a no-op. */
    function absorb(incoming) {
      if (!incoming) return { added: 0, changed: false };
      var added = 0, changed = false;

      var tomb = incoming.deleted;
      if (tomb) {
        Object.keys(tomb).forEach(function (id) {
          var ts = tomb[id];
          if (typeof ts !== 'number') return;
          if (ts > (db.deleted[id] || 0)) { db.deleted[id] = ts; changed = true; }
        });
      }

      (incoming.notes || []).forEach(function (n) {
        if (!n || !n.id) return;
        // Arrived older than its own tombstone: somebody deleted it after this
        // sender last looked. Dropping it here is what stops a tab left open
        // overnight from undoing a Clear done.
        if ((n.updated || 0) <= (db.deleted[n.id] || -1)) return;
        safeShots(n);
        var mine = byId(n.id);
        if (!mine) { db.notes.push(n); added++; changed = true; }
        else if ((n.updated || 0) > (mine.updated || 0)) {
          db.notes[db.notes.indexOf(mine)] = n;
          changed = true;
        }
      });

      // Tombstones that arrived in this same batch still have to be applied to
      // what was already here.
      var before = db.notes.length;
      db.notes = db.notes.filter(function (n) {
        return (n.updated || 0) > (db.deleted[n.id] || -1);
      });
      if (db.notes.length !== before) changed = true;

      return { added: added, changed: changed };
    }

    function merge(incoming, quiet) {
      if (!incoming || !incoming.notes) return 0;
      var r = absorb(incoming);
      if (r.changed) save();
      if (!quiet) toast(r.added ? r.added + ' note' + (r.added > 1 ? 's' : '') + ' imported'
                                : 'Nothing new, every one of those was already here');
      render();
      return r.added;
    }

    fileIn.addEventListener('change', function () {
      var f = fileIn.files && fileIn.files[0];
      if (!f) return;
      var r = new FileReader();
      r.onload = function () {
        try { merge(JSON.parse(r.result)); }
        catch (e) { toast('That file is not a notes export'); }
        fileIn.value = '';
      };
      r.readAsText(f);
    });

    /* ---- Sync ------------------------------------------------------------
       localStorage is no longer where the notes live; it is the copy this
       browser keeps so that a flat tyre at the server costs nobody a sentence.
       The server is where they are kept.

       The shape is deliberately dumb, because clever sync is how sync goes
       wrong. There is no session, no socket and no change log:

         - a write pushes the WHOLE board, debounced, and the server merges it;
         - a poll asks "anything past rev N?" and is a tiny reply when not;
         - both ends run the same merge, so ordering does not matter and a
           reply that overtakes another cannot corrupt anything.

       Pushing everything is wasteful in theory and irrelevant here: a heavy
       round of review is a few hundred notes, and the alternative, tracking
       which ones are dirty, is exactly the bookkeeping that produces notes
       that quietly never left. */

    var syncRev    = -1;      // last rev this browser has seen. -1 = never synced
    var syncBusy   = false;   // a request is in the air
    var syncAgain  = false;   // ...and something changed while it was
    var pushTimer  = null;
    var pullTimer  = null;
    var lastPushed = null;    // payload of the last accepted push, to skip no-ops

    var SYNC_WORDS = {
      busy: ['Saving…',  'Sending these notes to the server'],
      ok:   ['Saved',    'These notes are on the server, not only in this browser'],
      off:  ['Not saved', 'The server cannot be reached right now. Nothing is lost, ' +
                          'the notes are safe in this browser and go up by themselves ' +
                          'when it answers again.']
    };

    function setSync(state) {
      if (!syncEl) return;
      var w = SYNC_WORDS[state] || SYNC_WORDS.off;
      syncEl.className = 'rv-sync ' + state;
      /* A dot, and the words in the tooltip. Only the state worth interrupting
         for spends the tooltip on an explanation as well as a name. */
      syncEl.dataset.tip = state === 'off' ? w[0] + ', ' + w[1] : w[0];
      syncEl.setAttribute('aria-label', w[0] + '. ' + w[1]);
    }

    /* Only the notes and the tombstones travel. `me`, `visible` and the tool
       you last picked are this browser's business, and sending them would mean
       whoever saved last renames everybody else. */
    function syncPayload() {
      return JSON.stringify({ notes: db.notes, deleted: db.deleted });
    }

    function afterSync(d) {
      syncRev = d.rev;
      var r = absorb(d);
      // writeLocal, NOT save: save would queue another push of what we were
      // just sent, and the two ends would volley it between them forever.
      if (r.changed) { writeLocal(); render(); }
      setSync('ok');
    }

    function asJson(r) {
      if (!r.ok) throw new Error('HTTP ' + r.status);
      var type = r.headers.get('content-type') || '';
      // A missing endpoint does not always 404, an SPA fallback answers 200
      // with index.html. Trusting `ok` alone would parse a web page as notes.
      if (type.indexOf('json') < 0) throw new Error('not json');
      return r.json();
    }

    function doPush() {
      if (!SYNC_URL) return;
      if (syncBusy) { syncAgain = true; return; }
      var body = syncPayload();
      if (body === lastPushed && syncRev >= 0) { setSync('ok'); return; }
      syncBusy = true;
      setSync('busy');
      fetch(SYNC_URL, {
        method: 'POST', cache: 'no-store',
        headers: syncHeaders({ 'Content-Type': 'application/json' }),
        body: body
      })
        .then(asJson)
        .then(function (d) {
          if (!d || !d.ok) throw new Error('refused');
          lastPushed = body;
          afterSync(d);
        })
        .catch(function () { setSync('off'); })
        .then(function () {
          syncBusy = false;
          if (syncAgain) { syncAgain = false; pushSoon(); }
        });
    }

    /* Called from save(), so every edit schedules one. The debounce is what
       turns a typed sentence into a single request instead of thirty. */
    function pushSoon() {
      if (!SYNC_URL) return;
      clearTimeout(pushTimer);
      pushTimer = setTimeout(doPush, SYNC_DEBOUNCE);
    }

    function doPull() {
      if (!SYNC_URL || syncBusy) return;
      var url = SYNC_URL + (SYNC_URL.indexOf('?') < 0 ? '?' : '&') + 'rev=' + syncRev;
      syncBusy = true;
      fetch(url, { cache: 'no-store', headers: syncHeaders() })
        .then(asJson)
        .then(function (d) {
          if (!d || !d.ok) throw new Error('refused');
          if (d.changed) afterSync(d);
          else { syncRev = d.rev; setSync('ok'); }
        })
        .catch(function () { setSync('off'); })
        .then(function () { syncBusy = false; });
    }

    if (SYNC_URL) {
      setSync('busy');
      /* The first contact is a PUSH, not a pull, and that is the whole
         migration story: whatever this browser has been holding in
         localStorage goes up, whatever everyone else wrote comes back, in one
         round trip. Nobody has to export and re-import anything. */
      doPush();

      setTimeout(function () { checkConnections(); }, 1500);
      pullTimer = setInterval(function () {
        if (!document.hidden) doPull();
        // Connected tools, while somebody is looking at it.
        if (!document.hidden && Date.now() - conns.at >
            (sheet.classList.contains('open') ? 20000 : 60000)) checkConnections();
      }, SYNC_POLL);

      /* Coming back to a tab that has been in the background for an hour should
         not show an hour-old board while it waits for the next tick. */
      on(document, 'visibilitychange', function () {
        if (!document.hidden) doPull();
      });

      /* A tab being closed mid-sentence is the one case the debounce cannot
         cover, so spend the last moment on it. keepalive lets the request
         outlive the page; browsers that do not support it simply ignore it and
         the note is still in localStorage for next time. */
      on(window, 'pagehide', function () {
        if (!SYNC_URL) return;
        var body = syncPayload();
        if (body === lastPushed) return;
        try {
          fetch(SYNC_URL, {
            method: 'POST', keepalive: true,
            headers: syncHeaders({ 'Content-Type': 'application/json' }),
            body: body
          });
        } catch (e) { /* nothing useful to do at this point in a page's life */ }
      });
    }

    /* A notes.json sitting next to the harness is picked up on load and merged,
       which is how a round of notes travels with a deploy instead of living in
       one person's browser. Pass seedUrl:null to turn it off. */
    if (SEED_URL) {
      try {
        fetch(SEED_URL, { cache: 'no-store' })
          .then(function (r) {
            // A missing seed does not always 404: an SPA fallback hands back
            // index.html with a 200. Check the type rather than trusting ok.
            var type = r.headers.get('content-type') || '';
            if (!r.ok || type.indexOf('json') < 0) return null;
            return r.json();
          })
          .then(function (d) { if (d) merge(d, true); })
          .catch(function () { /* no seed file, or file:// */ });
      } catch (e) { /* fetch unavailable */ }
    }

    /* ---- Wiring ----------------------------------------------------------- */

    meInput.value = db.me || '';
    renderAccount();
    meInput.addEventListener('input', function () {
      db.me = meInput.value.slice(0, 24);
      saveSoon();
      // A name typed down here also unlocks a note being written up there.
      syncNameUi(meInput);
    });

    btnAdd.addEventListener('click', function () { armWith('pin'); });
    btnDraw.addEventListener('click', function () { armWith(lastDraw); });

    btnShow.addEventListener('click', function () {
      db.visible = !shown();
      save();
      if (!shown()) arm(false);
      syncShowBtn();
      onLayout();
      render();
    });

    function syncShowBtn() {
      btnShow.firstElementChild.outerHTML = svg(shown() ? 'eye' : 'eyeOff');
      btnShow.classList.toggle('rv-muted-btn', !shown());
      tipFor(btnShow, shown() ? 'Hide markup · H' : 'Show markup · H');
    }

    btnList.addEventListener('click', function () {
      /* Asked for by name, so it is the list from here on and stays put when
         the note being written is sent. */
      sheetForNote = null;
      markSheet();
      openDrawer(!drawer.classList.contains('open'));
    });
    /* Nothing closes this but the reviewer. All notes is a list you work FROM,
       read a note, look at the prototype, come back, and a panel that shuts
       the moment you touch anything else makes that a fight. It closes when you
       ask it to: the toolbar button again, the X, or Escape. */
    pick('[data-rv="close"]').addEventListener('click', closeDrawer);
    pick('.rv-conn-notice').addEventListener('click', showConnections);

    pick('[data-rv="settings"]').addEventListener('click', function () {
      openSheet(!sheet.classList.contains('open'));
    });
    pick('[data-rv="sheet-back"]').addEventListener('click', function () { openSheet(false); });
    pick('[data-rv="sheet-close"]').addEventListener('click', closeDrawer);

    /* Search narrows what the filters have already let through, rather than
       reaching past them. Two controls that each ignored the other would mean a
       result you cannot explain: "Open" selected, and an archived note in the
       list because its text matched. */
    searchIn.addEventListener('input', function () {
      query = searchIn.value.trim().toLowerCase();
      renderDrawer();
    });
    searchIn.addEventListener('keydown', function (e) {
      if (e.key !== 'Escape') return;
      // The search owns Escape while there is something in it, closing the
      // whole panel because you wanted to clear a word is a poor trade.
      e.stopPropagation();
      if (!query) { openDrawer(false); return; }
      clearSearch();
    });
    pick('[data-rv="unsearch"]').addEventListener('click', function () {
      clearSearch();
      searchIn.focus();
    });

    function clearSearch() {
      searchIn.value = '';
      query = '';
      renderDrawer();
    }
    /* Escape, from inside the sheet. The document-level shortcuts deliberately
       stand aside when a text field has the focus, otherwise every letter
       typed into the name box would arm a note, and opening settings puts the
       focus straight into one. So the sheet closes itself. */
    sheet.addEventListener('keydown', function (e) {
      if (e.key !== 'Escape') return;
      e.stopPropagation();
      openSheet(false);
    });


    Array.prototype.forEach.call(drawer.querySelectorAll('.rv-chip'), function (c) {
      c.addEventListener('click', function () {
        filter = c.dataset.f;
        Array.prototype.forEach.call(drawer.querySelectorAll('.rv-chip'), function (o) {
          o.classList.toggle('on', o === c);
        });
        renderDrawer();
      });
    });

    /* Single-key shortcuts on a page somebody else owns.

       `n` arms a note, `h` hides, `a` opens the list, `1`-`4` pick a tool, and
       every one of them calls preventDefault. That is fine while the guard below
       is right about whether the person is typing, and the guard was wrong in
       two ways that both end the same: a letter the customer typed into their
       OWN form never appears, and the notes panel opens instead.

       First, `e.target` on a listener bound to `document` is RETARGETED to the
       outermost shadow host, so an `<input>` inside a web component reads as
       `<sl-input>` or `<ion-input>` -- not INPUT, not contentEditable, guard
       passes. That is most modern design systems: Lit, Shoelace, Ionic,
       Salesforce Lightning. `composedPath()[0]` is the element actually focused,
       through any number of shadow roots.

       Second, the list left out `<select>`, where a letter is type-ahead, and
       anything wearing `role="textbox"`.

       The backstop under both: if what is focused is not ours, the keystroke is
       not ours either. A host page with its own `a` shortcut keeps it. */
    function typingSomewhereElse(e) {
      var t = (e.composedPath && e.composedPath()[0]) || e.target;
      if (!t || t.nodeType !== 1) return false;
      var tag = t.tagName;
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || tag === 'OPTION') return true;
      if (t.isContentEditable) return true;
      if (t.getAttribute && /^(?:textbox|searchbox|combobox|spinbutton)$/.test(t.getAttribute('role') || '')) return true;
      /* Focus is on something of the host page's rather than something of ours.
         `closest` stops at a shadow boundary, which is why the path is asked
         first and this is only the last word. */
      if (t.closest && !t.closest('.rv-layer, .rv-toolbar, .rv-drawer, .rv-modal, .rv-card, .rv-stage')) {
        if (t !== document.body && t !== document.documentElement && t.tabIndex >= 0) return true;
      }
      return false;
    }

    if (opts.keys !== false) {
      on(document, 'keydown', function (e) {
        if (typingSomewhereElse(e)) return;
        // A question is on screen: every key belongs to it, not to the tools.
        if (asking()) { if (e.key === 'Escape') closeAsk(false); return; }
        if (e.metaKey || e.ctrlKey || e.altKey) return;
        if (e.key >= '1' && e.key <= '4') {
          e.preventDefault();
          setTool(['pin', 'pen', 'arrow', 'circle'][Number(e.key) - 1]);
          if (!arming) arm(true);
        }
        else if (e.key === 'n') { e.preventDefault(); armWith('pin'); }
        else if (e.key === 'h') { e.preventDefault(); btnShow.click(); }
        else if (e.key === 'a') { e.preventDefault(); btnList.click(); }
        else if (e.key === 'Escape') {
          if (arming) arm(false);
          else if (sheet.classList.contains('open')) openSheet(false);
          else if (drawer.classList.contains('open')) closeDrawer();
          else if (openId) openCard(null);
        }
      });
    }

    /* ---- The tick --------------------------------------------------------- */
    /*
       The app is not instrumented, so this layer watches instead: which screen
       is showing (from the adapter) and where its scroller is. A structural
       change re-renders; everything else just re-places.
    */

    var rafPending = false;
    function schedule() {
      if (rafPending) return;
      rafPending = true;
      requestAnimationFrame(function () { rafPending = false; position(); });
    }

    function tick() {
      var s = screenOf(), vr = variantOf();
      if (s !== screenNow || vr !== variantNow) {
        screenNow = s;
        variantNow = vr;
        scrollEl = null;                 // new screen, new scroll container
        if (editing) { var ed = byId(editing); if (ed) commit(ed); else editing = null; }
        render();
        if (pendingJump) {
          var pj = byId(pendingJump);
          if (pj && pj.screen === screenNow && inVariant(pj)) { pendingJump = null; revealNote(pj); }
        }
        return;
      }
      var now = sig();
      if (now !== lastSig) render();
      else schedule();
    }

    /* The two listeners this layer puts INSIDE the prototype's own document.
       Held onto rather than fired and forgotten, for two reasons that both cost
       a bug:

         - THE IFRAME OUTLIVES THIS MOUNT. Switching device destroys the layer
           and builds another one without reloading the app, so a mount that has
           been destroyed has to stop listening, or every click in the
           prototype goes on calling a dead mount's openCard() as well as the
           live one's.
         - attach() runs again on every load, and adding a second copy on top of
           the first is how one click becomes two.
    */
    var inFrame = null;

    function detachFrame() {
      if (!inFrame) return;
      try {
        inFrame.doc.removeEventListener('scroll', inFrame.scroll, true);
        inFrame.doc.removeEventListener('click', inFrame.click, true);
      } catch (e) { /* the document has gone, and its listeners with it */ }
      inFrame = null;
    }

    function attach() {
      scrollEl = null;
      variantNow = '';                   // force the next tick to notice
      detachFrame();
      try {
        var doc = frame.contentDocument;
        if (doc) {
          // Scroll does not bubble, so capture. One listener on the document
          // survives the app swapping the scroller out underneath it.
          var onScroll = function () { schedule(); };
          /* Going back to driving the prototype puts the open card away. The app
             is still never messaged, this only listens, the same way the scroll
             above does, but a card left open over a screen the reviewer has
             moved on from is exactly the clutter one-card-at-a-time is for.

             THE GUARD IS NOT OPTIONAL WHEN THE APP IS THIS PAGE. Mounted around
             an iframe, this listener is on the prototype's document and can only
             ever see clicks on the prototype. Mounted ON a page, the app's
             document IS this one, so the same listener sees every click the
             layer's own UI receives, and clicking into the note you are
             currently writing closed it and buried it as empty.

             Asking the elements rather than matching class names, because the
             toolbar is the host's markup and this file does not get to know what
             it is called. The three that live on <body> are outside both. */
          var onClick = function (e) {
            var t = e.target;
            if (!t || t.nodeType !== 1) return;
            /* THE GUARDS FIRST, ALWAYS. Mounted around an iframe this listener
               only ever sees the prototype, and the order does not matter.
               Mounted ON a page the app's document IS this one, so it sees
               every tap the layer's own panel receives too, and anything that
               acts before these three acts on taps meant for the panel. */
            if (stage.contains(t) || toolbar.contains(t)) return;
            if (!t.isConnected) return;
            if (t.closest('.rv-drawer, .rv-modal, .rv-toast, .rv-tip')) return;
            if (PHONE_ON && sheetForNote && !arming) { sheetAway(); return; }
            if (arming || !openId) return;
            openCard(null);
          };
          doc.addEventListener('scroll', onScroll, true);
          doc.addEventListener('click', onClick, true);
          inFrame = { doc: doc, scroll: onScroll, click: onClick };
        }
      } catch (e) { /* not ready yet, or cross-origin */ }
      screenNow = '';
      tick();
    }

    /* Clicking away puts the card down, OUTSIDE the device as well as inside
       it. Inside is the listener above; this is everywhere else: the stage, the
       page around it, the device's own bezel.

       Controls keep their clicks. Pressing a button is aiming at the button,
       not clicking away from the note, which covers the toolbar, the drawer's
       filters, the dialog and a pin, wherever the host happens to keep them. */
    /* Tapping the page while the sheet is one note puts it away. A sheet that
       is one note is a thing you opened by pointing at something; tapping
       somewhere else is how anything else that behaves like that closes. The
       full list is not included: that one was asked for by name and closes
       from its own button. */
    on(document, 'click', function (e) {
      if (!PHONE_ON || !sheetForNote || arming) return;
      var t = e.target;
      if (!t || !t.closest) return;
      /* THE THING THAT WAS TAPPED HAS ALREADY BEEN REBUILT. Opening a fold in
         Settings rebuilds the whole sheet, so by the time this runs the row
         that was tapped is detached, and `closest` walking a detached tree
         finds no drawer above it: a tap INSIDE the panel read as a tap outside
         it and put the panel away. The neighbouring handler below has the same
         line for the same reason. A tap the UI has already acted on is not a
         tap away from anything. */
      if (!t.isConnected) return;
      if (t.closest('.rv-drawer, .rv-modal, .rv-toast, .rv-tip, .rv-pin, .rv-armbar')) return;
      if (toolbar && toolbar.contains && toolbar.contains(t)) return;
      sheetAway();
    });

    on(document, 'click', function (e) {
      if (!openId || arming || swallowClick) return;
      var t = e.target;
      if (!t || !t.closest) return;
      /* The thing that was clicked has already been rebuilt, a drawer row that
         opened this very card, say, replaced by the render that opening it
         caused. An orphan cannot be asked what it was part of (`closest` walks
         a detached tree and finds no drawer above it), and a click that the UI
         has already acted on is not a click AWAY from anything. */
      if (!t.isConnected) return;
      if (t.closest('.rv-card, .rv-pin, .rv-row, .rv-drawer, .rv-armbar, .rv-modal, .rv-toast, .rv-edge')) return;
      if (t.closest('button, a, input, select, textarea, label')) return;
      openCard(null);
    });

    // Leaving the page mid-note commits what was typed rather than losing it.
    on(window, 'pagehide', function () {
      if (!editing) return;
      var ed = byId(editing);
      if (ed && ed.text.trim()) { ed.updated = Date.now(); save(); }
    });

    on(frame, 'load', attach);
    var timer = setInterval(tick, opts.pollMs != null ? opts.pollMs : 220);
    on(window, 'resize', function () { render(); });

    /* Below the host's mobile breakpoint, PHONE MODE: the same tool, laid out
       for a thumb. All notes comes up from the bottom instead of in from the
       side, the toolbar stands still instead of hiding behind a hover, and the
       cards were already in the drawer at this width rather than in gutters
       there is no room for.

       IT USED TO SWITCH ITSELF OFF HERE, on the argument that this is a desk
       tool: two people at a screen, pointing. That argument was about the
       WALKTHROUGH, a prototype in a drawn phone on a desk display, and it did
       not survive the tool going onto real sites. Half the people who will ever
       be shown a staging site are shown it on a phone, and what they got was a
       page with the toolbar still on it and nothing behind the buttons: the
       pins, the ink and the drawer were all `display: none`, so Add note armed
       something that could not be clicked and All notes opened a panel that was
       not there. A tool that is off is fine. A tool that lies about being on is
       not, and standing down is what made the difference invisible.

       `phone: false` brings the old behaviour back for a host that really is
       desk-only, and it is now the only way to get it.

       Driven from here rather than from the host's stylesheet, so that a host
       which moves `mobileBreakpoint` does not also have to remember to move a
       media query. */
    var PHONE_OK = opts.phone !== false;
    var mq = window.matchMedia(MOBILE_Q);
    function standDown() {
      /* `de`, not `el`: `el()` is this file's element builder, and a local of
         that name here would shadow it for anything added to this function
         later. */
      var de = document.documentElement;
      PHONE_ON = PHONE_OK && mq.matches;
      de.classList.toggle('rv-phone', PHONE_ON);
      de.classList.toggle('rv-off', !PHONE_OK && mq.matches);
      /* Not on the first call: applyPrefs() runs on its own a few lines below,
         and it positions things that are not built yet. Every call after this
         is a real change of shape, a phone turned on its side into a width
         that holds gutters, and the docks have to move with it. */
      if (started) { applyPrefs(); keyboard(); }
    }
    if (mq.addEventListener) on(mq, 'change', standDown);
    else if (mq.addListener) {
      mq.addListener(standDown);
      offs.push(function () { mq.removeListener(standDown); });
    }
    standDown();

    /* ---- The keyboard ------------------------------------------------------
       A phone's keyboard does not shrink the page. iOS leaves the layout
       viewport exactly as it was and slides a keyboard over the bottom of it,
       so a sheet docked to the bottom of the screen stays docked to a bottom
       that is now behind the keys, taking the box you are typing in with it.

       `visualViewport` is the part still visible, and the difference between
       the two is what the keyboard took. Two numbers come out of it and go on
       <html>, where the stylesheets pick them up: how far to lift the sheet and
       the toolbar (`--rv-kb`), and how tall the sheet may be (`--rv-sheet-max`,
       which the `min()` in notefix.css takes the smallest of).

       Not on a desktop, where visualViewport also moves for pinch zoom and
       lifting the panel on a zoomed-in page would be nothing but surprising. */
    var vv = window.visualViewport;
    function keyboard() {
      var de = document.documentElement;
      if (!PHONE_ON || !vv) {
        de.style.removeProperty('--rv-kb');
        de.style.removeProperty('--rv-sheet-max');
        de.classList.remove('rv-keys');
        return;
      }
      /* What is hidden BELOW the visible part. `offsetTop` matters: the page
         is often scrolled up to reveal the field, and without it the keyboard
         measures as smaller than it is by exactly that much. */
      var under = Math.round(window.innerHeight - vv.height - vv.offsetTop);
      /* A threshold rather than `> 0`: the address bar collapsing is a few
         pixels of the same measurement and is not a keyboard. */
      var up = under > 120;
      de.style.setProperty('--rv-kb', (up ? under : 0) + 'px');
      /* Room for the toolbar above the sheet, and a floor so that a small
         phone in landscape gets a usable panel rather than a slot. */
      de.style.setProperty('--rv-sheet-max',
                           Math.max(200, Math.round(vv.height - 72)) + 'px');
      de.classList.toggle('rv-keys', up);
    }
    if (vv && vv.addEventListener) {
      on(vv, 'resize', keyboard);
      on(vv, 'scroll', keyboard);
    }
    keyboard();

    /* The panel changes height for reasons no listener here can enumerate: a
       note is typed into and grows, a fold is opened, a filter drops the list
       to nothing. Watching the box itself is the one answer that covers all of
       them. */
    if (window.ResizeObserver) {
      var watchSheet = new ResizeObserver(function () { sheetHeight(); });
      watchSheet.observe(drawer);
      offs.push(function () { watchSheet.disconnect(); });
    }

    applyPrefs();
    started = true;
    syncShowBtn();
    screenNow = screenOf();
    variantNow = variantOf();
    render();
    if (drawerWasOpen) openDrawer(true);

    /* NOW, not only on the frame's next load.

       This used to wait for `load`, which is fine exactly once, the iframe is
       created and mounted in the same breath on a cold page. Every mount after
       that is a device switch or a fill-mode resize, and those deliberately do
       NOT reload the prototype (that is the whole reason the iframe is never
       reparented). So the second mount onwards had no listeners inside the app
       at all: clicking the prototype stopped putting the open card away, and
       scrolling it fell back to the 220ms poll. */
    attach();

    /* ---- What the host gets back ------------------------------------------ */

    return {
      /* Subtract this from the width available to the phone: it is how much the
         gutters are currently taking. Call it from your own fit(). */
      railWidth: railWidth,
      /* Storage keys this layer owns. A "reset the demo" button that clears the
         iframe's localStorage must skip these, or a reset eats the walkthrough. */
      /* Land on a note by id, what a link from outside needs, and what makes
         ?note=<id> work. Returns false if this browser has never seen that id,
         so a caller can say so rather than silently doing nothing. */
      jumpTo: function (id) {
        var n = byId(id);
        if (n) jumpToNote(n);
        return !!n;
      },
      /* The host's account changed: somebody signed in or out. In place, not
         a remount, because the usual moment is halfway through a note, from
         the Sign in beside the name, and a remount would throw that note away. */
      accountChanged: function () {
        var me = signedIn();
        if (me && me.name) {
          db.me = String(me.name).slice(0, 24);
          meInput.value = db.me;
          // A note open for writing is signed by whoever finishes it.
          if (editing && justPlaced === editing) {
            var ed = byId(editing);
            if (ed) { ed.by = ''; delete ed.account; }
          }
          save();
        }
        renderAccount();
        render();
        doPush();
        if (me) offerClaim();
      },
      storageKeys: function () { return [NOTES_KEY, NOTES_BAK, WHO_KEY]; },
      notes: function () { return db.notes.slice(); },
      /* Force a round trip, useful after something outside this layer has
         reason to believe the board moved. No-op without a sync url. */
      sync: function () { doPull(); },
      render: render,
      open: function () { openDrawer(true); },
      close: closeDrawer,
      destroy: function () {
        detachFrame();
        clearInterval(timer);
        clearInterval(pullTimer);
        clearTimeout(pushTimer);
        offs.forEach(function (off) { off(); });
        offs = [];
        var de = document.documentElement;
        de.classList.remove('rv-off', 'rv-phone', 'rv-keys');
        de.style.removeProperty('--rv-kb');
        de.style.removeProperty('--rv-sheet-now');
        de.style.removeProperty('--rv-sheet-max');
        hideToast();
        hideTip();
        [drawer, ink, layer, leaders, cardsEl, modal, toastEl, tipEl].concat(mine)
          .forEach(function (n) { n && n.remove(); });
      }
    };
  }

  global.Notefix = {
    mount: mount,
    biggestScroller: biggestScroller,
    tags: DEFAULT_TAGS
  };

  /* The layer shipped as `Review` in the two harnesses this was vendored from.
     Keeping the old name pointed at the new object means those pages can adopt
     this file without being edited, which is what makes them a regression test
     rather than a rewrite. */
  global.Review = global.Notefix;
})(window);
