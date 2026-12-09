"""Independent QA tests for KAN-45 (completeness risks).

Goal of the product: find ALL @-mentions of the user and incoming DMs in a >= 48h
window with no silent loss, with >= 1000 spaces. Chat/People API are faked; nothing
touches the network.
"""

import re
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest


def _unwrap(tool):
    fn = getattr(tool, "fn", tool)
    while hasattr(fn, "__wrapped__"):
        fn = fn.__wrapped__
    return fn


# ---------------------------------------------------------------------------
# Fake paginated Chat API (honours pageSize and opaque tokens, like the real one)
# ---------------------------------------------------------------------------


class FakeList:
    """Serves ``items`` in pages; token = 'off<N>'. Records every request."""

    def __init__(self, items, key):
        self.items = items
        self.key = key
        self.calls = []

    def __call__(self, **kwargs):
        self.calls.append(kwargs)
        size = kwargs["pageSize"]
        token = kwargs.get("pageToken")
        start = int(token[3:]) if token else 0
        end = start + size
        body = {self.key: self.items[start:end]}
        if end < len(self.items):
            body["nextPageToken"] = f"off{end}"
        request = Mock()
        request.execute.return_value = body
        return request


def _spaces_service(spaces):
    service = Mock()
    fake = FakeList(spaces, "spaces")
    service.spaces().list.side_effect = fake
    return service, fake


def _messages_service(messages):
    service = Mock()
    service.spaces().get().execute.return_value = {"displayName": "S"}
    fake = FakeList(messages, "messages")
    service.spaces().messages().list.side_effect = fake
    return service, fake


async def _list(service, **kwargs):
    from gchat.chat_tools import list_spaces

    return await _unwrap(list_spaces)(
        chat_service=service,
        people_service=Mock(),
        user_google_email="t@example.com",
        **kwargs,
    )


async def _get(service, **kwargs):
    from gchat.chat_tools import get_messages

    return await _unwrap(get_messages)(
        chat_service=service,
        people_service=Mock(),
        user_google_email="t@example.com",
        space_id="spaces/S",
        **kwargs,
    )


def _ids(text, prefix):
    return re.findall(rf"ID: ({prefix}\d+)", text)


def _stats(text):
    m = re.search(r"Scanned (\d+) spaces, matched (\d+), skipped (\d+)", text)
    assert m, text[-300:]
    return tuple(int(x) for x in m.groups())


# ---------------------------------------------------------------------------
# list_spaces: 2500 spaces, 3 pages, accounting identity
# ---------------------------------------------------------------------------


def _big_account():
    """2500 spaces: 1200 fresh, 900 stale, 400 without lastActiveTime."""
    spaces = []
    for i in range(2500):
        s = {
            "name": f"spaces/S{i}",
            "displayName": f"Space {i}",
            "spaceType": "SPACE" if i % 2 else "DIRECT_MESSAGE",
        }
        if i < 1200:
            s["lastActiveTime"] = f"2026-12-08T{10 + i % 12:02d}:{i % 60:02d}:00Z"
        elif i < 2100:
            s["lastActiveTime"] = "2026-11-01T00:00:00Z"
        spaces.append(s)
    return spaces


@pytest.mark.asyncio
async def test_qa_2500_spaces_three_pages_accounting_identity():
    service, fake = _spaces_service(_big_account())

    result = await _list(service, page_size=1000, active_since="2026-12-07T00:00:00Z")

    assert len(fake.calls) == 3
    assert [c.get("pageToken") for c in fake.calls] == [None, "off1000", "off2000"]
    assert {c["pageSize"] for c in fake.calls} == {1000}
    scanned, matched, skipped = _stats(result)
    assert scanned == 2500
    assert matched == 1200
    assert skipped == 400
    filtered_by_date = 900
    assert matched + skipped + filtered_by_date == scanned
    ids = _ids(result, "spaces/S") or re.findall(r"ID: (spaces/S\d+)", result)
    assert len(ids) == matched == len(set(ids))
    assert "Next page token" not in result


@pytest.mark.asyncio
async def test_qa_sorted_desc_and_every_line_has_type_and_lastactive():
    service, _ = _spaces_service(_big_account())
    result = await _list(service, page_size=1000, active_since="2026-12-07T00:00:00Z")
    lines = [ln for ln in result.splitlines() if ln.startswith("- ")]
    stamps = [re.search(r"lastActiveTime: (\S+)\)", ln).group(1) for ln in lines]
    assert stamps == sorted(stamps, reverse=True)
    assert all("Type: SPACE" in ln or "Type: DIRECT_MESSAGE" in ln for ln in lines)


