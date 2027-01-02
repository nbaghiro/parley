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


@respx.mock
async def test_recent_follows_every_page_and_keeps_each_message_once() -> None:
    route = respx.get(f"{gmail.API}/messages").mock(
        side_effect=[
            Response(
                200,
                json={
                    "messages": [{"id": "m3", "threadId": "t3"}, {"id": "m2", "threadId": "t2"}],
                    "nextPageToken": "p2",
                },
            ),
            Response(
                200,
                json={"messages": [{"id": "m2", "threadId": "t2"}, {"id": "m1", "threadId": "t1"}]},
            ),
        ]
    )
    found = await client().recent("rt", mailbox="a@example.com", days=3)
    assert [m.id for m in found] == ["m1", "m2", "m3"]
    first, second = (c.request.url.params for c in route.calls)
    assert first["q"] == "newer_than:3d"
    assert "pageToken" not in first
    assert second["pageToken"] == "p2"


@respx.mock
async def test_recent_stops_after_the_most_pages_one_read_follows() -> None:
    route = respx.get(f"{gmail.API}/messages").mock(
        side_effect=[
            Response(
                200,
                json={
                    "messages": [{"id": f"m{n}", "threadId": f"t{n}"}],
                    "nextPageToken": f"p{n + 1}",
                },
            )
            for n in range(gmail.MAX_PAGES)
        ]
    )
    found = await client().recent("rt", mailbox="a@example.com", days=7)
    assert len(found) == gmail.MAX_PAGES
    assert route.call_count == gmail.MAX_PAGES


@respx.mock
async def test_a_refused_listing_is_classified() -> None:
    respx.get(f"{gmail.API}/messages").mock(
        return_value=Response(429, json={"error": {"status": "RESOURCE_EXHAUSTED"}})
    )
    with pytest.raises(gmail.GmailError) as e:
        await client().recent("rt", mailbox="a@example.com", days=7)
    assert (e.value.limit, e.value.transient) == ("rate", True)
    respx.get(f"{gmail.API}/history").mock(return_value=Response(403, json={}))
    with pytest.raises(gmail.GmailError) as gone:
        await client().changes("rt", mailbox="a@example.com", since="1")
    assert gone.value.auth


@respx.mock
async def test_find_sent_looks_up_the_message_id_in_the_sent_folder() -> None:
    route = respx.get(f"{gmail.API}/messages").mock(
        return_value=Response(
            200,
            json={
                "messages": [{"id": "m0"}, {"id": "m9", "threadId": "t9"}],
                "resultSizeEstimate": 1,
            },
        )
    )
    found = await client().find_sent("rt", mailbox="a@example.com", rfc_id="<abc@parley.example>")
    assert found == gmail.Sent("m9", "t9")
    params = route.calls.last.request.url.params
    assert params["q"] == "in:sent rfc822msgid:abc@parley.example"
    assert params["maxResults"] == "1"


@respx.mock
async def test_find_sent_with_no_match_is_none_and_a_refusal_raises() -> None:
    respx.get(f"{gmail.API}/messages").mock(
        return_value=Response(200, json={"resultSizeEstimate": 0})
    )
    assert await client().find_sent("rt", mailbox="a@example.com", rfc_id="<x@y>") is None
    respx.get(f"{gmail.API}/messages").mock(return_value=Response(401, json={}))
    with pytest.raises(gmail.GmailError) as e:
        await client().find_sent("rt", mailbox="a@example.com", rfc_id="<x@y>")
    assert e.value.auth
    respx.get(f"{gmail.API}/messages").mock(return_value=Response(200, text="<html>"))
    with pytest.raises(gmail.GmailError) as unread:
        await client().find_sent("rt", mailbox="a@example.com", rfc_id="<x@y>")
    assert unread.value.transient


@respx.mock
async def test_a_message_gmail_cant_fetch_or_decode_is_retried_later() -> None:
    route = respx.get(f"{gmail.API}/messages/m1")
    for answer in (
        Response(503, json={}),
        Response(200, text="<html>"),
        Response(200, json={"id": "m1", "threadId": "t1", "raw": "abcde"}),
    ):
        route.mock(return_value=answer)
        with pytest.raises(gmail.GmailError) as e:
            await client().fetch("rt", mailbox="a@example.com", message_id="m1")
        assert e.value.transient
        assert not e.value.auth


