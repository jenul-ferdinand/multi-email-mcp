[![ci](https://github.com/jenul-ferdinand/multi-email-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/jenul-ferdinand/multi-email-mcp/actions/workflows/ci.yml "ci") [![python](https://img.shields.io/badge/python-3.11%2B-blue?logo=python&logoColor=white)](pyproject.toml "python") [![license](https://img.shields.io/badge/license-MIT-green)](LICENSE "license") [![mcp](https://img.shields.io/badge/MCP-server-f2695c)](https://modelcontextprotocol.io "Model Context Protocol") [![uv](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/uv/main/assets/badge/v0.json)](https://github.com/astral-sh/uv "uv") [![ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff "ruff")

![Multi Email MCP](.github/banner.png)

I made this to clean up and organise emails for my family and myself, my dad's and mum's inboxes are very unorganised. It's a local MCP server that gives Claude Code access to several email accounts at once, one copy per mailbox. Gmail through Google's API, and any mailbox Thunderbird can sign in to (Yahoo, for one) through a small Thunderbird add-on. It's one piece of a family agent setup I'm still building, to manage our financial documents and other paperwork.

## Set up once

Google ties the sign-in to an OAuth client you create, so you need your own project in the [Google Cloud console](https://console.cloud.google.com/).

1. Create a project and enable the Gmail API for it.
2. Under Google Auth Platform, fill in Branding (the app name is what people see when they sign in) and pick External as the audience.
3. Under Clients, create an OAuth client of type Desktop app and download its JSON.
4. Save that file as `~/.config/multi-email-mcp/credentials.json` and make it owner-only (`chmod 600`).
5. On the Audience page, click Publish app. Left in Testing, Google expires every sign-in after seven days and only lets listed test users in.

A published app that Google hasn't verified shows an "unverified app" warning at sign-in. Click Advanced, then continue.

## Add an account

Do this for each mailbox. Pick a short name for it (e.g., `monash`, `dad`, `mum`): lowercase letters, digits and dashes.

<br/>

1. Sign in, on the same machine as your browser:

   ```sh
   uvx --from "multi-email-mcp[gmail] @ git+https://github.com/jenul-ferdinand/multi-email-mcp" multi-email-mcp dad auth
   ```

   Open the printed URL, sign in as that account and tick every box Google shows. Its owner has to approve the access. The command prints the address it signed in as, so check it matches the name you gave. Run this again when a tool tells you to. Open sessions pick up the new sign-in at their next call.

<br/>

2. Register a server for it with Claude Code, then restart Claude Code:

   ```sh
   claude mcp add -s user gmail-dad -- uvx --from "multi-email-mcp[gmail] @ git+https://github.com/jenul-ferdinand/multi-email-mcp" multi-email-mcp dad
   ```
  
<br/>

The tools show up under `gmail-dad`. `[gmail]` adds Google's libraries, which a mailbox through Thunderbird doesn't need. To run a cloned copy, use `uv run --project /path/to/multi-email-mcp` in place of `uvx --from ...`; it includes them.

A server that nobody uses for two minutes goes to sleep and gives its memory back, from about 70 MB down to 3 MB. The next call wakes it, which adds about a second, or longer when its files have to be read from a slow disk again. On Windows it stays awake.

## Credentials

No secrets are stored in the repo. `~/.config/multi-email-mcp/` holds `credentials.json` and one token per account in `tokens/<name>.json`, all owner-only. Anyone who can read a token file can read that mailbox, so keep this folder out of synced or backed-up locations you don't control.

To remove an account, delete its token file and run `claude mcp remove` for its server.

## Development

Before committing, run `uv run ruff format`, `uv run ruff check` and `uv run pytest`. Each provider is a folder in `src/` (`gmail/`, `thunderbird/`) that imports only from `shared/`, never from another provider, and the server loads only the one it was started for. A provider's own libraries go in an extra named after its folder, and the `dev` group includes that extra. `tests/` mirrors those folders. Tests are named by kind: `test_unit_*` for single functions, `test_inte_*` for whole tools on canned data, `test_smoke_*` for starting the real command. The add-on's own script is only run by `tests/thunderbird/test_smoke_live.py`, which is skipped unless you set `MULTI_EMAIL_MCP_LIVE=thunderbird:<account>` with Thunderbird open. `test_smoke_live_changes.py` also needs `MULTI_EMAIL_MCP_LIVE_CHANGES=1`: it moves one inbox message through every changing tool and puts it back. After deleting `build/`, run `uv sync --reinstall-package multi-email-mcp`. After pulling into a clone, run `uv sync` and restart open sessions, because a sleeping server wakes up on the new code.

## Tools

| Tool | What it does |
| --- | --- |
| `get_profile` | Signed-in address and mailbox totals |
| `search_threads` | Gmail query search, newest first, with paging. Lists the message ids of each thread |
| `get_thread`, `get_threads` | Headers, text body and attachment list for each message, for one thread or up to 25 at once |
| `get_message` | The same for one message |
| `download_attachment`, `download_attachments` | Save one attachment to disk, or every attachment of up to 50 messages, and return the paths |
| `list_labels`, `create_label`, `update_label`, `delete_label` | List, create, rename, recolour and delete labels; nested labels get their missing parents |
| `list_filters`, `create_filter`, `delete_filter` | List, create and delete Gmail filters, which label, archive or trash new mail as it arrives |
| `modify_thread_labels`, `modify_message_labels`, `modify_messages` | Add or remove labels (archive, mark read, star) on a thread, on one message or on up to 1,000 messages picked by id |
| `count_matching`, `count_senders` | Count the messages a search matches, exactly, and who sent them |
| `modify_matching` | Add or remove labels on every message a search matches (trash, archive, mark read), once the count you pass agrees |
| `list_bulk_senders` | Who sends the bulk mail a search matches: a message count for each sender, and whether its newest message offers one-click unsubscribing, a link, an address to write to, or nothing |
| `unsubscribe` | Sends the one-click unsubscribe request to up to 50 senders and returns the HTTP status each one answered |
| `trash_thread`, `untrash_thread`, `trash_message`, `untrash_message` | Move to Trash and back |
| `mark_thread_spam`, `unmark_thread_spam`, `mark_message_spam`, `unmark_message_spam` | Move to spam and back |
| `create_draft`, `get_draft`, `list_drafts`, `update_draft`, `delete_draft` | Write, read, list, change and delete drafts |
| `send_message`, `reply`, `forward` | Send a new message or a draft, reply in a thread, forward with attachments |

To file a batch of mail, find it with `search_threads`, save its files with `download_attachments`, then archive the same `message_ids` with `modify_messages`. Leave out a message that came back with an error, because some of its files are not on disk. Through Thunderbird, use `search_messages`, `download_attachments` and `move_messages`.

The read tools take a `format`: `text` (the default), `html`, `metadata`, and `raw` for one message or draft. `metadata` and `raw` don't look for files, so `attachments` is null; `text` and `html` list them. Results that name a thread carry a `view_url` that opens it in Gmail.

Drafts and outgoing mail take an `html_body`, `attachments`, `inline_images` and `include_signature`.

`send_message`, `reply` and `forward` send straight away and can't be undone. The server can't delete received mail for good, only move it to Trash. Deleting a draft, a label or a filter is permanent.

A filter works on new mail until you delete it, with or without this server running. What it moves to Trash, Gmail deletes after 30 days. `create_filter` takes a Gmail search, so you can try one with `count_matching` first. It can't forward mail. If you signed an account in before these tools existed, sign it in again to create or delete filters. Its other tools work without that.

`unsubscribe` can't be undone either. It only works for a sender whose newest message has a one-click header ([RFC 8058](https://www.rfc-editor.org/rfc/rfc8058)). It opens no links and sends no mail, so the other senders are left for you to do by hand.

## Mailboxes through Thunderbird

Some providers, Yahoo among them, give no API and may not offer an app password. Thunderbird can still sign in to them, so the server can read such a mailbox through Thunderbird: an add-on inside it does the reading and talks to the server on this machine only. Thunderbird has to be open while you use it. This side reads and files mail: it has no tools that send, and none that delete for good.

1. Add the mailbox to Thunderbird and let it finish syncing.

2. Make the link and the add-on. It asks for the mailbox's address:

   ```sh
   uvx --from git+https://github.com/jenul-ferdinand/multi-email-mcp multi-email-mcp thunderbird:yahoo-dad auth
   ```

   It writes `~/.config/multi-email-mcp/thunderbird/yahoo-dad.json` and `yahoo-dad.xpi`, both owner-only. The add-on file holds the secret the server expects, so keep it private.

3. In Thunderbird, open Add-ons and Themes, click the gear icon, choose Install Add-on From File and pick that `.xpi`.

4. Register the server, then restart Claude Code:

   ```sh
   claude mcp add -s user yahoo-dad -- uvx --from git+https://github.com/jenul-ferdinand/multi-email-mcp multi-email-mcp thunderbird:yahoo-dad
   ```

| Tool | What it does |
| --- | --- |
| `get_profile` | Mailbox address and folder count |
| `list_folders` | Every folder with its role and message counts |
| `search_messages` | Search by folder, sender, recipient, subject, body, dates, unread, flagged or attachment, newest first |
| `get_message`, `get_messages` | Headers, text body and attachment list, for one message or up to 50 in one call, with the same `format` choices as Gmail |
| `download_attachment`, `download_attachments` | Save one attachment to disk, or every attachment of up to 50 messages, and return the paths |
| `move_messages`, `trash_messages` | Move up to 50 messages into a folder, or to Trash |
| `mark_messages` | Mark up to 50 messages read or unread, flagged or unflagged |
| `move_matching`, `mark_matching` | Do the same to every message a search matches, up to 20,000 in one call, and only if the count is the one you expect |
| `create_folder`, `rename_folder` | Create a folder, or rename one of your own |

The last four rows change the mailbox and are hidden in read-only mode. A folder can't be deleted from here. Mail moved to Trash is removed for good by the provider after a while, on Yahoo about 7 days, so for a clean-up move it to a holding folder and empty that yourself.

A search by sender, recipient or subject matches part of the text in any case, so a domain finds everyone at it. A whole address finds that address alone. Body text is case-sensitive.

There are no threads and no labels here: each result is one message, and a message lives in one folder. A search that matches more than 20,000 messages says so with `capped`; narrow it with a folder or dates.

## Limits

| What | Gmail | Thunderbird |
| --- | --- | --- |
| Search results in one call | 50 threads | 50 messages |
| Read in one call | 25 threads | 50 messages |
| Messages whose files are saved in one call | 50 | 50 |
| Change by id in one call | 1 thread, or 1,000 messages | 50 messages |
| Change by search in one call | 20,000 messages | 20,000 messages |
| Matches a search will count | Gmail's own estimate | 20,000 |
| Bulk senders listed in one call | about 100 | not available |
| Senders unsubscribed in one call | 50 | not available |
| Files attached to one outgoing message | 25 MB | no sending |
| Mail kept in Trash | 30 days | set by the provider, about 7 days on Yahoo |

Thunderbird gets 2 minutes to answer a search or a read, 10 for a change by id and 30 for a change by search. After that its add-on gives the command up and takes the next one, so a search Thunderbird never finishes can't block the rest. The 20,000 figure is what the code allows. The largest move timed on a real Yahoo mailbox is 272 messages, which took 42 seconds there and 35 back. 180 messages took 58 and 31. After a move, Thunderbird can show one or two messages too few in the new folder until you open that folder.

If an id isn't in the mailbox, Gmail skips it and gives no error, so `modify_messages` returns how many ids you gave it.

Google gives each mailbox 6,000 quota units a minute. Reading a message costs 60 and each file 20, so `download_attachments` saves about 60 messages a minute. When the quota runs out it waits, for up to a minute at a time, and what it still can't load comes back as an error.

## Read-only mailboxes

Set `MULTI_EMAIL_MCP_READ_ONLY=1` when you register a server and it offers only the tools that leave the mailbox alone. Use it for an account that isn't yours.

```sh
claude mcp add -s user gmail-dad -e MULTI_EMAIL_MCP_READ_ONLY=1 -- uvx --from "multi-email-mcp[gmail] @ git+https://github.com/jenul-ferdinand/multi-email-mcp" multi-email-mcp dad
```

| Group | Tools | In read-only mode |
| --- | --- | --- |
| Read | Gmail: `get_profile`, `search_threads`, `get_thread`, `get_threads`, `get_message`, `download_attachment`, `download_attachments`, `list_labels`, `list_filters`, `get_draft`, `list_drafts`, `count_matching`, `count_senders`, `list_bulk_senders`. Thunderbird: `get_profile`, `list_folders`, `search_messages`, `get_message`, `get_messages`, `download_attachment`, `download_attachments` | Offered |
| Change, can be undone | Gmail: the label, trash and spam tools, `modify_messages`, `modify_matching`, `create_label`, `update_label`, `create_draft`, `update_draft`. Thunderbird: `move_messages`, `trash_messages`, `mark_messages`, `move_matching`, `mark_matching`, `create_folder`, `rename_folder` | Hidden |
| Permanent | Gmail: `send_message`, `reply`, `forward`, `unsubscribe`, `delete_draft`, `delete_label`, `create_filter`, `delete_filter`. Thunderbird: none | Hidden |

Each tool also tells the client which group it is in, through MCP's read-only and destructive hints, so a client can ask before the ones that send, unsubscribe, delete or create a filter.

Read-only mode limits what an agent is offered. The sign-in still holds Google's `gmail.modify` and `gmail.settings.filters` permissions, and the Thunderbird add-on keeps its permission to move mail, so keep the token and link files as private as before.

## Files in and out

Mail is untrusted input. A message can ask an agent to attach a private file and send it away, or to save its attachment over a file that matters. So the server only reads files to send, and only saves attachments, inside folders you allow. The account's download folder, `~/.cache/multi-email-mcp/<name>/attachments`, is always allowed. To add others, set `MULTI_EMAIL_MCP_ATTACH_DIRS` when you register the server, with folders separated by `:`.

```sh
claude mcp add -s user gmail-dad -e MULTI_EMAIL_MCP_ATTACH_DIRS=~/Documents/outbox -- uvx --from "multi-email-mcp[gmail] @ git+https://github.com/jenul-ferdinand/multi-email-mcp" multi-email-mcp dad
```

`download_attachments` gives each message a folder of its own in there, named after the message id on Gmail, and puts each file's position in front of its name, such as `03 statement.pdf`. Files that share a name are all kept. A file that is already there is never replaced by a different one unless you ask for it with `overwrite`. On Gmail, a part of a message that has no file name, such as a picture inside the text, isn't listed or saved.

A path that resolves outside those folders, a symlink included, is refused. Files in one message can total 25 MB.

See [docs/SECURITY.md](docs/SECURITY.md) for what the server guards against and how to report a problem, and [docs/PRIVACY.md](docs/PRIVACY.md) for where your data goes.

Python 3.11+. Unofficial and not affiliated with Google, Yahoo or Mozilla. MIT licensed.
