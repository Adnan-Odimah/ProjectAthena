"""The kill switch. Every feature that acts must check `stopped()` first.

The flag is a file, so it survives restarts.
"""

import os
from pathlib import Path


def state_dir():
    return Path(os.environ.get("ATHENA_STATE_DIR") or "~/.openjarvis/athena").expanduser()


def _flag():
    return state_dir() / "STOP"


def stop():
    state_dir().mkdir(mode=0o700, parents=True, exist_ok=True)
    _flag().touch()


def resume():
    _flag().unlink(missing_ok=True)


def stopped():
    # If the flag cannot be read, assume stopped.
    try:
        _flag().stat()
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return True
