"""Put the kill switch, action log and approvals in front of OpenJarvis's
Telegram channel.

OpenJarvis has no hook for this, so `install` wraps the channel class. The
allowlist runs before any message reaches this code. Reactions do not pass
through OpenJarvis, so they are checked against the allowlist here.
"""

import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import httpx

from safety import actionlog, killswitch

logger = logging.getLogger(__name__)

_COMMANDS = ("/stop", "/status", "/resume")
_APPROVE = "👍"
_REJECT = "👎"
_APPROVAL_SECONDS = 24 * 60 * 60


def _command(text):
    words = text.split()
    return words[0].split("@")[0].lower() if words else ""


def send_plain(token, chat_id, text):
    """Send with no formatting and no link previews, for untrusted text.

    Returns the Telegram message ID, or None if it was not sent.
    """
    try:
        response = httpx.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={
                "chat_id": chat_id,
                "text": text[:4096],
                "link_preview_options": {"is_disabled": True},
            },
            timeout=10,
        )
        if response.status_code != 200:
            return None
        return response.json()["result"]["message_id"]
    except (httpx.HTTPError, ValueError, KeyError) as e:
        # The error can contain the URL, which contains the token.
        logger.warning("Send failed (%s)", type(e).__name__)
        return None


def install(channel_class, plugins=None):
    """Wrap `channel_class`. Raises if it no longer looks as expected.

    `plugins` maps a command such as "/mail" to `run(reply, cancelled, args)`,
    which returns the result for the action log. `reply(text, approve=None)`
    sends plain text. With `approve`, the owner's thumbs up on that message
    calls `approve()`, which returns `(result, answer)`.
    """
    plugins = plugins or {}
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
        # Telegram message ID -> what a thumbs up on it would do. Lost on
        # restart, so a restart cancels every pending approval.
        self._athena_pending = {}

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

    def answer(self, chat_id, text):
        # Command replies skip the stop check, and use plain fixed text.
        if not original_send(self, chat_id, text):
            logger.warning("Could not answer a command")

    def run_command(self, message, command):
        chat_id = message.conversation_id
        if command == "/stop":
            # Count first: this works even if saving the flag fails.
            self._athena_stops += 1
            self._athena_pending.clear()
            try:
                killswitch.stop()
            except OSError:
                logger.exception("Could not save the stop flag")
                actionlog.log("stop", "owner command", "failed")
                answer(self, chat_id, "Stop NOT saved. Use qm stop 300.")
                return
            actionlog.log("stop", "owner command", "ok")
            answer(self, chat_id, "Stopped. Send /resume to start again.")
        elif command == "/resume":
            killswitch.resume()
            actionlog.log("resume", "owner command", "ok")
            answer(self, chat_id, "Running again.")
        else:
            state = "Stopped" if killswitch.stopped() else "Running"
            entry = actionlog.last()
            if entry:
                state += "\nLast action: {action}, {result}, {time}".format(**entry)
            answer(self, chat_id, state)

    def run_plugin(self, message, name, stops_at_start):
        def is_cancelled():
            return cancelled(self, stops_at_start)

        def reply(text, approve=None):
            if is_cancelled():
                return
            sent = send_plain(self._token, message.conversation_id, text)
            if sent is None:
                logger.warning("Could not send a %s reply", name)
            elif approve:
                expires = time.monotonic() + _APPROVAL_SECONDS
                self._athena_pending[sent] = (approve, stops_at_start, expires)

        if is_cancelled():
            result = "discarded: stopped"
        else:
            try:
                words = message.content.split(None, 1)
                args = words[1] if len(words) > 1 else ""
                result = plugins[name](reply, is_cancelled, args)
            except Exception as e:
                logger.warning("%s failed (%s)", name, type(e).__name__)
                result = "error"
        actionlog.log(name.lstrip("/"), "owner command", result)

    def decide(self, chat_id, approve, stops_at_start, approved):
        if not approved:
            result, text = "cancelled", "Cancelled. Nothing was sent."
        elif cancelled(self, stops_at_start):
            result, text = "refused: stopped", "I'm stopped. Nothing was sent."
        else:
            try:
                result, text = approve()
            except Exception as e:
                logger.warning("Approved action failed (%s)", type(e).__name__)
                result, text = "error", "That failed. Check before trying again."
        actionlog.log("approval", "owner reaction", result)
        answer(self, chat_id, text)

    def react(self, chat_id, user_id, message_id, added):
        """Handle emoji added to a message. Only the owner's chat counts."""
        allowed = {c.strip() for c in self._allowed_chat_ids.split(",") if c.strip()}
        # In a private chat the user's ID is the chat ID.
        if str(chat_id) not in allowed or str(user_id) != str(chat_id):
            return
        if not (_APPROVE in added or _REJECT in added):
            return
        # Removed before it runs, so one approval cannot send twice.
        pending = self._athena_pending.pop(message_id, None)
        if pending is None:
            return
        approve, stops_at_start, expires = pending
        if time.monotonic() > expires:
            actionlog.log("approval", "owner reaction", "expired")
            answer(self, str(chat_id), "That approval expired. Nothing was sent.")
            return
        self._athena_worker.submit(
            decide, self, str(chat_id), approve, stops_at_start, _REJECT not in added
        )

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
            if command in _COMMANDS:
                run_command(self, message, command)
            elif killswitch.stopped():
                action = command.lstrip("/") if command in plugins else "reply"
                actionlog.log(action, "message from owner", "refused: stopped")
                answer(
                    self,
                    message.conversation_id,
                    "I'm stopped. Send /resume to start again.",
                )
            elif command in plugins:
                self._athena_worker.submit(
                    run_plugin, self, message, command, self._athena_stops
                )
            else:
                self._athena_worker.submit(work, message, self._athena_stops)

        original_on_message(self, guarded)

    channel_class.__init__ = __init__
    channel_class.on_message = on_message
    channel_class.send = send
    channel_class.react = react


