# Changes

Newest first. Each version is a download at the releases page, and
`python3 tools/release.py` builds it from this repository.

## 0.1.0 (first public release)

- The review layer: pins, ink, cards, the All notes drawer, labels, decisions,
  deep links, and a picture of the page on each note (the
  project's owner can turn that off).
- Your own Notefix server: sign-in by emailed link (or Google and GitHub),
  projects, invitations, guests, the dashboard. A project can be handed to
  another owner, or deleted.
- GitHub Issues, Jira and Trello: a note becomes an issue and closes when it
  does. Notes can go to Claude Code, Codex or another AI agent, which answers
  with a branch to look at. Slack and email notifications.
- Safe on a server somebody has just installed: only the owner and invited
  people may make accounts (`NOTEFIX_SIGNUP`), it listens on its own machine
  only, and nothing is open without a sign-in unless named (`NOTES_BOARDS`).
- Free under PolyForm Shield 1.0.0.
