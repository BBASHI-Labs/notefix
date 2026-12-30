# Troubleshooting

The problems people actually hit, most common first. [On your own server](#on-your-own-server) is about sign-in, email and projects. From [Other people cannot see my notes](#other-people-cannot-see-my-notes) on, it is about the setup without accounts.

## The toolbar does not appear

1. **Is it tucked away?** On a desktop the toolbar tucks off the right edge until you move the pointer there. On a phone, tap the round **Notes** button in the bottom left corner.
2. **Open the browser console** (<kbd>⌥</kbd> <kbd>⌘</kbd> <kbd>J</kbd> in Chrome, <kbd>⌥</kbd> <kbd>⌘</kbd> <kbd>C</kbd> in Safari). Notefix prints a clear message when its files are blocked. The usual cause is the site's Content Security Policy: see [Install options](install.html#content-security-policy).
3. **Is this site on the project's list?** The console says the address *is not one of the sites of the project*. Add the page's address on the project's **Settings** tab.
4. **Does the file load?** Open the address in the tag's `src` directly, such as `https://notes.acme.com/v1/notefix-embed.js`. It should show JavaScript. Without accounts it is `https://your-site.com/notefix/notefix-embed.js`, and a 404 means the folder is not where the tag says.

## On your own server

| What happens | What to do |
| --- | --- |
| Nobody gets the sign-in email | The mail settings. The server's log says why each email failed. Until they work, emails are written to `outbox/` in the data folder |
| *This Notefix server is for invited people* | Invite them to a project, or let their company in with [`NOTEFIX_SIGNUP`](server.html#settings) |
| Links in emails go to the wrong address | `NOTEFIX_PUBLIC_URL` |
| *Too many links*, for everybody at once | The server takes every visitor for one person. Set `NOTEFIX_TRUST_PROXY`: see [Put HTTPS in front](server.html#3-put-https-in-front) |
| Notes with pictures do not save | Your web server refuses large requests. In nginx, `client_max_body_size 20m;` |
| Notes have no picture | The site's security policy: add `data:` to `img-src`. See [Content Security Policy](install.html#content-security-policy) |
| Connections stopped working after moving the server | `vault.key` was not moved with the database. Move it, or connect each tool again |
| A changed setting does nothing | Restart. With Docker, [remove the container and run it again](server.html#changing-a-setting) |

## Other people cannot see my notes

- The tag needs `data-api`. Without it, notes stay in each person's browser.
- Open `https://your-site.com/notefix-api/health`. It should show `{"ok": true, ...}`. If not, the proxy is not set up; see [step 2](team.html#2-put-it-at-a-path-on-your-site).
- Everyone must be on the same **board**. Set `data-board` so every page agrees, and make sure the name is in the store's `NOTES_BOARDS`.

## A deleted note came back

Someone had the page open from before the delete, and it was not deleted through Notefix. Always delete from the note's card, never by editing the database: Notefix remembers what was deleted, so an old copy in someone's browser cannot bring it back.

## Create an issue says nothing is connected

The tag is missing `data-issues="queue"`. See [How connections work](connections.html#1-turn-on-create-an-issue).

## A note says QUEUED and never gets a ticket

The note is waiting, but no connector picked it up.

- Is the connector running? `systemctl status notefix-github` (or `-jira`, `-trello`).
- Look at its log: `journalctl -u notefix-github -n 50`. Problems with the token or the repository are stated there in plain words.
- `NOTEFIX_BOARD` must be the same board as `data-board` on the page.
- The note was sent to a tracker that is not running. Settings shows which trackers are running; start that one.
- `HTTP Error 403: Forbidden` in the log, after `unhandled error on note`: `NOTEFIX_SECRET` does not match the store's `NOTES_CONNECTOR_SECRET`.

## Settings says Problem or Stopped

Open **Settings → Connected tools** and point at the row.

- **Stopped:** the connector or notifier is not running. `systemctl status notefix-github` (or `-jira`, `-trello`, `-notify`) says why, and `journalctl -u notefix-github -n 50` shows its last words.
- **Problem, the key stopped working:** the token expired or was revoked. Make a new one ([GitHub](github.html), [Jira](jira.html), [Trello](trello.html)), put it in the settings file, and restart the service.
- **Problem, cannot find where it sends things:** the repository, project or board was renamed or deleted, or the token's account lost access to it.
- **Problem, not answering:** the service is down or unreachable from your server. It keeps trying; nothing is lost.
- **Slack or email missing entirely:** the notifier needs `NOTEFIX_SECRET` to report in. Without it, messages still go out, but Settings cannot show them.

Settings catches up within a minute of a fix.

## The ticket was closed, but the note is still open

- The connector checks tickets **once a minute**. Wait a moment.
- **Trello:** the card must be in a list named in `TRELLO_DONE_LISTS` (`Done` by default), or archived.
- **Jira:** the status must be in Jira's *Done* category. A custom status like *Ready for QA* is usually *In progress*.
- Only tickets the connector filed itself are checked.

## Slack or email sends nothing

- **The first run sends nothing** on purpose. Leave a new note after it has started.
- A note must stay unchanged for 30 seconds, then changes are gathered for up to 90 more. Wait two minutes.
- Run once with `NOTEFIX_DRY_RUN=1` to see what it would send.
- **Email:** it refuses to send without `NOTEFIX_SECRET` and `NOTEFIX_PUBLIC_API`, and says so when it starts.
- **Emails in spam:** the `From` domain needs SPF and DKIM set up with your mail service.

## The email field is not in Settings

It only appears while a notifier with email set up is running for that board. That way nobody is offered emails that would never arrive.

## The store will not start

| It says | What to do |
| --- | --- |
| `… was written by a newer version of Notefix` | You started an older version on a newer database. Start the newer version, or restore a backup taken before upgrading |
| `NOTES_BOARDS: 'x' is not a board name` | Board names are letters, digits, `-` and `_` |
| `Address already in use` | Something else is on port 8097. Stop it, or set `NOTES_PORT` |
| `NOT imported x: x.json could not be read` | An old board file is damaged. Fix or move it, and start again. Nothing was lost |

## Notes do not move when the page scrolls

Your app scrolls inside a box rather than the window. Tell Notefix which box: see [Apps that scroll inside a box](install.html#apps-that-scroll-inside-a-box).

## Every note is filed under the same screen

Your app does not change the address when the screen changes. Tell Notefix the screen's name: see [Single page apps](install.html#single-page-apps).
