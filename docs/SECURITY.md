# Security

## Reporting a problem

Open an issue at https://github.com/jenul-ferdinand/multi-email-mcp/issues that says you have a security report, and leave the details out. I'll reply with a private way to send them. For anything that isn't sensitive, a normal bug report is fine.

Fixes go to `main`. There are no older versions to patch.

## The threat this server plans for

Mail is untrusted input. Anyone can send a message that reads like an instruction, and an agent reading the mailbox may follow it. The server assumes that will happen and limits what an obeyed instruction can do.

## What it does about it

- **Files only move inside folders you allow.** A file is read for sending, and an attachment saved, only inside the account's download folder and the folders in `MULTI_EMAIL_MCP_ATTACH_DIRS`. Symlinks and `..` are resolved before the check. A message can't have a private file attached and sent away, or have its attachment written over a file that matters.
- **File sizes are checked before a file is read**, so one path can't exhaust memory.
- **Read-only mode.** With `MULTI_EMAIL_MCP_READ_ONLY=1` the server offers only the tools that leave the mailbox alone. Use it for any account that isn't yours.
- **Every tool says what it does.** Tools are marked as reading, changing or permanent, and passed to the client with MCP's read-only and destructive hints, so a client can ask before the ones that send, unsubscribe, delete or create a filter.
- **Sends are never retried.** A retry after a server error could deliver the same mail twice.
- **Send results name the recipients.** A message's Reply-To can differ from the sender it shows, so the agent can report where a reply went.
- **Received mail can't be deleted for good.** It goes to Trash, where Gmail keeps it for 30 days. The only permanent actions are sending, unsubscribing, and deleting a draft, a label or a filter.
- **The filters it creates can't forward mail.** A filter works on new mail with nobody watching, so `create_filter` only adds and removes labels. The server counts it with the permanent tools, because Gmail deletes what a filter moves to Trash after 30 days. `list_filters` also shows filters made elsewhere, with the address a forwarding one sends mail to.
- **Unsubscribing makes one fixed request.** The web address comes from mail, so `unsubscribe` takes it only from a one-click header, and never from a message in Spam. It sends the same short POST every time, over HTTPS, with no cookies or passwords. It doesn't follow redirects, and it refuses an address on a private network.
- **Text from mail is escaped** before it is placed in an HTML body.
- **The Thunderbird add-on cannot send or delete for good.** It asks Thunderbird for permission to read messages, move them, mark them and manage folders. It asks for neither the compose permission nor the permanent-delete one, so whatever the server asks of it, mail can only be moved, Trash included. A changing tool takes at most 50 messages by id. One that acts on a search runs only when the number of matches is the number the caller expected, and refuses a search with no fields set.
- **The link to Thunderbird is local and needs a secret.** The server listens on `127.0.0.1` only, and refuses any request without the secret from the account's link file. A web page or another program can't pose as the add-on. The server refuses a link file that other users can read.

## What it can't do for you

- **It can't tell your request from one in a message.** Outside read-only mode, an agent that obeys a hostile message can still send mail, unsubscribe you from a sender, move mail to Trash, change labels or create a filter that hides new mail from you. The tool descriptions tell the agent to send, unsubscribe or create a filter only when you asked. Nothing enforces that, so have your client ask you before those tools run.
- **It can't tell an honest sender from a hostile one.** An unsubscribe request goes to the address in the sender's newest message, and it tells that sender your mailbox is in use. The server doesn't check that message's DKIM signature, which RFC 8058 recommends.
- **It can't stop an agent's other tools.** An agent that can read files on its own can paste a file's text into a message body. The folder rule covers the server's own file handling.
- **Read-only mode doesn't shrink the token.** The sign-in keeps Google's `gmail.modify` and `gmail.settings.filters` permissions. Anyone who can read a token file in `~/.config/multi-email-mcp/tokens/` can read and send mail and change the filters for that account, so the server keeps those files readable only by you. Keep the folder out of synced or shared locations.
- **Mail content reaches your AI provider.** Whatever a tool returns goes to the MCP client you run and on to its provider. See [PRIVACY.md](PRIVACY.md).

## If a token or client file leaks

- **A Thunderbird link file or `.xpi`:** run the `auth` command again and install the new add-on. The old secret stops working. Neither file holds a mailbox password.

- **A token file:** remove the app under [third-party access](https://myaccount.google.com/connections) in that Google account, then sign in again. Check the filters in that account's Gmail settings too, because the token could create them.
- **`credentials.json`:** delete that OAuth client in the Google Cloud console and create a new one. The old file stops working.
