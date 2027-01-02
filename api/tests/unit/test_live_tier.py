"""The live tier's two safety catches (`.docs/testing.md`, Live), checked without reaching
anyone.

- The PDL credit guard: `PDLProvider.credits` reads each pool's balance from a `HEAD` PDL bills
  nothing for, and `app.pdl_credits` refuses a run below the floor.
- The Gmail step's recipient guard: `InboxOnly` sends to `LIVE_TEST_INBOX` and nothing else,
  whatever headers the message carries, and the step skips (rather than fails) until it's set
  up. The step also fails when the Sent-folder lookup misses the intro, when the reply's
  headers don't name it, and says to mint a new token when Google answers `invalid_grant`.
"""

import uuid
from email.message import EmailMessage

import pytest
import respx
from httpx import Response

from app import live_gmail, mail, pdl_credits
from app.live_gmail import InboxOnly, Refused
from app.providers import gmail, pdl
from app.providers.gmail import Fetched, Listed, Sent
from app.providers.people import ProviderError

INBOX = "naib-test@inbox.example"
SENDER = "recruiter@agency.example"


def _credits(left: int, spent: str = "0") -> Response:
    return Response(
        400, headers={"x-totallimit-remaining": str(left), "x-call-credits-spent": spent}
    )


@respx.mock
async def test_pdl_credits_reads_each_pool_from_a_free_head() -> None:
    search = respx.head(f"{pdl.BASE}/person/search").mock(return_value=_credits(36))
    enrich = respx.head(f"{pdl.BASE}/person/enrich").mock(return_value=_credits(98))
    assert await pdl.PDLProvider("k").credits() == {"search": 36, "enrich": 98}
    assert search.calls[0].request.headers["X-Api-Key"] == "k"
    assert enrich.called


@respx.mock
async def test_pdl_credits_take_the_smallest_balance_pdl_gives() -> None:
    # What PDL sent on 2027-01-02: `x-totallimit-remaining` rose by one with each HEAD to
    # /person/enrich, and overages are a separate allowance, not credits left.
    headers = {
        "x-totallimit-remaining": "97",
        "x-totallimit-purchased-remaining": "96",
        "x-totallimit-overages-remaining": "0",
        "x-call-credits-spent": "0",
    }
    respx.head(f"{pdl.BASE}/person/search").mock(return_value=_credits(443))
    respx.head(f"{pdl.BASE}/person/enrich").mock(return_value=Response(400, headers=headers))
    assert await pdl.PDLProvider("k").credits() == {"search": 443, "enrich": 96}


@respx.mock
async def test_pdl_credits_raise_when_pdl_refuses_doesnt_say_or_bills() -> None:
    respx.head(f"{pdl.BASE}/person/search").mock(return_value=Response(401))
    with pytest.raises(ProviderError) as refused:
        await pdl.PDLProvider("k").credits()
    assert refused.value.rejected

    respx.head(f"{pdl.BASE}/person/search").mock(return_value=Response(400))
    with pytest.raises(ProviderError, match="didn't say"):
        await pdl.PDLProvider("k").credits()

    respx.head(f"{pdl.BASE}/person/search").mock(return_value=_credits(50, spent="1"))
    with pytest.raises(ProviderError, match="billed 1"):
        await pdl.PDLProvider("k").credits()


def test_the_guard_refuses_below_the_floor_in_either_pool() -> None:
    ok, line = pdl_credits.verdict({"search": 20, "enrich": 98}, 20)
    assert ok
    assert "20 search, 98 enrich" in line
    ok, line = pdl_credits.verdict({"search": 19, "enrich": 98}, 20)
    assert not ok
    assert "(search)" in line
    ok, line = pdl_credits.verdict({"search": 50, "enrich": 3}, 20)
    assert not ok
    assert "(enrich)" in line


@respx.mock
async def test_the_guard_refuses_without_a_key_or_an_answer() -> None:
    ok, line = await pdl_credits.check("", 20)
    assert not ok
    assert "PDL_API_KEY" in line
    respx.head(f"{pdl.BASE}/person/search").mock(return_value=Response(403))
    ok, line = await pdl_credits.check("k", 20)
    assert not ok
    assert "Couldn't read" in line


