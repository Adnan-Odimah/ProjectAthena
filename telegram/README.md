# Telegram, locked to one chat

Uses OpenJarvis's own Telegram channel and `allowed_chat_ids`. This folder adds
a startup check, because an empty allowlist lets anyone use the bot.

All commands run on the Jarvis VM.

## Setup

1. Get the code and the server packages:

       git clone https://github.com/Adnan-Odimah/ProjectAthena.git ~/athena
       uv pip install --python ~/.openjarvis/.venv/bin/python \
         -e "$HOME/.openjarvis/src[server,channel-telegram]"

2. Create a bot with @BotFather, then save its token yourself:

       (umask 077; nano ~/.openjarvis/telegram.env)

   The file holds one line: `TELEGRAM_BOT_TOKEN=<token>`

3. Send your bot a message, then find your chat ID:

       python3 ~/athena/telegram/chat_id.py

4. Add to `~/.openjarvis/config.toml`:

       [channel]
       enabled = true
       default_channel = "telegram"
       default_agent = "simple"

       [channel.telegram]
       allowed_chat_ids = "<your chat ID>"

5. Start it:

       mkdir -p ~/.config/systemd/user
       cp ~/athena/telegram/athena-telegram.service ~/.config/systemd/user/
       sudo loginctl enable-linger "$USER"
       systemctl --user daemon-reload
       systemctl --user enable --now athena-telegram

## Use

    systemctl --user status athena-telegram
    journalctl --user -u athena-telegram -f
    systemctl --user stop athena-telegram

`/stop`, `/status` and `/resume` work from Telegram: see
[safety](../safety/README.md).

## Limits

- The check runs when the service starts. Restart after editing the config.
- Running `jarvis serve` by hand skips the check and the kill switch.
- Messages from other chats are ignored and not logged.
