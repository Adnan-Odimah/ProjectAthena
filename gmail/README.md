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

OpenJarvis's sign-in grants more than `/mail` uses: it can change and trash
mail and edit calendar events, and read Drive, contacts and tasks. `/mail` only
reads. To revoke, remove the app at myaccount.google.com/connections.

## Protection

- Each email is summarised on its own by the local model, with no tools.
- Links are removed and Telegram previews are off.
- Email text is not saved or logged.
- A hostile email can still distort its own summary.
- Sender, subject and summary pass through Telegram, which does not end-to-end
  encrypt bot chats.
