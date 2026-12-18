"""Recipients components of Signal Export Beautifier."""
from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter
from typing import Any
from typing import Dict
from typing import Iterable
from typing import List
from typing import Optional
from typing import Sequence
from typing import Tuple

from .common import (
    as_str_id,
    clean_text,
    date_full,
    extract_timestamp,
    find_all_dicts_with_keys,
    find_first_key,
    first_scalar_from_keys,
    format_duration_ms,
    learned_profile_username,
    looks_like_hash_or_path,
    parse_ts,
    short_hash_text,
    time_short,
    value_as_int,
)
from .config import (
    BuildOptions,
)
from .constants import (
    OWNER_ABOUT_KEYS,
    SENSITIVE_FIELDS,
    SENSITIVE_PATH_HINTS,
)
from .importers import (
    get_record_id,
)
from .models import (
    ParseResult,
)


RECIPIENT_MATCH_KEYS = {
    "id",
    "uuid",
    "aci",
    "pni",
    "serviceId",
    "recipientId",
    "recipient_id",
    "threadRecipientId",
    "conversationId",
    "phoneNumber",
    "e164",
    "number",
}

CHAT_RECIPIENT_KEYS = {
    "recipientId",
    "recipient_id",
    "threadRecipientId",
    "conversationId",
    "serviceId",
    "aci",
    "pni",
    "e164",
    "phoneNumber",
}

MESSAGE_PARTICIPANT_KEYS = {
    "authorId",
    "senderId",
    "sourceId",
    "sourceServiceId",
    "sourceUuid",
    "fromId",
    "from",
    "recipientId",
    "destinationId",
    "destinationServiceId",
    "toId",
    "to",
    "aci",
    "pni",
    "serviceId",
    "phoneNumber",
    "e164",
}

GROUP_TITLE_KEYS = {
    "title",
    "name",
    "displayName",
    "groupName",
}

NICKNAME_KEYS = {
    "nickname",
    "nicknameName",
    "nicknameDisplayName",
    "nicknameGivenName",
    "nicknameFamilyName",
    "localName",
    "customName",
    "alias",
}

CONTACT_NAME_KEYS = {
    "name",
    "displayName",
    "contactName",
    "systemName",
    "systemDisplayName",
    "systemNickname",
    "systemGivenName",
    "systemFamilyName",
    "givenName",
    "familyName",
    "firstName",
    "lastName",
}

PROFILE_NAME_KEYS = {
    "profileName",
    "profileDisplayName",
    "profileGivenName",
    "profileFamilyName",
}

USERNAME_KEYS = {
    "username",
    "usernameLink",
    "usernameLinkHandle",
}

PHONE_NAME_KEYS = {
    "phoneNumber",
    "e164",
    "number",
}

NAME_PART_PAIRS = (
    ("nicknameGivenName", "nicknameFamilyName"),
    ("systemGivenName", "systemFamilyName"),
    ("contactGivenName", "contactFamilyName"),
    ("profileGivenName", "profileFamilyName"),
    ("givenName", "familyName"),
    ("firstName", "lastName"),
)

NICKNAME_PART_PAIRS = (
    ("given", "family"),
    ("givenName", "familyName"),
    ("firstName", "lastName"),
    ("nicknameGivenName", "nicknameFamilyName"),
)

NICKNAME_VALUE_KEYS = {
    "nickname",
    "name",
    "displayName",
    "value",
    "given",
    "family",
    "givenName",
    "familyName",
    "firstName",
    "lastName",
}


AVATAR_COLOR_PALETTE: Dict[str, Tuple[str, str]] = {
    "A100": ("#e3e3fe", "#3838f5"),
    "A110": ("#dde7fc", "#1251d3"),
    "A120": ("#d8e8f0", "#086da0"),
    "A130": ("#cde4cd", "#067906"),
    "A140": ("#eae0fd", "#661aff"),
    "A150": ("#f5e3fe", "#9f00f0"),
    "A160": ("#f6d8ec", "#b8057c"),
    "A170": ("#f5d7d7", "#be0404"),
    "A180": ("#fef5d0", "#836b01"),
    "A190": ("#eae6d5", "#7d6f40"),
    "A200": ("#d2d2dc", "#4f4f6d"),
    "A210": ("#d7d7d9", "#5c5c5c"),
}
SUPPORTED_AVATAR_COLOR_KEYS = frozenset(AVATAR_COLOR_PALETTE.keys())
DEFAULT_AVATAR_COLOR_KEY = "A200"
DEFAULT_AVATAR_COLORS: Tuple[str, str] = AVATAR_COLOR_PALETTE[DEFAULT_AVATAR_COLOR_KEY]

NOTE_TO_SELF_TITLE = "Note to Self"
RESOURCE_IMAGES_ROOT = "resources/images"
RESOURCE_ICONS_ROOT = f"{RESOURCE_IMAGES_ROOT}/icons"
RESOURCE_AVATARS_ROOT = f"{RESOURCE_IMAGES_ROOT}/avatars"
NOTE_TO_SELF_AVATAR_DATA_URL = f"{RESOURCE_AVATARS_ROOT}/note-to-self.png"
GROUP_AVATAR_FILENAME_TEMPLATE = "default-group-{color_key}.png"


def normalize_match_values(value: Any) -> List[str]:
    if value is None or isinstance(value, bool):
        return []
    if isinstance(value, (int, float)):
        raw = str(int(value))
    elif isinstance(value, str):
        raw = value.strip()
    else:
        return []
    if not raw:
        return []

    variants = {raw}
    lower = raw.lower()
    variants.add(lower)

    digits = re.sub(r"\D+", "", raw)
    if digits and len(digits) >= 7:
        variants.add(digits)
        variants.add("+" + digits)

    if re.fullmatch(r"[0-9a-fA-F-]{32,40}", raw):
        variants.add(raw.lower())

    return [v for v in variants if v]


def collect_strings_for_keys(obj: Any, keys: set[str], depth: int = 0, max_depth: int = 8) -> List[str]:
    out: List[str] = []
    if depth > max_depth:
        return out
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in keys:
                if isinstance(v, (str, int, float)) and not isinstance(v, bool):
                    out.append(str(v))
                elif isinstance(v, dict):

                    nested_id = get_record_id(v)
                    if nested_id:
                        out.append(nested_id)
            if isinstance(v, (dict, list)):
                out.extend(collect_strings_for_keys(v, keys, depth + 1, max_depth))
    elif isinstance(obj, list):
        for v in obj:
            out.extend(collect_strings_for_keys(v, keys, depth + 1, max_depth))
    return out


def build_recipient_lookup(recipients: Dict[str, Dict[str, Any]]) -> Dict[str, Tuple[str, Dict[str, Any]]]:
    lookup: Dict[str, Tuple[str, Dict[str, Any]]] = {}
    for rid, recipient in recipients.items():
        raw_values: List[Any] = [rid]
        raw_values.extend(collect_strings_for_keys(recipient, RECIPIENT_MATCH_KEYS, max_depth=6))
        for raw in raw_values:
            for key in normalize_match_values(raw):
                lookup.setdefault(key, (rid, recipient))
    return lookup


def account_match_values(account: Optional[Dict[str, Any]]) -> set[str]:
    values: set[str] = set()
    if not isinstance(account, dict):
        return values
    for raw in collect_strings_for_keys(account, RECIPIENT_MATCH_KEYS | MESSAGE_PARTICIPANT_KEYS, max_depth=6):
        values.update(normalize_match_values(raw))
    return values


