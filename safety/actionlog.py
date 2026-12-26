"""One line per action: when, what, why and the result.

Pass short fixed descriptions only. Never message text, tokens or keys.
"""

import json
import logging
import os
from datetime import datetime, timezone

from .killswitch import state_dir

logger = logging.getLogger(__name__)


def path():
    return state_dir() / "actions.jsonl"


def log(action, reason, result):
    entry = {
        "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "action": action,
        "reason": reason,
        "result": result,
    }
    # A logging failure must never block /stop, so warn instead of raising.
    try:
        state_dir().mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(path(), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        with os.fdopen(fd, "a") as f:
            f.write(json.dumps(entry) + "\n")
    except OSError as e:
        logger.warning("Could not write the action log: %s", e)


def last():
    """The most recent entry, or None."""
    try:
        lines = path().read_text().splitlines()
        return json.loads(lines[-1]) if lines else None
    except (OSError, ValueError):
        return None