@respx.mock
async def test_a_fetched_message_without_its_id_or_date_keeps_the_asked_id() -> None:
    raw = b"Subject: Hi\r\n\r\nHello"
    respx.get(f"{gmail.API}/messages/m1").mock(
        return_value=Response(
            200, json={"threadId": "t1", "raw": base64.urlsafe_b64encode(raw).decode()}
        )
    )
    found = await client().fetch("rt", mailbox="a@example.com", message_id="m1")
    assert found == gmail.Fetched("m1", "t1", (), raw, None)


@respx.mock
async def test_a_profile_without_a_history_id_is_retried_later() -> None:
    respx.get(f"{gmail.API}/profile").mock(
        return_value=Response(200, json={"emailAddress": "a@example.com"})
    )
    with pytest.raises(gmail.GmailError) as e:
        await client().history_id("rt", mailbox="a@example.com")
    assert e.value.transient
    assert e.value.message == "Gmail didn't say where a@example.com's history stands"


@respx.mock
async def test_a_5xx_while_reading_is_retried_later() -> None:
    respx.get(f"{gmail.API}/profile").mock(return_value=Response(502, json={}))
    with pytest.raises(gmail.GmailError) as e:
        await client().history_id("rt", mailbox="a@example.com")
    assert (e.value.transient, e.value.auth, e.value.unconfirmed) == (True, False, False)
    assert e.value.status == 502


@respx.mock
async def test_a_401_while_reading_fetches_a_new_access_token_next_time() -> None:
    token = respx.post(gmail.TOKEN_URL).mock(
        return_value=Response(200, json={"access_token": "at", "expires_in": 3600})
    )
    respx.get(f"{gmail.API}/profile").mock(
        side_effect=[Response(401, json={}), Response(200, json={"historyId": 77})]
    )
    reader = gmail.GoogleGmail("cid", "secret")
    with pytest.raises(gmail.GmailError):
        await reader.history_id("rt", mailbox="a@example.com")
    assert await reader.history_id("rt", mailbox="a@example.com") == "77"
    assert token.call_count == 2


@respx.mock
async def test_the_address_is_the_profiles_lowercased() -> None:
    respx.get(f"{gmail.API}/profile").mock(
        return_value=Response(200, json={"emailAddress": "Avery@Example.com", "historyId": "1"})
    )
    assert await client().address("rt") == "avery@example.com"
    for answer, auth in (
        (Response(200, json={"historyId": "1"}), False),
        (Response(200, json={"emailAddress": "avery"}), False),
        (Response(403, json={"error": {"status": "PERMISSION_DENIED"}}), True),
    ):
        respx.get(f"{gmail.API}/profile").mock(return_value=answer)
        with pytest.raises(gmail.GmailError) as e:
            await client().address("rt")
        assert e.value.auth is auth


@respx.mock
async def test_a_last_page_without_a_history_id_reads_on_from_its_last_entry() -> None:
    respx.get(f"{gmail.API}/history").mock(
        return_value=Response(
            200,
            json={"history": [{"id": "140", "messagesAdded": []}, {"messagesAdded": []}]},
        )
    )
    changes = await client().changes("rt", mailbox="a@example.com", since="100")
    assert changes == gmail.Changes(messages=(), history_id="140")


@respx.mock
async def test_a_thread_lists_its_messages_and_one_the_mailbox_doesnt_have_is_empty() -> None:
    route = respx.get(f"{gmail.API}/threads/t1").mock(
        return_value=Response(
            200,
            json={
                "id": "t1",
                "historyId": "900",
                "messages": [
                    {"id": "m1", "threadId": "t1", "labelIds": ["SENT"]},
                    {"id": "m2", "threadId": "t1", "labelIds": ["INBOX", "UNREAD"]},
                ],
            },
        )
    )
    found = await client().thread("rt", mailbox="a@example.com", thread_id="t1")
    assert [(m.id, m.labels) for m in found] == [("m1", ("SENT",)), ("m2", ("INBOX", "UNREAD"))]
    assert route.calls.last.request.url.params["format"] == "minimal"
    respx.get(f"{gmail.API}/threads/elsewhere").mock(
        return_value=Response(404, json={"error": {"code": 404, "message": "Not Found"}})
    )
    assert await client().thread("rt", mailbox="a@example.com", thread_id="elsewhere") == []
