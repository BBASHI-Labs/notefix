# Run your own Notefix server

Notefix runs on your own machine: accounts, projects, the dashboard, connections and email, all in one small server. Your notes never leave your server. Plan on twenty minutes, most of it email and your web server's settings.

## Before you start

You need:

- A server with **Docker**, or **Python 3.8 or newer**.
- An address for it with HTTPS, such as `https://notes.acme.com`. A subdomain of its own is simplest.
- A mail server Notefix can send through (SMTP). Sign-in is by emailed link, so without one nobody can sign in, except from the server itself.

### 1. Write the settings

Every setting is one `NAME=value` line in `/etc/notefix.env`. No quotes, and no comments after a value: they would become part of it. Make the file readable only by root, since it has your mail password in it:

```sh
sudo install -m 600 /dev/null /etc/notefix.env
sudoedit /etc/notefix.env
```

```sh
NOTEFIX_PUBLIC_URL=https://notes.acme.com
NOTEFIX_ADMINS=you@acme.com
NOTEFIX_TRUST_PROXY=1
NOTEFIX_EMAIL_FROM=Notefix <notes@acme.com>
NOTEFIX_SMTP_HOST=smtp.acme.com
NOTEFIX_SMTP_USER=notes@acme.com
NOTEFIX_SMTP_PASSWORD=...
```