def own_match_values(account: Optional[Dict[str, Any]], recipients: Dict[str, Dict[str, Any]]) -> set[str]:
    values = account_match_values(account)
    for rid, recipient in recipients.items():
        if not is_self_recipient(recipient):
            continue
        raw_values: List[Any] = [rid]
        raw_values.extend(collect_strings_for_keys(recipient, RECIPIENT_MATCH_KEYS | MESSAGE_PARTICIPANT_KEYS, max_depth=6))
        for raw in raw_values:
            values.update(normalize_match_values(raw))
    return values


def value_matches_any(raw: Any, values: set[str]) -> bool:
    if raw is None or not values:
        return False
    return any(v in values for v in normalize_match_values(raw))


def chat_to_recipient_id(chat: Dict[str, Any]) -> Optional[str]:
    for key in ("recipientId", "recipient_id", "threadRecipientId", "conversationId"):
        v = as_str_id(chat.get(key))
        if v:
            return v
    return as_str_id(find_first_key(chat, {"recipientId", "recipient_id", "threadRecipientId", "conversationId"}))


def candidate_chat_recipient_values(chat_id: str, chat: Dict[str, Any]) -> List[str]:
    values: List[str] = [chat_id]
    direct = chat_to_recipient_id(chat)
    if direct:
        values.append(direct)

    for key in CHAT_RECIPIENT_KEYS:
        v = chat.get(key)
        if isinstance(v, (str, int)) and not isinstance(v, bool):
            values.append(str(v))
        elif isinstance(v, dict):
            nested_id = get_record_id(v)
            if nested_id:
                values.append(nested_id)

    values.extend(collect_strings_for_keys(chat, CHAT_RECIPIENT_KEYS, max_depth=5))

    deduped: List[str] = []
    seen: set[str] = set()
    for value in values:
        for norm_value in normalize_match_values(value):
            if norm_value not in seen:
                seen.add(norm_value)
                deduped.append(norm_value)
    return deduped


def resolve_chat_recipient(
    chat_id: str,
    chat: Dict[str, Any],
    recipient_lookup: Dict[str, Tuple[str, Dict[str, Any]]],
    raw_items: Optional[List[Dict[str, Any]]] = None,
    own_values: Optional[set[str]] = None,
) -> Tuple[Optional[str], Optional[Dict[str, Any]]]:
    for value in candidate_chat_recipient_values(chat_id, chat):
        hit = recipient_lookup.get(value)
        if hit:
            return hit

    if raw_items:
        own_values = own_values or set()
        counts: Counter = Counter()
        for item in raw_items[:300] + raw_items[-300:]:
            for raw in collect_strings_for_keys(item, MESSAGE_PARTICIPANT_KEYS, max_depth=5):
                for value in normalize_match_values(raw):
                    if value in own_values:
                        continue
                    if value in recipient_lookup:
                        counts[value] += 1
        if counts:
            value, _count = counts.most_common(1)[0]
            return recipient_lookup[value]

    return None, None


