"""/forward: find an email, pick the recipient, and send only on approval.

Only the owner's own words decide what is searched and who receives it. Email
content is copied into the forward and never given to the model. The message
shown for approval is built first, and those exact bytes are sent.
"""

import base64
import html
import json
import logging
import re
from email import message_from_bytes
from email.message import EmailMessage
from email.policy import default
from email.utils import getaddresses

import httpx

from gmail import draft, mail

logger = logging.getLogger(__name__)

_USERINFO = "https://www.googleapis.com/oauth2/v3/userinfo"
_CONTACTS = "https://people.googleapis.com/v1/people/me/connections"
_UPLOAD = "https://gmail.googleapis.com/upload/gmail/v1/users/me/messages/send"
_MAX_BYTES = 20 * 1024 * 1024
_MATCHES = 5
# Describe the request, not the email, so searching for them would miss it.
_FILLER = {"the", "a", "an", "latest", "last", "recent", "email", "mail", "message"}
_ADDRESS = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PARSE = (
    "The text is a request to forward an email, written by the mailbox owner. "
    'Answer as JSON: {"from": "who the email is from, or empty", "keywords": '
    '"words describing the email, such as invoice, or empty", "to": "who to '
    'forward it to, or empty"}. Use only words that appear in the request.'
)

# The choice being waited on: (kind, options, what is already decided).
waiting = None


def parse(request):
    answer = mail.ask_model(
        _PARSE, request, format="json", options={"temperature": 0}
    )
    fields = json.loads(answer)
    said = request.lower()

    def only_said(value):
        # Drop anything the model added that the owner did not write.
        words = re.findall(r"[\w@.+'-]+", str(value or ""))
        return " ".join(w for w in words if w.lower() in said)

    wanted = {key: only_said(fields.get(key)) for key in ("from", "keywords", "to")}
    wanted["keywords"] = " ".join(
        w for w in wanted["keywords"].split() if w.lower() not in _FILLER
    )
    return wanted


def _get(gmail, url, **params):
    def call(token):
        response = httpx.get(
            url,
            headers={"Authorization": f"Bearer {token}"},
            params=params,
            timeout=30,
        )
        response.raise_for_status()
        return response.json()

    return gmail._call_with_refresh(call)


def _message(gmail, message_id, **params):
    return draft._api(gmail, "GET", f"/messages/{message_id}", params=params)


def _list(gmail, query, limit):
    found = draft._api(
        gmail, "GET", "/messages", params={"q": query, "maxResults": limit}
    )
    return [m["id"] for m in found.get("messages", [])]


def search(gmail, sender, keywords):
    """The newest matching emails. Gmail leaves out spam and bin."""
    query = f"from:({sender}) {keywords}" if sender else keywords
    matches = []
    for message_id in _list(gmail, query.strip(), _MATCHES):
        message = _message(
            gmail,
            message_id,
            format="metadata",
            metadataHeaders=["From", "Subject", "Date"],
        )
        headers = draft._headers(message["payload"])
        matches.append(
            {
                "id": message_id,
                "size": message.get("sizeEstimate", 0),
                "from": headers.get("from", ""),
                "subject": headers.get("subject", ""),
                "date": headers.get("date", "")[:16],
            }
        )
    return matches


def _matches(name, display, address):
    words = set(re.findall(r"\w+", f"{display} {address.split('@')[0]}".lower()))
    return all(w in words for w in re.findall(r"\w+", name.lower()))


def _from_contacts(gmail, name):
    try:
        page = _get(
            gmail, _CONTACTS, personFields="names,emailAddresses", pageSize=1000
        )
    except Exception as e:
        logger.warning("Could not read contacts (%s)", type(e).__name__)
        return []
    found = []
    for person in page.get("connections", []):
        display = " ".join(n.get("displayName", "") for n in person.get("names", []))
        for entry in person.get("emailAddresses", []):
            if _matches(name, display, entry.get("value", "")):
                found.append(entry["value"])
    return found


def _from_sent(gmail, name):
    # Only mail the owner sent, so an incoming email cannot plant an address.
    found = []
    for message_id in _list(gmail, f"in:sent to:({name})", 20):
        message = _message(
            gmail, message_id, format="metadata", metadataHeaders=["To", "Cc"]
        )
        headers = draft._headers(message["payload"])
        for display, address in getaddresses(
            [headers.get("to", ""), headers.get("cc", "")]
        ):
            if _matches(name, display, address):
                found.append(address)
    return found


def recipients(gmail, name):
    typed = _ADDRESS.findall(name)
    if typed:
        return typed[:1]
    found = _from_contacts(gmail, name) or _from_sent(gmail, name)
    return list(dict.fromkeys(a.lower() for a in found))[:_MATCHES]


def _parts(message):
    """The leaf parts, keeping an attached email whole."""
    if message.get_content_maintype() == "multipart":
        for part in message.iter_parts():
            yield from _parts(part)
    else:
        yield message