@pytest.mark.asyncio
async def test_qa_space_type_filter_quoted_on_all_pages_with_walk():
    service, fake = _spaces_service(_big_account())
    await _list(
        service,
        page_size=1000,
        space_type="dm",
        active_since="2026-12-07T00:00:00Z",
    )
    assert all(c["filter"] == 'spaceType = "DIRECT_MESSAGE"' for c in fake.calls)
    service, fake = _spaces_service(_big_account())
    await _list(service, space_type="room")
    assert fake.calls[0]["filter"] == 'spaceType = "SPACE"'


@pytest.mark.asyncio
async def test_qa_unparsable_lastactivetime_counted_as_skipped_not_lost_silently():
    spaces = [
        {
            "name": "spaces/S0",
            "displayName": "A",
            "spaceType": "SPACE",
            "lastActiveTime": "garbage",
        },
        {
            "name": "spaces/S1",
            "displayName": "B",
            "spaceType": "SPACE",
            "lastActiveTime": "2026-12-08T00:00:00Z",
        },
    ]
    service, _ = _spaces_service(spaces)
    result = await _list(service, active_since="2026-12-07T00:00:00Z")
    assert _stats(result) == (2, 1, 1)


@pytest.mark.asyncio
async def test_qa_active_since_resume_with_max_spaces_no_loss_no_dup():
    spaces = [
        {
            "name": f"spaces/S{i}",
            "displayName": f"S{i}",
            "spaceType": "SPACE",
            "lastActiveTime": "2026-12-08T00:00:00Z",
        }
        for i in range(2500)
    ]
    service, fake = _spaces_service(spaces)
    seen, token, rounds = [], None, 0
    while True:
        rounds += 1
        out = await _list(
            service,
            page_size=100,
            max_spaces=450,
            active_since="2026-12-07T00:00:00Z",
            page_token=token,
        )
        seen += re.findall(r"ID: (spaces/S\d+)", out)
        m = re.search(r"Next page token: (\S+)", out)
        if not m:
            break
        token = m.group(1)
        assert rounds < 20
    assert sorted(seen, key=lambda x: int(x[8:])) == [
        f"spaces/S{i}" for i in range(2500)
    ]
    assert len(seen) == len(set(seen))
    assert {c["pageSize"] for c in fake.calls} == {100}


@pytest.mark.asyncio
async def test_qa_active_since_future_date_matches_nothing_and_says_so():
    service, _ = _spaces_service(_big_account())
    result = await _list(service, page_size=1000, active_since="2099-01-01T00:00:00Z")
    assert _stats(result) == (2500, 0, 400)


# ---------------------------------------------------------------------------
# get_messages: mentions, threads, DMs, resume
# ---------------------------------------------------------------------------


def _msg(i, **extra):
    m = {
        "name": f"spaces/S/messages/M{i}",
        "text": f"t{i}",
        "createTime": "2026-12-08T10:00:00Z",
        "sender": {"name": "users/111", "type": "HUMAN"},
    }
    m.update(extra)
    return m


def _um(uid, name="", mtype="MENTION", utype="HUMAN"):
    user = {"name": uid, "type": utype}
    if name:
        user["displayName"] = name
    return {"type": "USER_MENTION", "userMention": {"type": mtype, "user": user}}


@pytest.mark.asyncio
@patch("gchat.chat_tools._resolve_sender", new_callable=AsyncMock)
async def test_qa_multiple_mentions_and_thread_reply_mention(mock_resolve):
    mock_resolve.return_value = "Anna"
    messages = [
        _msg(
            1,
            annotations=[
                _um("users/10", "Me"),
                _um("users/20", "Bob"),
                _um("users/all"),
            ],
        ),
        _msg(
            2,
            thread={"name": "spaces/S/threads/T9"},
            threadReply=True,
            annotations=[_um("users/10", "Me")],
        ),
    ]
    service, _ = _messages_service(messages)
    out = await _get(service)
    blocks = out.split("(Message ID: ")
    b1 = next(b for b in blocks if "t1" in b)
    b2 = next(b for b in blocks if "t2" in b)
    assert "users/10" in b1 and "users/20" in b1 and "users/all (@all)" in b1
    assert "[thread: spaces/S/threads/T9]" in b2
    assert "[mentions: users/10 (Me)]" in b2