def looks_like_opaque_identifier(value: str) -> bool:
    s = value.strip()
    if not s:
        return True
    if looks_like_hash_or_path(s):
        return True
    if re.fullmatch(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", s):
        return True
    if re.fullmatch(r"[0-9a-fA-F]{24,}", s):
        return True
    if re.fullmatch(r"[A-Za-z0-9_-]{32,}", s):
        return True
    return False


def clean_display_name_candidate(value: Any, allow_phone: bool = False) -> str:
    if not isinstance(value, str):
        return ""
    s = clean_text(value)
    s = re.sub(r"\s+", " ", s).strip()
    if not s or len(s) > 160:
        return ""

    low = s.lower()
    if low in {"unknown", "none", "null", "n/a", "deleted account"}:
        return ""
    if re.fullmatch(r"chat\s+\d+", s, flags=re.IGNORECASE):
        return ""
    if re.fullmatch(r"\d+", s):
        return ""
    if looks_like_opaque_identifier(s):
        return ""

    if allow_phone:
        digits = re.sub(r"\D+", "", s)
        if digits and len(digits) >= 7:
            return s

    if re.fullmatch(r"\+?[\d\s().-]{7,}", s):
        return ""
    return s


def collect_joined_name_pairs(obj: Any, depth: int = 0, max_depth: int = 8) -> List[str]:
    out: List[str] = []
    if depth > max_depth:
        return out
    if isinstance(obj, dict):
        for left_key, right_key in NAME_PART_PAIRS:
            left = clean_display_name_candidate(obj.get(left_key))
            right = clean_display_name_candidate(obj.get(right_key))
            full = " ".join(part for part in (left, right) if part).strip()
            if full:
                out.append(full)
        for v in obj.values():
            if isinstance(v, (dict, list)):
                out.extend(collect_joined_name_pairs(v, depth + 1, max_depth))
    elif isinstance(obj, list):
        for v in obj:
            out.extend(collect_joined_name_pairs(v, depth + 1, max_depth))
    return out


def collect_signal_nickname_candidates(obj: Any, depth: int = 0, max_depth: int = 8) -> List[str]:
    out: List[str] = []
    if depth > max_depth:
        return out

    if isinstance(obj, dict):
        for k, v in obj.items():
            key_l = str(k).lower()
            if key_l == "nickname":
                if isinstance(v, str):
                    cleaned = clean_display_name_candidate(v)
                    if cleaned:
                        out.append(cleaned)
                elif isinstance(v, dict):

                    for left_key, right_key in NICKNAME_PART_PAIRS:
                        left = clean_display_name_candidate(v.get(left_key))
                        right = clean_display_name_candidate(v.get(right_key))
                        full = " ".join(part for part in (left, right) if part).strip()
                        if full:
                            out.append(full)

                    for value_key in ("displayName", "name", "value"):
                        cleaned = clean_display_name_candidate(v.get(value_key))
                        if cleaned:
                            out.append(cleaned)
                elif isinstance(v, list):
                    out.extend(collect_signal_nickname_candidates(v, depth + 1, max_depth))

            if k in {"nicknameName", "nicknameDisplayName", "localName", "customName", "alias"}:
                cleaned = clean_display_name_candidate(v)
                if cleaned:
                    out.append(cleaned)

            if isinstance(v, (dict, list)):
                out.extend(collect_signal_nickname_candidates(v, depth + 1, max_depth))

    elif isinstance(obj, list):
        for v in obj:
            out.extend(collect_signal_nickname_candidates(v, depth + 1, max_depth))

    return dedupe_preserve_order(out)


def collect_contact_notes(obj: Any, depth: int = 0, max_depth: int = 8) -> List[str]:
    out: List[str] = []
    if depth > max_depth:
        return out
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == "note":
                cleaned = clean_text(v) if isinstance(v, str) else ""
                cleaned = re.sub(r"\s+", " ", cleaned).strip()
                if cleaned:
                    out.append(cleaned[:500])
            if isinstance(v, (dict, list)):
                out.extend(collect_contact_notes(v, depth + 1, max_depth))
    elif isinstance(obj, list):
        for v in obj:
            out.extend(collect_contact_notes(v, depth + 1, max_depth))
    return dedupe_preserve_order(out)


def first_contact_note(recipient: Optional[Dict[str, Any]], chat: Optional[Dict[str, Any]]) -> str:
    for obj in (recipient, chat):
        notes = collect_contact_notes(obj)
        if notes:
            return notes[0]
    return ""


def collect_name_candidates(obj: Optional[Dict[str, Any]], keys: set[str], allow_phone: bool = False) -> List[str]:
    if not isinstance(obj, dict):
        return []
    out: List[str] = []
    for raw in collect_strings_for_keys(obj, keys, max_depth=8):
        cleaned = clean_display_name_candidate(raw, allow_phone=allow_phone)
        if cleaned:
            out.append(cleaned)
    return out


def dedupe_preserve_order(values: Sequence[str]) -> List[str]:
    out: List[str] = []
    seen: set[str] = set()
    for value in values:
        key = value.casefold()
        if key not in seen:
            seen.add(key)
            out.append(value)
    return out


def group_title_candidates(*objects: Optional[Dict[str, Any]]) -> List[str]:
    candidates: List[str] = []
    for obj in objects:
        if not isinstance(obj, dict):
            continue

        has_group_marker = is_group_record(obj) or any(str(k).lower().startswith("group") for k in obj.keys())

        if has_group_marker:
            for key in ("title", "name", "displayName", "groupName"):
                cleaned = clean_display_name_candidate(obj.get(key))
                if cleaned:
                    candidates.append(cleaned)

        for nested_key in ("group", "groupV2", "groupInfo", "groupContext", "conversation"):
            nested = obj.get(nested_key)
            if isinstance(nested, dict):
                candidates.extend(collect_name_candidates(nested, GROUP_TITLE_KEYS))

    return dedupe_preserve_order(candidates)


def is_self_recipient(recipient: Optional[Dict[str, Any]]) -> bool:
    if not isinstance(recipient, dict):
        return False
    self_value = recipient.get("self")
    return self_value is True or isinstance(self_value, dict)


def is_group_record(obj: Optional[Dict[str, Any]]) -> bool:
    if not isinstance(obj, dict):
        return False
    for key in ("group", "groupV2", "groupInfo", "groupContext"):
        value = obj.get(key)
        if isinstance(value, dict):
            return True
    return False


def is_group_chat_record(
    recipient: Optional[Dict[str, Any]],
    chat: Optional[Dict[str, Any]],
) -> bool:
    return is_group_record(recipient) or is_group_record(chat) or bool(group_title_candidates(recipient, chat))


def first_group_snapshot(*objects: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    for obj in objects:
        if not isinstance(obj, dict):
            continue
        for key in ("group", "groupV2", "groupInfo", "groupContext"):
            group = obj.get(key)
            if not isinstance(group, dict):
                continue
            snapshot = group.get("snapshot")
            if isinstance(snapshot, dict):
                return snapshot
            return group
    return {}


def group_member_counts(*objects: Optional[Dict[str, Any]]) -> Tuple[int, int]:
    snapshot = first_group_snapshot(*objects)
    members = snapshot.get("members") if isinstance(snapshot, dict) else None
    if not isinstance(members, list):
        return 0, 0
    total = 0
    admins = 0
    for member in members:
        if not isinstance(member, dict):
            continue
        total += 1
        role = str(member.get("role") or "").strip().upper()
        if role in {"ADMINISTRATOR", "ADMIN", "OWNER"}:
            admins += 1
    return total, admins


def group_description_text(*objects: Optional[Dict[str, Any]]) -> str:
    snapshot = first_group_snapshot(*objects)
    if not isinstance(snapshot, dict):
        return ""

    def clean_description_value(value: Any) -> str:
        if isinstance(value, str):
            cleaned = clean_text(value)
            return "" if looks_like_opaque_identifier(cleaned) else cleaned
        if isinstance(value, dict):
            for key in ("descriptionText", "groupDescriptionText", "description", "text", "body", "value", "displayText"):
                cleaned = clean_description_value(value.get(key))
                if cleaned:
                    return cleaned
        return ""

    for key in ("description", "groupDescription", "about", "note"):
        cleaned = clean_description_value(snapshot.get(key))
        if cleaned:
            return cleaned
    return ""

def group_announcements_only(*objects: Optional[Dict[str, Any]]) -> bool:
    snapshot = first_group_snapshot(*objects)
    if not isinstance(snapshot, dict):
        return False
    value = find_first_key(snapshot, {"announcementsOnly", "announcementOnly", "isAnnouncementOnly"})
    parsed = bool_or_none(value)
    return bool(parsed) if parsed is not None else False


def member_primary_id(member: Dict[str, Any]) -> str:
    return first_scalar_from_keys(member, ("userId", "aci", "pni", "serviceId", "recipientId", "recipient_id", "uuid", "phoneNumber", "e164")) or ""


def group_member_label_text(member: Dict[str, Any]) -> str:
    if not isinstance(member, dict):
        return ""

    def label_from_obj(value: Any) -> str:
        if isinstance(value, str):
            cleaned = clean_text(value)
            if cleaned and not looks_like_opaque_identifier(cleaned):
                return cleaned[:80]
            return ""
        if not isinstance(value, dict):
            return ""
        emoji = first_nonempty([clean_text(value.get(k)) for k in ("emoji", "symbol", "icon") if isinstance(value.get(k), str)])
        text = first_nonempty([clean_text(value.get(k)) for k in ("text", "title", "name", "label", "value", "displayName") if isinstance(value.get(k), str)])
        joined = " ".join(part for part in (emoji, text) if part).strip()
        return joined[:80] if joined and not looks_like_opaque_identifier(joined) else ""

    emoji = clean_text(member.get("labelEmoji")) if isinstance(member.get("labelEmoji"), str) else ""
    text = clean_text(member.get("labelString")) if isinstance(member.get("labelString"), str) else ""
    direct_label = " ".join(part for part in (emoji, text) if part).strip()
    if direct_label and not looks_like_opaque_identifier(direct_label):
        return direct_label[:80]

    for key in ("memberLabel", "groupMemberLabel", "label", "customLabel", "roleLabel"):
        if key in member:
            label = label_from_obj(member.get(key))
            if label:
                return label
    for found in find_all_dicts_with_keys(member, {"memberLabel", "groupMemberLabel", "label", "labelEmoji", "labelString"}):
        for key in ("memberLabel", "groupMemberLabel", "label"):
            if key in found:
                label = label_from_obj(found.get(key))
                if label:
                    return label
    return ""


def group_member_rows_for_profile(
    recipient: Optional[Dict[str, Any]],
    chat: Optional[Dict[str, Any]],
    recipient_lookup: Dict[str, Tuple[str, Dict[str, Any]]],
    own_values: set[str],
    direct_chat_by_value: Optional[Dict[str, str]] = None,
) -> List[Dict[str, Any]]:
    snapshot = first_group_snapshot(recipient, chat)
    members = snapshot.get("members") if isinstance(snapshot, dict) else None
    if not isinstance(members, list):
        return []
    direct_chat_by_value = direct_chat_by_value or {}
    owner_fallback_index: Optional[int] = None
    if own_values:
        for candidate_index, candidate_member in enumerate(members):
            if not isinstance(candidate_member, dict):
                continue
            candidate_values: set[str] = set()
            for raw in collect_strings_for_keys(candidate_member, {"userId", "aci", "pni", "serviceId", "recipientId", "recipient_id", "uuid", "phoneNumber", "e164"}, max_depth=4):
                candidate_values.update(normalize_match_values(raw))
            if candidate_values & own_values:
                owner_fallback_index = candidate_index
                break
    if owner_fallback_index is None:
        for candidate_index, candidate_member in enumerate(members):
            if isinstance(candidate_member, dict) and group_member_label_text(candidate_member):
                owner_fallback_index = candidate_index
                break
    out: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for index, member in enumerate(members):
        if not isinstance(member, dict):
            continue
        raw_id = member_primary_id(member)
        values: set[str] = set()
        for raw in collect_strings_for_keys(member, {"userId", "aci", "pni", "serviceId", "recipientId", "recipient_id", "uuid", "phoneNumber", "e164"}, max_depth=4):
            values.update(normalize_match_values(raw))
        if raw_id:
            values.update(normalize_match_values(raw_id))
        key = raw_id or f"member-{index}"
        if key in seen:
            continue
        seen.add(key)

        is_owner = bool(values & own_values) or index == owner_fallback_index
        role = group_member_role_label(member.get("role"))
        label = group_member_label_text(member)
        row: Dict[str, Any]
        if is_owner:
            row = {
                "id": "",
                "title": "You",
                "avatar": "",
                "avatarImage": NOTE_TO_SELF_AVATAR_DATA_URL,
                "avatarBg": DEFAULT_AVATAR_COLORS[0],
                "avatarFg": DEFAULT_AVATAR_COLORS[1],
                "role": role,
                "label": label,
                "isNoteToSelf": True,
                "isGroup": False,
            }
        else:
            hit: Optional[Tuple[str, Dict[str, Any]]] = None
            for value in values:
                if value in recipient_lookup:
                    hit = recipient_lookup[value]
                    break
            if hit:
                rid, member_recipient = hit
                member_title = display_name_from_recipient(member_recipient, None, fallback=f"Recipient {rid}")
                color_key = normalize_avatar_color_key(avatar_color_key_from_record(member_recipient, None))
                avatar_bg, avatar_fg = avatar_colors_from_key(color_key)
                row = {
                    "id": direct_chat_id_for_participant(raw_id, direct_chat_by_value, own_values),
                    "title": member_title,
                    "avatar": avatar_text_from_recipient(member_recipient, None, member_title),
                    "avatarImage": avatar_image_from_recipient(member_recipient, None),
                    "avatarBg": avatar_bg,
                    "avatarFg": avatar_fg,
                    "role": role,
                    "label": label,
                    "isNoteToSelf": False,
                    "isGroup": False,
                }
            else:
                member_title = first_nonempty(collect_signal_nickname_candidates(member) + collect_joined_name_pairs(member) + collect_name_candidates(member, CONTACT_NAME_KEYS) + collect_name_candidates(member, PHONE_NAME_KEYS, allow_phone=True)) or "Unknown member"
                row = {
                    "id": "",
                    "title": member_title,
                    "avatar": avatar_initial(member_title),
                    "avatarImage": "",
                    "avatarBg": DEFAULT_AVATAR_COLORS[0],
                    "avatarFg": DEFAULT_AVATAR_COLORS[1],
                    "role": role,
                    "label": label,
                    "isNoteToSelf": False,
                    "isGroup": False,
                }
        out.append(row)
    return out


def recipient_blocked_timestamp(recipient: Optional[Dict[str, Any]]) -> int:
    if not isinstance(recipient, dict):
        return 0
    for key in ("blockedTimestamp", "blockedAt", "blockTimestamp", "dateBlocked"):
        ts = parse_ts(find_first_key(recipient, {key}))
        if ts:
            return int(ts)
    return 0


def recipient_is_blocked(recipient: Optional[Dict[str, Any]]) -> bool:
    if not isinstance(recipient, dict):
        return False
    value = find_first_key(recipient, {"blocked"})
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() == "true"
    return False


def recipient_registration_info(recipient: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not isinstance(recipient, dict):
        return {"registered": True, "unregisteredTimestamp": 0}
    not_registered = find_first_key(recipient, {"notRegistered"})
    if isinstance(not_registered, dict):
        ts = parse_ts(not_registered.get("unregisteredTimestamp")) or parse_ts(find_first_key(not_registered, {"unregisteredTimestamp"})) or 0
        return {"registered": False, "unregisteredTimestamp": int(ts or 0)}
    if not_registered is True:
        return {"registered": False, "unregisteredTimestamp": 0}
    registered = find_first_key(recipient, {"registered"})
    if isinstance(registered, bool):
        return {"registered": bool(registered), "unregisteredTimestamp": 0}
    return {"registered": True, "unregisteredTimestamp": 0}


def display_name_from_recipient(recipient: Optional[Dict[str, Any]], chat: Optional[Dict[str, Any]], fallback: str) -> str:
    if is_self_recipient(recipient):
        return NOTE_TO_SELF_TITLE

    candidate_buckets: List[List[str]] = [
        group_title_candidates(recipient, chat),
        collect_signal_nickname_candidates(recipient),
        collect_signal_nickname_candidates(chat),
        collect_joined_name_pairs(recipient) + collect_name_candidates(recipient, NICKNAME_KEYS),
        collect_joined_name_pairs(chat) + collect_name_candidates(chat, NICKNAME_KEYS),
        collect_name_candidates(recipient, CONTACT_NAME_KEYS),
        collect_name_candidates(chat, CONTACT_NAME_KEYS),
        collect_name_candidates(recipient, PROFILE_NAME_KEYS),
        collect_name_candidates(chat, PROFILE_NAME_KEYS),
        collect_name_candidates(recipient, USERNAME_KEYS),
        collect_name_candidates(chat, USERNAME_KEYS),
        collect_name_candidates(recipient, PHONE_NAME_KEYS, allow_phone=True),
        collect_name_candidates(chat, PHONE_NAME_KEYS, allow_phone=True),
    ]

    for bucket in candidate_buckets:
        for candidate in dedupe_preserve_order(bucket):
            if candidate:
                return candidate

    return fallback


def first_visible_initial(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    text = value.strip()
    for ch in text:
        if ch.isalnum():
            return ch
    for ch in text:
        if ch.isspace() or ch in {"\u200d", "\ufe0e", "\ufe0f"}:
            continue
        if unicodedata.category(ch)[0] in {"C", "M"}:
            continue
        return ch
    return ""


def first_signal_nickname_parts(obj: Any, depth: int = 0, max_depth: int = 8) -> Optional[Tuple[str, str]]:
    if depth > max_depth:
        return None
    if isinstance(obj, dict):
        for key, value in obj.items():
            if str(key).lower() == "nickname" and isinstance(value, dict):
                for left_key, right_key in NICKNAME_PART_PAIRS:
                    given = clean_display_name_candidate(value.get(left_key))
                    family = clean_display_name_candidate(value.get(right_key))
                    if given or family:
                        return given, family


                for value_key in ("displayName", "name", "value"):
                    single = clean_display_name_candidate(value.get(value_key))
                    if single:
                        return single, ""
            if isinstance(value, (dict, list)):
                found = first_signal_nickname_parts(value, depth + 1, max_depth)
                if found:
                    return found
    elif isinstance(obj, list):
        for value in obj:
            found = first_signal_nickname_parts(value, depth + 1, max_depth)
            if found:
                return found
    return None


def normalize_avatar_color_key(key: str, fallback: str = DEFAULT_AVATAR_COLOR_KEY) -> str:
    k = str(key or "").strip().upper()
    return k if k in SUPPORTED_AVATAR_COLOR_KEYS else fallback


def group_avatar_data_url(record: Optional[Dict[str, Any]]) -> str:
    if not is_group_record(record):
        return ""
    color_key = normalize_avatar_color_key(avatar_color_key_from_record(record, None))
    return f"{RESOURCE_AVATARS_ROOT}/" + GROUP_AVATAR_FILENAME_TEMPLATE.format(color_key=color_key.lower())


def avatar_image_from_recipient(
    recipient: Optional[Dict[str, Any]],
    chat: Optional[Dict[str, Any]] = None,
) -> str:
    if is_self_recipient(recipient):
        return NOTE_TO_SELF_AVATAR_DATA_URL
    for obj in (recipient, chat):
        if is_group_record(obj):
            return group_avatar_data_url(obj)
    return ""


def avatar_text_from_recipient(
    recipient: Optional[Dict[str, Any]],
    chat: Optional[Dict[str, Any]],
    title: str,
) -> str:
    if is_self_recipient(recipient):
        return ""

    for obj in (recipient, chat):
        parts = first_signal_nickname_parts(obj)
        if parts:
            given, family = parts
            text = first_visible_initial(given) + first_visible_initial(family)
            if text:
                return text[:2]

    words = [w for w in re.split(r"\s+", clean_text(title)) if w]
    if len(words) >= 2:
        text = first_visible_initial(words[0]) + first_visible_initial(words[1])
        if text:
            return text[:2]
    single = first_visible_initial(title)
    return single or "?"


def avatar_color_key_from_record(
    recipient: Optional[Dict[str, Any]],
    chat: Optional[Dict[str, Any]],
) -> str:
    for obj in (recipient, chat):
        raw = find_first_key(obj, {"avatarColor"}) if isinstance(obj, dict) else None
        if isinstance(raw, str):
            key = raw.strip().upper()
            if key:
                return key
    return ""


def avatar_colors_from_key(key: str) -> Tuple[str, str]:
    return AVATAR_COLOR_PALETTE.get(normalize_avatar_color_key(key), DEFAULT_AVATAR_COLORS)


def avatar_initial(title: str) -> str:
    return avatar_text_from_recipient(None, None, title)


def pinned_order(chat: Dict[str, Any]) -> Optional[int]:
    raw = chat.get("pinnedOrder")
    if raw is None:
        raw = find_first_key(chat, {"pinnedOrder"})
    if isinstance(raw, bool) or raw is None:
        return None
    try:
        order = int(raw)
    except (TypeError, ValueError):
        return None
    if order <= 0:
        return None
    return order


def is_pinned(chat: Dict[str, Any]) -> bool:
    if pinned_order(chat) is not None:
        return True
    for key in ("pinned", "isPinned"):
        if chat.get(key) is True:
            return True
    raw = find_first_key(chat, {"pinned", "isPinned"})
    return raw is True


def iter_folder_member_values(value: Any) -> Iterable[Any]:
    if value is None or isinstance(value, bool):
        return
    if isinstance(value, (str, int, float)):
        yield value
        return
    if isinstance(value, dict):
        nested_id = get_record_id(value)
        if nested_id:
            yield nested_id
            return
        for nested in value.values():
            yield from iter_folder_member_values(nested)
        return
    if isinstance(value, list):
        for nested in value:
            yield from iter_folder_member_values(nested)


def chat_folder_display_name(folder: Dict[str, Any], fallback: str) -> str:
    name = clean_display_name_candidate(folder.get("name"))
    if name:
        return name
    for key in ("title", "displayName", "label"):
        name = clean_display_name_candidate(folder.get(key))
        if name:
            return name
    return fallback


def chat_folder_type(folder: Dict[str, Any]) -> str:
    raw = folder.get("folderType")
    if raw is None:
        raw = find_first_key(folder, {"folderType"})
    return str(raw or "").strip().upper()


def should_render_chat_folder(folder: Dict[str, Any]) -> bool:
    folder_type = chat_folder_type(folder)
    if folder_type == "ALL":
        return False

    explicit_members = chat_folder_included_recipient_values(folder)
    explicit_name = chat_folder_display_name(folder, fallback="")

    if (
        not explicit_name
        and not explicit_members
        and folder.get("includeAllIndividualChats") is True
        and folder.get("includeAllGroupChats") is True
    ):
        return False

    return bool(explicit_name or explicit_members)


def chat_folder_included_recipient_values(folder: Dict[str, Any]) -> List[Any]:
    values: List[Any] = []
    for key in ("includedRecipientIds", "includedRecipients", "recipientIds", "recipients"):
        if key in folder:
            values.extend(iter_folder_member_values(folder.get(key)))
    return values


def chat_folder_match_values(
    chat_id: str,
    chat: Dict[str, Any],
    rec_id: Optional[str],
    recipient: Optional[Dict[str, Any]],
) -> set[str]:

    values: set[str] = set(candidate_chat_recipient_values(chat_id, chat))
    for raw in (chat_id, rec_id):
        values.update(normalize_match_values(raw))
    if isinstance(recipient, dict):
        for raw in collect_strings_for_keys(recipient, RECIPIENT_MATCH_KEYS, max_depth=6):
            values.update(normalize_match_values(raw))
    return values



def direct_chat_id_for_participant(
    raw_id: Optional[str],
    direct_chat_by_value: Dict[str, str],
    own_values: set[str],
) -> str:

    if not raw_id or value_matches_any(raw_id, own_values):
        return ""
    for value in normalize_match_values(raw_id):
        chat_id = direct_chat_by_value.get(value)
        if chat_id:
            return chat_id
    return ""



PROFILE_USERNAME_KEYS = USERNAME_KEYS | {"usernameLinkHandle", "handle"}
PROFILE_PHONE_KEYS = PHONE_NAME_KEYS | {"phone", "phoneNumber", "e164"}


def first_nonempty(values: Sequence[str]) -> str:
    for value in values:
        value = clean_text(value)
        if value:
            return value
    return ""


def first_clean_value_from_objects(
    objects: Sequence[Optional[Dict[str, Any]]],
    keys: set[str],
    allow_phone: bool = False,
) -> str:
    for obj in objects:
        candidates = collect_name_candidates(obj, keys, allow_phone=allow_phone)
        value = first_nonempty(candidates)
        if value:
            return value
    return ""


def collect_profile_display_candidates(obj: Any, depth: int = 0, max_depth: int = 8) -> List[str]:

    out: List[str] = []
    if depth > max_depth:
        return out
    if isinstance(obj, dict):

        for left_key, right_key in (("profileGivenName", "profileFamilyName"),):
            left = clean_display_name_candidate(obj.get(left_key))
            right = clean_display_name_candidate(obj.get(right_key))
            full = " ".join(part for part in (left, right) if part).strip()
            if full:
                out.append(full)
        for key in ("profileName", "profileDisplayName"):
            cleaned = clean_display_name_candidate(obj.get(key))
            if cleaned:
                out.append(cleaned)

        profile = obj.get("profile")
        if isinstance(profile, dict):
            for left_key, right_key in (("given", "family"), ("givenName", "familyName"), ("firstName", "lastName")):
                left = clean_display_name_candidate(profile.get(left_key))
                right = clean_display_name_candidate(profile.get(right_key))
                full = " ".join(part for part in (left, right) if part).strip()
                if full:
                    out.append(full)
            for key in ("name", "displayName", "profileName"):
                cleaned = clean_display_name_candidate(profile.get(key))
                if cleaned:
                    out.append(cleaned)

        for value in obj.values():
            if isinstance(value, (dict, list)):
                out.extend(collect_profile_display_candidates(value, depth + 1, max_depth))
    elif isinstance(obj, list):
        for value in obj:
            out.extend(collect_profile_display_candidates(value, depth + 1, max_depth))
    return dedupe_preserve_order(out)


def first_profile_display_name(recipient: Optional[Dict[str, Any]], chat: Optional[Dict[str, Any]]) -> str:
    for obj in (recipient, chat):
        value = first_nonempty(collect_profile_display_candidates(obj))
        if value:
            return value
    return ""


def first_start_chat_username(raw_items: Sequence[Dict[str, Any]]) -> str:
    ordered = sorted(raw_items, key=lambda item: (extract_timestamp(item) or 0, item.get("_line") or 0))
    for item in ordered:
        username = learned_profile_username(item)
        if username:
            return username
    return ""


def profile_identity_values(
    recipient_id: Optional[str],
    recipient: Optional[Dict[str, Any]],
    chat: Optional[Dict[str, Any]],
) -> set[str]:
    values: set[str] = set()
    for raw in (recipient_id,):
        values.update(normalize_match_values(raw))
    for obj in (recipient, chat):
        if not isinstance(obj, dict):
            continue
        keys = RECIPIENT_MATCH_KEYS | MESSAGE_PARTICIPANT_KEYS | PROFILE_USERNAME_KEYS | PROFILE_PHONE_KEYS
        for raw in collect_strings_for_keys(obj, keys, max_depth=7):
            values.update(normalize_match_values(raw))
    return values


def group_member_role_label(role: Any) -> str:
    normalized = str(role or "").strip().upper()
    if normalized in {"ADMINISTRATOR", "ADMIN", "OWNER"}:
        return "Admin"
    return "Member"


def collect_group_membership_index(
    parsed: ParseResult,
    all_chat_ids: set[str],
    recipient_lookup: Dict[str, Tuple[str, Dict[str, Any]]],
    own_values: set[str],
) -> List[Dict[str, Any]]:

    memberships: List[Dict[str, Any]] = []
    member_id_keys = {"userId", "aci", "pni", "serviceId", "recipientId", "recipient_id", "phoneNumber", "e164", "uuid"}
    for group_chat_id in sorted(all_chat_ids):
        group_chat = parsed.chats.get(group_chat_id, {"id": group_chat_id})
        raw_items = parsed.chat_items_by_chat_id.get(group_chat_id, [])
        group_rec_id, group_recipient = resolve_chat_recipient(
            chat_id=group_chat_id,
            chat=group_chat,
            recipient_lookup=recipient_lookup,
            raw_items=raw_items,
            own_values=own_values,
        )
        if not is_group_chat_record(group_recipient, group_chat):
            continue
        group_title = display_name_from_recipient(group_recipient, group_chat, fallback=f"Chat {group_chat_id}")
        snapshot = first_group_snapshot(group_recipient, group_chat)
        members = snapshot.get("members") if isinstance(snapshot, dict) else None
        if not isinstance(members, list):
            continue
        for member in members:
            if not isinstance(member, dict):
                continue
            member_values: set[str] = set()
            for raw in collect_strings_for_keys(member, member_id_keys, max_depth=4):
                member_values.update(normalize_match_values(raw))
            if not member_values:
                continue
            memberships.append({
                "chatId": group_chat_id,
                "title": group_title,
                "role": group_member_role_label(member.get("role")),
                "values": member_values,
            })
    return memberships


def common_groups_for_profile(
    profile_values: set[str],
    current_chat_id: Optional[str],
    group_memberships: Sequence[Dict[str, Any]],
) -> List[Dict[str, str]]:
    if not profile_values:
        return []
    out: List[Dict[str, str]] = []
    seen: set[str] = set()
    for membership in group_memberships:
        if current_chat_id and str(membership.get("chatId") or "") == str(current_chat_id):
            continue
        member_values = membership.get("values")
        if not isinstance(member_values, set) or not (profile_values & member_values):
            continue
        group_id = str(membership.get("chatId") or "")
        if group_id in seen:
            continue
        seen.add(group_id)
        out.append({
            "chatId": group_id,
            "title": str(membership.get("title") or "Group"),
            "role": str(membership.get("role") or "Member"),
        })
    return out


def sensitive_value_to_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (str, int, float)) and not isinstance(value, bool):
        return str(value)
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    except Exception:
        return str(value)


def collect_sensitive_metadata_for_profile(
    recipient: Optional[Dict[str, Any]],
    chat: Optional[Dict[str, Any]],
    include_fields: set[str],
) -> List[Dict[str, str]]:

    selected = set(include_fields or set())
    if not selected:
        return []

    allowed = (SENSITIVE_FIELDS | SENSITIVE_PATH_HINTS) & selected
    if not allowed:
        return []

    rows: List[Dict[str, str]] = []
    seen: set[Tuple[str, str]] = set()

    def walk(obj: Any, path: str = "") -> None:
        if isinstance(obj, dict):
            for k, v in obj.items():
                child_path = f"{path}.{k}" if path else str(k)
                matched = (
                    child_path in allowed
                    or str(k) in allowed
                    or any(child_path.endswith(f".{allowed_path}") for allowed_path in allowed if "." in allowed_path)
                )
                if matched:
                    text = sensitive_value_to_text(v)
                    if text:
                        row = (child_path, text)
                        if row not in seen:
                            seen.add(row)
                            rows.append({"key": child_path, "value": text})
                if isinstance(v, (dict, list)):
                    walk(v, child_path)
        elif isinstance(obj, list):
            for index, v in enumerate(obj):
                child_path = f"{path}[{index}]" if path else f"[{index}]"
                if isinstance(v, (dict, list)):
                    walk(v, child_path)

    for obj in (recipient, chat):
        if isinstance(obj, dict):
            walk(obj)
    return rows


def build_chat_profile_metadata(
    recipient_id: Optional[str],
    recipient: Optional[Dict[str, Any]],
    chat: Optional[Dict[str, Any]],
    title: str,
    raw_items: Optional[Sequence[Dict[str, Any]]] = None,
    common_groups: Optional[Sequence[Dict[str, str]]] = None,
    include_sensitive_fields: Optional[set[str]] = None,
    recipient_lookup: Optional[Dict[str, Tuple[str, Dict[str, Any]]]] = None,
    own_values: Optional[set[str]] = None,
    direct_chat_by_value: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:

    objects: Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]] = (recipient, chat)
    nickname = first_nonempty(
        collect_signal_nickname_candidates(recipient)
        + collect_signal_nickname_candidates(chat)
    )
    profile_name = first_profile_display_name(recipient, chat)
    username = first_clean_value_from_objects(objects, PROFILE_USERNAME_KEYS)
    chat_start_username = first_start_chat_username(raw_items or [])
    phone_number = first_clean_value_from_objects(objects, PROFILE_PHONE_KEYS, allow_phone=True)
    note = first_contact_note(recipient, chat)

    is_group = is_group_chat_record(recipient, chat)
    is_self = is_self_recipient(recipient)
    account_type = "Note to Self" if is_self else ("Group chat" if is_group else "Signal contact")
    member_count, admin_count = group_member_counts(recipient, chat)
    group_members = group_member_rows_for_profile(
        recipient,
        chat,
        recipient_lookup or {},
        own_values or set(),
        direct_chat_by_value or {},
    ) if is_group else []
    group_description = group_description_text(recipient, chat) if is_group else ""
    signal_connection = bool(is_self or is_group or profile_name or username or chat_start_username or phone_number)

    return {
        "accountType": account_type,
        "displayName": title,
        "nickname": nickname,
        "profileName": profile_name,
        "username": username,
        "chatStartUsername": chat_start_username,
        "phoneNumber": phone_number,
        "recipientId": recipient_id or "",
        "contactNote": note,
        "isGroup": is_group,
        "memberCount": member_count,
        "adminCount": admin_count,
        "groupDescription": group_description,
        "groupAnnouncementsOnly": group_announcements_only(recipient, chat) if is_group else False,
        "groupWhoCanSendMessages": "Only Admins" if (group_announcements_only(recipient, chat) if is_group else False) else "Everyone",
        "groupMembers": group_members,
        "signalConnection": signal_connection,
        "commonGroups": list(common_groups or []),
        "sensitiveMetadata": collect_sensitive_metadata_for_profile(
            recipient,
            chat,
            include_sensitive_fields or set(),
        ),
    }



def collect_owner_about_candidates(obj: Any, depth: int = 0, max_depth: int = 8) -> List[str]:
    out: List[str] = []
    if depth > max_depth:
        return out
    if isinstance(obj, dict):
        for key, value in obj.items():
            if key in OWNER_ABOUT_KEYS and isinstance(value, str):
                cleaned = clean_text(value)
                if cleaned and not looks_like_opaque_identifier(cleaned):
                    out.append(cleaned)
            if isinstance(value, (dict, list)):
                out.extend(collect_owner_about_candidates(value, depth + 1, max_depth))
    elif isinstance(obj, list):
        for value in obj:
            out.extend(collect_owner_about_candidates(value, depth + 1, max_depth))
    return dedupe_preserve_order(out)


def first_owner_about(account: Optional[Dict[str, Any]]) -> str:
    if not isinstance(account, dict):
        return ""
    return first_nonempty(collect_owner_about_candidates(account))


def build_owner_profile(parsed: ParseResult) -> Dict[str, Any]:
    account = parsed.account if isinstance(parsed.account, dict) else {}
    title = first_nonempty(
        collect_signal_nickname_candidates(account)
        + collect_joined_name_pairs(account)
        + collect_name_candidates(account, CONTACT_NAME_KEYS)
        + collect_name_candidates(account, PROFILE_NAME_KEYS)
    ) or "You"
    username = first_nonempty(collect_name_candidates(account, PROFILE_USERNAME_KEYS))
    phone = first_nonempty(collect_name_candidates(account, PROFILE_PHONE_KEYS, allow_phone=True))
    subtitle = username or phone or "Signal account"
    about = first_owner_about(account)
    return {
        "title": title,
        "subtitle": subtitle,
        "username": username,
        "phoneNumber": phone,
        "about": about,
        "avatar": avatar_initial(title),
        "avatarBg": DEFAULT_AVATAR_COLORS[0],
        "avatarFg": DEFAULT_AVATAR_COLORS[1],
    }


def bool_or_none(value: Any) -> Optional[bool]:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        s = value.strip().lower()
        if s in {"true", "yes", "1", "on"}:
            return True
        if s in {"false", "no", "0", "off"}:
            return False
    return None


def parse_hhmm(value: Any) -> str:
    if value is None or isinstance(value, bool):
        return ""
    try:
        n = int(value)
    except Exception:
        return ""
    if n < 0:
        return ""
    hour = n // 100
    minute = n % 100
    if hour > 23 or minute > 59:
        return ""
    suffix = "AM" if hour < 12 else "PM"
    hour12 = hour % 12 or 12
    return f"{hour12}:{minute:02d} {suffix}"


def compact_sensitive_rows(parsed: ParseResult, include_fields: set[str]) -> List[Dict[str, str]]:
    selected = set(include_fields or set())
    allowed = (SENSITIVE_FIELDS | SENSITIVE_PATH_HINTS) & selected
    if not allowed:
        return []
    rows: List[Dict[str, str]] = []
    seen: set[Tuple[str, str]] = set()

    def walk(obj: Any, path: str = "") -> None:
        if isinstance(obj, dict):
            for key, value in obj.items():
                child_path = f"{path}.{key}" if path else str(key)
                matched = (
                    child_path in allowed
                    or str(key) in allowed
                    or any(child_path.endswith(f".{allowed_path}") for allowed_path in allowed if "." in allowed_path)
                )
                if matched:
                    text = sensitive_value_to_text(value)
                    if text:
                        row = (child_path, text)
                        if row not in seen:
                            seen.add(row)
                            rows.append({"key": child_path, "value": text})
                if isinstance(value, (dict, list)):
                    walk(value, child_path)
        elif isinstance(obj, list):
            for index, value in enumerate(obj):
                if isinstance(value, (dict, list)):
                    walk(value, f"{path}[{index}]" if path else f"[{index}]")

    for source in (parsed.metadata, parsed.account, parsed.version_records, parsed.unknown_records):
        walk(source)
    return rows[:200]


def compact_chat_row_model(chat: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": str(chat.get("id") or ""),
        "title": str(chat.get("title") or "Unknown"),
        "avatar": str(chat.get("avatar") or ""),
        "avatarImage": str(chat.get("avatarImage") or ""),
        "avatarBg": str(chat.get("avatarBg") or DEFAULT_AVATAR_COLORS[0]),
        "avatarFg": str(chat.get("avatarFg") or DEFAULT_AVATAR_COLORS[1]),
        "isNoteToSelf": bool(chat.get("isNoteToSelf")),
        "isGroup": bool(chat.get("isGroup")),
    }


def find_note_to_self_chat(chat_infos: Sequence[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    for chat in chat_infos:
        if chat.get("isNoteToSelf"):
            return chat
    return None


def chat_info_matches_values(chat: Dict[str, Any], values: set[str]) -> bool:
    if not values:
        return False
    match_values = chat.get("matchValues")
    if isinstance(match_values, list) and values & {str(v) for v in match_values}:
        return True
    for raw in (chat.get("id"), chat.get("recipientId")):
        if values & set(normalize_match_values(raw)):
            return True
    profile = chat.get("profileMeta") if isinstance(chat.get("profileMeta"), dict) else {}
    for raw in (profile.get("recipientId"), profile.get("phoneNumber"), profile.get("username")):
        if values & set(normalize_match_values(raw)):
            return True
    return False


def chat_row_for_values(values: set[str], chat_infos: Sequence[Dict[str, Any]], own_values: Optional[set[str]] = None) -> Optional[Dict[str, Any]]:
    own_values = own_values or set()
    if values & own_values:
        own_chat = find_note_to_self_chat(chat_infos)
        if own_chat:
            return compact_chat_row_model(own_chat)
    for chat in chat_infos:
        if chat_info_matches_values(chat, values):
            return compact_chat_row_model(chat)
    return None


def folder_chat_rows_for_values(raw_values: Sequence[Any], chat_infos: Sequence[Dict[str, Any]], own_values: set[str]) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for raw in raw_values:
        values: set[str] = set()
        for nested in iter_folder_member_values(raw):
            values.update(normalize_match_values(nested))
        if not values:
            values.update(normalize_match_values(raw))
        row = chat_row_for_values(values, chat_infos, own_values)
        if not row:
            continue
        row_id = row.get("id") or row.get("title") or ""
        if row_id in seen:
            continue
        seen.add(str(row_id))
        rows.append(row)
    return rows


def notification_allowed_member_values(member: Any) -> set[str]:
    values: set[str] = set()
    member_id_keys = {"recipientId", "recipient_id", "id", "uuid", "aci", "pni", "serviceId", "phoneNumber", "e164", "userId"}
    if isinstance(member, (str, int, float)) and not isinstance(member, bool):
        values.update(normalize_match_values(member))
    elif isinstance(member, dict):
        nested_id = get_record_id(member)
        if nested_id:
            values.update(normalize_match_values(nested_id))
        for raw in collect_strings_for_keys(member, member_id_keys, max_depth=5):
            values.update(normalize_match_values(raw))
    return values


def schedule_days_label(days: Any) -> str:
    if not isinstance(days, list) or not days:
        return ""
    cleaned = [str(d).strip().title()[:3] for d in days if str(d).strip()]
    canonical = {"Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"}
    if canonical.issubset(set(cleaned)) and len(set(cleaned)) >= 7:
        return "Daily"
    return ", ".join(cleaned[:7])


def notification_profile_model(profile: Dict[str, Any], chat_infos: Sequence[Dict[str, Any]], own_values: set[str]) -> Dict[str, Any]:
    start = parse_hhmm(profile.get("scheduleStartTime"))
    end = parse_hhmm(profile.get("scheduleEndTime"))
    raw_allowed = profile.get("allowedMembers") if isinstance(profile.get("allowedMembers"), list) else []
    allowed_rows: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for member in raw_allowed:
        values = notification_allowed_member_values(member)
        row = chat_row_for_values(values, chat_infos, own_values)
        if row:
            row_id = str(row.get("id") or row.get("title") or "")
            if row_id and row_id not in seen:
                seen.add(row_id)
                allowed_rows.append(row)
            continue
        if isinstance(member, dict):
            title = first_nonempty(
                collect_signal_nickname_candidates(member)
                + collect_joined_name_pairs(member)
                + collect_name_candidates(member, CONTACT_NAME_KEYS)
                + collect_name_candidates(member, PROFILE_NAME_KEYS)
                + collect_name_candidates(member, PHONE_NAME_KEYS, allow_phone=True)
            )
            if title:
                key = title.casefold()
                if key not in seen:
                    seen.add(key)
                    allowed_rows.append({
                        "id": "",
                        "title": title,
                        "avatar": avatar_initial(title),
                        "avatarImage": "",
                        "avatarBg": DEFAULT_AVATAR_COLORS[0],
                        "avatarFg": DEFAULT_AVATAR_COLORS[1],
                        "isNoteToSelf": False,
                        "isGroup": False,
                    })
    return {
        "name": clean_text(profile.get("name")) or "Notification profile",
        "emoji": clean_text(profile.get("emoji")),
        "color": profile.get("color"),
        "createdAt": parse_ts(profile.get("createdAtMs")) or 0,
        "allowAllCalls": bool_or_none(profile.get("allowAllCalls")),
        "allowAllMentions": bool_or_none(profile.get("allowAllMentions")),
        "allowedMembersCount": len(raw_allowed),
        "allowedMembers": allowed_rows,
        "scheduleEnabled": bool_or_none(profile.get("scheduleEnabled")),
        "scheduleStart": start,
        "scheduleEnd": end,
        "scheduleDays": schedule_days_label(profile.get("scheduleDaysEnabled")),
        "id": as_str_id(profile.get("id")) or short_hash_text(json.dumps(profile, sort_keys=True, default=str), 10),
    }


def count_word(n: int, singular: str, plural: str) -> str:
    if n == 0:
        return "None"
    if n == 1:
        return f"One {singular}"
    return f"{n} {plural}"


def phone_number_sharing_label(raw: Any) -> str:
    s = str(raw or "").strip().upper()
    if not s:
        return "Everyone"
    if s in {"NOBODY", "NO_ONE", "NONE", "HIDDEN", "NEVER"}:
        return "Nobody"
    return "Everyone"


def phone_number_discoverability_label(raw: Any) -> str:
    value = bool_or_none(raw)
    if value is True:
        return "Nobody"
    if value is False:
        return "Everyone"
    s = str(raw or "").strip().upper()
    if s in {"NOBODY", "NO_ONE", "NONE", "NOT_DISCOVERABLE", "DISABLED", "FALSE"}:
        return "Nobody"
    return "Everyone"


def story_view_receipts_enabled(account: Optional[Dict[str, Any]], settings: Dict[str, Any]) -> bool:
    for source in (account, settings):
        if not isinstance(source, dict):
            continue
        value = find_first_key(source, {"storyViewReceiptsEnabled"})
        parsed = bool_or_none(value)
        if parsed is not None:
            return parsed
    return False


def build_settings_model(
    parsed: ParseResult,
    options: BuildOptions,
    chat_folders: Sequence[Dict[str, Any]],
    chat_infos: Sequence[Dict[str, Any]],
    own_values: set[str],
) -> Dict[str, Any]:
    settings = dict(parsed.global_settings or {})
    backup_ts = parse_ts(settings.get("backupTimeMs")) or 0
    blocked_chats = [compact_chat_row_model(chat) for chat in chat_infos if chat.get("blocked")]
    blocked_count = len(blocked_chats)
    active_timers = sum(1 for chat in chat_infos if int(chat.get("expirationTimerMs") or 0) > 0)
    owner = build_owner_profile(parsed)
    universal_seconds = value_as_int(settings.get("universalExpireTimerSeconds"))
    universal_ms = universal_seconds * 1000 if universal_seconds else value_as_int(settings.get("universalExpireTimer"))
    notification_profiles = [notification_profile_model(p, chat_infos, own_values) for p in parsed.notification_profiles]
    sharing_label = phone_number_sharing_label(settings.get("phoneNumberSharingMode"))
    discovery_label = phone_number_discoverability_label(settings.get("notDiscoverableByPhoneNumber"))
    folder_count = len(chat_folders)
    return {
        "version": str(settings.get("version") or ""),
        "backupTimeMs": int(settings.get("backupTimeMs") or 0) if value_as_int(settings.get("backupTimeMs")) is not None else 0,
        "backupTimestamp": backup_ts,
        "backupDateText": date_full(backup_ts) if backup_ts else "N/A",
        "backupTimeText": time_short(backup_ts) if backup_ts else "N/A",
        "currentAppVersion": clean_text(settings.get("currentAppVersion")) or "N/A",
        "totalLines": parsed.total_lines,
        "chatCount": len(chat_infos),
        "messageCount": sum(len(v) for v in parsed.chat_items_by_chat_id.values()),
        "appTheme": clean_text(settings.get("appTheme")) or "N/A",
        "bubbleColorPreset": clean_text(settings.get("bubbleColorPreset")) or "N/A",
        "linkPreviews": bool_or_none(settings.get("linkPreviews")),
        "preferContactAvatars": bool_or_none(settings.get("preferContactAvatars")),
        "keepMutedChatsArchived": bool_or_none(settings.get("keepMutedChatsArchived")),
        "chatFolderCount": folder_count,
        "chatFolderSummary": f"{folder_count} folder" + ("" if folder_count == 1 else "s"),
        "notificationProfiles": notification_profiles,
        "notificationProfileSummary": count_word(len(notification_profiles), "profile", "profiles"),
        "phoneNumber": owner.get("phoneNumber") or "N/A",
        "blockedCount": blocked_count,
        "blockedUsers": blocked_chats,
        "universalExpireTimerMs": int(universal_ms or 0),
        "universalExpireTimerText": format_duration_ms(int(universal_ms or 0)) if universal_ms else "Off",
        "activeDisappearingChatCount": active_timers,
        "storiesEnabled": story_view_receipts_enabled(parsed.account, settings),
        "displayBadgesOnProfile": bool_or_none(settings.get("displayBadgesOnProfile")),
        "phoneNumberSharingMode": sharing_label,
        "phoneNumberDiscoverability": discovery_label,
        "defaultSentMediaQuality": clean_text(settings.get("defaultSentMediaQuality")) or "N/A",
        "sensitiveMetadata": compact_sensitive_rows(parsed, options.include_sensitive_fields),
    }
