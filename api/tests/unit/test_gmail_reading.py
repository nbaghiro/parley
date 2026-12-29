"""The Gmail adapter's reading (M5) against `respx`, and the fake mailbox."""

import base64

import pytest
import respx
from httpx import ConnectError, Response

from app.providers import fake_outreach, gmail
from app.providers.fake_outreach import FakeGmail


def client() -> gmail.GoogleGmail:
    respx.post(gmail.TOKEN_URL).mock(
        return_value=Response(200, json={"access_token": "at", "expires_in": 3600})
    )
    return gmail.GoogleGmail("cid", "secret")


@respx.mock
async def test_history_id_comes_from_the_profile() -> None:
    route = respx.get(f"{gmail.API}/profile").mock(
        return_value=Response(200, json={"emailAddress": "a@example.com", "historyId": "4321"})
    )
    assert await client().history_id("rt", mailbox="a@example.com") == "4321"
    assert route.calls.last.request.headers["Authorization"] == "Bearer at"


@respx.mock
async def test_changes_follow_every_page_and_keep_each_message_once() -> None:
    pages = [
        Response(
            200,
            json={
                "history": [
                    {
                        "messagesAdded": [
                            {"message": {"id": "m1", "threadId": "t1", "labelIds": ["INBOX"]}}
                        ]
                    },
                    {
                        "messagesAdded": [
                            {"message": {"id": "m2", "threadId": "t2", "labelIds": ["SENT"]}}
                        ]
                    },
                ],
                "nextPageToken": "p2",
                "historyId": "120",
            },
        ),
        Response(
            200,
            json={
                "history": [{"messagesAdded": [{"message": {"id": "m1", "threadId": "t1"}}]}],
                "historyId": "125",
            },
        ),
    ]
    route = respx.get(f"{gmail.API}/history").mock(side_effect=pages)
    changes = await client().changes("rt", mailbox="a@example.com", since="100")
    assert changes.history_id == "125"
    assert changes.messages == (
        gmail.Listed("m1", "t1", ("INBOX",)),
        gmail.Listed("m2", "t2", ("SENT",)),
    )
    first, second = (c.request.url.params for c in route.calls)
    assert first["startHistoryId"] == "100"
    assert first["historyTypes"] == "messageAdded"
    assert second["pageToken"] == "p2"


@respx.mock
async def test_history_left_unread_after_the_last_page_is_read_next_time() -> None:
    pages = [
        Response(
            200,
            json={
                "history": [
                    {
                        "id": str(200 + n),
                        "messagesAdded": [{"message": {"id": f"m{n}", "threadId": f"t{n}"}}],
                    }
                ],
                "nextPageToken": f"p{n + 1}",
                "historyId": "999",
            },
        )
        for n in range(gmail.MAX_PAGES)
    ]
    respx.get(f"{gmail.API}/history").mock(side_effect=pages)
    changes = await client().changes("rt", mailbox="a@example.com", since="100")
    assert len(changes.messages) == gmail.MAX_PAGES
    # Not the mailbox's current id, which would skip the pages still unread.
    assert changes.history_id == str(200 + gmail.MAX_PAGES - 1)


@respx.mock
async def test_history_gmail_no_longer_keeps_is_history_gone() -> None:
    respx.get(f"{gmail.API}/history").mock(return_value=Response(404, json={"error": {}}))
    with pytest.raises(gmail.HistoryGone):
        await client().changes("rt", mailbox="a@example.com", since="1")


@respx.mock
async def test_recent_lists_oldest_first() -> None:
    respx.get(f"{gmail.API}/messages").mock(
        return_value=Response(
            200,
            json={"messages": [{"id": "new", "threadId": "t2"}, {"id": "old", "threadId": "t1"}]},
        )
    )
    found = await client().recent("rt", mailbox="a@example.com", days=7)
    assert [m.id for m in found] == ["old", "new"]


