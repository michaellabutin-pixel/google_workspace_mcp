"""Unit tests for the KAN-45 fork additions to the Google Chat tools.

Chat/People API are stubbed; nothing touches the network.
"""

from unittest.mock import AsyncMock, Mock, patch

import pytest


def _make_message(text="Hello", msg_name="spaces/S/messages/M"):
    return {
        "name": msg_name,
        "text": text,
        "createTime": "2025-01-01T00:00:00Z",
        "sender": {"name": "users/123", "displayName": "Test User"},
    }


def _unwrap(tool):
    fn = getattr(tool, "fn", tool)
    while hasattr(fn, "__wrapped__"):
        fn = fn.__wrapped__
    return fn


# ---------------------------------------------------------------------------
# list_spaces: opt-in auto-walk, active_since, lastActiveTime
# ---------------------------------------------------------------------------


def _space(n, space_type="SPACE", last_active="2026-12-08T10:00:00.123456789Z"):
    space = {
        "name": f"spaces/S{n}",
        "displayName": f"Space {n}",
        "spaceType": space_type,
    }
    if last_active is not None:
        space["lastActiveTime"] = last_active
    return space


def _paged_spaces_service(pages):
    """Chat service stub whose spaces().list(...).execute() yields recorded pages."""
    service = Mock()
    calls = []

    def list_(**kwargs):
        calls.append(kwargs)
        request = Mock()
        request.execute.return_value = pages[len(calls) - 1]
        return request

    service.spaces().list.side_effect = list_
    return service, calls


async def _list(service, **kwargs):
    from gchat.chat_tools import list_spaces

    return await _unwrap(list_spaces)(
        chat_service=service,
        people_service=Mock(),
        user_google_email="t@example.com",
        **kwargs,
    )


@pytest.mark.asyncio
async def test_list_spaces_default_is_single_page_like_upstream():
    service, calls = _paged_spaces_service(
        [{"spaces": [_space(1)], "nextPageToken": "T2"}]
    )

    result = await _list(service, page_size=1)

    assert len(calls) == 1
    assert "Next page token: T2" in result
    assert "lastActiveTime: 2026-12-08T10:00:00.123456789Z" in result


@pytest.mark.asyncio
async def test_list_spaces_max_spaces_is_soft_cap_with_constant_page_size():
    service, calls = _paged_spaces_service(
        [
            {"spaces": [_space(1), _space(2)], "nextPageToken": "T2"},
            {"spaces": [_space(3)], "nextPageToken": "T3"},
        ]
    )

    result = await _list(service, page_size=2, max_spaces=3)

    assert [c.get("pageToken") for c in calls] == [None, "T2"]
    assert [c["pageSize"] for c in calls] == [2, 2]  # constant, never shrunk
    assert "Found 3 Chat spaces" in result  # whole last page is kept
    assert "Next page token: T3" in result  # token is exact: nothing dropped


@pytest.mark.asyncio
async def test_list_spaces_active_since_reads_all_pages_past_1000_spaces():
    pages = [
        {
            "spaces": [
                _space(i, last_active="2026-01-01T00:00:00Z") for i in range(1000)
            ],
            "nextPageToken": "T2",
        },
        {"spaces": [_space(1000 + i) for i in range(100)]},
    ]
    service, calls = _paged_spaces_service(pages)

    result = await _list(service, page_size=1000, active_since="2026-12-07T00:00:00Z")

    assert len(calls) == 2
    assert "Found 100 Chat spaces" in result
    assert "spaces/S1099" in result and "spaces/S5" not in result


@pytest.mark.asyncio
async def test_list_spaces_quotes_filter_on_every_walked_page():
    service, calls = _paged_spaces_service(
        [
            {"spaces": [_space(1)], "nextPageToken": "T2"},
            {"spaces": [_space(2)]},
        ]
    )

    await _list(service, space_type="room", max_spaces=10)

    assert [c["filter"] for c in calls] == ['spaceType = "SPACE"'] * 2


