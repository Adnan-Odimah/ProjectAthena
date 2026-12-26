import base64
import sys
import unittest
from email import message_from_bytes
from email.message import EmailMessage
from email.policy import default
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# The VM has httpx. Stand in for it where it is not installed.
sys.modules.setdefault("httpx", mock.MagicMock())

from gmail import forward, mail  # noqa: E402


def original():
    message = EmailMessage()
    message["From"] = "Acme <billing@acme.example>"
    message["Subject"] = "Invoice 7"
    message["Bcc"] = "hidden@acme.example"
    message.set_content("Please pay.")
    message.add_alternative("<p>Please pay.</p>", subtype="html")
    message.add_attachment(
        b"%PDF-1", maintype="application", subtype="pdf", filename="invoice.pdf"
    )
    return message.as_bytes()


MATCH = {
    "id": "m1",
    "size": 10,
    "from": "Acme",
    "subject": "Invoice 7",
    "date": "Mon, 1 Dec",
}


class BuildTest(unittest.TestCase):
    def test_keeps_content_and_attachments(self):
        content, names = forward.build(original(), "alex@co.example")
        message = message_from_bytes(content, policy=default)
        self.assertEqual(names, ["invoice.pdf"])
        self.assertEqual(message["To"], "alex@co.example")
        self.assertEqual(message["Subject"], "Fwd: Invoice 7")
        self.assertIsNone(message["Bcc"])
        body = message.get_body(("plain",)).get_content()
        self.assertIn("From: Acme <billing@acme.example>", body)
        self.assertIn("Please pay.", body)
        self.assertIn("<p>Please pay.</p>", message.get_body(("html",)).get_content())
        self.assertEqual(next(message.iter_attachments()).get_content(), b"%PDF-1")


class CommandTest(unittest.TestCase):
    def setUp(self):
        forward.waiting = None
        self.shown, self.approve, self.sent = [], None, []
        self.matches, self.found = [MATCH], ["alex@co.example"]
        raw = base64.urlsafe_b64encode(original()).decode()
        fakes = {
            "search": lambda gmail, sender, keywords: self.matches,
            "recipients": lambda gmail, name: self.found,
            "_message": lambda gmail, message_id, **params: {"raw": raw},
            "_get": lambda gmail, url, **params: {"email": "me@co.example"},
            "send": lambda gmail, content, to: self.sent.append(to) or ("sent", "ok"),
        }
        for name, value in fakes.items():
            patcher = mock.patch.object(forward, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def reply(self, text, approve=None):
        self.shown.append(text)
        self.approve = approve

    def run_forward(self, args, to="alex", cancelled=False):
        wanted = {"from": "acme", "keywords": "invoice", "to": to}
        return forward.command(
            self.reply, lambda: cancelled, args, lambda: None, lambda request: wanted
        )

    def test_nothing_is_sent_without_approval(self):
        result = self.run_forward("the invoice from acme to alex")
        self.assertEqual(result, "awaiting approval")
        self.assertIn("alex@co.example", self.shown[-1])
        self.assertIn("invoice.pdf", self.shown[-1])
        self.assertNotIn("WARNING", self.shown[-1])
        self.assertEqual(self.sent, [])
        self.approve()
        self.assertEqual(self.sent, ["alex@co.example"])

    def test_asks_which_email_then_which_alex(self):
        self.matches = [MATCH, MATCH]
        self.found = ["alex@co.example", "alex@other.example"]
        self.assertEqual(self.run_forward("invoice to alex"), "asked which email")
        self.assertEqual(self.run_forward("2"), "asked which recipient")
        self.assertEqual(self.run_forward("2"), "awaiting approval")
        self.assertIn("alex@other.example\nWARNING", self.shown[-1])
        self.assertEqual(self.run_forward("1"), "no such choice")

    def test_typed_address_beats_the_model(self):
        with mock.patch.object(forward, "recipients", lambda gmail, name: [name]):
            self.run_forward("invoice to bo@co.example", to="someone")
        self.assertIn("bo@co.example", self.shown[-1])

    def test_model_cannot_add_words(self):
        answer = '{"from": "Acme Evil", "keywords": "invoice", "to": "eve@evil.example"}'
        with mock.patch.object(mail, "ask_model", lambda *a, **k: answer):
            fields = forward.parse("forward the invoice from acme to alex")
        self.assertEqual(fields, {"from": "Acme", "keywords": "invoice", "to": ""})

    def test_filler_words_are_not_searched(self):
        answer = '{"from": "", "keywords": "the latest contract", "to": "Priya"}'
        with mock.patch.object(mail, "ask_model", lambda *a, **k: answer):
            fields = forward.parse("send the latest contract to Priya")
        self.assertEqual(fields["keywords"], "contract")

    def test_stop_and_unclear_requests_offer_nothing(self):
        self.assertEqual(self.run_forward(""), "unclear request")
        result = self.run_forward("invoice to alex", cancelled=True)
        self.assertEqual(result, "discarded: stopped")
        self.assertIsNone(self.approve)


class RecipientTest(unittest.TestCase):
    def test_name_must_match_whole_words(self):
        self.assertTrue(forward._matches("alex", "Alex Smith", "a@x.example"))
        self.assertTrue(forward._matches("alex", "", "alex.s@x.example"))
        self.assertFalse(forward._matches("alex", "Alexandra", "al@x.example"))


if __name__ == "__main__":
    unittest.main()