def exit_if_listener_dies(channel_class):
    """End the process if Telegram polling stops unasked, so systemd restarts it.

    OpenJarvis only logs this at debug level and carries on, deaf.
    """
    original_lifecycle = channel_class._run_polling_lifecycle

    async def lifecycle(self, app, async_stop_event):
        reason = "it returned"
        try:
            await original_lifecycle(self, app, async_stop_event)
        except BaseException as e:
            # Only the type: the message can contain the URL with the token.
            reason = type(e).__name__
            raise
        finally:
            if not self._stop_event.is_set():
                logger.error("Telegram listener stopped (%s); restarting", reason)
                os._exit(1)

    channel_class._run_polling_lifecycle = lifecycle


def listen_for_reactions(channel_class):
    """Ask Telegram for reactions, which OpenJarvis does not subscribe to."""
    from telegram import Update
    from telegram.ext import MessageReactionHandler, Updater

    original_lifecycle = channel_class._run_polling_lifecycle
    original_polling = Updater.start_polling

    async def start_polling(self, *args, **kwargs):
        kwargs["allowed_updates"] = [Update.MESSAGE, Update.MESSAGE_REACTION]
        return await original_polling(self, *args, **kwargs)

    async def lifecycle(self, app, async_stop_event):
        async def on_reaction(update, context):
            reaction = update.message_reaction
            if reaction is None or reaction.user is None:
                return
            before = {getattr(r, "emoji", None) for r in reaction.old_reaction}
            after = {getattr(r, "emoji", None) for r in reaction.new_reaction}
            self.react(
                reaction.chat.id, reaction.user.id, reaction.message_id, after - before
            )

        app.add_handler(MessageReactionHandler(on_reaction))
        await original_lifecycle(self, app, async_stop_event)

    Updater.start_polling = start_polling
    channel_class._run_polling_lifecycle = lifecycle