@pytest.mark.asyncio
async def test_list_spaces_active_since_filters_sorts_and_handles_timezones():
    service, _ = _paged_spaces_service(
        [
            {
                "spaces": [
                    _space(1, last_active="2026-12-07T09:00:00Z"),  # too old
                    _space(2, last_active="2026-12-08T23:00:00.999999999Z"),
                    _space(3, last_active="2026-12-01T00:00:00Z"),  # too old
                    _space(4, last_active=None),  # unknown -> excluded
                    _space(5, last_active="2026-12-08T12:00:00+03:00"),  # 09:00Z
                ]
            }
        ]
    )

    result = await _list(service, active_since="2026-12-07T10:00:00Z")

    assert "Found 2 Chat spaces" in result
    assert "spaces/S1" not in result
    assert "spaces/S3" not in result and "spaces/S4" not in result
    assert result.index("spaces/S2") < result.index("spaces/S5")


@pytest.mark.asyncio
async def test_list_spaces_walk_mode_sorts_desc_unknown_last():
    service, _ = _paged_spaces_service(
        [
            {
                "spaces": [
                    _space(1, last_active="2026-01-01T00:00:00Z"),
                    _space(2, last_active=None),
                    _space(3, last_active="2026-03-01T00:00:00Z"),
                ]
            }
        ]
    )

    result = await _list(service, max_spaces=10)

    assert (
        result.index("spaces/S3")
        < result.index("spaces/S1")
        < result.index("spaces/S2")
    )


@pytest.mark.asyncio
async def test_list_spaces_active_since_none_match():
    service, _ = _paged_spaces_service(
        [{"spaces": [_space(1, last_active="2020-01-01T00:00:00Z")]}]
    )

    result = await _list(service, active_since="2026-12-07T00:00:00Z")

    assert result.startswith("No Chat spaces found")


# ---------------------------------------------------------------------------
# get_messages: pagination and total cap
# ---------------------------------------------------------------------------


def _paged_messages_service(pages):
    service = Mock()
    service.spaces().get().execute.return_value = {"displayName": "Test Space"}
    calls = []

    def list_(**kwargs):
        calls.append(kwargs)
        request = Mock()
        request.execute.return_value = pages[len(calls) - 1]
        return request

    service.spaces().messages().list.side_effect = list_
    return service, calls


def _msgs(start, end):
    return [
        _make_message(text=f"m{i}", msg_name=f"spaces/S/messages/M{i}")
        for i in range(start, end)
    ]


@pytest.mark.asyncio
@patch("gchat.chat_tools._resolve_sender", new_callable=AsyncMock)
async def test_get_messages_collects_messages_past_the_first_page(mock_resolve):
    """The 51st+ message of a window must not be lost (AC-4)."""
    mock_resolve.return_value = "Test User"
    service, calls = _paged_messages_service(
        [
            {"messages": _msgs(0, 50), "nextPageToken": "T2"},
            {"messages": _msgs(50, 75)},
        ]
    )

    from gchat.chat_tools import get_messages

    result = await _unwrap(get_messages)(
        chat_service=service,
        people_service=Mock(),
        user_google_email="t@e.com",
        space_id="spaces/S",
        page_size=50,
        max_messages=500,
        message_filter='createTime > "2026-12-07T00:00:00Z"',
    )

    assert "spaces/S/messages/M74" in result
    assert "spaces/S/messages/M50" in result
    assert "Next page token" not in result
    assert [c.get("pageToken") for c in calls] == [None, "T2"]
    assert all(c["filter"] == 'createTime > "2026-12-07T00:00:00Z"' for c in calls)


@pytest.mark.asyncio
@patch("gchat.chat_tools._resolve_sender", new_callable=AsyncMock)
async def test_get_messages_max_messages_caps_total_and_returns_token(mock_resolve):
    mock_resolve.return_value = "Test User"
    service, calls = _paged_messages_service(
        [
            {"messages": _msgs(0, 3), "nextPageToken": "T2"},
            {"messages": _msgs(3, 5), "nextPageToken": "T3"},
        ]
    )

    from gchat.chat_tools import get_messages

    result = await _unwrap(get_messages)(
        chat_service=service,
        people_service=Mock(),
        user_google_email="t@e.com",
        space_id="spaces/S",
        page_size=3,
        max_messages=5,
    )

    # pageSize is constant; the page that reaches the cap is returned whole
    # (soft cap), so the token continues exactly after the last shown message.
    assert [c["pageSize"] for c in calls] == [3, 3]
    assert "spaces/S/messages/M4" in result
    assert "Next page token: T3" in result


