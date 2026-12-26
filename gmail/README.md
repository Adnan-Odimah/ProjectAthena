# Gmail summaries

Send `/mail` in Telegram for summaries of up to 5 unread emails from the last
7 days.

## Connect

1. At console.cloud.google.com, signed in with the work account:
   - create a project
   - enable the Gmail API and Google Calendar API
   - under Google Auth Platform, set the audience to **Internal** (only offered
     on Google Workspace)
   - create a client of type **Desktop app**, and keep its ID and secret
2. From your computer, open a session that forwards the sign-in port:

       ssh -L 8789:127.0.0.1:8789 <your usual options and VM>

3. In that session, run this and follow the link it prints:

       ~/.openjarvis/.venv/bin/python ~/athena/gmail/connect.py

4. Restart: `systemctl --user restart athena-telegram`

## Access

OpenJarvis's sign-in grants more than Athena uses: it can read, change, trash
and **send** mail, edit calendar events, and read Drive, contacts and tasks.
`/mail` only reads. Athena sends only a reply you approved. To revoke, remove
the app at myaccount.google.com/connections.

## Protection

- Each email is summarised on its own by the local model, with no tools.
- Links are removed and Telegram previews are off.
- Email text is not saved or logged.
- A hostile email can still distort its own summary.
- Sender, subject and summary pass through Telegram, which does not end-to-end
  encrypt bot chats.

## Replies

1. `/mail`, which numbers the summaries.
2. `/draft 2`, or `/draft 2 not friday, saturday?`. Your words are notes for the
   email, not its text. If Athena needs a decision or fact from you, it asks;
   answer with `/draft 2 <answers>`. It asks once per email.
3. Athena saves a Gmail draft and shows you the recipient, subject and text.
4. React 👍 to send it, or 👎 to cancel.

- Only your reaction counts. Approvals expire after 24 hours, and `/stop` or a
  restart cancels them. No reaction means nothing is sent.
- A draft with a `[placeholder]`, a removed link, or bank or account details
  cannot be approved. One that mentions money carries a warning.
- **Read every draft.** In testing, a hostile email could still make the local
  model agree to things. Your reaction is the safeguard.
- If the draft was changed in Gmail, Athena will not send it.
- It replies to one address only, not reply-all, and warns if that address
  differs from the sender.
- The draft text passes through Telegram.

## Forwarding

`/forward the invoice from Acme to Alex`

1. If several emails or addresses match, answer with `/forward <number>`.
2. Athena shows the recipient, the email and its attachment names.
3. React 👍 to send, or 👎 to cancel.

- Only your request decides what is searched and who receives it.
- The address comes from your request, your Google contacts, or mail you have
  sent. Contacts needs the People API enabled in your Google Cloud project;
  without it, sent mail is still searched.
- Attachments are passed on unopened.
