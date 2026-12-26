"""Start the `jarvis` CLI with the kill switch attached to Telegram."""

import sys
from pathlib import Path

# The repo root, for `safety` and the plug-ins. This script's own folder is already on the path.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def main():
    from openjarvis.channels.telegram import TelegramChannel
    from openjarvis.cli import main as jarvis

    import guard
    from gmail import draft, forward, mail

    guard.install(
        TelegramChannel,
        plugins={
            "/mail": mail.command,
            "/draft": draft.command,
            "/forward": forward.command,
        },
    )
    guard.listen_for_reactions(TelegramChannel)
    guard.exit_if_listener_dies(TelegramChannel)
    jarvis()


if __name__ == "__main__":
    main()