def build(raw, to):
    """The forward of the raw original, and the names of its attachments."""
    original = message_from_bytes(raw, policy=default)
    header = "".join(
        f"{name}: {' '.join(str(original.get(name, '')).split())}\n"
        for name in ("From", "Date", "Subject", "To")
    )
    header = f"---------- Forwarded message ----------\n{header}\n"
    plain = page = None
    files = []
    for part in _parts(original):
        kind = part.get_content_type()
        is_file = part.get_filename() or part.get_content_disposition() == "attachment"
        if not is_file and kind == "text/plain" and plain is None:
            plain = part.get_content()
        elif not is_file and kind == "text/html" and page is None:
            page = part.get_content()
        else:
            files.append(part)

    forwarded = EmailMessage()
    forwarded["To"] = to
    subject = " ".join(str(original.get("Subject", "")).split())
    forwarded["Subject"] = f"Fwd: {subject}"
    forwarded.set_content(header + (plain or "(The message is in HTML.)"))
    if page is not None:
        block = f"<pre>{html.escape(header)}</pre>"
        forwarded.add_alternative(block + page, subtype="html")

    names = []
    for number, part in enumerate(files, 1):
        name = part.get_filename() or f"attachment-{number}"
        content = part.get_payload(decode=True)
        if content is None:  # an attached email
            content = part.get_payload(0).as_bytes()
        kind = part.get_content_type()
        maintype, subtype = (
            ("application", "octet-stream")
            if kind.startswith(("message/", "multipart/"))
            else kind.split("/", 1)
        )
        forwarded.add_attachment(
            content, maintype=maintype, subtype=subtype, filename=name
        )
        names.append(name)
    return forwarded.as_bytes(), names


def send(gmail, content, to):
    def call(token):
        response = httpx.post(
            _UPLOAD,
            params={"uploadType": "media"},
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "message/rfc822",
            },
            content=content,
            timeout=120,
        )
        response.raise_for_status()
        return response.json()

    try:
        gmail._call_with_refresh(call)
    except Exception as e:
        logger.warning("Forward failed (%s)", type(e).__name__)
        return "failed", "Gmail error. Check Sent before trying again."
    return "sent", f"Forwarded to {to}."


def _label(match):
    return (
        f"{match['date']}  {mail.clean(match['from'], 60)}\n"
        f"   {mail.clean(match['subject'], 90)}"
    )


def _ask(reply, question, options):
    listed = "\n".join(f"{i}. {text}" for i, text in enumerate(options, 1))
    reply(f"{question}\n{listed}\n\nAnswer with /forward <number>.")


def _preview(reply, cancelled, gmail, match, to):
    if match["size"] > _MAX_BYTES:
        reply("That email is too large to forward. Do it in Gmail.")
        return "too large"
    raw = _message(gmail, match["id"], format="raw")["raw"]
    content, names = build(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)), to)
    if cancelled():
        return "discarded: stopped"
    own = _get(gmail, _USERINFO).get("email", "")
    outside = to.split("@")[-1].lower() != own.split("@")[-1].lower()
    files = "\n".join(f"- {mail.clean(n, 100)}" for n in names) or "none"
    warning = "\nWARNING: outside your company's domain." if outside else ""
    reply(
        f"Forward to: {to}{warning}\n\n{_label(match)}\n\nAttachments:\n{files}"
        "\n\n---\nReact 👍 to send, 👎 to cancel.",
        approve=lambda: send(gmail, content, to),
    )
    return "awaiting approval"


def _choose_recipient(reply, cancelled, gmail, match, name):
    found = recipients(gmail, name)
    if not found:
        reply(
            f"I couldn't find an address for {name}. Run the request again with "
            "their full email address."
        )
        return "no recipient"
    if len(found) > 1:
        global waiting
        waiting = ("recipient", found, match)
        _ask(reply, f"Which {name}?", found)
        return "asked which recipient"
    return _preview(reply, cancelled, gmail, match, found[0])


def command(reply, cancelled, args, connect=draft._connect, parser=parse):
    """Run /forward <request>, or /forward <number> to answer a question."""
    global waiting
    request = args.strip()
    try:
        if request.isdigit():
            choice = int(request) - 1
            if waiting is None or not 0 <= choice < len(waiting[1]):
                reply("There is no such choice. Start with /forward <request>.")
                return "no such choice"
            kind, options, decided = waiting
            waiting = None
            gmail = connect()
            if kind == "email":
                return _choose_recipient(
                    reply, cancelled, gmail, options[choice], decided
                )
            return _preview(reply, cancelled, gmail, decided, options[choice])

        waiting = None
        wanted = parser(request) if request else {}
        # A typed address is taken from the request itself, not the model.
        typed = _ADDRESS.findall(request)
        to = typed[-1] if typed else wanted.get("to", "")
        if not to or not (wanted.get("from") or wanted.get("keywords")):
            reply("Try: /forward the invoice from Acme to Alex")
            return "unclear request"
        gmail = connect()
        matches = search(gmail, wanted["from"], wanted["keywords"])
        if cancelled():
            return "discarded: stopped"
        if not matches:
            reply("I found no matching email. Try fewer or different words.")
            return "no matching email"
        if len(matches) > 1:
            waiting = ("email", matches, to)
            _ask(reply, "Which email?", [_label(m) for m in matches])
            return "asked which email"
        return _choose_recipient(reply, cancelled, gmail, matches[0], to)
    except Exception as e:
        # Only the type: the message could quote email content.
        logger.warning("/forward failed (%s)", type(e).__name__)
        reply("Couldn't do that. Check the service log.")
        return "failed"
