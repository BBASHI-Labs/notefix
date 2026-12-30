# Connectors

Things that run on the private side of the network, next to the store, and
carry notes somewhere people already look. Nothing here ever runs in the
browser, and nothing the browser can reach ever holds their credentials.

| | reads | writes | |
| --- | --- | --- | --- |
| `notify.py` | `GET /<board>?rev=N` | Slack, email | tells people what changed |
| `runner.py` | `GET /<board>/issues`, `GET /<board>` | GitHub Issues, Trello, Jira, an agent | files raised notes, and keeps each in step with its ticket |

`trackers/agent.py` hands a note to a command of yours that passes it to an AI
agent (its chat channel, its queue). Two come with it in `agents/`: `to-worker.py`
with `worker.py`, which runs Claude Code, Codex or another agent on each note and
pushes a branch, and `to-webhook.py`, which posts the note to a web address. The
agent closes the note itself with
`POST /<board>/notes/<id>/done` under its own name. See the docs'
*Hand notes to an agent* page.

## What Settings shows

Both report in to the store (`health.py`): what they are, where they send things
(`acme/web`, `#design-review`), and whether the last try worked. The page's
**Settings → Connected tools** reads it back as Working, Problem or Stopped.

Only a category of problem is sent (`key`, `missing`, `offline`, `setup`,
`other`), never the error: the page is readable by anyone who can open it, and
tracker errors can name boards and repositories nobody reviewing the page should
see. The error stays in this process's log. Stopped is the store's call, after
three reporting intervals of silence, since a crashed process cannot say so.

The runner also calls the tracker's `ping()` on every check, the same test it
makes at start, so an expired key shows in Settings before a note fails on it,
and a fixed one clears without waiting for the next note. Reporting in needs
`NOTEFIX_SECRET` when the store has `NOTES_CONNECTOR_SECRET`.

## runner.py

```sh
NOTEFIX_API=http://127.0.0.1:8097 NOTEFIX_BOARD=staging \
NOTEFIX_SECRET=<same as NOTES_CONNECTOR_SECRET on the store> \
NOTEFIX_SITE=https://staging.example.com \
GITHUB_TOKEN=github_pat_... GITHUB_REPO=acme/web \
python3 runner.py github
```

One process per board per tracker, and several trackers can run on one board. A
note raised with more than one running carries `issue.to`, the tracker picked on
the page, and each connector files only its own (the store refuses the others'
claims). A note with no `to` goes to whichever claims it first.

1. Somebody presses **Create an issue** on a note.
2. Within `NOTEFIX_POLL` seconds this claims it, checks the tracker does not
   already have it, and files it: the note's words as the body, where it was
   said underneath, a link back to the note, and a hidden `notefix:<id>` marker.
3. The note shows the ticket (`#12`, a link) and **stays open**.
4. Every `NOTEFIX_CHECK` seconds it looks at the tickets it filed. Closed, the
   note goes done. Reopened, the note opens again. A note a reviewer marked done
   by hand is left alone.

A crash between filing and reporting back costs nothing: the claim runs out,
the note comes back, and the marker finds the ticket already made. A tracker
that is down is retried, backing off to an hour, and given up on with one loud
line after `NOTEFIX_GIVE_UP` tries.

**GitHub.** A fine-grained token on the one repo, with **Issues: Read and write**
and nothing else. `GITHUB_LABELS=a,b` labels what it files. GitHub has no API
for putting an image on an issue, so screenshots stay on the note, one click
away through the link.

**Trello.** `TRELLO_KEY` from trello.com/power-ups/admin, and `TRELLO_TOKEN`
from `https://trello.com/1/authorize?expiration=never&name=Notefix&scope=read,write&response_type=token&key=<key>`.
The API secret is not needed. `TRELLO_BOARD` is the board's name. Cards go in
`TRELLO_LIST` (the first list if unset). Trello has no status, so which lists
mean finished is yours to say: `TRELLO_DONE_LISTS`, `Done` by default; a card in
one of them, or archived, closes the note. Screenshots are attached to the card.
A Trello token can do whatever its account can, on every board, so give it an
account that is only a member of the review board.

**Jira Cloud.** `JIRA_SITE` (`https://acme.atlassian.net`), `JIRA_EMAIL`, and
`JIRA_TOKEN` from id.atlassian.com, Security, **Create API token** (the plain
kind). `JIRA_PROJECT` is the project key. Issues are Bugs where the project has
them, else Tasks (`JIRA_ISSUE_TYPE` to choose), labelled `notefix`. Closed means
the status is in Jira's **done category**, whatever the column is called, so
there is nothing to configure. `JIRA_SPRINT=active` puts new issues in the
current sprint, for a Scrum board where the backlog is out of sight. The
description is Atlassian Document Format, not Markdown, and screenshots are
attached.

