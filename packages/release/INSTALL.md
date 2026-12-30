# Installing Notefix

The long version. `README.md` has the short one.

Version `{{VERSION}}`.

There are two ways to run Notefix:

- **Your own Notefix server** (sections 1 to 8): sign-in, projects,
  invitations, guests, the dashboard, trackers, Slack and email. This is what
  almost everybody wants.
- **Boards** (section 9): the old, simpler way. No accounts and no dashboard;
  anybody who can reach a board can read and write it, so it only belongs
  behind a lock of its own.

---

## 1. Run the server

You need Docker, or Python 3.8 or newer with SQLite 3.24 or newer (any Python
from the last several years). Nothing else: no packages to install.

### The settings file

Every setting is an environment variable. Put them in `/etc/notefix.env`, one
`NAME=value` per line, readable only by root (it holds your mail password). No
quotes, and no comments after a value: they would become part of it.

```sh
NOTEFIX_PUBLIC_URL=https://notes.acme.com
NOTEFIX_ADMINS=you@acme.com
NOTEFIX_TRUST_PROXY=1
NOTEFIX_EMAIL_FROM=Notefix <notes@acme.com>
NOTEFIX_SMTP_HOST=smtp.acme.com
NOTEFIX_SMTP_USER=notes@acme.com
NOTEFIX_SMTP_PASSWORD=...
NOTEFIX_MAIL_FOOTER=Acme Ltd, IT · it@acme.com
```

`NOTEFIX_PUBLIC_URL` is the address people reach the server at; every link in
every email is built from it. Section 8 lists every setting.

### With Docker

```sh
docker build -t notefix server/
docker run -d --name notefix --restart unless-stopped \
  -p 127.0.0.1:8097:8097 \
  -v notefix-data:/data \
  --env-file /etc/notefix.env \
  notefix
```

`-p 127.0.0.1:8097:8097` keeps it reachable from this machine only, so the
only way in is through your HTTPS proxy (section 2). **The volume is your
notes**: without `-v`, removing the container removes them.

### With Python, as a service

Put the unzipped download in `/opt/notefix`, so that
`/opt/notefix/server/server.py` exists, and write the service:

```ini
# /etc/systemd/system/notefix.service
[Unit]
Description=Notefix
After=network.target

[Service]
EnvironmentFile=/etc/notefix.env
Environment=NOTES_DATA=/var/lib/notefix
ExecStart=/usr/bin/python3 /opt/notefix/server/server.py
Restart=always
User=notefix

[Install]
WantedBy=multi-user.target
```

Then make its user and data folder, and start it:

```sh
sudo useradd --system notefix
sudo install -d -o notefix -m 700 /var/lib/notefix
sudo systemctl enable --now notefix
```

It listens on `127.0.0.1:8097` (`NOTES_HOST`, `NOTES_PORT`). Its log says what
it found at start: where the database is, whether mail is set up, and who may
sign up.

### Without a mail server

It still starts, and writes each email to `outbox/` in the data folder instead
of sending it. Fine for trying it out on your own machine; nobody else can sign
in until mail works.

---

## 2. Put HTTPS in front

The server speaks plain HTTP and expects a proxy in front that does HTTPS. Give
it **a whole address of its own** (`notes.acme.com`), not a path on another
site: sign-in cookies and the dashboard's links assume they are at the root.

**nginx**

```nginx
server {
    server_name notes.acme.com;
    # listen 443 ssl; and your certificate, as for any site
    client_max_body_size 20m;   # notes carry pictures; the default is 1 MB
    location / {
        proxy_pass http://127.0.0.1:8097;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

**Caddy** (does the certificate itself)

```
notes.acme.com {
    reverse_proxy 127.0.0.1:8097
}
```

**Apache**

```apache
<VirtualHost *:443>
    ServerName notes.acme.com
    # SSLEngine on, and your certificate
    ProxyPreserveHost On
    RequestHeader set X-Forwarded-Proto "https"
    ProxyPass        / http://127.0.0.1:8097/
    ProxyPassReverse / http://127.0.0.1:8097/
