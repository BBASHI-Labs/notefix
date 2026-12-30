# Device shells

A phone, a tablet and a browser, around one iframe. Shared by both frames, so
there is exactly one drawing of a phone in this repo rather than two that
quietly diverge, which is the failure this project was started to undo.

```html
<link rel="stylesheet" href="/shells/shells.css">
<script src="/shells/shells.js"></script>
<script>
  var shell = Shells.mount(scaler, { src: '/apps/x/', paper: '#F6F7F9' });
  shell.set({ kind: 'phone', w: 390, h: 844, status: 54 });

  Notefix.mount({
    frame:    shell.frame,
    viewport: shell.viewport,     // the canvas
    device:   shell.device,       // leader lines stop at the metal
    veil:     shell.veil,
    size:     shell.canvas(),     // screen MINUS the status bar
    …
  });
</script>
```

## One structure, three appearances

The obvious build is three chunks of markup swapped in and out. It is wrong for
a reason that only shows up once you try it: **moving an `<iframe>` in the DOM
reloads it.** A device switch would throw away wherever the reviewer had
navigated to and whatever they had scrolled past, every time. A switch you
cannot use twice in a row is not a switch.

So the iframe is created once and never moved. `data-kind` on the root changes
the chrome around it, and the CSS does the rest.

## The sizes are the harness's, not the shell's

A shell is a shape. The numbers arrive as custom properties:

| | |
| --- | --- |
| `--dv-w`, `--dv-h` | the screen |
| `--dv-status` | how much of it the status bar takes, and therefore how far the app is inset below it |

`--dv-status` is `0` for the browser, whose chrome is a band **above** the canvas
rather than an overlay on it. That is the whole structural difference between the
three, and `canvas()` is the one place it is resolved.

## Two things that look like app bugs but are the frame's

**A native app's safe-area insets resolve to 0 in a browser.** Left alone, an app
draws its header at `y: 8` and the notch lands on top of it. The answer is not to
remove the notch, it is to make the status bar part of the chrome and inset the
app below it. It reads as a phone and the content clears the island.

**The layer's coordinate space is the canvas, not the device.** If the status bar
takes 54px, the canvas is 54px shorter than the screen. Hand `Notefix.mount` the
screen height instead and every pin drifts vertically by exactly that much.

## The tablet is not a big phone

A uniform bezel with a camera **on** it, rather than a notch cut **into** the
screen. That is the actual difference between the two objects, and getting it
wrong is what makes a tablet read as a phone that has been stretched.

## Inside another page

Both demos can sit in an iframe on another page, as they do on the site. They
notice (`window.top !== window.self`) and change three things:

- `Shells.rail(el, { pinned: true, key: 'sn_rail_pinned_framed' })`: the
  toolbar starts pinned, because a visitor to someone else's page has no reason
  to guess that it tucks away. The pin still turns auto-hide on, and that choice
  is kept apart from the demo pages' own.
- Links in the masthead open in the top window, not inside the frame.
- Atlas takes `?device=phone|tablet|desktop` as the device, does not remember
  it, and hides its own device buttons, since the page around it has its own.
