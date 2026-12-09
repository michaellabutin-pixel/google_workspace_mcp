"""Helpers added by the KAN-45 fork (kept out of upstream files to ease rebases)."""

import re
from datetime import datetime, timezone
from typing import List, Optional, Tuple


def parse_rfc3339(value: str) -> datetime:
    """Parse an RFC 3339 timestamp (Chat API style, up to nanoseconds) to aware UTC.

    Python < 3.11 ``fromisoformat`` rejects ``Z`` and >6 fractional digits, so the
    value is normalised first. Naive values are treated as UTC.
    """
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    text = re.sub(r"(\.\d{6})\d+", r"\1", text)
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def space_last_active(space: dict) -> Optional[datetime]:
    raw = space.get("lastActiveTime")
    if not raw:
        return None
    try:
        return parse_rfc3339(raw)
    except ValueError:
        return None


def filter_and_sort_spaces(
    spaces: List[dict], since: Optional[datetime]
) -> Tuple[List[dict], int]:
    """Keep spaces active at/after ``since`` (all if None); newest first.

    Returns ``(spaces, skipped)`` where ``skipped`` is the number of scanned spaces
    without a parsable lastActiveTime (dropped when ``since`` is set, sorted last
    otherwise). The boundary is inclusive: lastActiveTime == since is kept.
    """
    skipped = sum(1 for s in spaces if space_last_active(s) is None)
    if since is not None:
        spaces = [
            s
            for s in spaces
            if (last := space_last_active(s)) is not None and last >= since
        ]
    oldest = datetime.min.replace(tzinfo=timezone.utc)
    ordered = sorted(spaces, key=lambda s: space_last_active(s) or oldest, reverse=True)
    return ordered, skipped


def extract_mentions(msg: dict) -> List[str]:
    """Describe USER_MENTION annotations as ``users/{id} (Display Name)`` strings.

    ``@all`` is reported as ``users/all (@all)``. Other annotation types are
    ignored; a mention without a user is reported as ``unknown``.
    """
    mentions = []
    for ann in msg.get("annotations", []):
        if ann.get("type") != "USER_MENTION":
            continue
        mention = ann.get("userMention", {})
        user = mention.get("user", {})
        user_name = user.get("name", "unknown")
        label = "@all" if user_name == "users/all" else user.get("displayName", "")
        text = f"{user_name} ({label})" if label else user_name
        if user.get("type") == "BOT":
            text += " [BOT]"
        if mention.get("type") and mention["type"] != "MENTION":
            text += f" [{mention['type']}]"
        mentions.append(text)
    return mentions


def sender_and_mention_lines(msg: dict) -> List[str]:
    """Extra get_messages lines: ``[sender: users/{id} (TYPE)]`` and ``[mentions: ...]``."""
    lines = []
    sender = msg.get("sender", {})
    if sender.get("name"):
        sender_type = sender.get("type")
        suffix = f" ({sender_type})" if sender_type else ""
        lines.append(f"  [sender: {sender['name']}{suffix}]")
    mentions = extract_mentions(msg)
    if mentions:
        lines.append(f"  [mentions: {', '.join(mentions)}]")
    return lines


def chat_user_from_person(person: dict) -> dict:
    """Map a People API ``people/me`` response to the caller's Chat user identity.

    Chat ``users/{id}`` and People ``people/{id}`` share the numeric id for
    Workspace accounts (the mapping upstream ``_name_spaces`` also relies on).
    """
    resource = person.get("resourceName", "")
    if not resource.startswith("people/"):
        raise ValueError(f"Unexpected People API resourceName: '{resource}'")
    names = person.get("names", [])
    emails = person.get("emailAddresses", [])
    return {
        "chat_user": resource.replace("people/", "users/", 1),
        "display_name": names[0].get("displayName", "") if names else "",
        "email": emails[0].get("value", "") if emails else "",
    }
