import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# The VM has httpx. Stand in for it where it is not installed.
sys.modules.setdefault("httpx", mock.MagicMock())

from gmail import mail  # noqa: E402

EMAIL = SimpleNamespace(
    author="Eve <eve@example.com>", title="See https://bad.example/x",
    content="hi",
    source_id="m1",
)


class MailTest(unittest.TestCase):
    def run_command(self, emails, model=lambda e: "Summary", cancelled=lambda: False):
        self.sent = []
        return mail.command(self.sent.append, cancelled, "", lambda: emails, model)

    def test_one_reply_per_email_without_links(self):
        result = self.run_command([EMAIL, EMAIL], lambda e: "Go to www.bad.example/?d=1")
        self.assertEqual(result, "2 summarised")
        self.assertEqual(len(self.sent), 2)
        self.assertNotIn("bad.example", "".join(self.sent))

    def test_not_connected_and_empty(self):
        self.assertEqual(self.run_command(None), "not connected")
        self.assertEqual(self.run_command([]), "nothing unread")

    def test_stops_between_emails(self):
        checks = iter([False, True])
        result = self.run_command([EMAIL] * 3, cancelled=lambda: next(checks))
        self.assertEqual(result, "stopped after 1")
        self.assertEqual(len(self.sent), 1)

    def test_failure_does_not_leak_content(self):
        def broken(email):
            raise ValueError("secret body text")

        with self.assertLogs(mail.logger) as logs:
            self.assertEqual(self.run_command([EMAIL], broken), "failed")
        self.assertNotIn("secret", "".join(logs.output + self.sent))


if __name__ == "__main__":
    unittest.main()
