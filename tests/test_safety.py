import asyncio
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "telegram"))

# The VM has httpx. Stand in for it where it is not installed.
sys.modules.setdefault("httpx", mock.MagicMock())

import guard  # noqa: E402
from safety import actionlog, killswitch  # noqa: E402


def fake_channel(plugins=None):
    """A stand-in with the parts of TelegramChannel that the guard uses."""

    class Channel:
        def __init__(self):
            self._handlers = []
            self._token = "test-token"
            self._allowed_chat_ids = "1"
            self.sent = []

        def on_message(self, handler):
            self._handlers.append(handler)

        def send(self, channel, content, **kwargs):
            self.sent.append(content)
            return True

        def receive(self, text):
            for handler in self._handlers:
                handler(SimpleNamespace(content=text, conversation_id="1"))

        def wait(self):
            self._athena_worker.submit(lambda: None).result(timeout=5)

    guard.install(Channel, plugins)
    return Channel()


class SafetyTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = mock.patch.dict(os.environ, {"ATHENA_STATE_DIR": tmp.name})
        env.start()
        self.addCleanup(env.stop)
        self.channel = fake_channel()
        self.asked = []
        self.started = threading.Event()
        self.release = threading.Event()
        self.release.set()

        def model(message):
            self.asked.append(message.content)
            self.started.set()
            self.release.wait(timeout=5)
            self.channel.send("1", f"reply to {message.content}")

        self.channel.on_message(model)

    def entries(self):
        return [json.loads(line) for line in actionlog.path().read_text().splitlines()]

    def test_normal_message_gets_reply(self):
        self.channel.receive("hello")
        self.channel.wait()
        self.assertEqual(self.channel.sent, ["reply to hello"])
        self.assertEqual(self.entries()[-1]["result"], "sent")

    def test_stop_blocks_messages_until_resume(self):
        self.channel.receive("/stop")
        self.channel.receive("hello")
        self.channel.wait()
        self.assertEqual(self.asked, [])
        self.assertIn("stopped", self.channel.sent[-1].lower())
        self.channel.receive("/resume")
        self.channel.receive("again")
        self.channel.wait()
        self.assertEqual(self.asked, ["again"])

    def test_commands_never_reach_the_model(self):
        for text in ("/stop", "/STATUS", "/resume@my_bot", "/stop now"):
            self.channel.receive(text)
        self.channel.wait()
        self.assertEqual(self.asked, [])

    def test_stop_discards_reply_in_progress_and_queued_work(self):
        self.release.clear()
        self.channel.receive("slow")
        self.assertTrue(self.started.wait(timeout=5))
        self.channel.receive("queued")
        self.channel.receive("/stop")  # answered while the model is busy
        self.assertIn("Stopped", self.channel.sent[-1])
        self.channel.receive("/resume")  # must not revive the old work
        self.release.set()
        self.channel.wait()
        self.assertEqual(self.asked, ["slow"])
        self.assertFalse([s for s in self.channel.sent if s.startswith("reply to")])

    def test_stop_survives_restart(self):
        self.channel.receive("/stop")
        restarted = fake_channel()
        restarted.on_message(self.fail)
        restarted.receive("/status")
        self.assertTrue(restarted.sent[-1].startswith("Stopped"))
        self.assertFalse(restarted.send("1", "notification"))

    def test_stop_works_when_flag_cannot_be_saved(self):
        self.release.clear()
        self.channel.receive("slow")
        self.assertTrue(self.started.wait(timeout=5))
        with mock.patch.object(killswitch, "stop", side_effect=OSError), self.assertLogs():
            self.channel.receive("/stop")
        self.assertIn("NOT saved", self.channel.sent[-1])
        self.release.set()
        self.channel.wait()
        self.assertNotIn("reply to slow", self.channel.sent)

    def test_plugin_command_replies_and_respects_stop(self):
        def run(reply, cancelled, args):
            reply("from plugin")
            return "done"

        channel = fake_channel({"/mail": run})
        channel.on_message(self.fail)
        with mock.patch.object(guard, "send_plain") as send:
            channel.receive("/mail")
            channel.wait()
            send.assert_called_once_with("test-token", "1", "from plugin")
            self.assertEqual(self.entries()[-1]["action"], "mail")
            channel.receive("/stop")
            channel.receive("/mail")
            channel.wait()
            send.assert_called_once()
        self.assertEqual(self.entries()[-1]["result"], "refused: stopped")

    def ask_for_approval(self):
        self.done = []

        def run(reply, cancelled, args):
            def approve():
                self.done.append(args)
                return "sent", "Sent."

            reply("draft", approve=approve)
            return "awaiting approval"

        channel = fake_channel({"/draft": run})
        channel.on_message(self.fail)
        with mock.patch.object(guard, "send_plain", return_value=77):
            channel.receive("/draft 1")
            channel.wait()
        return channel

    def react(self, channel, emoji="👍", chat=1, user=1, message=77):
        channel.react(chat, user, message, {emoji})
        channel.wait()

    def test_thumbs_up_approves_once(self):
        channel = self.ask_for_approval()
        self.assertEqual(self.done, [])
        self.react(channel)
        self.react(channel)
        self.assertEqual(self.done, ["1"])

    def test_others_cannot_approve(self):
        channel = self.ask_for_approval()
        self.react(channel, chat=2, user=2)
        self.react(channel, user=2)
        self.react(channel, message=78)
        self.react(channel, emoji="❤")
        self.assertEqual(self.done, [])
        self.react(channel)
        self.assertEqual(self.done, ["1"])

    def test_thumbs_down_cancels(self):
        channel = self.ask_for_approval()
        self.react(channel, "👎")
        self.react(channel)
        self.assertEqual(self.done, [])

    def test_stop_cancels_pending_approval_even_after_resume(self):
        channel = self.ask_for_approval()
        channel.receive("/stop")
        channel.receive("/resume")
        self.react(channel)
        self.assertEqual(self.done, [])

    def test_old_approval_expires(self):
        channel = self.ask_for_approval()
        later = guard.time.monotonic() + guard._APPROVAL_SECONDS + 1
        with mock.patch.object(guard.time, "monotonic", return_value=later):
            self.react(channel)
        self.assertEqual(self.done, [])

    def run_listener(self, lifecycle, stop_requested):
        class Channel:
            _run_polling_lifecycle = lifecycle

            def __init__(self):
                self._stop_event = threading.Event()
                if stop_requested:
                    self._stop_event.set()

        guard.exit_if_listener_dies(Channel)
        with mock.patch.object(guard.os, "_exit") as leave:
            try:
                asyncio.run(Channel()._run_polling_lifecycle(None, None))
            except ValueError:
                pass
        return leave

    def test_dead_listener_ends_the_process(self):
        async def fails(self, app, event):
            raise ValueError("https://api.telegram.org/botSECRET/getMe")

        with self.assertLogs(guard.logger) as logs:
            self.run_listener(fails, False).assert_called_once_with(1)
        self.assertNotIn("SECRET", "".join(logs.output))

    def test_requested_stop_does_not_end_the_process(self):
        async def returns(self, app, event):
            return None

        self.run_listener(returns, True).assert_not_called()

    def test_log_holds_no_message_text(self):
        self.channel.receive("my secret plan")
        self.channel.wait()
        self.assertNotIn("secret", actionlog.path().read_text())
        self.assertEqual(actionlog.path().stat().st_mode & 0o777, 0o600)

    def test_unexpected_channel_is_refused(self):
        class Changed:
            on_message = send = lambda *a: None

        guard.install(Changed)
        with self.assertRaises(RuntimeError):
            Changed()


if __name__ == "__main__":
    unittest.main()
