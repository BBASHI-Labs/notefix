# Notefix

**Notes that stick to a web page instead of to a screenshot.** Click the thing
that is wrong, say what you mean, and the note stays on that exact element for
whoever opens the page next. Notes can become issues in GitHub, Jira or Trello,
and Slack or email tells people what changed.

Version `{{VERSION}}`. Free to use under the PolyForm Shield licence (`LICENSE`).

---

## Twenty minutes: your own Notefix server

This is the whole of Notefix on your own machine: sign-in, projects,
invitations, the dashboard, trackers and email. Your notes never leave it.

You need a server with **Docker** (or **Python 3.8+**), an address for it with
**HTTPS** (`https://notes.acme.com`), and a **mail server** to send sign-in
links through.

**1. Write the settings** to `/etc/notefix.env`, readable only by root:

```sh
NOTEFIX_PUBLIC_URL=https://notes.acme.com
NOTEFIX_ADMINS=you@acme.com
NOTEFIX_TRUST_PROXY=1
NOTEFIX_EMAIL_FROM=Notefix <notes@acme.com>
NOTEFIX_SMTP_HOST=smtp.acme.com
NOTEFIX_SMTP_USER=notes@acme.com
NOTEFIX_SMTP_PASSWORD=...
```

**2. Start it:**

```sh
docker build -t notefix server/
docker run -d --name notefix --restart unless-stopped \
  -p 127.0.0.1:8097:8097 -v notefix-data:/data \
  --env-file /etc/notefix.env notefix
```

**3. Put HTTPS in front** of `127.0.0.1:8097`, on the whole address
(`INSTALL.md` has nginx, Caddy and Apache).

**4. Sign in** at `https://notes.acme.com/app` with the address in
`NOTEFIX_ADMINS`, make a project, and copy the one-line tag it gives you onto
the pages you want reviewed. Invite your team from the project's People page.

That is it. `INSTALL.md` has the long version: running it without Docker,
who may sign up, backups, trackers, upgrading.

---

## What you get

| | |
| --- | --- |
| **Pins** | a note on an exact element, which survives reload and travels to everybody |
| **Ink** | draw, circle or point at something. The drawing *is* the note |
| **Pictures** | each note gets a picture of the page it was written on, which its writer can take off |
| **Cards** | one at a time, draggable, resizable, parked beside what they are about |
| **All notes** | everything outstanding, filtered, searchable |
| **Guests** | clients can leave notes without an account, if you allow it |
| **Trackers** | a note becomes a GitHub, Jira or Trello issue, and closes when it does |
| **Slack and email** | new, decided and finished notes, as they happen or once a day |
| **Deep links** | `?note=<id>` reopens the page on that note |

---

## What is in this download

```
server/        the Notefix server: stdlib Python, one SQLite file, no dependencies
  Dockerfile     the same, as an image
notefix/       the four files the tag loads. Only for the simple way without
               accounts (INSTALL.md, "Boards"); the server hands them out itself
connectors/    the trackers and notifier as separate programs, for boards.
               The server runs its own; you do not need these with it
INSTALL.md     the long version
LICENSE        PolyForm Shield 1.0.0
VERSION        {{VERSION}}
```

---

## Before you put it anywhere real

1. **Set `NOTEFIX_ADMINS` before the server can be reached.** Without it, the
   first person to sign in becomes its owner. After that, only people somebody
   invited can make an account (`NOTEFIX_SIGNUP` changes that).
2. **Back up the data folder, and `vault.key` in it separately.** The database
   is your notes; the key unlocks the tracker and Slack connections saved in it.
3. **Every new note gets a picture of the page**, by itself, and a picture shows
   whatever was on it. Whoever writes the note can take it off. A project is
   exactly as sensitive as the pages it is on.
4. **With guests allowed, the project's notes are readable by anybody who knows
   its address**, which is in the tag on your page. Leave guests off for pages
   that are not public anyway.

---

## Help, and the rules

- `INSTALL.md` in this folder; the guides at https://docs.notefix.app
- Found a security problem? Write to contact@notefix.app, not a public issue.
- **Licence, in plain words:** free to use, at home or at work, to change and
  to pass on, as long as you do not use it to compete with Notefix: no selling
  it, and no offering it as a hosted service to other people. `LICENSE` is what
  actually applies.
- There is no promised support. Bug reports are welcome, and are read:
  https://github.com/BBASHI-Labs/notefix/issues
- Notefix is free. If you like it, you can leave a tip:
  https://ko-fi.com/bbashilabs

Made by BBASHI GmbH, Switzerland: https://notefix.app