class RecordingGmail:
    def __init__(self) -> None:
        self.sent: list[bytes] = []

    async def send(self, refresh_token: str, raw: bytes, *, thread_id: str | None) -> Sent:
        self.sent.append(raw)
        return Sent(id="m1", thread_id="t1")


def _email(**headers: str) -> bytes:
    msg = EmailMessage()
    msg["From"] = SENDER
    for name, value in headers.items():
        msg[name.replace("_", "-")] = value
    msg["Subject"] = "Hello"
    msg.set_content("Hi there.")
    return msg.as_bytes()


async def test_inbox_only_sends_to_the_inbox() -> None:
    gmail = RecordingGmail()
    guard = InboxOnly(gmail, "  Naib-Test@Inbox.example ")
    sent = await guard.send("token", _email(To=f"Naib <{INBOX.upper()}>"), thread_id=None)
    assert sent.id == "m1"
    assert len(gmail.sent) == 1


@pytest.mark.parametrize(
    "headers",
    [
        {"To": "someone@company.example"},
        {"To": f"{INBOX}, someone@company.example"},
        {"To": INBOX, "Cc": "someone@company.example"},
        {"To": INBOX, "Bcc": "someone@company.example"},
        {"To": INBOX, "Resent_To": "someone@company.example"},
        {},
    ],
)
async def test_inbox_only_refuses_any_other_recipient(headers: dict[str, str]) -> None:
    gmail = RecordingGmail()
    with pytest.raises(Refused):
        await InboxOnly(gmail, INBOX).send("token", _email(**headers), thread_id=None)
    assert gmail.sent == []


@pytest.mark.parametrize("inbox", ["", "not an address", f"{INBOX}, other@company.example"])
def test_inbox_only_needs_one_address(inbox: str) -> None:
    with pytest.raises(Refused):
        InboxOnly(RecordingGmail(), inbox)


async def test_the_readdressed_intro_reaches_only_the_inbox() -> None:
    msg = EmailMessage()
    msg["From"] = SENDER
    msg["To"] = "Jane Doe <jane@lumenpay.example>"
    msg["Cc"] = "manager@lumenpay.example"
    msg["Subject"] = "Payments role at Northwind"
    msg.set_content("Hi Jane.")
    raw = live_gmail.addressed_to_inbox(msg, INBOX)
    assert live_gmail.recipients(raw) == {INBOX}
    assert b"Subject: [Parley live test] Payments role at Northwind" in raw
    gmail = RecordingGmail()
    await InboxOnly(gmail, INBOX).send("token", raw, thread_id=None)
    assert gmail.sent == [raw]


async def test_the_step_skips_and_says_what_is_missing() -> None:
    outcome = await live_gmail.run({"LIVE_TEST_INBOX": INBOX, "GOOGLE_CLIENT_ID": "id"})
    assert outcome.status == "skipped"
    [line] = outcome.lines
    assert "GOOGLE_CLIENT_SECRET" in line
    assert "LIVE_GMAIL_REFRESH_TOKEN" in line
    assert "LIVE_TEST_INBOX" not in line
    assert (await live_gmail.run({})).status == "skipped"


class Mailbox:
    def __init__(self, messages: dict[str, Fetched]) -> None:
        self.messages = messages

    async def recent(self, refresh_token: str, *, mailbox: str, days: int) -> list[Listed]:
        return [Listed(m.id, m.thread_id, m.labels) for m in self.messages.values()]

    async def fetch(self, refresh_token: str, *, mailbox: str, message_id: str) -> Fetched | None:
        return self.messages.get(message_id)


def _fetched(id: str, thread: str, sender: str, labels: tuple[str, ...] = ("INBOX",)) -> Fetched:
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = SENDER
    msg["Subject"] = "Re: Payments role"
    msg["Message-ID"] = f"<{id}@mail.example>"
    msg["In-Reply-To"] = "<parley-00000000-0000-4000-8000-000000000001@agency.example>"
    msg.set_content("Sounds good, let's talk.")
    return Fetched(id=id, thread_id=thread, labels=labels, raw=msg.as_bytes())