</VirtualHost>
```

**`NOTEFIX_TRUST_PROXY=1`** tells the server to believe the visitor's address
the proxy passes on, so sign-in limits count each visitor rather than the
proxy. It believes it only from this machine or a private network. If your
proxy is elsewhere, give its address instead: `NOTEFIX_TRUST_PROXY=10.0.0.5`.
Without the setting, every visitor shares one allowance, and the log says so.

---

## 3. Sign in, and who else may

Open `https://notes.acme.com/app` and sign in with the address in
`NOTEFIX_ADMINS`. There are no passwords: you get a link and a code by email.

**Who may make an account** is `NOTEFIX_SIGNUP`:

| value | who |
| --- | --- |
| `invite` (the default) | the people in `NOTEFIX_ADMINS`, then only people invited to a project |
| `acme.com,acme.ch` | the same, and anybody with an address at those domains |
| `open` | anybody who can reach the server |

Somebody turned away is told to ask for an invitation, and no email is sent.
**If `NOTEFIX_ADMINS` is not set, the first person to sign in gets in**, so set
it before the server can be reached.

`NOTEFIX_ADMINS` can also open `/app/admin`: how many accounts and projects
there are, and whether they are used. Counts only, never anybody's notes.

Sign in with Google or GitHub is optional; https://docs.notefix.app/server.html
says how to register the app.

---

## 4. Make a project and put the tag on your site

In the dashboard: **New project**, give it a name and the address of the site
it is for. It gives you one line:

```html
<script src="https://notes.acme.com/v1/notefix-embed.js"
        data-project="acme-website-k7f2q9" defer></script>
```

Put it just before `</body>`, on the pages you want reviewed: usually your
staging site, behind a condition in your layout so it is never in production:

```html
{% if env == "staging" %}
  <script src="https://notes.acme.com/v1/notefix-embed.js" data-project="acme-website-k7f2q9" defer></script>
{% endif %}
```

Only the sites listed on the project can use it: a page anywhere else is
refused. Add more on the project's Settings page.

### Who can leave notes

- **Members**: people you invite from the project's People page. They sign in
  from the page itself, once.
- **Guests**, if you turn them on: anybody who opens the page can leave notes,
  with a name and, to hear when their note is done, an email. Guests read every note on
  the project and change only their own. **So with guests on, the project's
  notes, pictures included, can be read by anybody who knows its address**,
  which is in the tag on your page. Off is the default; leave it off unless
  the pages are meant for outsiders.

### The picture on a note

Every new note gets a picture of the page as its writer sees it, by itself. They
see it while writing and can take it off with the **x** on it. It shows whatever
the page shows, so prefer test data on pages you review; what somebody typed
into a form is not in it. The project's owner can turn these pictures off for
everybody, in the project's Settings.

### Content Security Policy

**The most common reason nothing appears.** If your site sends a
`Content-Security-Policy`, add your Notefix address to three directives, and `data:` to a fourth:

```
script-src  'self' https://notes.acme.com;
style-src   'self' https://notes.acme.com;
connect-src 'self' https://notes.acme.com;
img-src     'self' data:;
```

`data:` is for the pictures on notes. Without it everything else works.

The browser console says exactly what was blocked.

### Single page apps

Notefix files each note under the page's path, and follows any router that
changes the address. If yours does not, or you would rather use your own screen
names, say how to name the current screen, **before** the tag:

```html
<script>
  window.NotefixConfig = {
    screen: function () { return myRouter.currentRouteName(); }
  };
</script>
```

**If your app scrolls inside a box** and notes do not move when you scroll,
point at the box:

```js
window.NotefixConfig = {
  scroller: function () { return document.querySelector('.app-scroll'); }
};
```

**Give it something to anchor to.** A note remembers every way it can find its
element again, and the best is a stable attribute: every `data-testid` in your
app keeps notes attached through a redesign. An `id` is nearly as good.

---

