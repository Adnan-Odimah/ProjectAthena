import base64
import sys
import unittest
from email import message_from_bytes
from email.policy import default
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# The VM has httpx. Stand in for it where it is not installed.
sys.modules.setdefault("httpx", mock.MagicMock())

from gmail import draft, mail  # noqa: E402


class FakeGmail:
    """Stands in for the Gmail API. Bodies are plain strings in payloads."""

    def __init__(self, reply_to=None):
        headers = {
            "From": "Sam <sam@example.com>",
            "Subject": "Invoice",
            "Message-ID": "<a@b>",
        }
        if reply_to:
            headers["Reply-To"] = reply_to
        self.original = self.payload(headers, "When will you pay?")
        self.draft = None
        self.sent = []

    @staticmethod
    def payload(headers, body):
        listed = [{"name": k, "value": v} for k, v in headers.items()]
        return {"headers": listed, "body": body}

    def api(self, gmail, method, path, params=None, json=None):
        if path.startswith("/messages/"):
            return {"payload": self.original, "threadId": "t1"}
        if method == "POST" and path == "/drafts":
            raw = base64.urlsafe_b64decode(json["message"]["raw"])
            message = message_from_bytes(raw, policy=default)
            headers = {"To": str(message["To"]), "Subject": str(message["Subject"])}
            self.draft = self.payload(headers, message.get_content().strip())
            return {"id": "d1"}
        if method == "GET":
            return {"message": {"payload": self.draft}}
        self.sent.append(json["id"])
        return {}


class DraftTest(unittest.TestCase):
    def setUp(self):
        mail.numbered.clear()
        mail.numbered["1"] = "m1"
        self.addCleanup(mail.numbered.clear)
        draft.context.clear()
        self.addCleanup(draft.context.clear)

    def run_draft(self, fake, text="Friday works.", args="1", cancelled=False, asks=()):
        fakes = (("_api", fake.api), ("_text", lambda payload: payload["body"]))
        for name, value in fakes:
            patcher = mock.patch.object(draft, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.shown, self.approve = [], None

        def reply(message, approve=None):
            self.shown.append(message)
            self.approve = approve

        def model(source, notes, name):
            self.notes = notes
            return text

        return draft.command(
            reply,
            lambda: cancelled,
            args,
            lambda: None,
            model,
            lambda source, notes: list(asks),
            lambda gmail: "Alex",
        )

    def test_nothing_is_sent_without_approval(self):
        fake = FakeGmail()
        self.assertEqual(self.run_draft(fake), "saved, awaiting approval")
        self.assertIn(
            "To: sam@example.com\nSubject: Re: Invoice\n\nFriday works.", self.shown[0]
        )
        self.assertEqual(fake.sent, [])
        self.assertEqual(self.approve()[0], "sent")
        self.assertEqual(fake.sent, ["d1"])

    def test_edited_draft_is_not_sent(self):
        def edit_body(payload):
            payload["body"] = "Different"

        def set_header(name):
            def change(payload):
                headers = [h for h in payload["headers"] if h["name"] != name]
                payload["headers"] = headers + [{"name": name, "value": "x@y.example"}]

            return change

        changes = [edit_body] + [set_header(n) for n in ("To", "Cc", "Bcc", "Subject")]
        for change in changes:
            with self.subTest(change=change):
                fake = FakeGmail()
                self.run_draft(fake)
                change(fake.draft)
                self.assertEqual(self.approve()[0], "refused: draft changed")
                self.assertEqual(fake.sent, [])

    def test_gaps_cannot_be_approved(self):
        result = self.run_draft(FakeGmail(), "I can pay on [date].")
        self.assertEqual(result, "saved with gaps")
        self.assertIsNone(self.approve)

    def test_asks_first_then_writes_from_the_answer(self):
        fake = FakeGmail()
        asks = ["When can you pay?"]
        self.assertEqual(self.run_draft(fake, asks=asks), "asked questions")
        self.assertIn("When can you pay?", self.shown[0])
        self.assertIsNone(fake.draft)
        # Asked once only, even if the model would ask again.
        result = self.run_draft(fake, args="1 month end", asks=asks)
        self.assertEqual(result, "saved, awaiting approval")
        self.assertEqual(self.notes, "month end")

    def test_later_notes_are_added(self):
        self.run_draft(FakeGmail(), args="1 friday")
        self.run_draft(FakeGmail(), args="1 no, saturday")
        self.assertEqual(self.notes, "friday; no, saturday")

    def test_bare_yes_and_no_are_spelt_out(self):
        for note in ("ok", "Yes!", " yep "):
            self.assertTrue(draft.spell_out(note).startswith("Yes."))
        self.assertTrue(draft.spell_out("nope").startswith("No."))
        for note in ("not friday", "ok but after 3", "friday; no"):
            self.assertEqual(draft.spell_out(note), note)

    def test_bank_details_cannot_be_approved(self):
        for text in (
            "Our bank details changed.",
            "Use 12-34-56.",
            "Account number 99887766.",
            "IBAN to follow.",
        ):
            with self.subTest(text=text):
                result = self.run_draft(FakeGmail(), text)
                self.assertEqual(result, "saved, bank details")
                self.assertIsNone(self.approve)

    def test_money_is_flagged(self):
        self.run_draft(FakeGmail(), "We will pay £900 today.")
        self.assertIn("CHECK: this mentions money", self.shown[0])
        self.assertIsNotNone(self.approve)

    def test_redirected_reply_address_is_flagged(self):
        self.run_draft(FakeGmail(reply_to="other@evil.example"))
        self.assertIn("To: other@evil.example\nWARNING", self.shown[0])

    def test_unknown_number_and_stop_save_nothing(self):
        for args, cancelled in (("9", False), ("", False), ("1", True)):
            with self.subTest(args=args, cancelled=cancelled):
                fake = FakeGmail()
                self.run_draft(fake, args=args, cancelled=cancelled)
                self.assertIsNone(fake.draft)


if __name__ == "__main__":
    unittest.main()