@pytest.mark.asyncio
@patch("gchat.chat_tools._resolve_sender", new_callable=AsyncMock)
async def test_get_messages_default_is_single_page_like_upstream(mock_resolve):
    mock_resolve.return_value = "Test User"
    service, calls = _paged_messages_service(
        [{"messages": _msgs(0, 2), "nextPageToken": "T2"}]
    )

    from gchat.chat_tools import get_messages

    result = await _unwrap(get_messages)(
        chat_service=service,
        people_service=Mock(),
        user_google_email="t@e.com",
        space_id="spaces/S",
    )

    assert len(calls) == 1
    assert "Next page token: T2" in result


@pytest.mark.asyncio
@patch("gchat.chat_tools._resolve_sender", new_callable=AsyncMock)
async def test_get_messages_resumes_from_page_token(mock_resolve):
    mock_resolve.return_value = "Test User"
    service, calls = _paged_messages_service([{"messages": _msgs(5, 6)}])

    from gchat.chat_tools import get_messages

    await _unwrap(get_messages)(
        chat_service=service,
        people_service=Mock(),
        user_google_email="t@e.com",
        space_id="spaces/S",
        page_token="T3",
    )

    assert calls[0]["pageToken"] == "T3"


# ---------------------------------------------------------------------------
# get_messages: sender id, thread, USER_MENTION annotations
# ---------------------------------------------------------------------------


def _mention(user_id, display_name="", user_type="HUMAN", mention_type="MENTION"):
    user = {"name": user_id, "type": user_type}
    if display_name:
        user["displayName"] = display_name
    return {
        "type": "USER_MENTION",
        "startIndex": 0,
        "length": 5,
        "userMention": {"type": mention_type, "user": user},
    }


@pytest.mark.asyncio
@patch("gchat.chat_tools._resolve_sender", new_callable=AsyncMock)
async def test_get_messages_outputs_sender_id_thread_and_mentions(mock_resolve):
    mock_resolve.return_value = "Anna"
    msg = _make_message(text="@Ivan @all please look", msg_name="spaces/S/messages/M1")
    msg["sender"] = {"name": "users/111", "type": "HUMAN"}
    msg["thread"] = {"name": "spaces/S/threads/T1"}
    msg["threadReply"] = True
    msg["annotations"] = [
        _mention("users/222", "Ivan"),
        _mention("users/all", "all"),
        {"type": "RICH_LINK", "richLinkMetadata": {"uri": "https://example.com/x"}},
    ]
    service, _ = _paged_messages_service([{"messages": [msg]}])

    from gchat.chat_tools import get_messages

    result = await _unwrap(get_messages)(
        chat_service=service,
        people_service=Mock(),
        user_google_email="t@e.com",
        space_id="spaces/S",
    )

    assert "[2025-01-01T00:00:00Z] Anna:" in result
    assert "[sender: users/111 (HUMAN)]" in result
    assert "[thread: spaces/S/threads/T1]" in result
    assert "[mentions: users/222 (Ivan), users/all (@all)]" in result
    assert "(Message ID: spaces/S/messages/M1)" in result


@pytest.mark.asyncio
@patch("gchat.chat_tools._resolve_sender", new_callable=AsyncMock)
async def test_get_messages_thread_shown_for_non_reply_and_no_mentions_line(
    mock_resolve,
):
    mock_resolve.return_value = "Anna"
    msg = _make_message(text="top level")
    msg["thread"] = {"name": "spaces/S/threads/T9"}
    service, _ = _paged_messages_service([{"messages": [msg]}])

    from gchat.chat_tools import get_messages

    result = await _unwrap(get_messages)(
        chat_service=service,
        people_service=Mock(),
        user_google_email="t@e.com",
        space_id="spaces/S",
    )

    assert "[thread: spaces/S/threads/T9]" in result
    assert "[mentions:" not in result


def test_extract_mentions_handles_bots_missing_user_and_other_types():
    from gchat.fork_helpers import extract_mentions as _extract_mentions

    msg = {
        "annotations": [
            _mention("users/b1", "Helper", user_type="BOT"),
            {"type": "USER_MENTION", "userMention": {}},
            _mention("users/5", "Eve", mention_type="ADD"),
            {"type": "SLASH_COMMAND"},
        ]
    }
    assert _extract_mentions(msg) == [
        "users/b1 (Helper) [BOT]",
        "unknown",
        "users/5 (Eve) [ADD]",
    ]
    assert _extract_mentions({}) == []