| variable | default | |
| --- | --- | --- |
| `NOTEFIX_API` | `http://127.0.0.1:8097` | the store |
| `NOTEFIX_BOARD` | `staging` | |
| `NOTEFIX_SECRET` | | the store's `NOTES_CONNECTOR_SECRET` |
| `NOTEFIX_SITE` | | public address of the site, for the link back |
| `NOTEFIX_LINK` | `NOTEFIX_SITE{screen}?note={id}` | the link, when the site's URLs are shaped differently |
| `NOTEFIX_POLL` | `15` | seconds between reads of the queue |
| `NOTEFIX_CHECK` | `60` | seconds between looks at filed tickets |
| `NOTEFIX_GIVE_UP` | `8` | attempts on one note before it goes quiet |
| `NOTEFIX_ONCE` | | `1` for a single pass |

A new tracker is a module in `trackers/` with an `Adapter`: `configure()`,
`create(note, ctx)` returning `{ref, url, ext}`, `status(ext)` returning `open`
or `closed`, and optionally `find(note_id)`, `attach(ticket, shots)`, `ping()`
and a `target` naming where it files, for Settings.
Written from a friend's `runner.py` and `github.py`.

## notify.py

```sh
NOTEFIX_API=http://127.0.0.1:8097 \
NOTEFIX_BOARD=staging \
NOTEFIX_SITE=https://staging.example.com \
NOTIFY_SLACK_WEBHOOK=https://hooks.slack.com/services/... \
python3 notify.py
```

One process per board. It posts one message per burst of review, not one per
note:

```
Notefix · staging: 1 new, 1 decision
• New from Ben on /checkout: “The pay button is too faint on the dark theme” · Open
• Decision from Ana on /: “Keep the green header” · Open
```

**What it announces.** A new note, a note turned into a decision, a note marked
done (with the ticket reference when a connector filed it), a note reopened, and
a new sign-off. Edits, drags, archiving and deletes stay quiet.

**When.** A note has to stop changing for `NOTIFY_SETTLE` seconds before it
counts, because a saved note is often touched again straight away: a typo
fixed, a screenshot pasted, the note turned into a decision. (An empty pin,
which the layer stores the moment it is dropped, is never announced at all.)
Whatever is ready is gathered for `NOTIFY_BATCH` seconds into one message. With
the defaults, a note reaches the channel about two minutes after it is saved.

**Where it sends.** A Slack channel, a list of people by email, or both. Each
has its own timing, and each person has their own: somebody on a daily summary
and somebody hearing within minutes can both be on one board.

**What it remembers.** The last state it announced for each note, in
`NOTIFY_STATE`. The first run records the board as it stands and sends nothing,
so restarting it, or pointing it at a board with history, never replays the
past. A message is only marked sent once Slack or the mail server accepts it,
so one that is down delays a message and does not lose it.

| variable | default | |
| --- | --- | --- |
| `NOTEFIX_API` | `http://127.0.0.1:8097` | the store |
| `NOTEFIX_BOARD` | `staging` | which board to watch |
| `NOTEFIX_SITE` | *(none)* | public address of the site, for the link to each note |
| `NOTEFIX_LINK` | `NOTEFIX_SITE{screen}?note={id}` | the link, when the site's URLs are shaped differently |
| `NOTIFY_SLACK_WEBHOOK` | *(none)* | a Slack incoming webhook |
| `NOTIFY_ALERTS` | `on` | announce a connection on the board that breaks, once, and its recovery, once. `off` to stay quiet |
| `NOTIFY_ALERT_AFTER` | `120` | seconds a problem must last before it is announced |
| `NOTIFY_ALERT_EMAIL` | *(none)* | also email those to this address, for whoever runs the server. Never to people signed up for news about notes |
| `NOTIFY_SLACK_CHANNEL` | *(none)* | the channel's name as the page's Settings shows it. A label only: a webhook does not say where it posts |
| `NOTIFY_STATE` | `./notefix-notify-<board>.json` | where it remembers what it announced |
| `NOTIFY_SETTLE` | `30` | seconds a note must stay unchanged |
| `NOTIFY_BATCH` | `90` | seconds to gather changes into one Slack message |
| `NOTEFIX_POLL` | `15` | seconds between reads |
| `NOTEFIX_ONCE` | | `1` for a single pass. As a cron job, set `NOTIFY_SETTLE` and `NOTIFY_BATCH` to `0` and let the cron interval do the waiting |
| `NOTEFIX_DRY_RUN` | | `1` to print messages instead of sending them |

Against the local dev server, on the mobile frame:

```sh
NOTEFIX_API=http://127.0.0.1:8820/api NOTEFIX_BOARD=mobile \
NOTEFIX_LINK='http://127.0.0.1:8820/mobile/?note={id}' \
NOTEFIX_DRY_RUN=1 python3 packages/connectors/notify.py
```

### Email

Email goes through whatever mail provider you already use (Postmark, SES,
Resend, Google Workspace, your own server), over SMTP, and comes from your
domain. There is no Notefix mail service in the middle.