`NOTEFIX_ADMINS` is you: the address you will sign in with. Every other setting is [below](#settings).

### 2. Start it

Pick one.

**With Docker**, from inside the unzipped download:

```sh
sudo docker build -t notefix server/
sudo docker run -d --name notefix --restart unless-stopped \
  -p 127.0.0.1:8097:8097 \
  -v notefix-data:/data \
  --env-file /etc/notefix.env \
  notefix
```

**With Python**, put the unzipped download in `/opt/notefix`, so that `/opt/notefix/server/server.py` exists, and make a service:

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

Make its user and data folder, and start it:

```sh
sudo useradd --system notefix
sudo install -d -o notefix -m 700 /var/lib/notefix
sudo systemctl enable --now notefix
```

**Check it.** On the server, `curl http://127.0.0.1:8097/health` answers `{"ok": true, ...}`. The log says where the database is, whether email is set up and who may make an account: `sudo docker logs notefix`, or `journalctl -u notefix`.

> [!WARNING]
> **The data folder is your notes, and `vault.key` in it unlocks your saved connections.** Back up both: see [Back it up](#back-it-up).

### 3. Put HTTPS in front

Point your web server at port 8097, on the whole address:

```nginx
server {
    server_name notes.acme.com;
    # listen 443 ssl; and your certificate, as for any site
    client_max_body_size 20m;
    location / {
        proxy_pass http://127.0.0.1:8097;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

`client_max_body_size` matters: notes carry pictures, and nginx refuses anything over 1 MB unless told otherwise, so notes would stop saving. Caddy needs only `reverse_proxy 127.0.0.1:8097`, and gets the certificate itself. Apache is in the download's `INSTALL.md`.

Give Notefix an address of its own, not a path on another site: sign-in and the dashboard expect to be at the root.

Behind a proxy like this, set `NOTEFIX_TRUST_PROXY=1`, so sign-in limits count each visitor, not the proxy. It believes the proxy only when the request really comes from this machine or a private network; if your proxy is somewhere else, give its address instead (`NOTEFIX_TRUST_PROXY=10.0.0.5`).

The server listens on this machine only (`127.0.0.1`), so the only way in is through your proxy, with HTTPS. In Docker it listens inside the container, and `-p 127.0.0.1:8097:8097` above keeps it on this machine.

### 4. Sign in and make a project

Open `https://notes.acme.com/app`, sign in with the email address in `NOTEFIX_ADMINS`, and follow [Your first project](start.html) from step 2. Your tag loads from your own server:

```html
<script src="https://notes.acme.com/v1/notefix-embed.js"
        data-project="acme-website-k7f2q9" defer></script>
```

> [!NOTE]
> **Who can make an account.** The people in `NOTEFIX_ADMINS` (you), then only people somebody has invited to a project. Anybody else who asks for a sign-in link is told to ask for an invitation, and no email is sent. If `NOTEFIX_ADMINS` is not set, the first person to sign in gets in: set it before the server can be reached. To let a whole company in, set `NOTEFIX_SIGNUP=acme.com`; `NOTEFIX_SIGNUP=open` lets anybody in.

## One-click connecting

Out of the box, owners connect GitHub, Jira, Trello and Slack by pasting a key, with a guide on each step. Register an app with a tool, give its details to the server, and that tool gets a **Continue with** button instead. Each is optional and separate.

Every callback address is your public address plus `/app/oauth/` and the tool: `https://notes.acme.com/app/oauth/github`, and so on.

### GitHub

GitHub, **Settings**, **Developer settings**, **GitHub Apps**, **New GitHub App**:

- **Callback URL**: `https://notes.acme.com/app/oauth/github`
- Tick **Request user authorization (OAuth) during installation**.
- **Webhook**: untick **Active**.
- **Repository permissions**: **Issues**, Read and write. **Metadata** turns Read-only by itself.
- **Account permissions**: **Email addresses**, Read-only. This is for Sign in with GitHub; leave it at No access if you do not want that.
- **Where can this GitHub App be installed**: only on this account, unless other organisations will use your server.

Create it, then **Generate a new client secret** and **Generate a private key**.

> [!WARNING]
> The client secret is 40 characters of `0`-`9` and `a`-`f`, shown once. The value that starts with `SHA256:` beside the private key is the key's fingerprint, not a secret: with it in `NOTEFIX_GITHUB_CLIENT_SECRET`, GitHub refuses every sign-in.

**One address per app.** After somebody installs the app, GitHub sends them to the **first** callback URL in the list, whichever server they started from. Give each address its own app: one for `notes.acme.com`, another for a staging server. (To reorder the list anyway: delete the others, save, then add them back. Swapping two addresses in place is refused as *already been taken*.)

Put the private key file in the data folder, where the server can read it and nobody else can:

```sh
# Docker
sudo docker cp acme-notefix.private-key.pem notefix:/data/github-app.pem
sudo docker exec -u root notefix chown notefix /data/github-app.pem

# Python
sudo install -m 600 -o notefix acme-notefix.private-key.pem /var/lib/notefix/github-app.pem
```

Then add the app to `/etc/notefix.env`. The slug is the end of the app's address, `github.com/apps/acme-notefix`. With Python, the key's path is `/var/lib/notefix/github-app.pem`.

```sh
NOTEFIX_GITHUB_APP_ID=123456
NOTEFIX_GITHUB_APP_SLUG=acme-notefix
NOTEFIX_GITHUB_CLIENT_ID=Iv23li...
NOTEFIX_GITHUB_CLIENT_SECRET=...
NOTEFIX_GITHUB_APP_KEY=/data/github-app.pem
```

[Restart](#changing-a-setting) the server. With Docker you can then **check the app**. This asks GitHub about it with its own key, and prints its name and permissions, which should include `'issues': 'write'`:

```sh
sudo docker exec notefix python3 -c "import json,urllib.request,oauth; print(json.load(urllib.request.urlopen(urllib.request.Request('https://api.github.com/app', headers={'Authorization': 'Bearer ' + oauth.app_jwt(), 'User-Agent': 'notefix'}))))"
```

### Jira

[developer.atlassian.com/console/myapps](https://developer.atlassian.com/console/myapps), **Create**, **OAuth 2.0 integration**:

- **Permissions**, **Jira API**: add `read:jira-work`, `write:jira-work` and `read:jira-user`, and, for sprints, `read:project:jira`, `read:board-scope:jira-software`, `read:sprint:jira-software` and `write:sprint:jira-software`.
- **Authorization**, **OAuth 2.0 (3LO)**: callback `https://notes.acme.com/app/oauth/jira`.

```sh
NOTEFIX_ATLASSIAN_CLIENT_ID=...
NOTEFIX_ATLASSIAN_CLIENT_SECRET=...
```

### Trello

[trello.com/power-ups/admin](https://trello.com/power-ups/admin), **New**. Under **API key**, generate one, and add `https://notes.acme.com` to **Allowed origins**.

```sh
NOTEFIX_TRELLO_KEY=...
```

### Slack

[api.slack.com/apps](https://api.slack.com/apps), **Create New App**, **From scratch**:

- **OAuth & Permissions**: redirect URL `https://notes.acme.com/app/oauth/slack`, and the scope `incoming-webhook`.
- **Basic Information** has the client ID and secret.

```sh
NOTEFIX_SLACK_CLIENT_ID=...
NOTEFIX_SLACK_CLIENT_SECRET=...
```

## Sign in with Google

Out of the box, people sign in with an emailed link. Register a Google client and the sign-in page, and the window your sites open, also show **Continue with Google**. The emailed link stays.

In [console.cloud.google.com](https://console.cloud.google.com), in a project of its own:

- **Google Auth Platform**, then **Get started**: your app's name, and **External**.
- **Branding**: your public address as the home page, and its domain under **Authorised domains**.
- **Data access**: only `openid`, `.../auth/userinfo.email` and `.../auth/userinfo.profile`. They need no review from Google.
- **Clients**, **Create client**, **Web application**, with the redirect URI `https://notes.acme.com/app/oauth/google`.
- **Audience**: while you try it, only the test users you list can sign in. Press **Publish app** when everyone should.

```sh
NOTEFIX_GOOGLE_CLIENT_ID=....apps.googleusercontent.com
NOTEFIX_GOOGLE_CLIENT_SECRET=...
```

Google tells the server the person's name and email address, and signs in the account for that address, the same one an emailed link would. An address Google has not confirmed is not accepted.

**Sign in with GitHub** comes with the [GitHub App](#github): once it is set up, with **Email addresses** Read-only, **Continue with GitHub** appears beside Google. It signs in the account for the GitHub account's confirmed primary address. GitHub asks each person to authorise the app once, and after that sends them straight back.

## Changing a setting

The server reads its settings when it starts.

- **Python:** `sudo systemctl restart notefix`.
- **Docker:** a container keeps the settings it was made with, so `docker restart` is not enough. Remove it and run it again, with the same `docker run` command as before. Your notes are in the `notefix-data` volume and stay:

```sh
sudo docker rm -f notefix
```

## Back it up

Two things in the data folder matter: `notefix.db`, which is every note, project and account, and `vault.key`, which unlocks the saved keys for your trackers and Slack. Without `vault.key`, a restored server has every note, but each connection has to be connected again.

Take a copy of the database while it runs:

```sh
# Docker
sudo docker exec notefix python3 server.py backup /data/backup-$(date +%F).db
sudo docker cp notefix:/data/backup-$(date +%F).db /backups/
sudo docker exec notefix rm /data/backup-$(date +%F).db

# Python
sudo NOTES_DATA=/var/lib/notefix python3 /opt/notefix/server/server.py backup /backups/notefix-$(date +%F).db
```

Copy `vault.key` once, and keep it apart from the database copies, so a stolen copy of the database does not also give away those keys. Run the database copy every night from cron.

> [!WARNING]
> Do not copy `notefix.db` with `cp` while the server is running. The live database is three files, and a copy taken mid-write may not open.

**To restore:** stop the server, put the copy in the data folder as `notefix.db`, remove any `notefix.db-wal` and `notefix.db-shm` beside it, put `vault.key` back, make sure both belong to the `notefix` user, and start it. Try this once, before you need it.

## Upgrading

1. Take a backup.
2. Download the new version and replace the `server/` folder with its own.
3. **Python:** `sudo systemctl restart notefix`. **Docker:** `docker build` again, then `docker rm -f notefix` and the same `docker run` as before.

The database updates itself when the server starts. An older version refuses to open a newer database, so a downgrade by accident cannot damage your notes. Your sites pick up the new version by themselves; the tag does not change.

## Settings

Everything is optional except the address and mail.

| Setting | Default | What it does |
| --- | --- | --- |
| `NOTEFIX_PUBLIC_URL` | none | The address people reach the server at. Links in emails use it. Required for sign-in from anywhere but the server itself |
| `NOTES_DATA` | `/data` | The folder for `notefix.db`, `vault.key` and the outbox |
| `NOTES_PORT` | `8097` | The port it listens on |
| `NOTES_HOST` | `127.0.0.1` | The address it listens on. In a container, every address (`0.0.0.0`) |
| `NOTEFIX_ADMINS` | none | Your email address, comma separated for more. They may always sign up, and see the server's numbers at `/app/admin` |
| `NOTEFIX_SIGNUP` | `invite` | Who else may make an account: `invite` (people invited to a project), a list of email domains (`acme.com,acme.ch`), or `open` (anybody) |
| `NOTEFIX_EMAIL_FROM` | none | Who email is from, like `Notefix <notes@acme.com>` |
| `NOTEFIX_SMTP_HOST` | none | Your mail server. Without it, email is written to `outbox/` in the data folder |
| `NOTEFIX_SMTP_PORT` | `587` | `465` with `ssl` |
| `NOTEFIX_SMTP_TLS` | `starttls` | `starttls`, `ssl` or `none` |
| `NOTEFIX_SMTP_USER`, `NOTEFIX_SMTP_PASSWORD` | none | Mail server sign-in |
| `NOTEFIX_TRUST_PROXY` | off | `1` behind a proxy on this machine or a private network that sets `X-Forwarded-For`; or the proxy's addresses (`10.0.0.5,10.0.1.0/24`) |
| `NOTES_IDLE_TIMEOUT` | `60` | Seconds a connection may sit silent before it is closed |
| `NOTES_MAX_CONNECTIONS` | `128` | Connections served at once; more are closed straight away |
| `NOTEFIX_VAULT_KEY` | `vault.key` | The key for saved connections, as 64 hex digits, instead of the file |
| `NOTEFIX_ALERT_AFTER` | `120` | Seconds a broken key waits before the owner is emailed |
| `NOTEFIX_ALERT_OFFLINE_AFTER` | `900` | The same, for a tool that is not answering |
| `NOTEFIX_DIGEST_HOUR` | `9` | The hour daily email goes out, server time |
| `NOTEFIX_LINKS_PER_IP` | `20` | Sign-in links one IP address may ask for in an hour |
| `NOTEFIX_INVITES_PER_DAY` | `50` | Invitations per project per day |
| `NOTEFIX_PROJECTS_PER_ACCOUNT` | `60` | Projects one account may own |
| `NOTEFIX_MAIL_FOOTER` | `Sent by Notefix` | The last line of every email, in plain words: who you are and how to reach you |
| `NOTEFIX_LEGAL_URL` | none | Where your `privacy.html` and `terms.html` are, linked from emails and sign-in. `off` for none |
| `NOTEFIX_DOCS_URL` | `https://docs.notefix.app/` | Where the Help links go |
| `NOTEFIX_BOARDS_PER_PROJECT` | `500` | Pages with notes per project |
| `NOTEFIX_GUESTS_PER_PROJECT` | `20000` | Guest browsers per project |
| `NOTEFIX_JIRA_HOSTS` | `atlassian.net` | Jira addresses a pasted key may point at |
