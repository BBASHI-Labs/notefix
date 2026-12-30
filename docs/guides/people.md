# People and guests

A project has members, who are your team, and guests, who are everybody else on your site. Members sign in. A new project is for its members only: until you let guests in, a visitor sees no notes, only a button to sign in.

## Who can do what

| | Owner | Member | Guest |
| --- | --- | --- | --- |
| Read notes, write notes, agree on decisions | ✓ | ✓ | ✓ |
| Change, resolve and delete notes | ✓ | ✓ | only their own |
| Create an issue | ✓ | ✓ | only if you allow it |
| Pause a connection from the page | ✓ | ✓ | – |
| Invite people, sites, guests on or off | ✓ | – | – |
| Change the project's name and address | ✓ | – | – |
| Turn automatic pictures on notes off | ✓ | – | – |
| Delete the project, or hand it on | ✓ | – | – |
| Connections and Slack | ✓ | – | – |

The server enforces this. It does not just hide buttons: a guest's change to somebody else's note is not saved, and their page puts the note back the way it was.

A member's dashboard shows only what is theirs to use: where the notes are, the [Notes](start.html#reading-the-notes-away-from-the-site) list, the boards, and their own [email settings](connect.html#email). The tag, the sites, the people and the connections belong to the owner, so they are not on a member's pages at all.

## Invite your team

On the project's **People** tab, type an email and press **Send invite**. They get a link to join, which works once, for 14 days. If they have no account yet, the link makes one.

They do not have to use the link. Signing in to Notefix with the address you invited, on your site or on the dashboard, takes the invitation up on the spot, and the project is simply there.

Owners can cancel an invitation, and remove people. Anybody can leave a project, except its owner, who hands it on first.

### Hand a project to somebody else

A project has one owner: whoever made it, until they hand it on. On the **People** tab, press **Make owner** beside a member. The next page says what it means, and asks you to confirm.

They decide about the project from then on, and get an email saying so. You stay in it as a member, and can leave if you want. You cannot take it back: only the new owner can make you the owner again.

Connections keep working with the keys you gave them. If a key is from your own account, ask the new owner to connect again with theirs.

## Signing in on your site

On a members-only project, the toolbar is a single button to sign in. (On a phone, tap the round **Notes** button first.) Where guests are allowed, **Sign in** is beside the name box on a new note, and in Settings. Either opens a small Notefix window: the person continues with Google or GitHub, or types their email and opens the link your server sends, and the window closes by itself. If the link opens in another browser, or the email is on their phone, the window also takes the code from that email. From then on their notes carry their account, which nobody else can put on a note.

Signing in on your site is separate from the dashboard, and separate for each site. **Sign out everywhere else**, on [your account page](account.html), ends them all.

## Guests

Guests type a name, and their notes are marked **guest**, so your team can tell. They only exist on projects where you turned guests on. Each guest can change and delete only the notes they wrote, from the browser they wrote them in.

To change what guests may do, open **People**, then **Guests**:

- **Let guests leave notes.** Off unless you asked for it when the project was made. On, anybody on your site leaves notes with a name they type. Off, only signed-in members see notes or leave them, and a visitor sees one button on the toolbar, to sign in.
- **Guests may create issues.** Off, and only available while guests are on. On, a guest's note can go to your tracker without a member looking first.

### Hearing back

A guest can give an email in Settings, under **Notifications**, to hear when one of their notes is done or reopened, or when somebody else agrees to it. They get one email to confirm the address first, and nothing else until they do. Every email has a link to change how often, or stop and remove the address.

Members choose their own email on the dashboard instead: see [Email](connect.html#email).

### Keeping notes after signing up

When somebody signs in from a browser where they left notes as a guest, Notefix asks: **Keep your notes?** Yes puts them under their account, with its name. Only the browser that wrote the notes can do this: copying a guest's name gets nobody anything.
