"""Put the kill switch and action log in front of OpenJarvis's Telegram channel.

OpenJarvis has no hook for this, so `install` wraps the channel class. The
allowlist runs before any of this code.
"""

import logging
import threading
from concurrent.futures import ThreadPoolExecutor

from safety import actionlog, killswitch

logger = logging.getLogger(__name__)

_COMMANDS = ("/stop", "/status", "/resume")


def _command(text):
    words = text.split()
    name = words[0].split("@")[0].lower() if words else ""
    return name if name in _COMMANDS else None


def install(channel_class):
    """Wrap `channel_class`. Raises if it no longer looks as expected."""
    original_init = channel_class.__init__
    original_on_message = channel_class.on_message
    original_send = channel_class.send

    def __init__(self, *args, **kwargs):
        original_init(self, *args, **kwargs)
        if not isinstance(getattr(self, "_handlers", None), list):
            raise RuntimeError("Telegram channel has changed; kill switch cannot attach")
        # One worker keeps replies in order and leaves the listener free, so
        # /stop is read while the model is still working.
        self._athena_worker = ThreadPoolExecutor(max_workers=1)
        self._athena_job = threading.local()
        self._athena_stops = 0

    def cancelled(self, stops_at_start):
        return killswitch.stopped() or self._athena_stops != stops_at_start

    def send(self, channel, content, **kwargs):
        stops_at_start = getattr(self._athena_job, "stops", self._athena_stops)
        if cancelled(self, stops_at_start):
            self._athena_job.result = "discarded: stopped"
            return False
        ok = original_send(self, channel, content, **kwargs)
        self._athena_job.result = "sent" if ok else "send failed"
        return ok

    def answer(self, message, text):
        # Command replies skip the stop check, and use plain fixed text.
        if not original_send(self, message.conversation_id, text):
            logger.warning("Could not answer a command")

    def run_command(self, message, command):
        if command == "/stop":
            # Count first: this works even if saving the flag fails.
            self._athena_stops += 1
            try:
                killswitch.stop()
            except OSError:
                logger.exception("Could not save the stop flag")
                actionlog.log("stop", "owner command", "failed")
                answer(self, message, "Stop NOT saved. Use qm stop 300.")
                return
            actionlog.log("stop", "owner command", "ok")
            answer(self, message, "Stopped. Send /resume to start again.")
        elif command == "/resume":
            killswitch.resume()
            actionlog.log("resume", "owner command", "ok")
            answer(self, message, "Running again.")
        else:
            state = "Stopped" if killswitch.stopped() else "Running"
            entry = actionlog.last()
            if entry:
                state += "\nLast action: {action}, {result}, {time}".format(**entry)
            answer(self, message, state)

    def on_message(self, handler):
        def work(message, stops_at_start):
            self._athena_job.stops = stops_at_start
            self._athena_job.result = "no reply"
            try:
                if not cancelled(self, stops_at_start):
                    handler(message)
                else:
                    self._athena_job.result = "discarded: stopped"
            except Exception:
                logger.exception("Telegram handler error")
                self._athena_job.result = "error"
            actionlog.log("reply", "message from owner", self._athena_job.result)

        def guarded(message):
            command = _command(message.content)
            if command:
                run_command(self, message, command)
            elif killswitch.stopped():
                actionlog.log("reply", "message from owner", "refused: stopped")
                answer(self, message, "I'm stopped. Send /resume to start again.")
            else:
                self._athena_worker.submit(work, message, self._athena_stops)

        original_on_message(self, guarded)

    channel_class.__init__ = __init__
    channel_class.on_message = on_message
    channel_class.send = send
