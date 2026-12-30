# Contributing

Thank you for wanting to. A few things make a change easy to take:

- **Open an issue first** for anything bigger than a fix, so we can agree on
  the shape before you spend time on it.
- **No dependencies.** The server is standard-library Python and the layer is
  plain JavaScript with no build step. That is the point of both: they drop
  into places that cannot install things.
- **Tests with the change.** `for t in test/*_test.py; do python3 "$t"; done`
  and `npm test` both pass before and after.
- **Small and plain.** One change per pull request, described in plain words:
  what was wrong, and what it does now.

By sending a change you agree it may be used under this project's licence
(PolyForm Shield 1.0.0), and that BBASHI GmbH, which makes Notefix, may also
use it under other terms.