@pytest.mark.asyncio
@patch("gchat.chat_tools._resolve_sender", new_callable=AsyncMock)
async def test_qa_dm_without_mentions_visible_with_sender(mock_resolve):
    """A plain incoming DM has no annotations: it must still be identifiable."""
    mock_resolve.return_value = "Anna"
    service, _ = _messages_service([_msg(1, text="ping me")])
    out = await _get(service)
    assert "ping me" in out
    assert "[sender: users/111 (HUMAN)]" in out
    assert "[mentions:" not in out
    assert "spaces/S/messages/M1" in out


@pytest.mark.asyncio
@patch("gchat.chat_tools._resolve_sender", new_callable=AsyncMock)
async def test_qa_mention_without_user_object_and_app_sender(mock_resolve):
    mock_resolve.return_value = "Bot"
    m = _msg(1, sender={"name": "users/app9", "type": "BOT"})
    m["annotations"] = [{"type": "USER_MENTION", "userMention": {"type": "MENTION"}}]
    service, _ = _messages_service([m])
    out = await _get(service)
    assert "[sender: users/app9 (BOT)]" in out
    assert "[mentions: unknown]" in out


@pytest.mark.asyncio
@patch("gchat.chat_tools._resolve_sender", new_callable=AsyncMock)
async def test_qa_message_without_sender_name_does_not_crash(mock_resolve):
    mock_resolve.return_value = "Unknown"
    m = _msg(1)
    m["sender"] = {}
    service, _ = _messages_service([m])
    out = await _get(service)
    assert "t1" in out and "[sender:" not in out


@pytest.mark.asyncio
@patch("gchat.chat_tools._resolve_sender", new_callable=AsyncMock)
async def test_qa_max_messages_sequential_resume_no_loss_no_dup(mock_resolve):
    mock_resolve.return_value = "Anna"
    total = 237
    service, fake = _messages_service([_msg(i) for i in range(total)])
    seen, token, rounds = [], None, 0
    while True:
        rounds += 1
        out = await _get(service, page_size=50, max_messages=120, page_token=token)
        seen += re.findall(r"\(Message ID: (spaces/S/messages/M\d+)\)", out)
        m = re.search(r"Next page token: (\S+)", out)
        if not m:
            break
        token = m.group(1)
        assert rounds < 20
    assert seen == [f"spaces/S/messages/M{i}" for i in range(total)]
    assert {c["pageSize"] for c in fake.calls} == {50}


@pytest.mark.asyncio
@patch("gchat.chat_tools._resolve_sender", new_callable=AsyncMock)
async def test_qa_full_walk_past_1000_messages_with_filter(mock_resolve):
    mock_resolve.return_value = "Anna"
    service, fake = _messages_service([_msg(i) for i in range(1234)])
    out = await _get(
        service,
        page_size=50,
        max_messages=100000,
        message_filter='createTime > "2026-12-07T00:00:00Z"',
    )
    assert len(re.findall(r"\(Message ID:", out)) == 1234
    assert "Next page token" not in out
    assert all(c["filter"].startswith("createTime >") for c in fake.calls)


@pytest.mark.asyncio
@patch("gchat.chat_tools._resolve_sender", new_callable=AsyncMock)
async def test_qa_negative_max_messages_behaves_as_single_page(mock_resolve):
    mock_resolve.return_value = "Anna"
    service, fake = _messages_service([_msg(i) for i in range(120)])
    out = await _get(service, page_size=50, max_messages=-5)
    assert len(fake.calls) == 1
    assert "Next page token: off50" in out


# ---------------------------------------------------------------------------
# get_my_chat_user
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_qa_get_my_chat_user_requests_people_me_only():
    from gchat.chat_tools import get_my_chat_user

    service = Mock()
    service.people().get().execute.return_value = {
        "resourceName": "people/1099",
        "names": [{"displayName": "Mike"}],
        "emailAddresses": [{"value": "m@example.com"}],
    }
    out = await _unwrap(get_my_chat_user)(service, "m@example.com")
    assert "users/1099" in out and "Mike" in out
    kwargs = service.people().get.call_args.kwargs
    assert kwargs["resourceName"] == "people/me"


# ---------------------------------------------------------------------------
# Read-only registration (no server start, no Google)
# ---------------------------------------------------------------------------

WRITE_TOOLS = {"send_message", "create_reaction"}
NEW_OR_READ = {
    "list_spaces",
    "get_messages",
    "search_messages",
    "get_my_chat_user",
    "download_chat_attachment",
}


