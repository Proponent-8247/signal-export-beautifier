"""Messages components of Signal Export Beautifier."""
from __future__ import annotations

import re
import time
from collections import defaultdict
from typing import Any
from typing import Dict
from typing import List
from typing import Optional
from typing import Sequence
from typing import Tuple

from .common import (
    as_str_id,
    choose_message_text,
    clean_text,
    date_full,
    date_sep,
    dt_from_ts,
    extract_body_ranges,
    extract_timestamp,
    find_all_dicts_with_keys,
    find_first_key,
    first_scalar_from_keys,
    flatten_keys,
    format_duration_ms,
    learned_profile_username,
    parse_ts,
    sidebar_date,
    time_short,
    value_as_int,
)
from .importers import (
    get_record_id,
)
from .recipients import (
    clean_display_name_candidate,
    direct_chat_id_for_participant,
    display_name_from_recipient,
    normalize_match_values,
    value_matches_any,
)


def extract_direction(item: Dict[str, Any]) -> str:
    raw = item.get("direction") or find_first_key(item, {"direction"})
    if isinstance(raw, str):
        s = raw.lower()
        if "out" in s:
            return "outgoing"
        if "in" in s:
            return "incoming"
        if "less" in s:
            return "directionless"

    outgoing = item.get("outgoing")
    incoming = item.get("incoming")

    if outgoing is not None and incoming is None:
        return "outgoing"
    if incoming is not None and outgoing is None:
        return "incoming"
    if outgoing is True:
        return "outgoing"
    if incoming is True:
        return "incoming"

    if isinstance(find_first_key(item, {"outgoing"}), (dict, list)):
        return "outgoing"
    if isinstance(find_first_key(item, {"incoming"}), (dict, list)):
        return "incoming"

    return "directionless"


def extract_outgoing_send_status(item: Dict[str, Any]) -> str:
    if extract_direction(item) != "outgoing":
        return ""

    outgoing = item.get("outgoing")
    if not isinstance(outgoing, dict):
        found = find_first_key(item, {"outgoing"})
        outgoing = found if isinstance(found, dict) else None
    if not isinstance(outgoing, dict):
        return ""

    send_status = outgoing.get("sendStatus")
    entries: List[Any]
    if isinstance(send_status, list):
        entries = send_status
    elif isinstance(send_status, dict):
        entries = [send_status]
    else:
        entries = list(find_all_dicts_with_keys(outgoing, {"sent", "delivered", "read"}))

    best = ""
    rank = {"sent": 1, "delivered": 2, "read": 3}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        keys = {str(k).lower() for k in flatten_keys(entry, depth=0)}
        for status in ("read", "delivered", "sent"):
            if status in keys and rank[status] > rank.get(best, 0):
                best = status
    return best


def outgoing_send_status_entries(item: Dict[str, Any]) -> List[Dict[str, Any]]:
    if extract_direction(item) != "outgoing":
        return []
    outgoing = item.get("outgoing")
    if not isinstance(outgoing, dict):
        found = find_first_key(item, {"outgoing"})
        outgoing = found if isinstance(found, dict) else None
    if not isinstance(outgoing, dict):
        return []
    raw = outgoing.get("sendStatus")
    if isinstance(raw, list):
        entries = raw
    elif isinstance(raw, dict):
        entries = [raw]
    else:
        entries = []
    out: List[Dict[str, Any]] = []
    for entry in entries[:50]:
        if not isinstance(entry, dict):
            continue
        status = ""
        keys = {str(k).lower() for k in flatten_keys(entry, depth=0)}
        for candidate in ("read", "delivered", "sent"):
            if candidate in keys:
                status = candidate
                break
        out.append({
            "recipientId": as_str_id(entry.get("recipientId")) or as_str_id(find_first_key(entry, {"recipientId"})) or "",
            "status": status,
            "timestamp": parse_ts(entry.get("timestamp")) or parse_ts(find_first_key(entry, {"timestamp"})) or 0,
        })
    return out


def message_timestamp_metadata(item: Dict[str, Any]) -> Dict[str, int]:
    wanted = (
        "dateSent",
        "dateReceived",
        "dateServerSent",
        "serverTimestamp",
        "timestamp",
        "receivedAt",
        "sentAt",
        "createdAt",
    )
    out: Dict[str, int] = {}
    for key in wanted:
        value = item.get(key)
        ts = parse_ts(value)
        if not ts:
            found = find_first_key(item, {key})
            ts = parse_ts(found)
        if ts:
            out[key] = int(ts)
    return out


def detect_item_kind(item: Dict[str, Any]) -> str:
    keys = {k.lower() for k in flatten_keys(item)}
    joined = " ".join(keys)
    if extract_expiration_timer_change(item) is not None:
        return "autodelete"
    if extract_group_change_update_entries(item):
        return "group_update"
    if extract_group_creation_update(item) is not None:
        return "group_creation"
    if is_identity_verified_update(item):
        return "safety_verified"
    if is_message_request_accepted_update(item):
        return "message_request_accepted"
    if is_block_status_update(item):
        return "block_status"
    if is_start_chat_update(item):
        return "start_chat"
    if is_pin_message_update(item):
        return "pin_message"
    if is_profile_change_update(item):
        return "profile_change"
    if "call" in joined:
        return "call"
    if "remotedeletedmessage" in joined or "deleted" in joined:
        return "deleted"
    if "sticker" in joined:
        return "sticker"
    if "payment" in joined:
        return "system"
    if "unsupported" in joined:
        return "unsupported"
    return "message"



QUOTE_AUTHOR_TEXT_KEYS = {
    "authorName",
    "senderName",
    "fromName",
    "sourceName",
    "displayName",
}

QUOTE_AUTHOR_ID_KEYS = {
    "authorId",
    "senderId",
    "sourceId",
    "sourceServiceId",
    "sourceUuid",
    "fromId",
    "from",
    "recipientId",
}

QUOTE_TARGET_TIMESTAMP_KEYS = {
    "targetSentTimestamp",
    "targetTimestamp",
    "targetDateSent",
    "quotedSentTimestamp",
    "quotedTimestamp",
    "quotedMessageSentTimestamp",
    "sentTimestamp",
    "dateSent",
    "timestamp",
    "id",
}


def first_author_id_value(obj: Any) -> str:
    if not isinstance(obj, dict):
        return ""

    for key in ("authorId", "senderId", "sourceId", "sourceServiceId", "sourceUuid", "fromId"):
        value = as_str_id(obj.get(key))
        if value:
            return value

    for key in ("author", "sender", "from", "source"):
        value = obj.get(key)
        if isinstance(value, dict):
            nested = get_record_id(value)
            if nested:
                return nested
        else:
            value_id = as_str_id(value)
            if value_id and not clean_display_name_candidate(value_id):
                return value_id

    for key in QUOTE_AUTHOR_ID_KEYS:
        found = find_first_key(obj, {key})
        if isinstance(found, dict):
            nested = get_record_id(found)
            if nested:
                return nested
        else:
            value = as_str_id(found)
            if value and not clean_display_name_candidate(value):
                return value

    return ""