@respx.mock
async def test_an_entry_missing_an_id_is_skipped_and_the_rest_of_the_page_read() -> None:
    respx.get(f"{gmail.API}/history").mock(
        return_value=Response(
            200,
            json={
                "history": [
                    {
                        "id": "130",
                        "messagesAdded": [
                            {"message": {"id": "m0"}},
                            {"message": {"id": "m1", "threadId": "t1"}},
                        ],
                    }
                ],
                "historyId": "131",
            },
        )
    )
    respx.get(f"{gmail.API}/messages").mock(
        return_value=Response(
            200, json={"messages": [{"threadId": "t0"}, {"id": "m2", "threadId": "t2"}]}
        )
    )
    changes = await client().changes("rt", mailbox="a@example.com", since="100")
    assert changes.messages == (gmail.Listed("m1", "t1", ()),)
    assert changes.history_id == "131"
    found = await client().recent("rt", mailbox="a@example.com", days=7)
    assert [m.id for m in found] == ["m2"]


@respx.mock
async def test_fetch_decodes_the_raw_message() -> None:
    raw = b"From: x@example.com\r\nSubject: Hi\r\n\r\nHello"
    encoded = base64.urlsafe_b64encode(raw).decode().rstrip("=")
    respx.get(f"{gmail.API}/messages/m1").mock(
        return_value=Response(
            200,
            json={
                "id": "m1",
                "threadId": "t1",
                "labelIds": ["INBOX", "UNREAD"],
                "internalDate": "1764000000000",
                "raw": encoded,
            },
        )
    )
    found = await client().fetch("rt", mailbox="a@example.com", message_id="m1")
    assert found == gmail.Fetched("m1", "t1", ("INBOX", "UNREAD"), raw, 1764000000000)


@respx.mock
async def test_a_deleted_message_fetches_as_none() -> None:
    respx.get(f"{gmail.API}/messages/m1").mock(return_value=Response(404, json={}))
    assert await client().fetch("rt", mailbox="a@example.com", message_id="m1") is None


@respx.mock
async def test_reading_errors() -> None:
    respx.get(f"{gmail.API}/profile").mock(return_value=Response(401, json={}))
    with pytest.raises(gmail.GmailError) as e:
        await client().history_id("rt", mailbox="a@example.com")
    assert e.value.auth

    respx.get(f"{gmail.API}/profile").mock(side_effect=ConnectError("down"))
    with pytest.raises(gmail.GmailError) as e:
        await client().history_id("rt", mailbox="a@example.com")
    assert e.value.transient
    assert not e.value.auth


async def test_the_fake_mailbox_moves_its_history_on() -> None:
    fake = FakeGmail()
    start = await fake.history_id("rt", mailbox="a@example.com")
    delivered = fake_outreach.deliver("a@example.com", b"Subject: Hi\r\n\r\nHello", thread_id="t1")
    changes = await fake.changes("rt", mailbox="A@example.com", since=start)
    assert changes.messages == (gmail.Listed(delivered.id, "t1", ("INBOX", "UNREAD")),)
    assert int(changes.history_id) == int(start) + 1
    again = await fake.changes("rt", mailbox="a@example.com", since=changes.history_id)
    assert again.messages == ()
    assert await fake.fetch("rt", mailbox="a@example.com", message_id=delivered.id) == delivered
    with pytest.raises(gmail.HistoryGone):
        await fake.changes("rt", mailbox="a@example.com", since="1")
    with pytest.raises(gmail.GmailError) as e:
        await fake.history_id("fake-refresh-revoked", mailbox="a@example.com")
    assert e.value.auth
    # The `on-send` variant reads fine and is refused only when it sends.
    on_send = "fake-refresh-fake-gmail-revoked-on-send"
    assert await fake.history_id(on_send, mailbox="a@example.com") == changes.history_id
    with pytest.raises(gmail.GmailError) as e:
        await fake.send(on_send, b"To: b@example.com\r\n\r\nx", thread_id=None)
    assert e.value.auth


async def test_what_the_fake_sends_lands_in_the_senders_mailbox_as_sent() -> None:
    fake = FakeGmail()
    raw = b"From: Avery <avery@example.com>\r\nTo: maya@lumenpay.example\r\nSubject: Hi\r\n\r\nHi"
    sent = await fake.send("rt", raw, thread_id=None)
    [found] = fake_outreach.mailbox_messages("avery@example.com")
    assert (found.id, found.thread_id, found.labels) == (sent.id, sent.thread_id, ("SENT",))