# ---------------------------------------------------------------------------
# get_my_chat_user
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_my_chat_user_maps_people_me_to_chat_user_id():
    from gchat.chat_tools import get_my_chat_user

    service = Mock()
    service.people().get().execute.return_value = {
        "resourceName": "people/109876543210",
        "names": [{"displayName": "Michael L"}],
        "emailAddresses": [{"value": "m@example.com"}],
    }

    result = await _unwrap(get_my_chat_user)(
        service=service, user_google_email="m@example.com"
    )

    assert "users/109876543210" in result
    assert "Michael L" in result
    assert service.people().get.call_args.kwargs["resourceName"] == "people/me"


@pytest.mark.asyncio
async def test_get_my_chat_user_rejects_unexpected_resource_name():
    from gchat.chat_tools import get_my_chat_user

    service = Mock()
    service.people().get().execute.return_value = {"resourceName": "weird/1"}

    with pytest.raises(ValueError):
        await _unwrap(get_my_chat_user)(
            service=service, user_google_email="m@example.com"
        )


def test_get_my_chat_user_is_in_tool_tiers():
    import yaml

    with open("core/tool_tiers.yaml") as f:
        tiers = yaml.safe_load(f)
    assert "get_my_chat_user" in tiers["chat"]["extended"]


# ---------------------------------------------------------------------------
# Review fixes: m-1 stats line, m-2 constant pageSize, m-3 token loop,
# m-4 boundary/timezone/edge tests, N-1 input error
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_list_spaces_active_since_reports_scanned_matched_skipped():
    service, _ = _paged_spaces_service(
        [
            {
                "spaces": [
                    _space(1, last_active="2026-12-08T00:00:00Z"),
                    _space(2, last_active="2020-01-01T00:00:00Z"),
                    _space(3, last_active=None),
                    _space(4, last_active=None),
                ]
            }
        ]
    )

    result = await _list(service, active_since="2026-12-07T00:00:00Z")

    assert "Scanned 4 spaces, matched 1, skipped 2 without lastActiveTime" in result


@pytest.mark.asyncio
async def test_list_spaces_stats_line_also_when_nothing_matches():
    service, _ = _paged_spaces_service(
        [
            {
                "spaces": [
                    _space(1, last_active="2020-01-01T00:00:00Z"),
                    _space(2, last_active=None),
                ]
            }
        ]
    )

    result = await _list(service, active_since="2026-12-07T00:00:00Z")

    assert result.startswith("No Chat spaces found")
    assert "Scanned 2 spaces, matched 0, skipped 1 without lastActiveTime" in result


@pytest.mark.asyncio
async def test_list_spaces_without_active_since_has_no_stats_line():
    service, _ = _paged_spaces_service([{"spaces": [_space(1)]}])

    assert "Scanned" not in await _list(service, max_spaces=5)


@pytest.mark.asyncio
async def test_list_spaces_boundary_equal_to_active_since_is_included():
    service, _ = _paged_spaces_service(
        [
            {
                "spaces": [
                    _space(1, last_active="2026-12-07T10:00:00Z"),  # equal
                    _space(2, last_active="2026-12-07T09:59:59.999999Z"),  # just before
                ]
            }
        ]
    )

    result = await _list(service, active_since="2026-12-07T10:00:00Z")

    assert "spaces/S1" in result and "spaces/S2" not in result


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "active_since,included",
    [
        ("2026-12-07T10:00:00", True),  # no offset = UTC; equal
        ("2026-12-07T13:00:00+03:00", True),  # == 10:00Z
        ("2026-12-07T10:00:01", False),  # no offset, 1 s later
        ("2026-12-07T10:00:01+00:00", False),
        ("2026-12-07T12:00:01+03:00", True),  # 09:00:01Z, earlier than the space
    ],
)
async def test_list_spaces_active_since_offsets(active_since, included):
    service, _ = _paged_spaces_service(
        [{"spaces": [_space(1, last_active="2026-12-07T10:00:00Z")]}]
    )

    result = await _list(service, active_since=active_since)

    assert ("spaces/S1" in result) is included


