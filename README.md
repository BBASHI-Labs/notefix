# Notefix

**Notes that stick to a web page instead of to a screenshot.** Click the thing
that is wrong, say what you mean, and the note stays on that exact element, on
that exact screen, for whoever opens the page next. A note can become an issue
in GitHub, Jira or Trello and closes when the issue does; Slack and email tell
people what changed.

The page under review is never edited and never knows Notefix is there: a
staging build, a prototype, a client's live site. If it opens in a browser, it
can be marked up.

Free, and it runs on your own server: your notes never leave it, and nobody
else hosts them. [PolyForm Shield licence](LICENSE).

![Leaving a note, drawing a ring around a chart, and the list of notes on the page](media/atlas.gif)

*A reviewer pins a note to a number, rings a chart, and opens the list of
everything said on the page.* [Watch it as a video](media/atlas.mp4).

## See how it works

**1. Put one line on your site.** Make a project on your Notefix server and it
gives you a tag to paste in before `</body>`. That is the whole install on the
site's side.

![The project page with the tag to copy](media/dashboard-tag.png)

**2. People leave notes on the page itself.** An orange handle sits on the right
edge. Pin a note to anything, or draw on it; a picture of the page goes with the note.
Your team signs in, and guests can type a name if you let them.

![A note pinned to the status of a project in a table](media/site-note.png)

**3. It works inside phone and tablet frames too,** and a note stays on the
row it was pinned to while the list scrolls.

![Two notes left on a banking app shown in a phone frame](media/kite.gif)

[Watch it on a phone](media/kite.mp4).

**4. The team sees every note in one place,** with who wrote it, on which page,
and whether it is still open. Press one to open the page where it is pinned.

![The Notes tab of a project in the dashboard](media/dashboard-notes.png)

**5. Send notes where the work is.** Connect GitHub Issues, Jira or Trello and a
note becomes an issue with one click, and closes when the issue does. Slack and
email tell people about new notes.

![The Connections tab: GitHub Issues, Jira and Trello](media/dashboard-connections.png)

---

## Run your own

Download the latest release from https://github.com/BBASHI-Labs/notefix/releases, unzip it, and follow its `README.md`: Docker (or
plain Python), a settings file, HTTPS in front, and you sign in. About twenty
minutes, most of it email settings. The same text is in this repository at
[`packages/release/README.md`](packages/release/README.md), and the long
version at [`packages/release/INSTALL.md`](packages/release/INSTALL.md).

Build the download yourself:

```sh
python3 tools/release.py        # dist/notefix-<version>.zip
```

## Try it here

```sh
python3 dev.py                  # http://127.0.0.1:8820
```

Two demo apps, in a phone and in a browser, with the layer on top and a store
behind it. Nothing to install: the server is standard-library Python and one
SQLite file, and the layer is plain JavaScript and CSS with no build step.

| | |
| --- | --- |
| `/mobile/` | **Kite**, a phone app in a phone |
| `/desktop/` | **Atlas**, a responsive app in a phone, a tablet or a browser |
| `:8821/app` | the dashboard, on the store's own port: sign-in links are written to `.dev-notes/outbox/` |

## What is where

| | |
| --- | --- |
| `packages/layer/` | the review layer itself: `notefix.js` and `notefix.css` |
| `packages/embed/` | the one-tag loader that puts the layer on any page |
| `packages/store/` | the server: accounts, projects, the dashboard, the API, connections |
| `packages/connectors/` | GitHub, Jira, Trello, agents, Slack and email |
| `packages/harness/` | the device frames the demos sit in |
| `packages/release/` | the download's README and INSTALL |
| `examples/` | the two demo apps |
| `docs/` | how it all works, and the user guides |
| `test/` | the tests |

## Tests

```sh
for t in test/*_test.py; do python3 "$t"; done    # the server, plain Python
npm install && npm test                            # the layer, in a real browser (Playwright)
```

`test/README.md` says what each one covers.

## Support

Notefix is made by BBASHI Labs in Switzerland and stays free. If you like it, you can
[leave a tip on Ko-fi](https://ko-fi.com/bbashilabs).

## Help and contributing

- Guides: https://docs.notefix.app (sources in `docs/guides/`)
- Bugs and ideas: open an issue. There is no promised support, but issues are read.
- Security problems: see [SECURITY.md](SECURITY.md). Please not in a public issue.
- Changes: see [CONTRIBUTING.md](CONTRIBUTING.md).

Made by BBASHI GmbH, Switzerland.
