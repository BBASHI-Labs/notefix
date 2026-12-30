# Notefix docs

Notefix puts notes on a running web page, stuck to the exact thing they are about. Point at what is wrong, say why, and the note stays there for everyone who opens the page next.

<div class="paths">
  <a href="server.html"><strong>Run your own server</strong><span>Accounts, projects and a dashboard, on your machine.</span></a>
  <a href="start.html"><strong>Your first project</strong><span>Sign in, make a project, paste one line.</span></a>
  <a href="quick-start.html"><strong>Try it without a server</strong><span>Two minutes. A folder and one line.</span></a>
  <a href="team.html"><strong>Share notes without accounts</strong><span>For a site that is already behind a password.</span></a>
  <a href="connect.html"><strong>Connect GitHub, Jira or Trello</strong><span>Four steps in the dashboard. A note becomes a ticket.</span></a>
  <a href="agents.html"><strong>Hand notes to an agent</strong><span>An AI agent fixes it, you say yes, the note closes.</span></a>
  <a href="notifications.html"><strong>Tell Slack or email</strong><span>People hear about new notes without watching the page.</span></a>
</div>

## How it fits together

You run one small server. It holds the accounts, the projects and the notes, and it talks to your other tools. Your site gets one line of HTML, the **tag**, which puts the toolbar on the page.

| Piece | What it does | Where it runs |
| --- | --- | --- |
| **The tag** | The toolbar, pins, drawings and the list of notes | In the browser, on your page |
| **Your Notefix server** | Sign-in, projects and people; keeps the notes; files tickets; sends Slack messages and email | On your own machine |

<div class="flow">
  <div><strong>Your page</strong><span>with the tag</span></div><i aria-hidden="true">⇄</i>
  <div><strong>Your Notefix server</strong><span>accounts, notes, connections</span></div><i aria-hidden="true">⇄</i>
  <div><strong>Your tools</strong><span>GitHub · Jira · Trello · Slack · email</span></div>
</div>

### The smaller setup, without accounts

The same download also works without accounts, for a site that is already behind a password or a VPN. The pages under *Without accounts* and *Connections by hand* are about this setup only:

- **The four files alone**, copied onto your site. Notes stay in your own browser. No server at all: see [Quick start](quick-start.html).
- **The store**, the same server with named boards instead of projects. Everyone who can open the page shares its notes, with no sign-in: see [Share notes with your team](team.html).

## What it is not

- **Not a design tool.** It reviews real, running pages, not design files.
- **Not a bug tracker.** It feeds the tracker you already use.
- **Not a chat.** A note says one thing about one spot. There are no threads to keep up with.

> [!NOTE]
> Notefix is free, and runs on your own server: start with [Run your own Notefix server](server.html), then [Your first project](start.html). Your notes stay on your machine; nobody else hosts them.