async def test_the_reply_is_read_from_the_sent_thread_only() -> None:
    sent = Sent(id="out", thread_id="t1")
    box = Mailbox(
        {
            "out": _fetched("out", "t1", SENDER, ("SENT",)),
            "elsewhere": _fetched("elsewhere", "t2", INBOX),
            "stranger": _fetched("stranger", "t1", "someone@company.example"),
            "reply": _fetched("reply", "t1", INBOX),
        }
    )
    reply = await live_gmail.wait_for_reply(
        box, "token", mailbox=SENDER, inbox=INBOX, sent=sent, seconds=0
    )
    assert reply is not None
    assert reply.gmail_id == "reply"
    assert reply.sender == INBOX
    assert "Sounds good" in reply.text

    del box.messages["reply"]
    assert (
        await live_gmail.wait_for_reply(
            box, "token", mailbox=SENDER, inbox=INBOX, sent=sent, seconds=0
        )
        is None
    )


INTRO = uuid.UUID("00000000-0000-4000-8000-000000000001")


def test_a_reply_that_doesnt_name_the_intro_fails_the_step() -> None:
    named = mail.read(_fetched("reply", "t1", INBOX), SENDER)
    assert isinstance(named, mail.Reply)
    ok, line = live_gmail.judge_reply(named, INTRO)
    assert ok
    assert "name the intro" in line
    ok, line = live_gmail.judge_reply(named, uuid.uuid4())
    assert not ok
    assert "don't name the intro" in line


class SentFolder:
    def __init__(self, answers: list[Sent | None]) -> None:
        self.answers = answers
        self.asked: list[str] = []

    async def find_sent(self, refresh_token: str, *, mailbox: str, rfc_id: str) -> Sent | None:
        self.asked.append(rfc_id)
        return self.answers.pop(0) if self.answers else None


def _intro_raw() -> bytes:
    msg = EmailMessage()
    msg["To"] = INBOX
    msg["Message-ID"] = f"<parley-{INTRO}@agency.example>"
    msg.set_content("Hi")
    return msg.as_bytes()


async def test_the_step_checks_the_sent_folder_lookup_finds_the_intro() -> None:
    sent = Sent(id="out", thread_id="t1")
    # Gmail's search can lag: a miss, then the intro.
    folder = SentFolder([None, sent])
    found = await live_gmail.find_in_sent(
        folder, "token", mailbox=SENDER, raw=_intro_raw(), sent=sent, seconds=1, poll=0
    )
    assert found is None
    assert folder.asked == [f"<parley-{INTRO}@agency.example>"] * 2
    missed = await live_gmail.find_in_sent(
        SentFolder([]), "token", mailbox=SENDER, raw=_intro_raw(), sent=sent, seconds=0
    )
    assert missed is not None
    assert "didn't find the intro" in missed
    other = await live_gmail.find_in_sent(
        SentFolder([Sent("else", "t9")]), "token", mailbox=SENDER, raw=_intro_raw(), sent=sent
    )
    assert other is not None
    assert "different message" in other


@respx.mock
async def test_an_aged_out_refresh_token_says_to_mint_a_new_one() -> None:
    respx.post(gmail.TOKEN_URL).mock(
        return_value=Response(
            400,
            json={
                "error": "invalid_grant",
                "error_description": "Token has been expired or revoked.",
            },
        )
    )
    env = {
        "LIVE_TEST_INBOX": INBOX,
        "GOOGLE_CLIENT_ID": "id",
        "GOOGLE_CLIENT_SECRET": "secret",
        "LIVE_GMAIL_REFRESH_TOKEN": "rt-aged-out",
    }
    outcome = await live_gmail.run(env)
    assert outcome.status == "failed"
    [line] = outcome.lines
    assert "invalid_grant" in line
    assert "lasts 7 days, so mint a new one" in line