## 5. Trackers, Slack and email

On the project's **Connections** tab, **Connect** walks you through GitHub
Issues, Jira or Trello: you paste a key with a guide beside each step, then send
a test note. From then on **Create issue** on a note files it, and closing the
issue closes the note. Keys are kept encrypted on the server and never reach
the page. Slack is on the **Notifications** tab, with a webhook you paste.

One-click connecting ("Continue with GitHub" and so on) needs an app
registered with each tool: https://docs.notefix.app/server.html#one-click-connecting

Email (new notes, decisions, notes done or reopened; as it happens or once a
day) works as soon as mail does; each person chooses theirs.

---

## 6. Back it up

The data folder holds two things that matter:

- `notefix.db`: every note, project and account.
- `vault.key`: the key that unlocks saved tracker and Slack keys. Keep its
  backup **apart from** the database's, so a stolen copy of the database does
  not also give away those keys. Or set `NOTEFIX_VAULT_KEY` (64 hex digits) and keep it with your other secrets.

Take a consistent copy while it runs:

```sh
# Python
NOTES_DATA=/var/lib/notefix python3 /opt/notefix/server/server.py backup /backups/notefix-$(date +%F).db
# Docker
docker exec notefix python3 server.py backup /data/backup-$(date +%F).db
docker cp notefix:/data/backup-$(date +%F).db /backups/
```

**Do not copy `notefix.db` with `cp` while it runs**: the live database is
three files, and a copy of one mid-write may not open. To restore, stop the
server, put the backup in place as `notefix.db`, remove any `notefix.db-wal` and
`notefix.db-shm` beside it, and make sure the `notefix` user owns it. Try a
restore once, before you need one.

---

## 7. Upgrading

Back up first. Then replace `server/` with the new one and restart (Docker:
`docker build` again, then `docker rm -f notefix` and the same `docker run` as
before; the notes are in the volume). The database upgrades itself on start; a database from a newer
version is never opened by an older one, which refuses to start instead.

Pages pick up the new files by themselves: the tag stamps what it loads with
the server's version. `window.NotefixVersion` in a page's console says which
is running.

---

## 8. Every setting

| Setting | Default | What it does |
| --- | --- | --- |
| `NOTEFIX_PUBLIC_URL` | none | The address people reach the server at. Needed for sign-in from anywhere but this machine |
| `NOTEFIX_ADMINS` | none | Your address (commas for more). May always sign up; sees `/app/admin` |
| `NOTEFIX_SIGNUP` | `invite` | Who else may make an account: `invite`, a list of domains, or `open` |
| `NOTES_DATA` | `/data` | The folder for `notefix.db`, `vault.key` and `outbox/` |
| `NOTES_HOST` | `127.0.0.1` | The address it listens on. Inside a container, every address |
| `NOTES_PORT` | `8097` | The port |
| `NOTEFIX_TRUST_PROXY` | off | `1`, or your proxy's addresses. Section 2 |
| `NOTEFIX_EMAIL_FROM` | none | Who email is from: `Notefix <notes@acme.com>` |
| `NOTEFIX_SMTP_HOST` | none | Your mail server. Without it, email goes to `outbox/` |
| `NOTEFIX_SMTP_PORT` | `587` | `465` with `ssl` |
| `NOTEFIX_SMTP_TLS` | `starttls` | `starttls`, `ssl` or `none` |
| `NOTEFIX_SMTP_USER`, `NOTEFIX_SMTP_PASSWORD` | none | Mail server sign-in |
| `NOTEFIX_MAIL_FOOTER` | `Sent by Notefix` | The last line of every email: who you are, how to reach you |
| `NOTEFIX_LEGAL_URL` | none | Where your `privacy.html` and `terms.html` are, linked from emails |
| `NOTEFIX_DOCS_URL` | `https://docs.notefix.app/` | Where Help links go |
| `NOTEFIX_VAULT_KEY` | `vault.key` | The key for saved connections, instead of the file |
| `NOTEFIX_PROJECTS_PER_ACCOUNT` | `60` | Projects one account may own |
| `NOTEFIX_INVITES_PER_DAY` | `50` | Invitations per project per day |
| `NOTEFIX_LINKS_PER_IP` | `20` | Sign-in links one address may ask for in an hour |
| `NOTES_IDLE_TIMEOUT` | `60` | Seconds a silent connection is kept open |
| `NOTES_MAX_CONNECTIONS` | `128` | Connections served at once; more are closed straight away |