def source_message_author_display(
    item: Dict[str, Any],
    chat_id: str,
    chat_title: str,
    recipient_lookup: Dict[str, Tuple[str, Dict[str, Any]]],
    own_values: set[str],
) -> str:
    author_id = first_author_id_value(item)
    if author_id:
        return author_display_name(author_id, chat_id, chat_title, recipient_lookup, own_values)

    direction = extract_direction(item)
    if direction == "outgoing":
        return "You"
    if direction == "incoming":
        return chat_title or "Someone"
    return ""


def build_message_author_display_index(
    raw_items: List[Dict[str, Any]],
    chat_id: str,
    chat_title: str,
    recipient_lookup: Dict[str, Tuple[str, Dict[str, Any]]],
    own_values: set[str],
) -> Dict[int, str]:
    by_ts: Dict[int, str] = {}
    for raw_item in raw_items:
        ts = extract_timestamp(raw_item)
        if not ts:
            continue
        display = source_message_author_display(raw_item, chat_id, chat_title, recipient_lookup, own_values)
        if display:
            by_ts.setdefault(ts, display)
    return by_ts


def extract_quote_target_timestamp(quote_obj: Dict[str, Any]) -> int:
    for key in QUOTE_TARGET_TIMESTAMP_KEYS:
        value = find_first_key(quote_obj, {key})
        ts = parse_ts(value)
        if ts:
            return ts
    return 0


def quote_author_display_name(
    quote_obj: Dict[str, Any],
    chat_id: str,
    chat_title: str,
    recipient_lookup: Dict[str, Tuple[str, Dict[str, Any]]],
    own_values: set[str],
    message_author_by_ts: Optional[Dict[int, str]] = None,
) -> str:

    for key in QUOTE_AUTHOR_TEXT_KEYS:
        value = find_first_key(quote_obj, {key})
        cleaned = clean_display_name_candidate(value)
        if cleaned:
            return cleaned

    author_id = first_author_id_value(quote_obj)
    if author_id:
        return author_display_name(author_id, chat_id, chat_title, recipient_lookup, own_values)

    target_ts = extract_quote_target_timestamp(quote_obj)
    if target_ts and message_author_by_ts:
        display = message_author_by_ts.get(target_ts)
        if display:
            return display

    direction = extract_direction(quote_obj)
    if direction == "outgoing":
        return "You"
    if direction == "incoming":
        return chat_title or "Someone"

    return ""


def extract_quote(
    item: Dict[str, Any],
    chat_id: str = "",
    chat_title: str = "",
    recipient_lookup: Optional[Dict[str, Tuple[str, Dict[str, Any]]]] = None,
    own_values: Optional[set[str]] = None,
    message_author_by_ts: Optional[Dict[int, str]] = None,
) -> Optional[Dict[str, Any]]:
    quote_obj = None
    for key in ("quote", "quotedMessage", "replyTo", "quoted"):
        found = find_first_key(item, {key})
        if isinstance(found, dict):
            quote_obj = found
            break
    if not quote_obj:
        return None

    text = choose_message_text(quote_obj)
    author = ""
    if recipient_lookup is not None and own_values is not None:
        author = quote_author_display_name(
            quote_obj=quote_obj,
            chat_id=chat_id,
            chat_title=chat_title,
            recipient_lookup=recipient_lookup,
            own_values=own_values,
            message_author_by_ts=message_author_by_ts,
        )

    if not author:
        for key in ("author", "authorName", "sender", "senderName", "from"):
            value = find_first_key(quote_obj, {key})
            cleaned = clean_display_name_candidate(value, allow_phone=False)
            if cleaned:
                author = cleaned
                break

    target_ts = extract_quote_target_timestamp(quote_obj)

    if not text and not author and not target_ts:
        return None

    return {
        "author": author[:120],
        "text": text[:500],
        "targetTs": int(target_ts or 0),
    }


def extract_reactions(item: Dict[str, Any]) -> List[Dict[str, str]]:
    found = find_first_key(item, {"reactions", "reaction"})
    reactions: List[Dict[str, str]] = []
    raw_list: List[Any]
    if isinstance(found, list):
        raw_list = found
    elif isinstance(found, dict):
        raw_list = [found]
    else:
        return []

    for r in raw_list[:40]:
        if not isinstance(r, dict):
            continue
        emoji = ""
        author = ""
        for key in ("emoji", "reaction", "value"):
            v = r.get(key)
            if isinstance(v, str) and v.strip():
                emoji = v.strip()
                break
        for key in ("author", "authorName", "sender", "senderName", "from"):
            v = r.get(key)
            if isinstance(v, str) and v.strip():
                author = v.strip()
                break
        if emoji:
            reactions.append({"emoji": emoji, "author": author[:80]})
    return reactions



def time_short_plain(ts: Optional[int]) -> str:
    if not ts:
        return "N/A"
    try:
        return dt_from_ts(ts).strftime("%-I:%M %p")
    except ValueError:
        return dt_from_ts(ts).strftime("%I:%M %p").lstrip("0")


def extract_individual_call(item: Dict[str, Any]) -> Dict[str, Any]:
    call = find_first_key(item, {"individualCall"})
    return call if isinstance(call, dict) else {}


def extract_call_timestamp(item: Dict[str, Any]) -> Optional[int]:
    call = extract_individual_call(item)
    for key in ("startedCallTimestamp", "startedCallTimestampMs", "timestamp", "timestampMs"):
        ts = parse_ts(call.get(key))
        if ts:
            return ts
    return None


def call_display_info(item: Dict[str, Any], fallback_direction: str, ts: Optional[int]) -> Dict[str, Any]:
    call = extract_individual_call(item)
    call_type = str(call.get("type") or "").upper()
    state = str(call.get("state") or "").upper()
    direction = str(call.get("direction") or "").upper()

    if not direction:
        if fallback_direction == "incoming":
            direction = "INCOMING"
        elif fallback_direction == "outgoing":
            direction = "OUTGOING"

    keys = " ".join(flatten_keys(item)).lower()
    medium = "video" if "VIDEO" in call_type or "video" in keys else "voice"
    accepted = state == "ACCEPTED"

    if direction == "INCOMING":
        if state == "MISSED":
            label = f"Missed {medium} call"
            list_label = "Missed"
        elif state == "NOT_ACCEPTED":
            label = f"Declined {medium} call"
            list_label = "Declined"
        elif accepted:
            label = f"Incoming {medium} call"
            list_label = "Incoming"
        else:
            label = f"Incoming {medium} call"
            list_label = "Incoming"
    elif direction == "OUTGOING":
        if accepted:
            label = f"Outgoing {medium} call"
            list_label = "Outgoing"
        elif state in {"NOT_ACCEPTED", "MISSED"}:
            label = f"Unanswered {medium} call"
            list_label = "Unanswered"
        else:
            label = f"Outgoing {medium} call"
            list_label = "Outgoing"
    else:
        label = f"{medium.capitalize()} call"
        list_label = "Call"

    short_date = sidebar_date(ts)
    list_text = list_label if short_date == "N/A" else f"{list_label} ‧ {short_date}"

    return {
        "label": label,
        "listLabel": list_label,
        "listText": list_text,
        "text": f"{label} ‧ {time_short_plain(ts)}",
        "state": state,
        "callDirection": direction,
        "callType": call_type,
        "accepted": accepted,
    }


