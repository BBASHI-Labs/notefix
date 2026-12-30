# Connect your tools

Connect a tracker, and **Create issue** on a note makes a real ticket in GitHub, Jira or Trello. When the ticket is closed, the note turns done on the page, for everyone. Connect Slack or email, and people hear about notes without watching the page.

Only a project's owner connects tools. Everything here is on the project's **Connections** and **Notifications** tabs.

## Trackers

Press **Connect** beside GitHub, Jira or Trello. Every tool takes the same four steps, one question at a time:

1. **Let Notefix in.** Make a key in the tool and paste it. The page shows exactly which key, with a link to where it is made, and checks it on the spot.
2. **Where.** Pick the repository, Jira project or Trello board from a list.
3. **Options.** The likely answer is already chosen.
4. **Try it.** Send a test note, and see it arrive as a real ticket.

Then **Finish**. Nothing is saved until you do.

| Tool | Where | Options |
| --- | --- | --- |
| GitHub | the repository | labels for new issues |
| Jira | the site, if you have several, then the project | the issue type (Bug if there is one, else Task); on Scrum boards, put new issues in the current sprint |
| Trello | the board | the list new cards go in; the lists that mean done |

The key is kept encrypted on your server and never reaches the page. Tickets are opened in the name of the account the key belongs to, so many teams make an account just for this. More about each key: [GitHub](github.html#1-make-a-token-for-notefix), [Jira](jira.html#1-make-an-api-token), [Trello](trello.html#1-get-an-api-key).

### One-click connecting

Whoever runs your server can [set up an app](server.html#one-click-connecting) with GitHub, Jira or Trello. That tool's first step is then one button, **Continue with GitHub**, Jira or Trello: you allow Notefix on the tool's own page and there is no key to make. **Use a key instead** is still there, for an account that cannot install apps. The other three steps are the same.

### GitHub, with one click

Notes become issues opened by your server's own GitHub App, shown on GitHub with a *bot* label. No personal token exists for anybody to leak, and nobody's own account is named as the author.

1. Press **Continue with GitHub**. The first time, GitHub asks you to authorise the app, which lets Notefix see who you are.
2. GitHub asks where to install the app: your own account or an organisation, and which repositories. Choose **Only select repositories** and pick only the ones notes should go to. If you are not an owner of the organisation, GitHub sends its owners a request instead, and you continue once they approve it.
3. Back in Notefix, pick the repository. Only repositories the app is installed on are listed.
4. **Options:** labels for new issues, separated by commas. Labels the repository does not have yet are made.
5. **Try it:** a test note arrives as a real issue. Close or delete it on GitHub, then press **Finish**.

If the app is already installed, step 2 is skipped.

The app can read and write issues, and read the repository's name and settings. It cannot see or change your code.

**To change the repositories later**, open the app's settings on GitHub and press **Configure**:

- **Your own account:** **Settings**, **Applications**, **Installed GitHub Apps**.
- **An organisation:** the organisation's **Settings**, **GitHub Apps**.

A repository you add there shows up the next time you connect. One you remove stops receiving issues: the Connections tab says so, and the owner is emailed.

### More than one tracker

Connect several, and each note asks where it should go. Each browser can keep a default in Settings.

## When a connection breaks

A note is never lost. While a tracker is not working, notes wait, and are filed once it works again.

- **The Connections tab** shows each tracker as *Working*, *Paused* or *Not working*, with what went wrong in plain words.
- **The owner gets one email** per problem, not one per note: within two minutes when a key stopped working or a repository is gone, and after fifteen when the tool is not answering, since that usually passes. One more email says when it works again.
- **The project's overview** shows it too, with **Fix**.

**Reconnect** goes through the steps again. **Pause** stops new notes going out, while tickets already filed still close their notes. **Disconnect** deletes the saved access.

### Asking the owner

A member who presses **Create issue** with nothing connected sees **Ask** with the owner's name. The owner gets one email with the link to connect a tracker.

## Slack

On **Notifications**, press **Connect Slack**. Slack gives each channel a **webhook**, an address that posts to it: [how to make one](notifications.html#1-make-a-slack-webhook). Paste it, type the channel's name, and send the test message. From then on, new notes, decisions and finished ones appear a minute or two after they happen, gathered into one message, each with a link to the note.

If whoever runs your server has [set up a Slack app](server.html#slack), there is an **Add to Slack** button instead: you pick the channel on Slack's page. **Paste a webhook instead** stays, for a workspace that cannot add apps.

## Email

Email is each person's own choice. Nobody can sign somebody else up.

- **Members** choose on the project's **Notifications** tab: as it happens, or once a day, about every note or only notes they wrote.
- **Guests** give an address in Settings on your site. See [Hearing back](people.html#hearing-back).

Nobody gets an email about a note they just wrote themselves.
