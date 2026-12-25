import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "telegram"))

from chat_id import private_chats  # noqa: E402
from check import check, config_path  # noqa: E402

ENV = {"TELEGRAM_BOT_TOKEN": "test-token"}


def config(**changes):
    channel = {
        "enabled": True,
        "default_channel": "telegram",
        "default_agent": "simple",
        "telegram": {"allowed_chat_ids": "12345"},
    }
    channel.update(changes)
    return {"channel": channel}


class CheckTest(unittest.TestCase):
    def test_locked_config_passes(self):
        self.assertEqual(check(config(), ENV), [])

    def test_unsafe_allowlists_fail(self):
        for value in (None, "", " ", "0", "-100123", "1,2", "12345,", 12345, "*"):
            with self.subTest(value=value):
                telegram = {} if value is None else {"allowed_chat_ids": value}
                self.assertEqual(len(check(config(telegram=telegram), ENV)), 1)

    def test_other_unsafe_settings_fail(self):
        for bad in (
            config(enabled=False),
            config(default_channel="discord"),
            config(default_agent="orchestrator"),
            config(telegram={"allowed_chat_ids": "12345", "bot_token": "x"}),
            {**config(), "server": {"host": "0.0.0.0"}},
            {},
        ):
            with self.subTest(bad=bad):
                self.assertTrue(check(bad, ENV))

    def test_missing_token_fails(self):
        self.assertEqual(len(check(config(), {})), 1)

    def test_config_path_follows_overrides(self):
        self.assertEqual(config_path({"OPENJARVIS_CONFIG": "/a/c.toml"}), Path("/a/c.toml"))
        self.assertEqual(config_path({"OPENJARVIS_HOME": "/b"}), Path("/b/config.toml"))


class ChatIdTest(unittest.TestCase):
    def test_only_private_chats(self):
        updates = [
            {"message": {"chat": {"id": 1, "type": "private", "first_name": "A"}}},
            {"message": {"chat": {"id": -2, "type": "group"}}},
            {"edited_message": {}},
        ]
        self.assertEqual(private_chats(updates), {1: "A"})


if __name__ == "__main__":
    unittest.main()