def call_text(item: Dict[str, Any], direction: str, ts: Optional[int]) -> str:
    return str(call_display_info(item, direction, ts).get("text") or "Call")


def extract_simple_update(item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    update = item.get("updateMessage")
    if isinstance(update, dict):
        simple = update.get("simpleUpdate")
        if isinstance(simple, dict):
            return simple
    simple = find_first_key(item, {"simpleUpdate"})
    return simple if isinstance(simple, dict) else None


def simple_update_type(item: Dict[str, Any]) -> str:
    simple = extract_simple_update(item)
    if not isinstance(simple, dict):
        return ""
    return str(simple.get("type") or "").strip().upper()


def is_identity_verified_update(item: Dict[str, Any]) -> bool:
    return simple_update_type(item) in {"IDENTITY_VERIFIED", "IDENTITY_UPDATE"}


def is_message_request_accepted_update(item: Dict[str, Any]) -> bool:
    return simple_update_type(item) == "MESSAGE_REQUEST_ACCEPTED"


def is_block_status_update(item: Dict[str, Any]) -> bool:
    return simple_update_type(item) in {"BLOCKED", "UNBLOCKED"}



def is_start_chat_update(item: Dict[str, Any]) -> bool:
    return bool(learned_profile_username(item))


def safety_number_verified_display_info(
    item: Dict[str, Any],
    chat_id: str,
    chat_title: str,
    recipient_lookup: Dict[str, Tuple[str, Dict[str, Any]]],
    own_values: set[str],
) -> Dict[str, Any]:
    update_type = simple_update_type(item)
    if update_type == "IDENTITY_UPDATE":
        return {
            "text": "Safety Number has changed",
            "changed": True,
        }

    target = clean_text(chat_title) or "this contact"
    return {
        "text": f"You marked your Safety Number with {target} as verified",
        "changed": False,
    }


def message_request_accepted_display_info(
    item: Dict[str, Any],
    chat_id: str,
    chat_title: str,
    recipient_lookup: Dict[str, Tuple[str, Dict[str, Any]]],
    own_values: set[str],
) -> Dict[str, Any]:

    target = clean_text(chat_title) or "this contact"
    return {
        "text": f"You accepted {target}'s message request",
    }


def block_status_display_info(
    item: Dict[str, Any],
    chat_id: str,
    chat_title: str,
    recipient_lookup: Dict[str, Tuple[str, Dict[str, Any]]],
    own_values: set[str],
) -> Dict[str, Any]:

    update_type = simple_update_type(item)
    blocked = update_type == "BLOCKED"
    text = "You blocked this person" if blocked else "You unblocked this person"
    return {
        "text": text,
        "type": update_type,
        "blocked": blocked,
    }


def start_chat_display_info(
    item: Dict[str, Any],
    chat_id: str,
    chat_title: str,
    recipient_lookup: Dict[str, Tuple[str, Dict[str, Any]]],
    own_values: set[str],
) -> Dict[str, Any]:
    username = learned_profile_username(item)
    target = username or "this contact"
    return {
        "text": f"You started this chat with {target}",
        "username": username,
    }


def extract_pin_details(item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    details = item.get("pinDetails")
    if isinstance(details, dict):
        return details
    details = find_first_key(item, {"pinDetails"})
    return details if isinstance(details, dict) else None


def pin_details_pinned_at_ts(item: Dict[str, Any]) -> int:
    details = extract_pin_details(item) or {}
    for key in ("pinnedAtTimestamp", "pinnedAtTimestampMs", "pinnedAt", "datePinned", "timestamp"):
        ts = parse_ts(details.get(key))
        if ts:
            return ts
    return 0


def pin_details_expires_at_ts(item: Dict[str, Any]) -> int:
    details = extract_pin_details(item) or {}
    for key in ("pinExpiresAtTimestamp", "pinExpiresAtTimestampMs", "expiresAt", "expirationTimestamp"):
        ts = parse_ts(details.get(key))
        if ts:
            return ts
    return 0


def extract_pin_message_update(item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    update = item.get("updateMessage")
    if isinstance(update, dict) and "pinMessage" in update:
        pin = update.get("pinMessage")
        return pin if isinstance(pin, dict) else {}
    pin = find_first_key(item, {"pinMessage"})
    return pin if isinstance(pin, dict) else None


def is_pin_message_update(item: Dict[str, Any]) -> bool:
    return extract_pin_message_update(item) is not None


def pin_message_display_info(
    item: Dict[str, Any],
    chat_id: str,
    chat_title: str,
    recipient_lookup: Dict[str, Tuple[str, Dict[str, Any]]],
    own_values: set[str],
) -> Dict[str, Any]:
    pin = extract_pin_message_update(item) or {}
    author_id = as_str_id(item.get("authorId"))
    if not author_id:
        author_id = as_str_id(find_first_key(item, {"authorId"}))
    actor = author_display_name(author_id, chat_id, chat_title, recipient_lookup, own_values)
    target_ts = parse_ts(pin.get("targetSentTimestamp"))
    target_author_id = as_str_id(pin.get("authorId"))
    return {
        "text": f"{actor} pinned a message",
        "targetTs": target_ts or 0,
        "targetAuthorId": target_author_id or "",
    }


def deleted_message_display_info(
    item: Dict[str, Any],
    chat_id: str,
    chat_title: str,
    recipient_lookup: Dict[str, Tuple[str, Dict[str, Any]]],
    own_values: set[str],
) -> Dict[str, Any]:
    author_id = as_str_id(item.get("authorId")) or as_str_id(find_first_key(item, {"authorId"}))
    actor = author_display_name(author_id, chat_id, chat_title, recipient_lookup, own_values)
    if actor == "You":
        text = "You deleted this message"
    else:
        text = f"{actor} deleted this message"
    return {"text": text, "actor": actor}


def message_author_name_from_model(
    msg: Dict[str, Any],
    chat_id: str,
    chat_title: str,
    recipient_lookup: Dict[str, Tuple[str, Dict[str, Any]]],
    own_values: set[str],
    fallback_author_id: str = "",
) -> str:
    author_id = as_str_id(msg.get("authorId")) or fallback_author_id
    return author_display_name(author_id, chat_id, chat_title, recipient_lookup, own_values)


def attachment_preview_srcs(att: Dict[str, Any]) -> Tuple[str, str]:
    root = str(att.get("src_root") or "").strip()
    single = str(att.get("src_single") or "").strip()
    return root, single


def build_pinned_preview_for_message(
    target: Optional[Dict[str, Any]],
    pin_event: Dict[str, Any],
    chat_id: str,
    chat_title: str,
    recipient_lookup: Dict[str, Tuple[str, Dict[str, Any]]],
    own_values: set[str],
) -> Dict[str, Any]:
    target_author_id = str(pin_event.get("pinTargetAuthorId") or "")
    source = target if isinstance(target, dict) else {}
    author_name = message_author_name_from_model(
        source,
        chat_id,
        chat_title,
        recipient_lookup,
        own_values,
        fallback_author_id=target_author_id,
    )
    body_text = clean_text(source.get("text"))
    attachments = source.get("attachments") if isinstance(source.get("attachments"), list) else []

    preview_kind = "text"
    preview_text = body_text or "Pinned message"
    thumb_root = ""
    thumb_single = ""
    file_name = ""

    if attachments:
        first = attachments[0] if isinstance(attachments[0], dict) else {}
        first_kind = str(first.get("kind") or "file").strip().lower()
        file_name = str(first.get("filename") or "").strip()
        if first_kind in {"image", "video"} and not first.get("broken"):
            preview_kind = first_kind
            preview_text = "Photo" if first_kind == "image" else "Video"
            thumb_root, thumb_single = attachment_preview_srcs(first)
        else:
            preview_kind = "file"
            preview_text = body_text or file_name or "File"

    if str(source.get("kind") or "") == "deleted" and body_text:
        preview_kind = "deleted"
        preview_text = body_text

    return {
        "targetTs": int(pin_event.get("pinTargetTs") or source.get("ts") or 0),
        "targetMsgId": str(source.get("id") or ""),
        "authorName": author_name or "Someone",
        "previewKind": preview_kind,
        "previewText": preview_text,
        "thumbSrcRoot": thumb_root,
        "thumbSrcSingle": thumb_single,
        "fileName": file_name,
        "pinEventTs": int(pin_event.get("ts") or 0),
    }


def build_pinned_messages_for_chat(
    messages: List[Dict[str, Any]],
    chat_id: str,
    chat_title: str,
    recipient_lookup: Dict[str, Tuple[str, Dict[str, Any]]],
    own_values: set[str],
) -> List[Dict[str, Any]]:

    pinned: List[Dict[str, Any]] = []
    seen_targets: set[int] = set()

    pinned_targets = [m for m in messages if m.get("isPinnedTarget") and int(m.get("ts") or 0) > 0]
    for target in sorted(
        pinned_targets,
        key=lambda m: (int(m.get("pinPinnedAtTs") or 0), int(m.get("ts") or 0), int(m.get("line") or 0)),
        reverse=True,
    ):
        target_ts = int(target.get("ts") or 0)
        if not target_ts or target_ts in seen_targets:
            continue
        seen_targets.add(target_ts)
        pin_event = {
            "pinTargetTs": target_ts,
            "pinTargetAuthorId": str(target.get("authorId") or ""),
            "ts": int(target.get("pinPinnedAtTs") or target_ts or 0),
        }
        pinned.append(build_pinned_preview_for_message(target, pin_event, chat_id, chat_title, recipient_lookup, own_values))

    pin_events = [m for m in messages if m.get("kind") == "pin_message" and int(m.get("pinTargetTs") or 0) > 0]
    if not pin_events:
        return pinned

    by_ts: Dict[int, List[Dict[str, Any]]] = defaultdict(list)
    for msg in messages:
        ts = int(msg.get("ts") or 0)
        if ts:
            by_ts[ts].append(msg)

    for pin in sorted(pin_events, key=lambda m: (int(m.get("ts") or 0), int(m.get("line") or 0)), reverse=True):
        target_ts = int(pin.get("pinTargetTs") or 0)
        if not target_ts or target_ts in seen_targets:
            continue
        seen_targets.add(target_ts)
        candidates = [m for m in by_ts.get(target_ts, []) if m.get("kind") != "pin_message"]
        target_author_id = str(pin.get("pinTargetAuthorId") or "")
        if target_author_id:
            exact = [m for m in candidates if any(v in set(normalize_match_values(m.get("authorId"))) for v in normalize_match_values(target_author_id))]
            if exact:
                candidates = exact
        target = candidates[0] if candidates else None
        pinned.append(build_pinned_preview_for_message(target, pin, chat_id, chat_title, recipient_lookup, own_values))
    return pinned

def extract_profile_change_update(item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    update = item.get("updateMessage")
    if isinstance(update, dict):
        change = update.get("profileChange")
        if isinstance(change, dict):
            return change
    change = find_first_key(item, {"profileChange"})
    return change if isinstance(change, dict) else None


def is_profile_change_update(item: Dict[str, Any]) -> bool:
    change = extract_profile_change_update(item)
    return isinstance(change, dict) and bool(clean_text(change.get("previousName")) or clean_text(change.get("newName")))


def profile_change_display_info(
    item: Dict[str, Any],
    chat_id: str,
    chat_title: str,
    recipient_lookup: Dict[str, Tuple[str, Dict[str, Any]]],
    own_values: set[str],
) -> Dict[str, Any]:

    change = extract_profile_change_update(item) or {}
    previous_name = clean_text(change.get("previousName")) or clean_text(chat_title) or "This contact"
    new_name = clean_text(change.get("newName"))
    name_line = f"{previous_name} changed their profile name to :{new_name}" if new_name else f"{previous_name} changed their profile name"
    return {
        "previousName": previous_name,
        "newName": new_name,
        "safetyText": "Safety Number has changed",
        "nameText": name_line,
        "text": f"Safety Number has changed\n{name_line}",
    }


def extract_expiration_timer_change(item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    update = item.get("updateMessage")
    if isinstance(update, dict) and "expirationTimerChange" in update:
        change = update.get("expirationTimerChange")
        return change if isinstance(change, dict) else {}

    if isinstance(update, dict):
        group_change = update.get("groupChange")
        if isinstance(group_change, dict):
            updates = group_change.get("updates")
            if isinstance(updates, list):
                for entry in updates:
                    if isinstance(entry, dict) and "groupExpirationTimerUpdate" in entry:
                        change = entry.get("groupExpirationTimerUpdate")
                        if isinstance(change, dict):
                            return {**change, "_groupExpirationTimerUpdate": True}
                        return {"_groupExpirationTimerUpdate": True}

    change = find_first_key(item, {"expirationTimerChange"})
    if isinstance(change, dict):
        return change
    change = find_first_key(item, {"groupExpirationTimerUpdate"})
    if isinstance(change, dict):
        return {**change, "_groupExpirationTimerUpdate": True}
    return None


def extract_group_creation_update(item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    update = item.get("updateMessage")
    if isinstance(update, dict):
        group_change = update.get("groupChange")
        if isinstance(group_change, dict):
            updates = group_change.get("updates")
            if isinstance(updates, list):
                for entry in updates:
                    if isinstance(entry, dict) and "groupCreationUpdate" in entry:
                        change = entry.get("groupCreationUpdate")
                        return change if isinstance(change, dict) else {}
    change = find_first_key(item, {"groupCreationUpdate"})
    if isinstance(change, dict):
        return change
    return None


def expiration_timer_ms(change: Dict[str, Any]) -> Optional[int]:
    for key in ("expiresInMs", "expireTimerMs", "expirationTimerMs", "timerMs"):
        ms = value_as_int(change.get(key))
        if ms is not None:
            return ms
    for key in ("expiresInSeconds", "expireTimer", "expirationTimer", "timerSeconds"):
        seconds = value_as_int(change.get(key))
        if seconds is not None:
            return seconds * 1000
    return None


def chat_expiration_timer_ms(
    chat: Optional[Dict[str, Any]],
    recipient: Optional[Dict[str, Any]] = None,
) -> Optional[int]:

    for obj in (chat, recipient):
        if not isinstance(obj, dict):
            continue
        for key in ("expirationTimerMs", "expireTimerMs", "expiresInMs", "timerMs"):
            ms = value_as_int(obj.get(key))
            if ms is not None and ms > 0:
                return ms
        for key in ("expirationTimerSeconds", "expireTimerSeconds", "expiresInSeconds", "timerSeconds", "expireTimer"):
            seconds = value_as_int(obj.get(key))
            if seconds is not None and seconds > 0:
                return seconds * 1000

        timer = find_first_key(obj, {"disappearingMessagesTimer"})
        if isinstance(timer, dict):
            for key in ("expiresInMs", "expireTimerMs", "expirationTimerMs", "timerMs"):
                ms = value_as_int(timer.get(key))
                if ms is not None and ms > 0:
                    return ms
            for key in ("disappearingMessagesDuration", "expiresInSeconds", "expireTimer", "expirationTimer", "timerSeconds"):
                seconds = value_as_int(timer.get(key))
                if seconds is not None and seconds > 0:
                    return seconds * 1000
    return None



def author_display_name(
    author_id: Optional[str],
    chat_id: str,
    chat_title: str,
    recipient_lookup: Dict[str, Tuple[str, Dict[str, Any]]],
    own_values: set[str],
) -> str:
    if value_matches_any(author_id, own_values):
        return "You"

    if author_id:
        for value in normalize_match_values(author_id):
            hit = recipient_lookup.get(value)
            if hit:
                rid, recipient = hit
                return display_name_from_recipient(recipient, None, fallback=chat_title or f"Recipient {rid}")


        if any(v in set(normalize_match_values(chat_id)) for v in normalize_match_values(author_id)):
            return chat_title or "Someone"

    return chat_title or "Someone"


def autodelete_display_info(
    item: Dict[str, Any],
    chat_id: str,
    chat_title: str,
    recipient_lookup: Dict[str, Tuple[str, Dict[str, Any]]],
    own_values: set[str],
) -> Dict[str, Any]:
    change = extract_expiration_timer_change(item) or {}
    ms = expiration_timer_ms(change)
    enabled = ms is not None and ms > 0
    author_id = as_str_id(item.get("authorId")) or as_str_id(find_first_key(item, {"authorId"}))
    actor = author_display_name(author_id, chat_id, chat_title, recipient_lookup, own_values)

    if enabled:
        duration = format_duration_ms(ms)
        text = f"{actor} set the disappearing message time to {duration}."
    else:
        text = f"{actor} turned off disappearing messages."

    return {
        "text": text,
        "enabled": enabled,
        "durationMs": ms or 0,
    }


def group_creation_display_info(
    item: Dict[str, Any],
    chat_id: str,
    chat_title: str,
    recipient_lookup: Dict[str, Tuple[str, Dict[str, Any]]],
    own_values: set[str],
) -> Dict[str, Any]:
    author_id = as_str_id(item.get("authorId")) or as_str_id(find_first_key(item, {"authorId"}))
    actor = author_display_name(author_id, chat_id, chat_title, recipient_lookup, own_values)
    if actor == "You":
        text = "You created the group."
    else:
        text = f"{actor} created the group."
    return {"text": text, "actor": actor}


GROUP_UPDATE_KEYS = {
    "groupCreationUpdate",
    "groupMemberRemovedUpdate",
    "groupMemberAddedUpdate",
    "groupAnnouncementOnlyChangeUpdate",
    "groupMemberLabelAccessLevelChangeUpdate",
    "groupAttributesAccessLevelChangeUpdate",
    "groupMembershipAccessLevelChangeUpdate",
    "groupInviteLinkEnabledUpdate",
    "groupInviteLinkAdminApprovalUpdate",
    "groupAdminStatusUpdate",
    "groupDescriptionUpdate",
    "groupNameUpdate",
    "groupAvatarUpdate",
}

GROUP_UPDATE_DEFAULT_ICON = "megaphone.png"
GROUP_UPDATE_ICON_BY_TYPE = {
    "groupCreationUpdate": "people.png",
    "groupMemberRemovedUpdate": "minus-person.png",
    "groupMemberAddedUpdate": "plus-person.png",
    "groupAnnouncementOnlyChangeUpdate": "megaphone.png",
    "groupMemberLabelAccessLevelChangeUpdate": "megaphone.png",
    "groupAttributesAccessLevelChangeUpdate": "megaphone.png",
    "groupMembershipAccessLevelChangeUpdate": "megaphone.png",
    "groupInviteLinkEnabledUpdate": "megaphone.png",
    "groupInviteLinkAdminApprovalUpdate": "megaphone.png",
    "groupAdminStatusUpdate": "megaphone.png",
    "groupDescriptionUpdate": "pencil.png",
    "groupNameUpdate": "pencil.png",
    "groupAvatarUpdate": "media.png",
}


def extract_group_change_update_entries(item: Dict[str, Any]) -> List[Tuple[str, Dict[str, Any]]]:

    entries: List[Tuple[str, Dict[str, Any]]] = []
    update = item.get("updateMessage")
    if isinstance(update, dict):
        group_change = update.get("groupChange")
        if isinstance(group_change, dict):
            updates = group_change.get("updates")
            if isinstance(updates, list):
                for entry in updates:
                    if not isinstance(entry, dict):
                        continue
                    for update_type, payload in entry.items():
                        if update_type not in GROUP_UPDATE_KEYS:
                            continue
                        entries.append((update_type, payload if isinstance(payload, dict) else {}))

    if entries:
        return entries

    for update_type in GROUP_UPDATE_KEYS:
        found = find_first_key(item, {update_type})
        if isinstance(found, dict):
            entries.append((update_type, found))
    return entries



def item_author_id(item: Dict[str, Any]) -> Optional[str]:
    return as_str_id(item.get("authorId")) or as_str_id(find_first_key(item, {"authorId"}))


def group_update_actor_id(update_type: str, payload: Dict[str, Any], item: Dict[str, Any]) -> Optional[str]:
    keys_by_type = {
        "groupMemberRemovedUpdate": ("removerAci", "updaterAci"),
    }
    candidate_keys = keys_by_type.get(update_type, ("updaterAci", "editorAci", "removerAci"))
    actor_id = first_scalar_from_keys(payload, candidate_keys)
    if actor_id:
        return actor_id
    return item_author_id(item)


def participant_display_from_id(
    raw_id: Optional[str],
    chat_id: str,
    chat_title: str,
    recipient_lookup: Dict[str, Tuple[str, Dict[str, Any]]],
    own_values: set[str],
    fallback: str = "this member",
    own_label: str = "You",
) -> str:
    if raw_id and value_matches_any(raw_id, own_values):
        return own_label
    if raw_id:
        for value in normalize_match_values(raw_id):
            hit = recipient_lookup.get(value)
            if hit:
                rid, recipient = hit
                return display_name_from_recipient(recipient, None, fallback=f"Recipient {rid}")
    return fallback


def group_update_actor_display(
    update_type: str,
    payload: Dict[str, Any],
    item: Dict[str, Any],
    chat_id: str,
    chat_title: str,
    recipient_lookup: Dict[str, Tuple[str, Dict[str, Any]]],
    own_values: set[str],
) -> str:

    payload_actor_id = group_update_actor_id(update_type, payload, item)
    actor = participant_display_from_id(
        payload_actor_id,
        chat_id,
        chat_title,
        recipient_lookup,
        own_values,
        fallback="",
        own_label="You",
    )
    if actor:
        return actor

    author_id = item_author_id(item)
    if author_id and author_id != payload_actor_id:
        actor = participant_display_from_id(
            author_id,
            chat_id,
            chat_title,
            recipient_lookup,
            own_values,
            fallback="",
            own_label="You",
        )
        if actor:
            return actor

    if extract_direction(item) == "outgoing":
        return "You"

    return "Someone"


def group_update_access_level_label(raw: Any) -> str:
    s = str(raw or "").strip().upper()
    if s in {"ADMINISTRATOR", "ADMIN", "OWNER", "ONLY_ADMINS"}:
        return "Only admins"
    if s in {"MEMBER", "MEMBERS", "ALL", "ALL_MEMBERS", "ANY"}:
        return "All members"
    cleaned = clean_text(raw) if isinstance(raw, str) else ""
    return cleaned or "All members"


def group_avatar_update_removed(payload: Dict[str, Any]) -> bool:
    trueish_keys = {
        "removed",
        "isRemoved",
        "wasRemoved",
        "avatarRemoved",
        "wasAvatarRemoved",
        "removedAvatar",
        "delete",
        "deleted",
        "isDeleted",
        "isRemoval",
    }
    for key in trueish_keys:
        value = payload.get(key)
        if value is True:
            return True
        if isinstance(value, str) and value.strip().lower() in {"true", "yes", "removed", "delete", "deleted"}:
            return True
    for key in ("newAvatar", "avatar", "avatarPath", "avatarFile"):
        if key in payload and not payload.get(key):
            return True
    return False



def group_update_display_infos(
    item: Dict[str, Any],
    chat_id: str,
    chat_title: str,
    recipient_lookup: Dict[str, Tuple[str, Dict[str, Any]]],
    own_values: set[str],
    direct_chat_by_value: Optional[Dict[str, str]] = None,
) -> List[Dict[str, Any]]:
    infos: List[Dict[str, Any]] = []
    direct_chat_by_value = direct_chat_by_value or {}
    for update_type, payload in extract_group_change_update_entries(item):
        actor_id = group_update_actor_id(update_type, payload, item) or item_author_id(item) or ""
        actor = group_update_actor_display(
            update_type,
            payload,
            item,
            chat_id,
            chat_title,
            recipient_lookup,
            own_values,
        )
        actor_chat_id = direct_chat_id_for_participant(actor_id, direct_chat_by_value, own_values)
        target_id = ""
        target = ""
        icon = GROUP_UPDATE_ICON_BY_TYPE.get(update_type, GROUP_UPDATE_DEFAULT_ICON)
        description = ""

        if update_type == "groupCreationUpdate":
            text = f"{actor} created the group."

        elif update_type == "groupMemberRemovedUpdate":
            target_id = first_scalar_from_keys(payload, ("removedAci", "removedMemberAci", "memberAci")) or ""
            target = participant_display_from_id(target_id, chat_id, chat_title, recipient_lookup, own_values, own_label="you")
            text = f"{actor} removed {target}."

        elif update_type == "groupMemberAddedUpdate":
            target_id = first_scalar_from_keys(payload, ("newMemberAci", "addedAci", "memberAci")) or ""
            target = participant_display_from_id(target_id, chat_id, chat_title, recipient_lookup, own_values, own_label="you")
            text = f"{actor} added {target}."

        elif update_type == "groupAnnouncementOnlyChangeUpdate":
            announcement_only = payload.get("isAnnouncementOnly") is True
            if announcement_only:
                text = f"{actor} changed the group settings to only allow admins to send messages."
            else:
                text = f"{actor} changed the group settings to allow all members to send messages."

        elif update_type == "groupMemberLabelAccessLevelChangeUpdate":
            level = group_update_access_level_label(payload.get("accessLevel"))
            text = f"{actor} changed who can add member labels to \"{level}\"."

        elif update_type == "groupAttributesAccessLevelChangeUpdate":
            level = group_update_access_level_label(payload.get("accessLevel"))
            text = f"{actor} changed who can edit group info to \"{level}\"."

        elif update_type == "groupMembershipAccessLevelChangeUpdate":
            level = group_update_access_level_label(payload.get("accessLevel"))
            text = f"{actor} changed who can edit group membership to \"{level}\"."

        elif update_type == "groupInviteLinkEnabledUpdate":
            explicitly_disabled = payload.get("isEnabled") is False or payload.get("enabled") is False
            if explicitly_disabled:
                text = f"{actor} turned off the group link."
            else:
                text = f"{actor} turned on the group link with admin approval disabled."

        elif update_type == "groupInviteLinkAdminApprovalUpdate":
            requires_approval = payload.get("linkRequiresAdminApproval") is not False
            if requires_approval:
                text = f"{actor} enabled admin approval for the group link."
            else:
                text = f"{actor} disabled admin approval for the group link."

        elif update_type == "groupAdminStatusUpdate":
            target_id = first_scalar_from_keys(payload, ("memberAci", "aci", "updatedMemberAci")) or ""
            target = participant_display_from_id(target_id, chat_id, chat_title, recipient_lookup, own_values, own_label="you")
            if payload.get("wasAdminStatusGranted") is True:
                text = f"{actor} made {target} an admin."
            else:
                text = f"{actor} revoked admin privileges from {target}."

        elif update_type == "groupDescriptionUpdate":
            description = clean_text(payload.get("newDescription"))
            if "newDescription" in payload and not description:
                text = f"{actor} removed the group description."
            else:
                text = f"{actor} changed the group description."

        elif update_type == "groupNameUpdate":
            new_name = clean_text(payload.get("newGroupName")) or clean_text(payload.get("newName")) or clean_text(payload.get("newTitle"))
            text = f"{actor} changed the group name to \"{new_name}\"." if new_name else f"{actor} changed the group name."

        elif update_type == "groupAvatarUpdate":
            if group_avatar_update_removed(payload):
                text = f"{actor} removed the group avatar."
            else:
                text = f"{actor} changed the group avatar."

        else:
            text = f"{actor} updated the group."

        target_chat_id = direct_chat_id_for_participant(target_id, direct_chat_by_value, own_values)
        infos.append({
            "type": update_type,
            "icon": icon,
            "text": text,
            "actor": actor,
            "actorId": actor_id,
            "actorChatId": actor_chat_id,
            "target": target,
            "targetId": target_id,
            "targetChatId": target_chat_id,
            "description": description,
        })
    return infos


def message_date_summary(messages_by_chat: Dict[str, List[Dict[str, Any]]]) -> Dict[str, Any]:
    timestamps = [
        int(m.get("ts") or 0)
        for messages in messages_by_chat.values()
        for m in messages
        if int(m.get("ts") or 0) > 0
    ]
    first_ts = min(timestamps) if timestamps else 0
    last_ts = max(timestamps) if timestamps else 0
    return {
        "firstMessageTimestamp": first_ts,
        "lastMessageTimestamp": last_ts,
        "firstMessageDateText": date_full(first_ts) if first_ts else "N/A",
        "lastMessageDateText": date_full(last_ts) if last_ts else "N/A",
    }



def extract_revisions(item: Dict[str, Any]) -> List[Dict[str, Any]]:
    revisions = item.get("revisions")
    if isinstance(revisions, list):
        return [r for r in revisions if isinstance(r, dict)]
    return []


def has_revisions(item: Dict[str, Any]) -> bool:
    return bool(extract_revisions(item))


def extract_revision_original_timestamp(item: Dict[str, Any]) -> int:
    revisions = extract_revisions(item)
    if not revisions:
        return 0
    return extract_timestamp(revisions[0]) or 0


def extract_revision_latest_timestamp(item: Dict[str, Any]) -> int:
    revisions = extract_revisions(item)
    candidates = [extract_timestamp(item) or 0]
    candidates.extend(extract_timestamp(rev) or 0 for rev in revisions)
    return max(candidates) if candidates else 0


EDIT_TARGET_TIMESTAMP_KEYS = {
    "targetSentTimestamp",
    "targetTimestamp",
    "targetDateSent",
    "targetSentAt",
    "originalSentTimestamp",
    "originalTimestamp",
    "originalDateSent",
}

EDIT_TIMESTAMP_KEYS = {
    "editMessageTimestamp",
    "editTimestamp",
    "editedAt",
    "dateEdited",
}


def extract_edit_message_update(item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    update = item.get("updateMessage")
    if isinstance(update, dict):
        edit = update.get("editMessage")
        if isinstance(edit, dict):
            return edit
    edit = item.get("editMessage")
    if isinstance(edit, dict):
        return edit
    found = find_first_key(item, {"editMessage"})
    return found if isinstance(found, dict) else None


def extract_edit_target_timestamp(item: Dict[str, Any]) -> int:
    edit = extract_edit_message_update(item)
    if not isinstance(edit, dict):
        return 0
    for key in EDIT_TARGET_TIMESTAMP_KEYS:
        ts = parse_ts(edit.get(key))
        if ts:
            return ts
    for key in EDIT_TARGET_TIMESTAMP_KEYS:
        ts = parse_ts(find_first_key(edit, {key}))
        if ts:
            return ts
    return 0


def extract_edit_timestamp(item: Dict[str, Any]) -> int:
    edit = extract_edit_message_update(item)
    for obj in (edit, item):
        if not isinstance(obj, dict):
            continue
        for key in EDIT_TIMESTAMP_KEYS:
            ts = parse_ts(obj.get(key))
            if ts:
                return ts
        for key in EDIT_TIMESTAMP_KEYS:
            ts = parse_ts(find_first_key(obj, {key}))
            if ts:
                return ts
    return extract_timestamp(item) or 0


def message_has_edit_history(item: Dict[str, Any]) -> bool:
    if has_revisions(item):
        return True
    history = find_first_key(item, {"editHistory"})
    if isinstance(history, list) and history:
        return True
    if extract_edit_message_update(item):
        return True
    for key in EDIT_TIMESTAMP_KEYS:
        if parse_ts(find_first_key(item, {key})):
            return True
    return False


def edit_history_entry_from_raw(obj: Dict[str, Any], fallback_ts: int = 0) -> Dict[str, Any]:
    ts = extract_timestamp(obj) or fallback_ts or 0
    text = choose_message_text(obj)
    return {
        "text": text,
        "bodyRanges": extract_body_ranges(obj),
        "ts": int(ts or 0),
        "date": date_sep(ts) if ts else "",
        "time": time_short(ts) if ts else "",
        "attachments": [],
    }


def dedupe_edit_history_entries(entries: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    seen: set[Tuple[str, int]] = set()
    for entry in entries:
        text_value = clean_text(entry.get("text"))
        ts_value = int(entry.get("ts") or 0)
        attachments = entry.get("attachments") if isinstance(entry.get("attachments"), list) else []
        if not text_value and not attachments:
            continue
        key = (text_value, ts_value)
        if key in seen:
            continue
        seen.add(key)
        out.append({
            "text": text_value,
            "bodyRanges": entry.get("bodyRanges") if isinstance(entry.get("bodyRanges"), list) else [],
            "ts": ts_value,
            "date": clean_text(entry.get("date")) or (date_sep(ts_value) if ts_value else ""),
            "time": clean_text(entry.get("time")) or (time_short(ts_value) if ts_value else ""),
            "attachments": attachments,
        })
    return out


def build_edit_history(item: Dict[str, Any]) -> List[Dict[str, Any]]:
    entries: List[Dict[str, Any]] = []
    for rev in extract_revisions(item):
        entries.append(edit_history_entry_from_raw(rev))

    raw_history = find_first_key(item, {"editHistory"})
    if isinstance(raw_history, list):
        for entry in raw_history:
            if isinstance(entry, dict):
                entries.append(edit_history_entry_from_raw(entry))

    return dedupe_edit_history_entries(entries)


def edit_history_entry_from_message_model(msg: Dict[str, Any]) -> Dict[str, Any]:
    ts = int(msg.get("ts") or 0)
    return {
        "text": clean_text(msg.get("text")),
        "bodyRanges": msg.get("bodyRanges") if isinstance(msg.get("bodyRanges"), list) else [],
        "ts": ts,
        "date": clean_text(msg.get("date")) or (date_sep(ts) if ts else ""),
        "time": clean_text(msg.get("time")) or (time_short(ts) if ts else ""),
        "attachments": msg.get("attachments") if isinstance(msg.get("attachments"), list) else [],
    }


def edited_message_key(m: Dict[str, Any]) -> Tuple[str, str, str, int]:
    return (
        str(m.get("chatId") or ""),
        str(m.get("authorId") or ""),
        str(m.get("direction") or ""),
        int(m.get("editTargetTs") or m.get("ts") or 0),
    )


def coalesce_edited_messages(messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if not messages:
        return messages

    best_edit_by_key: Dict[Tuple[str, str, str, int], Dict[str, Any]] = {}
    for msg in messages:
        if not msg.get("edited") or not int(msg.get("editTargetTs") or 0):
            continue
        key = edited_message_key(msg)
        previous = best_edit_by_key.get(key)
        if previous is None or (int(msg.get("editTimestamp") or 0), int(msg.get("line") or 0)) >= (int(previous.get("editTimestamp") or 0), int(previous.get("line") or 0)):
            best_edit_by_key[key] = msg

    if not best_edit_by_key:
        return messages

    out: List[Dict[str, Any]] = []
    emitted_edit_keys: set[Tuple[str, str, str, int]] = set()
    for msg in messages:
        key = edited_message_key(msg)
        replacement = best_edit_by_key.get(key)
        if replacement is not None:
            if key in emitted_edit_keys:
                continue
            emitted_edit_keys.add(key)


            original_line = int(msg.get("line") or replacement.get("line") or 0)
            replacement_line = int(replacement.get("line") or original_line or 0)
            original_entry = edit_history_entry_from_message_model(msg)
            replacement_history = replacement.get("editHistory") if isinstance(replacement.get("editHistory"), list) else []
            msg = {
                **replacement,
                "ts": int(replacement.get("editTargetTs") or replacement.get("ts") or 0),
                "line": min(original_line or replacement_line, replacement_line or original_line),
                "edited": True,
                "editHistory": dedupe_edit_history_entries([original_entry, *replacement_history]),
            }
        out.append(msg)
    return out



def preview_text(msg: Optional[Dict[str, Any]]) -> str:
    if not msg:
        return ""
    if msg.get("kind") == "call":
        return msg.get("text", "Call")[:140]
    if msg.get("kind") == "sticker":
        emoji = clean_text(msg.get("stickerEmoji"))
        return f"Sticker {emoji}".strip()[:180]
    text = clean_text(msg.get("text") or "")
    if not text and msg.get("attachments"):
        text = "Attachment"
    text = re.sub(r"\s+", " ", text).strip()
    return text[:180]


def call_sidebar_label(list_label: str) -> str:
    return "Outgoing" if list_label == "Unanswered" else list_label


def call_sidebar_text(display_label: str, short_date: str, count: int = 1) -> str:
    prefix = f"({count}) " if count > 1 else ""
    if short_date == "N/A":
        return f"{prefix}{display_label}".strip()
    return f"{prefix}{display_label} ‧ {short_date}"


def call_group_key(call: Dict[str, Any]) -> Tuple[str, str, str, str, str]:
    return (
        str(call.get("chatId") or ""),
        str(call.get("callListLabel") or ""),
        str(call.get("callState") or ""),
        str(call.get("callDirection") or ""),
        str(call.get("callType") or ""),
    )


def collect_calls(chat_infos: List[Dict[str, Any]], messages_by_chat: Dict[str, List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    title_by_id = {c["id"]: c["title"] for c in chat_infos}
    calls: List[Dict[str, Any]] = []
    for cid, msgs in messages_by_chat.items():
        for m in msgs:
            if m.get("kind") == "call":
                ts = int(m.get("ts") or 0)
                list_label = str(m.get("callListLabel") or "Call")
                display_label = call_sidebar_label(list_label)
                short_date = sidebar_date(ts)
                calls.append({
                    "chatId": cid,
                    "title": title_by_id.get(cid, cid),
                    "ts": ts,
                    "date": m.get("date"),
                    "shortDate": short_date,
                    "text": m.get("text"),
                    "callListLabel": list_label,
                    "callSidebarLabel": display_label,
                    "callListText": call_sidebar_text(display_label, short_date, 1),
                    "callState": m.get("callState", ""),
                    "callDirection": m.get("callDirection", ""),
                    "callType": m.get("callType", ""),
                    "callAccepted": bool(m.get("callAccepted", False)),
                    "callCount": 1,
                })

    calls.sort(key=lambda c: c.get("ts") or 0, reverse=True)

    grouped: List[Dict[str, Any]] = []
    active: Optional[Dict[str, Any]] = None
    active_key: Optional[Tuple[str, str, str, str, str]] = None
    active_oldest_ts = 0
    group_window_seconds = 15 * 60

    for call in calls:
        key = call_group_key(call)
        ts = int(call.get("ts") or 0)
        if (
            active is not None
            and active_key == key
            and int(active.get("ts") or 0)
            and ts
            and abs(int(active.get("ts") or 0) - ts) <= group_window_seconds
        ):
            active["callCount"] = int(active.get("callCount") or 1) + 1
            active["groupedCallTimestamps"] = [*active.get("groupedCallTimestamps", []), ts]
            active_oldest_ts = min(active_oldest_ts, ts)
            active["callListText"] = call_sidebar_text(
                str(active.get("callSidebarLabel") or active.get("callListLabel") or "Call"),
                str(active.get("shortDate") or "N/A"),
                int(active.get("callCount") or 1),
            )
            continue

        active = {**call, "groupedCallTimestamps": [ts] if ts else []}
        active_key = key
        active_oldest_ts = ts
        grouped.append(active)

    return grouped