def _chat_tool_objects():
    import gchat.chat_tools  # noqa: F401  (registers on the shared server)
    from core.server import server
    from core.tool_registry import get_tool_components

    comps = get_tool_components(server)
    return {n: comps[n] for n in WRITE_TOOLS | NEW_OR_READ}


def _fake_server_with(tools):
    comps = {f"tool:{n}@1": t for n, t in tools.items()}
    provider = SimpleNamespace(_components=comps, removed=[])

    def remove_tool(name):
        provider.removed.append(name)
        del provider._components[f"tool:{name}@1"]

    provider.remove_tool = remove_tool
    return SimpleNamespace(local_provider=provider)


def test_qa_read_only_mode_removes_write_tools_keeps_read_and_new(monkeypatch):
    from core import tool_registry

    tools = _chat_tool_objects()
    fake = _fake_server_with(tools)
    monkeypatch.setattr(tool_registry, "is_read_only_mode", lambda: True)
    monkeypatch.setattr(tool_registry, "is_oauth21_enabled", lambda: False)
    monkeypatch.setattr(tool_registry, "is_permissions_mode", lambda: False)
    monkeypatch.setattr(tool_registry, "get_enabled_tools", lambda: None)
    monkeypatch.setattr(tool_registry, "get_disabled_tools", lambda: set())

    tool_registry.filter_server_tools(fake)

    assert set(fake.local_provider.removed) == WRITE_TOOLS
    remaining = set(tool_registry.get_tool_components(fake))
    assert remaining == NEW_OR_READ
    assert "get_my_chat_user" in remaining


def test_qa_new_tools_are_readonly_annotated_and_scopes_are_read_only():
    from auth.scopes import get_all_read_only_scopes

    tools = _chat_tool_objects()
    allowed = set(get_all_read_only_scopes())
    for name in ("list_spaces", "get_messages", "get_my_chat_user"):
        fn = getattr(tools[name], "fn", tools[name])
        scopes = getattr(fn, "_required_google_scopes", [])
        assert scopes and all(s in allowed for s in scopes), (name, scopes)
        ann = getattr(tools[name], "annotations", None)
        assert ann is not None and ann.readOnlyHint is True, name
        assert ann.destructiveHint is False, name


def test_qa_new_parameters_are_exposed_in_tool_schemas():
    tools = _chat_tool_objects()
    ls = tools["list_spaces"].parameters["properties"]
    gm = tools["get_messages"].parameters["properties"]
    assert {"active_since", "max_spaces", "page_token", "page_size"} <= set(ls)
    assert {"max_messages", "page_token", "message_filter"} <= set(gm)


def test_qa_tier_membership_of_chat_tools():
    from core.tool_tier_loader import resolve_tools_from_tier

    core_tools, _ = resolve_tools_from_tier("core", ["chat"])
    ext_tools, _ = resolve_tools_from_tier("extended", ["chat"])
    assert "get_messages" in core_tools
    assert "get_my_chat_user" in ext_tools and "list_spaces" in ext_tools


def test_qa_every_registered_chat_tool_is_in_tool_tiers():
    from core.tool_registry import get_tool_components
    from core.tool_tier_loader import resolve_tools_from_tier
    import gchat.chat_tools  # noqa: F401
    from core.server import server

    tiered = set(resolve_tools_from_tier("complete", ["chat"])[0])
    registered = {
        n
        for n, t in get_tool_components(server).items()
        if "gchat" in getattr(getattr(t, "fn", t), "__module__", "")
    }
    assert registered <= tiered, registered - tiered


def test_qa_permissions_chat_readonly_keeps_read_tools_drops_write(monkeypatch):
    from auth.permissions import get_scopes_for_permission
    from core import tool_registry

    scopes = set(get_scopes_for_permission("chat", "readonly"))
    fake = _fake_server_with(_chat_tool_objects())
    monkeypatch.setattr(tool_registry, "is_read_only_mode", lambda: False)
    monkeypatch.setattr(tool_registry, "is_oauth21_enabled", lambda: False)
    monkeypatch.setattr(tool_registry, "is_permissions_mode", lambda: True)
    monkeypatch.setattr(tool_registry, "get_allowed_scopes_set", lambda: scopes)
    monkeypatch.setattr(tool_registry, "get_enabled_tools", lambda: None)
    monkeypatch.setattr(tool_registry, "get_disabled_tools", lambda: set())

    tool_registry.filter_server_tools(fake)

    assert set(tool_registry.get_tool_components(fake)) == NEW_OR_READ