The rest (alert timings, Jira and Slack address lists, one-click app settings)
are at https://docs.notefix.app/server.html#settings. Restart after
changing any. A Docker container keeps the settings it was made with: remove it
and `docker run` it again.

---

## 9. Boards: the simple way, without accounts

A board is a notebook with no sign-in: **anybody who can reach it can read and
change every note on it.** It is for a server that sits entirely behind a lock
of its own (a VPN, basic auth on the whole site) and for people who want no
accounts at all. Nothing is a board unless you name it.

**1. Copy the `notefix` folder** into whatever your site serves static files
from, so the files are on your own site.

**2. Run the server with the boards named**, and a secret for the connectors:

```sh
NOTES_DATA=/var/lib/notefix \
NOTES_BOARDS=staging,checkout \
NOTES_CONNECTOR_SECRET=$(python3 -c "import secrets;print(secrets.token_hex(24))") \
python3 server/server.py
```

The log warns at every start that the boards are open; that is the point of it.

**3. Put it at a path on the same site**, and only there:

```nginx
location /notefix-api/ {
    proxy_pass http://127.0.0.1:8097/;
    proxy_set_header Host $host;
    client_max_body_size 20m;
}
```

**4. The tag:**

```html
<script src="/notefix/notefix-embed.js"
        data-project="Acme staging"
        data-api="/notefix-api"
        data-board="staging"></script>
```

Without `data-board`, a page uses a board named after its path (`/checkout`
writes to `checkout`), and that name must be in `NOTES_BOARDS`, or it is
refused. Taking a name out never deletes a board.

**Trackers for boards** run as separate programs from `connectors/`, beside the
server; `connectors/README.md` has each one's settings. Add
`data-issues="queue"` to the tag. Never put a tracker key in the page: anything
the page holds, anybody who opens it holds.

---

## 10. Removing it

Delete the tag. Notefix never changes your page: it draws on top and reads
where things are, so the page works exactly the same without it. Notes stay in
the database until you delete it.

---

## 11. Troubleshooting

| symptom | almost always |
| --- | --- |
| No toolbar at all | your Content Security Policy blocks the files. Check the console. Section 4 |
| No toolbar on a phone | tap the round Notes button, bottom left. `data-phone="off"` hides it on purpose |
| "… is not one of the sites of the project" in the console | add the page's address on the project's Settings page |
| Nobody gets the sign-in email | mail settings; the log says why each one failed. Until then they are in `outbox/` |
| Sign-in links point at the wrong address | `NOTEFIX_PUBLIC_URL` |
| Somebody is told the server is for invited people | invite them, or see `NOTEFIX_SIGNUP` |
| "Too many links asked for" for everybody | the proxy's visitor address is not believed: `NOTEFIX_TRUST_PROXY` |
| Notes do not move when I scroll | supply `scroller`. Section 4 |
| Every note is on the same screen | your router does not change the address. Supply `screen` |
| A connection stopped working after moving servers | `vault.key` was not moved with the database |

---

## 12. What it does to your site

- **It never modifies your page.** No wrapping, submitting or messaging.
- It adds its own elements and stylesheets, all prefixed `.rv-` and `.sn-`,
  and `data-sn-*` attributes on `<html>` for each reviewer's display settings.
- It keeps a copy of notes in the browser's `localStorage`, under keys
  beginning `sn_`.
- It sends notes to your Notefix server and nowhere else. No analytics, no third
  parties. For the picture on a note it reads the page's own stylesheets and
  fonts again, from wherever the page loads them.
