# Privacy

Multi Email MCP runs on your own computer. It has no server of its own, and nothing it handles is sent to its author.

## What it can access

The Gmail mailboxes you sign in to, through two of Google's permissions:

- `gmail.modify` covers reading mail, labels, Trash, spam, drafts and sending. It cannot delete received mail for good.
- `gmail.settings.filters` covers reading, creating and deleting filters, and none of your other settings.

## Where your data goes

- Between your computer and Google's Gmail API, over an encrypted connection.
- For a mailbox read through Thunderbird, between the server and Thunderbird on your own computer only. Thunderbird itself talks to the mail provider.
- When you unsubscribe from a sender, to the web address in that sender's newest message. The address usually tells the sender who you are, and the request shows them your IP address and this program's name. Nothing else from your mailbox is sent.
- To the MCP client you run it with, such as Claude Code. Whatever a tool returns, including mail content, is passed to that client and on to its AI provider, under that provider's terms.

It goes nowhere else. There is no analytics, tracking or advertising, and nothing is sold or shared.

## What is stored

- A sign-in token per account in `~/.config/multi-email-mcp/tokens/`, readable only by you.
- Attachments you ask it to download, in `~/.cache/multi-email-mcp/` or a folder you allow.

Both stay on your computer. The server keeps no copy of your mail.

## Removing access

Delete the account's token file, then remove the app under [third-party access](https://myaccount.google.com/connections) in your Google account. Filters stay in Gmail and go on working until you delete them.

## Questions

Open an issue at https://github.com/jenul-ferdinand/multi-email-mcp/issues.
