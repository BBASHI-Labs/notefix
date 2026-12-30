# Security and privacy

What Notefix keeps, where, and who can reach it. The short version: everything stays on your own server, and your notes are as sensitive as the pages they are about.

## Who can see notes

### On a server with accounts

This is the usual setup. Each project has its own notes, and you choose who sees them:

- **Only people you invite**, the default. They sign in, and a visitor sees one button to do that, and no notes.
- **Guests too**, if you turn them on. Then anyone who opens your site can read every note on the project, pictures included, and leave their own. They can change and delete only what they wrote.

Either way:

- A project only answers on the sites you list. This keeps other websites out. It is not a lock: with guests on, somebody who knows the project's address, which is in the tag on your page, can read its notes without your site.
- What each person may do is checked on the server, not just hidden on the page. See [who can do what](people.html#who-can-do-what).
- There are no passwords to steal. People sign in with an emailed link that works once, or with Google or GitHub if you set them up.
- Only the people in `NOTEFIX_ADMINS`, and people somebody has invited, can make an account, unless you change [`NOTEFIX_SIGNUP`](server.html#settings).

### On a store without accounts

> [!WARNING]
> **A board has no sign-in.** Anyone who can open a page with Notefix on it can read every note on that board, write new ones, and delete them. Only use this setup on pages that are already protected: behind a password, a VPN or an internal network.

## Pictures

**Notefix adds a picture of the page to every new note by itself**, and people can paste screenshots too. A picture shows whatever was on the page: customer names, emails, figures. **Your notes are as sensitive as the pages they are about.**

- Whoever writes the note sees the picture first, and can take it off with the **×** on it.
- What somebody typed into a form, passwords included, is not in the automatic picture. What the page itself had already filled in is.
- With Jira and Trello connected, a ticket carries the note's pictures.
- A project's owner can turn automatic pictures off for the whole project: **Settings**, **Pictures on notes**. People can still paste a screenshot.

Tell the people who review your site, and prefer test data on the pages they review. [More about the picture](notes.html#the-picture-on-a-note).

## Where things are kept

| What | Where | Who can reach it |
| --- | --- | --- |
| Notes and pictures | `notefix.db`, in the data folder on your server | The project's people, and guests if you allow them. On a board, anyone who can open the page |
| Accounts | The same database | The server. A project's owner sees who is in it |
| Tracker and Slack keys | The same database, encrypted with `vault.key`. Never shown again after they are saved | Only the server |
| The same keys, without accounts | Settings files on your server | Only the connector and notifier |
| Guests' email addresses | The database, apart from the notes | The server, and on a board only programs holding the secret |
| A copy of the notes, your sign-in and your settings | Each reviewer's browser storage, on your site | That browser |

Whoever runs the server can read its database, so they can read every project on it. Keep its folder and its backups as safe as the pages themselves.

Nothing is sent to the makers of Notefix. Your server only talks to your mail server and the tools you connect.

## Keys never reach the page

The page is visible to everyone who opens it, so it never holds a tracker key, a webhook address or a password. The page only marks a note as waiting. Your server holds the key and files the ticket.

- Give each key the least it needs: one repository, one project, one board.
- Back up `vault.key` apart from the database, so a stolen copy of the database does not also give away your tracker keys.
- Without accounts, keep settings files readable only by you (`chmod 600`), and set `NOTES_CONNECTOR_SECRET`, so only your connector and notifier can change a note's ticket or read email addresses.

## What the server checks

- **Ticket links** shown on notes must be `https` and on GitHub, Trello or Atlassian, so a note can never carry a link to somewhere else. Add your own tracker's address with `NOTES_ISSUE_HOSTS`.
- **Size limits** on every request, note and drawing, so one misbehaving browser cannot fill the disk.
- **Sign-in links are limited**, for each address and each connection, and work once, for 15 minutes.
- **Email is confirmed first.** A guest who gives an address gets one email asking to confirm, and nothing else until they do.
- **Email links are signed**, and only change settings for the one address they were sent to.

## Deleting data

- **One note:** delete it from its card. It is removed for everyone.
- **Finished notes:** Settings, **Clear finished**. Decisions are kept.
- **An account:** on [the account page](account.html#delete-your-account), which says exactly what goes with it: every project that person owns, with all its notes.
- **One project:** its owner, with [**Delete this project**](start.html#delete-a-project) at the bottom of its Settings tab.
- **One email address:** the link in any notification email, or Settings on the page.
- **Everything:** stop the server and delete its data folder, and its backups.

Deleted notes are gone from the database. Copies in your backups stay until you delete those.