@pytest.mark.asyncio
async def test_list_spaces_active_since_with_max_spaces_stops_and_filters():
    service, calls = _paged_spaces_service(
        [
            {
                "spaces": [
                    _space(1, last_active="2026-12-08T00:00:00Z"),
                    _space(2, last_active="2020-01-01T00:00:00Z"),
                ],
                "nextPageToken": "T2",
            },
            {
                "spaces": [_space(3, last_active="2026-12-09T00:00:00Z")],
                "nextPageToken": "T3",
            },
            {"spaces": [_space(4)]},
        ]
    )

    result = await _list(
        service, page_size=2, max_spaces=3, active_since="2026-12-07T00:00:00Z"
    )

    assert len(calls) == 2  # stops once 3 spaces were scanned
    assert "Scanned 3 spaces, matched 2, skipped 0" in result
    assert result.index("spaces/S3") < result.index("spaces/S1")
    assert "Next page token: T3" in result


@pytest.mark.asyncio
async def test_list_spaces_empty_page_with_token_mid_walk_is_followed():
    service, calls = _paged_spaces_service(
        [
            {"nextPageToken": "T2"},  # empty page, more to come
            {"spaces": [_space(1)]},
        ]
    )

    result = await _list(service, active_since="2026-01-01T00:00:00Z")

    assert len(calls) == 2
    assert "spaces/S1" in result


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", ["yesterday", "2026-13-45T00:00:00Z", "12/07/2026"])
async def test_list_spaces_invalid_active_since_is_user_input_error(bad):
    from core.utils import UserInputError

    service, calls = _paged_spaces_service([{"spaces": []}])

    with pytest.raises(UserInputError) as exc:
        await _list(service, active_since=bad)

    assert "active_since" in str(exc.value) and bad in str(exc.value)
    assert calls == []  # fails before any API call


@pytest.mark.asyncio
async def test_list_spaces_repeated_next_page_token_stops_with_warning():
    service, calls = _paged_spaces_service(
        [
            {"spaces": [_space(1)], "nextPageToken": "T2"},
            {"spaces": [_space(2)], "nextPageToken": "T2"},  # same token again
            {"spaces": [_space(3)]},  # must never be requested
        ]
    )

    result = await _list(service, max_spaces=100)

    assert len(calls) == 2
    assert "WARNING" in result and "same nextPageToken" in result
    assert "spaces/S1" in result and "spaces/S2" in result
    assert "Next page token" not in result  # the looping token is not offered


@pytest.mark.asyncio
async def test_list_spaces_token_equal_to_incoming_page_token_is_a_loop():
    service, calls = _paged_spaces_service(
        [{"spaces": [_space(1)], "nextPageToken": "T1"}]
    )

    result = await _list(service, page_token="T1", max_spaces=100)

    assert len(calls) == 1
    assert "WARNING" in result


@pytest.mark.asyncio
@patch("gchat.chat_tools._resolve_sender", new_callable=AsyncMock)
async def test_get_messages_repeated_next_page_token_stops_with_warning(mock_resolve):
    mock_resolve.return_value = "Test User"
    service, calls = _paged_messages_service(
        [
            {"messages": _msgs(0, 2), "nextPageToken": "T2"},
            {"messages": _msgs(2, 4), "nextPageToken": "T2"},
            {"messages": _msgs(4, 6)},
        ]
    )

    from gchat.chat_tools import get_messages

    result = await _unwrap(get_messages)(
        chat_service=service,
        people_service=Mock(),
        user_google_email="t@e.com",
        space_id="spaces/S",
        max_messages=100,
    )

    assert len(calls) == 2
    assert "WARNING" in result and "same nextPageToken" in result
    assert "spaces/S/messages/M3" in result
    assert "Next page token" not in result


@pytest.mark.asyncio
@patch("gchat.chat_tools._resolve_sender", new_callable=AsyncMock)
async def test_get_messages_page_size_constant_and_empty_mid_page_followed(
    mock_resolve,
):
    mock_resolve.return_value = "Test User"
    service, calls = _paged_messages_service(
        [
            {"messages": _msgs(0, 2), "nextPageToken": "T2"},
            {"nextPageToken": "T3"},  # empty page with token mid-walk
            {"messages": _msgs(2, 3)},
        ]
    )

    from gchat.chat_tools import get_messages

    result = await _unwrap(get_messages)(
        chat_service=service,
        people_service=Mock(),
        user_google_email="t@e.com",
        space_id="spaces/S",
        page_size=2,
        max_messages=100,
    )

    assert [c["pageSize"] for c in calls] == [2, 2, 2]
    assert [c.get("pageToken") for c in calls] == [None, "T2", "T3"]
    assert "spaces/S/messages/M2" in result