```sh
NOTIFY_EMAIL_PEOPLE=/etc/notefix/people.json \
NOTIFY_EMAIL_FROM='Notefix <notefix@acme.com>' \
NOTIFY_SMTP_HOST=smtp.postmarkapp.com NOTIFY_SMTP_USER=... NOTIFY_SMTP_PASSWORD=... \
NOTEFIX_SECRET=<same as NOTES_CONNECTOR_SECRET on the store> \
NOTEFIX_PUBLIC_API=https://staging.example.com/notefix-api \
python3 notify.py
```

Email reaches two kinds of people: whoever signs up from the page, and anyone
you list in a people file of your own. Either works without the other.

#### Signing up from the page

With the notifier running, Settings in the layer grows an **Email** field under
the name. A reviewer types an address, gets one email asking them to confirm,
and picks how often and about what on the page it links to. Until they press
Confirm, nothing else is sent. From then on they hear about **their own notes**
by default: done, reopened, signed off by somebody else. Stop emails
in Settings removes the address, and so does the link in any email.

Their notes are found by a random reviewer id the layer stamps on everything
that browser writes, not by name, so two people both called Ben get their own
news. The field only appears while a notifier is reading sign-ups, so a board
with no mail set up never offers it.

#### A people file

For people who should hear without signing up, a client's project lead or
your own team. The file is yours to keep:

```json
[
  { "email": "ana@acme.com",    "names": ["Ana"], "every": "batch", "about": "all"  },
  { "email": "sam@bigco.com",   "names": ["Sam"], "every": "daily", "about": "mine" }
]
```

| field | | |
| --- | --- | --- |
| `every` | `batch` | `batch`: a few minutes after something changes. `daily`: one summary at `NOTIFY_DIGEST_HOUR`. `off` |
| `about` | `all` | `all`, or `mine`: only news about notes they wrote |
| `names` | | the names they write notes under, so `mine` can find notes they wrote before signing up from the page, or from a browser that never did |

Those are defaults. **Every email links to a page where the reader changes
them**, or stops, and what they choose there wins over this file. Mail apps
also get a one-click Unsubscribe header. Nobody is told about a note they wrote
themselves or a sign-off they gave, and someone who says stop gets nothing
further, including anything already waiting for tomorrow's summary.

That page is served by the store, so email needs two things Slack does not:
`NOTEFIX_SECRET`, matching `NOTES_CONNECTOR_SECRET` on the store, and
`NOTEFIX_PUBLIC_API`, the store's address as a reader's browser reaches it
(https). The notifier refuses to send email without both, because an email
with no way to stop it is not one this should send.

| variable | default | |
| --- | --- | --- |
| `NOTIFY_EMAIL_PEOPLE` | *(none)* | the people file above. Email is on with this or with `NOTIFY_SMTP_HOST` alone |
| `NOTIFY_EMAIL_FROM` | *(required for email)* | `Notefix <notefix@acme.com>`. Use a domain with SPF and DKIM set up for your provider, or it lands in spam |
| `NOTIFY_SMTP_HOST` | *(required for email)* | |
| `NOTIFY_SMTP_PORT` | `587`, or `465` with `ssl` | |
| `NOTIFY_SMTP_TLS` | `starttls` | `starttls`, `ssl`, or `none` for a local test server |
| `NOTIFY_SMTP_USER`, `NOTIFY_SMTP_PASSWORD` | | |
| `NOTIFY_EMAIL_BATCH` | `600` | seconds to gather changes into one email |
| `NOTIFY_DIGEST_HOUR` | `9` | hour of the daily summary, in the notifier's local time (`TZ`) |
| `NOTEFIX_SECRET` | *(required for email)* | |
| `NOTEFIX_PUBLIC_API` | *(required for email)* | |

To see real messages locally without sending any, run
[Mailpit](https://mailpit.axllent.org) (`brew install mailpit && mailpit`) and
point `NOTIFY_SMTP_HOST=127.0.0.1 NOTIFY_SMTP_PORT=1025 NOTIFY_SMTP_TLS=none` at it.

### As a service

```ini
# /etc/systemd/system/notefix-notify.service
[Unit]
Description=Notefix notifier
After=network.target

[Service]
User=notefix
EnvironmentFile=/etc/notefix-notify.env
Environment=NOTIFY_STATE=/var/lib/notefix/notify-staging.json
ExecStart=/usr/bin/python3 /opt/notefix/connectors/notify.py
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
```

The webhook URL, the SMTP password and the secret are all credentials. Keep
them in the env file, `chmod 600`, never in `ExecStart`. The state file holds no
addresses, only hashes of them.

### Not yet

- **Mentions.** A note carries a name, not a Slack user, so `@Ben` in a note is
  plain text in the channel. Needs a small map from names to Slack ids.
- **Other channels.** Teams and a signed generic webhook are one more sink each.
