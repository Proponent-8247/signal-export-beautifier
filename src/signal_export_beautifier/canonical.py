"""Private, exact-byte canonical records for the explicit Desktop v1 profile.

The acquisition layer owns path security and raw-byte preservation. This module
accepts caller-owned, seekable binary streams; it never opens source paths.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass, is_dataclass
from decimal import Decimal
from hashlib import sha256
import json
from itertools import chain
import re
from typing import Any, BinaryIO, Iterator

SCHEMA_VERSION = "v1.0.0"
ADAPTER_ID = "desktop-plaintext-v1.1.1"
ADAPTER_VERSION = "v1.1.1"
MAX_UINT64 = 2**64 - 1
DECIMAL_ID = re.compile(r"(?:0|[1-9][0-9]{0,19})\Z")


class InvalidRecord(ValueError):
    """Stable diagnostic code, never a raw source excerpt."""


class SourceChangedError(RuntimeError):
    """The consumed stream did not match its frozen inventory."""


@dataclass(frozen=True)
class InventoryEntry:
    name: str
    length: int
    sha256: str


@dataclass(frozen=True)
class RawRecordRef:
    file: str
    file_sha256: str
    offset: int
    length: int
    ordinal: int
    sha256: str


@dataclass(frozen=True)
class CanonicalRecord:
    schema: str
    namespace: str
    id: str
    kind: str
    raw: RawRecordRef
    disposition: str
    diagnostics: tuple[str, ...]
    source: Any
    payload: dict[str, Any] | None


@dataclass(frozen=True)
class ScanSummary:
    total_records: int
    dispositions: dict[str, int]
    interpretation_complete: bool
    # Full archive completeness additionally requires resolution, verified
    # acquisition/media, publication and independent verification.


def _unique_object(items: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in items:
        if key in result:
            raise InvalidRecord("duplicate-json-key")
        result[key] = value
    return result


def _reject_constant(_: str) -> None:
    raise InvalidRecord("nonfinite-json-number")


def _validate_unicode(value: Any) -> None:
    if isinstance(value, str):
        try:
            value.encode("utf-8", errors="strict")
        except UnicodeError:
            raise InvalidRecord("unpaired-surrogate") from None
    elif isinstance(value, list):
        for item in value:
            _validate_unicode(item)
    elif isinstance(value, dict):
        for key, item in value.items():
            _validate_unicode(key)
            _validate_unicode(item)


def decode_json(raw: bytes) -> Any:
    try:
        value = json.loads(raw.decode("utf-8", errors="strict"),
                           object_pairs_hook=_unique_object,
                           parse_float=Decimal, parse_constant=_reject_constant)
        _validate_unicode(value)
        return value
    except InvalidRecord:
        raise
    except UnicodeError:
        raise InvalidRecord("invalid-utf8") from None
    except (ValueError, RecursionError, ArithmeticError):
        raise InvalidRecord("invalid-json-or-resource-limit") from None


def canonical_json(value: Any) -> str:
    """Deterministic JSON; exact decimal numbers, never binary floating point."""
    if is_dataclass(value) and not isinstance(value, type):
        return canonical_json(asdict(value))
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError("nonfinite decimal")
        return str(value)
    if isinstance(value, dict):
        if any(not isinstance(key, str) for key in value):
            raise TypeError("JSON object keys must be strings")
        return "{" + ",".join(canonical_json(k) + ":" + canonical_json(value[k])
                              for k in sorted(value)) + "}"
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(canonical_json(v) for v in value) + "]"
    if value is None or isinstance(value, (str, bool, int)):
        return json.dumps(value, ensure_ascii=True, allow_nan=False)
    raise TypeError("unsupported canonical JSON type")


def _uint64(value: Any) -> str | None:
    if isinstance(value, str) and DECIMAL_ID.fullmatch(value) and int(value) <= MAX_UINT64:
        return value
    return None


def timestamp(obj: dict[str, Any], field: str) -> dict[str, Any]:
    value = obj.get(field)
    normalized = _uint64(value)
    return {"field": field, "original": value, "unit": "ms",
            "precision": "ms", "utc_ms": normalized,
            "status": "missing" if field not in obj else
                      "known" if normalized is not None else "invalid"}


def _object(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise InvalidRecord("expected-object")
    return value


def _array(obj: dict[str, Any], key: str) -> list[Any]:
    value = obj.get(key, [])
    if not isinstance(value, list):
        raise InvalidRecord("expected-array")
    return value


def _identifier(obj: dict[str, Any], key: str) -> str:
    value = _uint64(obj.get(key))
    if value is None:
        raise InvalidRecord("invalid-or-missing-identifier")
    return value


def _optional_string(obj: dict[str, Any], key: str) -> str | None:
    if key not in obj:
        return None
    if not isinstance(obj[key], str):
        raise InvalidRecord("invalid-string")
    return obj[key]


def _fields(obj: dict[str, Any], allowed: set[str], diagnostics: set[str]) -> None:
    if obj.keys() - allowed:
        diagnostics.add("uninterpreted-fields")


def _oneof(obj: dict[str, Any], choices: set[str], diagnostics: set[str]) -> str | None:
    found = choices.intersection(obj)
    if len(found) > 1:
        raise InvalidRecord("conflicting-oneof")
    if not found:
        diagnostics.add("missing-oneof")
        return None
    key = next(iter(found))
    _object(obj[key])
    return key


def _check_timestamp(value: dict[str, Any], diagnostics: set[str], required=False) -> None:
    if value["status"] == "invalid" or required and value["status"] == "missing":
        diagnostics.add("invalid-or-missing-timestamp")


def _text(text: Any, diagnostics: set[str]) -> tuple[str | None, list[Any]]:
    obj = _object(text)
    _fields(obj, {"body", "bodyRanges"}, diagnostics)
    body = _optional_string(obj, "body")
    ranges = _array(obj, "bodyRanges")
    for value in ranges:
        item = _object(value)
        _fields(item, {"start", "length", "mentionAci", "style"}, diagnostics)
        for key in ("start", "length"):
            if key in item and (type(item[key]) is not int or not 0 <= item[key] <= 2**32-1):
                raise InvalidRecord("invalid-body-range")
        if "mentionAci" in item and "style" in item:
            raise InvalidRecord("conflicting-body-range")
        if "mentionAci" in item:
            _optional_string(item, "mentionAci")
        if "style" in item and (type(item["style"]) not in (str, int) or item["style"] not in (
                "NONE", "BOLD", "ITALIC", "SPOILER", "STRIKETHROUGH", "MONOSPACE",
                0, 1, 2, 3, 4, 5)):
            diagnostics.add("unsupported-body-style")
    return body, ranges


def _attachment(pointer: Any, entity_id: str, diagnostics: set[str],
                wrapper: dict[str, Any] | None = None) -> dict[str, Any]:
    obj = _object(pointer)
    _fields(obj, {"contentType", "incrementalMac", "incrementalMacChunkSize", "fileName",
                  "width", "height", "caption", "blurHash", "locatorInfo", "audioWaveform",
                  "audioDurationSeconds"}, diagnostics)
    if wrapper is not None:
        _fields(wrapper, {"pointer", "flag", "wasDownloaded", "clientUuid"}, diagnostics)
    locator = _object(obj.get("locatorInfo", {}))
    _fields(locator, {"key", "plaintextHash", "encryptedDigest", "size", "transitCdnKey",
                      "transitCdnNumber", "transitTierUploadTimestamp", "mediaTierCdnNumber",
                      "localKey"}, diagnostics)
    _typed_fields(obj, {"incrementalMac": "string", "incrementalMacChunkSize": "uint32",
                        "width": "uint32", "height": "uint32", "caption": "string",
                        "blurHash": "string", "audioWaveform": "string",
                        "audioDurationSeconds": "number"}, diagnostics)
    _typed_fields(locator, {"key": "string", "localKey": "string", "transitCdnKey": "string",
                            "transitCdnNumber": "uint32", "transitTierUploadTimestamp": "uint64",
                            "mediaTierCdnNumber": "uint32"}, diagnostics)
    if wrapper is not None:
        _typed_fields(wrapper, {"wasDownloaded": "bool", "clientUuid": "string", "flag": "enum"}, diagnostics)
    size = locator.get("size")
    if "size" in locator and (type(size) is not int or not 0 <= size <= 2**32-1):
        raise InvalidRecord("invalid-attachment-size")
    plain = _optional_string(locator, "plaintextHash")
    encrypted = _optional_string(locator, "encryptedDigest")
    if plain is not None and encrypted is not None:
        raise InvalidRecord("conflicting-attachment-integrity")
    return {"entity_id": entity_id, "name": _optional_string(obj, "fileName"),
            "mime": _optional_string(obj, "contentType"), "declared_size": size,
            "plaintext_hash": plain, "encrypted_digest": encrypted,
            "client_uuid": _optional_string(wrapper or {}, "clientUuid"),
            "resolution": "unresolved", "content": None,
            "source": wrapper if wrapper is not None else obj}


def _attachments(obj: dict[str, Any], owner: str, diagnostics: set[str]) -> list[dict[str, Any]]:
    result = []
    for index, value in enumerate(_array(obj, "attachments")):
        wrapper = _object(value)
        result.append(_attachment(wrapper.get("pointer"), f"{owner}:attachment:{index}",
                                  diagnostics, wrapper))
    if "longText" in obj:
        result.append(_attachment(obj["longText"], f"{owner}:long-text:0", diagnostics))
    return result


def _reactions(obj: dict[str, Any], owner: str, namespace: str,
               diagnostics: set[str]) -> list[dict[str, Any]]:
    result = []
    for index, value in enumerate(_array(obj, "reactions")):
        item = _object(value)
        _fields(item, {"emoji", "authorId", "sentTimestamp", "sortOrder"}, diagnostics)
        author = _uint64(item.get("authorId"))
        if author is None:
            diagnostics.add("invalid-or-missing-reaction-author")
        sent = timestamp(item, "sentTimestamp")
        _check_timestamp(sent, diagnostics, required=True)
        emoji = _optional_string(item, "emoji")
        if emoji is None:
            diagnostics.add("missing-reaction-emoji")
        if "sortOrder" in item and _uint64(item["sortOrder"]) is None:
            diagnostics.add("invalid-reaction-sort-order")
        result.append({"entity_id": f"{owner}:reaction:{index}",
                       "emoji": emoji, "author_id": author,
                       "author_ref": f"{namespace}:recipient:{author}" if author is not None else None,
                       "sent": sent, "sort_order": item.get("sortOrder")})
    return result


def _quote(value: Any, owner: str, namespace: str, diagnostics: set[str]) -> dict[str, Any]:
    obj = _object(value)
    _fields(obj, {"authorId", "targetSentTimestamp", "text", "attachments", "type",
                  "unknownPrivateReply", "privateReplyGroupRecipientId"}, diagnostics)
    author = _uint64(obj.get("authorId"))
    if author is None:
        diagnostics.add("invalid-or-missing-quote-author")
    _typed_fields(obj, {"privateReplyGroupRecipientId": "uint64", "unknownPrivateReply": "bool"}, diagnostics)
    if "privateReplyGroupRecipientId" in obj and "unknownPrivateReply" in obj:
        raise InvalidRecord("conflicting-private-reply-context")
    target = timestamp(obj, "targetSentTimestamp")
    _check_timestamp(target, diagnostics)
    body, ranges = _text(obj["text"], diagnostics) if "text" in obj else (None, [])
    attachments = []
    for i, value in enumerate(_array(obj, "attachments")):
        item = _object(value)
        thumbnail = None
        if "thumbnail" in item:
            wrapper = _object(item["thumbnail"])
            thumbnail = _attachment(wrapper.get("pointer"), f"{owner}:quote-thumbnail:{i}",
                                    diagnostics, wrapper)
        _fields(item, {"fileName", "contentType", "thumbnail"}, diagnostics)
        attachments.append({"name": _optional_string(item, "fileName"),
                            "mime": _optional_string(item, "contentType"),
                            "thumbnail": thumbnail})
    _typed_fields(obj, {"type": "enum"}, diagnostics)
    _enum_value(obj.get("type"), ("UNKNOWN", "NORMAL", "GIFT_BADGE", "VIEW_ONCE", "POLL"), diagnostics)
    return {"entity_id": f"{owner}:quote:0", "author_id": author,
            "author_ref": f"{namespace}:recipient:{author}" if author is not None else None,
            "target_sent": target, "body": body, "body_ranges": ranges,
            "attachments": attachments, "type": obj.get("type"),
            "private_reply_group_recipient_id": obj.get("privateReplyGroupRecipientId"),
            "unknown_private_reply": obj.get("unknownPrivateReply"),
            "resolution": "unresolved", "target_ref": None}


# Enum names and numeric positions follow the pinned Desktop v1 protobuf.
# Preserve the original typed value; normalization belongs to the consumer.
_ENUM_FIELDS = {
    "flag": ("NONE", "VOICE_MESSAGE", "BORDERLESS", "GIF"),
    "visibility": ("VISIBLE", "HIDDEN", "HIDDEN_MESSAGE_REQUEST"),
    "identityState": ("DEFAULT", "VERIFIED", "UNVERIFIED"),
    "avatarColor": tuple(f"A{n}" for n in range(100, 211, 10)),
    "storySendMode": ("DEFAULT", "DISABLED", "ENABLED"),
    "role": ("UNKNOWN", "DEFAULT", "ADMINISTRATOR"),
    "restrictions": ("UNKNOWN", "NONE", "ADMIN_APPROVAL"),
    "privacyMode": ("UNKNOWN", "ONLY_WITH", "ALL_EXCEPT", "ALL"),
    "phoneNumberSharingMode": ("UNKNOWN", "EVERYBODY", "NOBODY"),
    "defaultSentMediaQuality": ("UNKNOWN_QUALITY", "STANDARD", "HIGH"),
    "appTheme": ("UNKNOWN_APP_THEME", "SYSTEM", "LIGHT", "DARK"),
    "callsUseLessDataSetting": ("UNKNOWN_CALL_DATA_SETTING", "NEVER", "MOBILE_DATA_ONLY", "WIFI_AND_MOBILE_DATA"),
    "unreadBadgeType": ("UNKNOWN_BADGE_TYPE", "UNREAD_MESSAGES", "UNREAD_CHATS"),
    "color": ("UNKNOWN", "BLUE", "WHITE", "GREY", "OLIVE", "GREEN", "ORANGE", "PINK", "PURPLE"),
    "navigationBarSize": ("UNKNOWN_BAR_SIZE", "NORMAL", "COMPACT"),
    "reason": ("UNKNOWN", "NETWORK", "IDENTITY_KEY_MISMATCH"),
}


def _typed_fields(obj: dict[str, Any], fields: dict[str, str],
                  diagnostics: set[str]) -> dict[str, Any]:
    """Validate explicitly supported scalar fields; retain missing as missing."""
    result = {}
    for name, kind in fields.items():
        if name not in obj:
            continue
        value = obj[name]
        valid = (kind == "string" and isinstance(value, str) or
                 kind == "bool" and type(value) is bool or
                 kind == "uint32" and type(value) is int and 0 <= value <= 2**32-1 or
                 kind == "uint64" and _uint64(value) is not None or
                 kind == "number" and type(value) in (int, Decimal) and value >= 0 or
                 kind == "enum" and (isinstance(value, str) or type(value) is int))
        if not valid:
            raise InvalidRecord("invalid-typed-field")
        if kind == "enum" and name in _ENUM_FIELDS:
            _enum_value(value, _ENUM_FIELDS[name], diagnostics)
        result[name] = value
    return result


def _group_member(value, diagnostics):
    member = _object(value)
    schema = {"userId":"string", "role":"enum", "joinedAtVersion":"uint32",
              "labelEmoji":"string", "labelString":"string"}
    _fields(member,set(schema),diagnostics)
    if not member.get("userId"):
        diagnostics.add("missing-group-member-id")
    return _typed_fields(member,schema,diagnostics)


def _recipient_profile(variant: str | None, obj: dict[str, Any],
                       diagnostics: set[str]) -> dict[str, Any] | None:
    if variant is None:
        return None
    if variant == "contact":
        fields = {name: "string" for name in (
            "aci", "pni", "username", "profileKey", "profileGivenName",
            "profileFamilyName", "identityKey", "note", "systemGivenName",
            "systemFamilyName", "systemNickname", "keyTransparencyData")}
        fields.update({name: "bool" for name in ("blocked", "profileSharing", "hideStory")})
        fields.update({name: "enum" for name in ("visibility", "identityState", "avatarColor")})
        fields.update({"e164": "uint64", "blockedAtTimestamp": "uint64", "hiddenAtTimestamp": "uint64"})
        profile = _typed_fields(obj, fields, diagnostics)
        _fields(obj, set(fields) | {"registered", "notRegistered", "nickname", "sharedName"}, diagnostics)
        for key in ("nickname", "sharedName"):
            if key in obj:
                names = _object(obj[key])
                _fields(names, {"given", "family"}, diagnostics)
                profile[key] = _typed_fields(names, {"given": "string", "family": "string"}, diagnostics)
        registration = {"registered", "notRegistered"}.intersection(obj)
        if len(registration) > 1:
            raise InvalidRecord("conflicting-registration")
        if registration:
            key = next(iter(registration))
            info = _object(obj[key])
            _fields(info, {"unregisteredTimestamp"} if key == "notRegistered" else set(), diagnostics)
            profile["registration"] = {"type": key, "source": _typed_fields(info, {"unregisteredTimestamp": "uint64"} if key == "notRegistered" else {}, diagnostics)}
        return profile
    if variant == "group":
        fields = {"masterKey": "string", "whitelisted": "bool", "hideStory": "bool",
                  "storySendMode": "enum", "blocked": "bool", "avatarColor": "enum",
                  "blockedAtTimestamp": "uint64", "deletedTombstone": "bool"}
        profile = _typed_fields(obj, fields, diagnostics)
        _fields(obj, set(fields) | {"snapshot"}, diagnostics)
        if "snapshot" in obj:
            snapshot = _object(obj["snapshot"])
            _fields(snapshot, {"title", "description", "avatarUrl", "disappearingMessagesTimer",
                               "accessControl", "version", "members", "membersPendingProfileKey",
                               "membersPendingAdminApproval", "inviteLinkPassword",
                               "announcementsOnly", "membersBanned", "terminated"}, diagnostics)
            group = _typed_fields(snapshot, {"avatarUrl": "string", "version": "uint32",
                                            "announcementsOnly": "bool", "terminated": "bool",
                                            "inviteLinkPassword": "string"}, diagnostics)
            for key, field in (("title", "title"), ("description", "descriptionText")):
                if key in snapshot:
                    attribute = _object(snapshot[key])
                    _fields(attribute, {field}, diagnostics)
                    group[key] = _optional_string(attribute, field)
            if "members" in snapshot:
                group["members"]=[_group_member(value,diagnostics) for value in _array(snapshot,"members")]
            if "membersPendingProfileKey" in snapshot:
                invites=[]
                for value in _array(snapshot,"membersPendingProfileKey"):
                    entry=_object(value)
                    _fields(entry,{"member","addedByUserId","timestamp"},diagnostics)
                    typed=_typed_fields(entry,{"addedByUserId":"string","timestamp":"uint64"},diagnostics)
                    typed["member"]=_group_member(entry.get("member"),diagnostics)
                    invites.append(typed)
                group["membersPendingProfileKey"]=invites
            for key in ("membersPendingAdminApproval","membersBanned"):
                if key in snapshot:
                    members=[]
                    for value in _array(snapshot,key):
                        entry=_object(value)
                        schema={"userId":"string","timestamp":"uint64"}
                        _fields(entry,set(schema),diagnostics)
                        if not entry.get("userId"):
                            diagnostics.add("missing-group-member-id")
                        members.append(_typed_fields(entry,schema,diagnostics))
                    group[key]=members
            if "accessControl" in snapshot:
                access=_object(snapshot["accessControl"])
                fields={"attributes","members","addFromInviteLink","memberLabel"}
                _fields(access,fields,diagnostics)
                typed={}
                for key in sorted(fields & access.keys()):
                    typed[key]=_enum_value(access[key],("UNKNOWN","ANY","MEMBER","ADMINISTRATOR","UNSATISFIABLE"),diagnostics)
                group["accessControl"]=typed
            if "disappearingMessagesTimer" in snapshot:
                timer=_object(snapshot["disappearingMessagesTimer"])
                _fields(timer,{"disappearingMessagesDuration"},diagnostics)
                group["disappearingMessagesTimer"]=_typed_fields(timer,{"disappearingMessagesDuration":"uint32"},diagnostics)
            profile["snapshot"] = group
        return profile
    if variant == "self":
        _fields(obj, {"avatarColor"}, diagnostics)
        return _typed_fields(obj, {"avatarColor": "enum"}, diagnostics)
    if variant in {"releaseNotes", "deletedContact"}:
        _fields(obj, set(), diagnostics)
        return {}
    if variant == "callLink":
        fields = {"rootKey": "string", "adminKey": "string", "name": "string",
                  "restrictions": "enum", "expirationMs": "uint64"}
        _fields(obj, set(fields), diagnostics)
        return _typed_fields(obj, fields, diagnostics)
    if variant == "distributionList":
        _fields(obj, {"distributionId", "deletionTimestamp", "distributionList"}, diagnostics)
        profile = _typed_fields(obj, {"distributionId": "string", "deletionTimestamp": "uint64"}, diagnostics)
        if "deletionTimestamp" in obj and "distributionList" in obj:
            raise InvalidRecord("conflicting-distribution-list-state")
        if "distributionList" in obj:
            value = _object(obj["distributionList"])
            _fields(value, {"name", "allowReplies", "privacyMode", "memberRecipientIds"}, diagnostics)
            detail = _typed_fields(value, {"name": "string", "allowReplies": "bool", "privacyMode": "enum"}, diagnostics)
            members = _array(value, "memberRecipientIds")
            if any(_uint64(member) is None for member in members):
                raise InvalidRecord("invalid-distribution-list-member")
            detail["memberRecipientIds"] = members
            profile["distributionList"] = detail
        elif "deletionTimestamp" not in obj:
            diagnostics.add("missing-distribution-list-state")
        return profile
    diagnostics.add("uninterpreted-recipient-variant")
    return None


def _account_profile(obj: dict[str, Any], diagnostics: set[str]) -> dict[str, Any]:
    fields = {key: "string" for key in ("profileKey", "username", "givenName", "familyName",
              "avatarUrlPath", "avatarUrl", "svrPin", "bioText", "bioEmoji")}
    _fields(obj, set(fields) | {"usernameLink", "donationSubscriberData", "accountSettings",
                                "backupsSubscriberData", "androidSpecificSettings", "iosSpecificSettings"}, diagnostics)
    profile = _typed_fields(obj, fields, diagnostics)
    if "accountSettings" in obj:
        settings = _object(obj["accountSettings"])
        booleans = ("readReceipts", "sealedSenderIndicators", "typingIndicators", "linkPreviews",
                    "notDiscoverableByPhoneNumber", "preferContactAvatars", "displayBadgesOnProfile",
                    "keepMutedChatsArchived", "hasSetMyStoriesPrivacy", "hasViewedOnboardingStory",
                    "storiesDisabled", "storyViewReceiptsEnabled", "hasSeenGroupStoryEducationSheet",
                    "hasCompletedUsernameOnboarding", "optimizeOnDeviceStorage", "pinReminders",
                    "allowSealedSenderFromAnyone", "allowAutomaticKeyVerification",
                    "hasSeenAdminDeleteEducationDialog", "includeMutedChatsInBadge",
                    "reactionNotifications", "notifyForCallsIfMuted", "notifyForMentionsIfMuted",
                    "notifyForRepliesIfMuted", "showUnreadReminders", "notifyWhenContactJoins")
        schema = {key: "bool" for key in booleans}
        schema.update({key: "enum" for key in ("phoneNumberSharingMode", "defaultSentMediaQuality",
                                              "appTheme", "callsUseLessDataSetting", "unreadBadgeType")})
        schema.update({"universalExpireTimerSeconds": "uint32", "screenLockTimeoutMinutes": "uint32",
                       "backupTier": "uint64"})
        _fields(settings, set(schema) | {"preferredReactionEmoji", "defaultChatStyle",
                                        "customChatColors", "autoDownloadSettings"}, diagnostics)
        typed = _typed_fields(settings, schema, diagnostics)
        if "preferredReactionEmoji" in settings:
            reactions = _array(settings, "preferredReactionEmoji")
            if any(not isinstance(value, str) for value in reactions):
                raise InvalidRecord("invalid-preferred-reaction")
            typed["preferredReactionEmoji"] = reactions
        for key in ("defaultChatStyle", "customChatColors", "autoDownloadSettings"):
            if key in settings:
                diagnostics.add("uninterpreted-account-setting")
        profile["accountSettings"] = typed
    nested = {
        "usernameLink": {"entropy": "string", "serverId": "string", "color": "enum"},
        "donationSubscriberData": {"subscriberId": "string", "currencyCode": "string", "manuallyCancelled": "bool"},
        "backupsSubscriberData": {"subscriberId": "string", "purchaseToken": "string", "originalTransactionId": "uint64"},
        "androidSpecificSettings": {"useSystemEmoji": "bool", "screenshotSecurity": "bool", "navigationBarSize": "enum"},
        "iosSpecificSettings": {"isSystemCallLogEnabled": "bool"},
    }
    for key, schema in nested.items():
        if key in obj:
            value = _object(obj[key])
            _fields(value, set(schema), diagnostics)
            if key == "backupsSubscriberData" and {"purchaseToken", "originalTransactionId"} <= value.keys():
                raise InvalidRecord("conflicting-subscription-id")
            profile[key] = _typed_fields(value, schema, diagnostics)
    return profile


def _send_statuses(details: dict[str, Any], owner: str, namespace: str,
                   diagnostics: set[str]) -> list[dict[str, Any]]:
    choices = {"pending", "sent", "delivered", "read", "viewed", "skipped", "failed"}
    result = []
    for i, value in enumerate(_array(details, "sendStatus")):
        obj = _object(value)
        _fields(obj, {"recipientId", "timestamp"} | choices, diagnostics)
        recipient = _identifier(obj, "recipientId")
        state = _oneof(obj, choices, diagnostics)
        if state:
            schema = ({"sealedSender": "bool"} if state in {"sent", "delivered", "read", "viewed"}
                      else {"reason": "enum"} if state == "failed" else {})
            _fields(obj[state], set(schema), diagnostics)
            _typed_fields(obj[state], schema, diagnostics)
        sent = timestamp(obj, "timestamp")
        # Desktop omits this time when its send-state updatedAt is unavailable.
        _check_timestamp(sent, diagnostics)
        result.append({"entity_id": f"{owner}:send-status:{i}", "recipient_id": recipient,
                       "recipient_ref": f"{namespace}:recipient:{recipient}", "time": sent,
                       "state": state, "details": obj.get(state) if state else None})
    return result


MESSAGE_VARIANTS = {"standardMessage", "contactMessage", "stickerMessage",
                    "remoteDeletedMessage", "updateMessage", "paymentNotification",
                    "giftBadge", "viewOnceMessage", "directStoryReplyMessage", "poll",
                    "adminDeletedMessage"}
DIRECTIONS = {"incoming", "outgoing", "directionless"}
UPDATES = {"simpleUpdate", "groupChange", "expirationTimerChange", "profileChange",
           "threadMerge", "sessionSwitchover", "individualCall", "groupCall",
           "learnedProfileChange", "pollTerminate", "pinMessage"}


# Explicit Desktop/libsignal v1 group-update role schema. Keep source data private.
GROUP_UPDATE_FIELDS = {
    "genericGroupUpdate": {"updaterAci":"aci"},
    "groupCreationUpdate": {"updaterAci":"aci"},
    "groupNameUpdate": {"updaterAci":"aci","newGroupName":"string"},
    "groupAvatarUpdate": {"updaterAci":"aci","wasRemoved":"bool"},
    "groupDescriptionUpdate": {"updaterAci":"aci","newDescription":"string"},
    "groupMembershipAccessLevelChangeUpdate": {"updaterAci":"aci","accessLevel":"enum"},
    "groupMemberLabelAccessLevelChangeUpdate": {"updaterAci":"aci","accessLevel":"enum"},
    "groupAttributesAccessLevelChangeUpdate": {"updaterAci":"aci","accessLevel":"enum"},
    "groupAnnouncementOnlyChangeUpdate": {"updaterAci":"aci","isAnnouncementOnly":"bool"},
    "groupAdminStatusUpdate": {"updaterAci":"aci","memberAci":"aci","wasAdminStatusGranted":"bool"},
    "groupMemberLeftUpdate": {"aci":"aci"},
    "groupMemberRemovedUpdate": {"removerAci":"aci","removedAci":"aci","deleteData":"bool"},
    "selfInvitedToGroupUpdate": {"inviterAci":"aci"},
    "selfInvitedOtherUserToGroupUpdate": {"inviteeServiceId":"service"},
    "groupUnknownInviteeUpdate": {"inviterAci":"aci","inviteeCount":"uint32"},
    "groupInvitationAcceptedUpdate": {"inviterAci":"aci","newMemberAci":"aci"},
    "groupInvitationDeclinedUpdate": {"inviterAci":"aci","inviteeAci":"aci"},
    "groupMemberJoinedUpdate": {"newMemberAci":"aci"},
    "groupMemberAddedUpdate": {"updaterAci":"aci","newMemberAci":"aci","hadOpenInvitation":"bool","inviterAci":"aci"},
    "groupSelfInvitationRevokedUpdate": {"revokerAci":"aci"},
    "groupInvitationRevokedUpdate": {"updaterAci":"aci","invitees":"invitees"},
    "groupJoinRequestUpdate": {"requestorAci":"aci"},
    "groupJoinRequestApprovalUpdate": {"requestorAci":"aci","updaterAci":"aci","wasApproved":"bool"},
    "groupJoinRequestCanceledUpdate": {"requestorAci":"aci"},
    "groupSequenceOfRequestsAndCancelsUpdate": {"requestorAci":"aci","count":"uint32"},
    "groupInviteLinkResetUpdate": {"updaterAci":"aci"},
    "groupInviteLinkEnabledUpdate": {"updaterAci":"aci","linkRequiresAdminApproval":"bool"},
    "groupInviteLinkAdminApprovalUpdate": {"updaterAci":"aci","linkRequiresAdminApproval":"bool"},
    "groupInviteLinkDisabledUpdate": {"updaterAci":"aci"},
    "groupMemberJoinedByLinkUpdate": {"newMemberAci":"aci"},
    "groupV2MigrationUpdate": {},
    "groupV2MigrationSelfInvitedUpdate": {},
    "groupV2MigrationInvitedMembersUpdate": {"invitedMembersCount":"uint32"},
    "groupV2MigrationDroppedMembersUpdate": {"droppedMembersCount":"uint32"},
    "groupExpirationTimerUpdate": {"expiresInMs":"uint64","updaterAci":"aci"},
    "groupTerminateChangeUpdate": {"updaterAci":"aci","deleteData":"bool"},
}

def _group_details(obj, schema, diagnostics, prefix=""):
    _fields(obj, set(schema), diagnostics)
    actors, details = [], {}
    for field, kind in schema.items():
        if field not in obj:
            continue
        if kind in {"aci", "pni", "service"}:
            value = _optional_string(obj, field)
            if value == "":
                diagnostics.add("empty-group-actor")
            actors.append({"role": prefix+field, "service_kind": kind, "service_id": value})
        elif kind == "invitees":
            for i, invitee in enumerate(_array(obj, field)):
                extra, _ = _group_details(_object(invitee),
                    {"inviterAci":"aci","inviteeAci":"aci","inviteePni":"pni"},
                    diagnostics, f"invitee:{i}:")
                actors.extend(extra)
        elif field == "accessLevel":
            details[field] = _enum_value(obj[field], ("UNKNOWN","ANY","MEMBER","ADMINISTRATOR","UNSATISFIABLE"), diagnostics)
        else:
            details.update(_typed_fields(obj, {field: kind}, diagnostics))
    return actors, details


def _enum_value(value, names, diagnostics):
    if value is None:
        return None
    if isinstance(value, str) and value in names:
        return value
    if type(value) is int and 0 <= value < len(names):
        return names[value]
    diagnostics.add("unsupported-enum-value")
    return None


def _message(obj: dict[str, Any], entity_id: str, namespace: str,
             diagnostics: set[str]) -> dict[str, Any]:
    _fields(obj, {"chatId", "authorId", "dateSent", "expireStartDate", "expiresInMs",
                  "revisions", "sms", "pinDetails"} | MESSAGE_VARIANTS | DIRECTIONS, diagnostics)
    chat = _identifier(obj, "chatId")
    author = _identifier(obj, "authorId")
    sent = timestamp(obj, "dateSent")
    _check_timestamp(sent, diagnostics, required=True)
    direction = _oneof(obj, DIRECTIONS, diagnostics)
    details = obj.get(direction, {}) if direction else {}
    _fields(details, {"dateReceived", "dateServerSent", "read", "sealedSender",
                      "sendStatus"} if direction != "directionless" else set(), diagnostics)
    received = timestamp(details, "dateReceived")
    server = timestamp(details, "dateServerSent")
    _check_timestamp(received, diagnostics)
    _check_timestamp(server, diagnostics)
    variant = _oneof(obj, MESSAGE_VARIANTS, diagnostics)
    payload = {"entity_id": entity_id, "chat_id": chat, "author_id": author,
               "conversation_ref": f"{namespace}:conversation:{chat}",
               "author_ref": f"{namespace}:recipient:{author}",
               "sent": sent, "received": received, "server_sent": server,
               "direction": direction, "direction_status": "known" if direction else "missing",
               "direction_details": details, "variant": variant, "body": None,
               "body_ranges": [], "body_range_unit": "utf16-code-unit",
               "attachments": [], "reactions": [], "quote": None, "revisions": [],
               "send_statuses": _send_statuses(details, entity_id, namespace, diagnostics)}
    _typed_fields(details, {"read": "bool", "sealedSender": "bool"}, diagnostics)
    _typed_fields(obj, {"sms": "bool", "expireStartDate": "uint64", "expiresInMs": "uint64"}, diagnostics)
    if "pinDetails" in obj:
        pin = _object(obj["pinDetails"])
        _fields(pin, {"pinnedAtTimestamp", "pinExpiresAtTimestamp", "pinNeverExpires"}, diagnostics)
        pinned = timestamp(pin, "pinnedAtTimestamp")
        _check_timestamp(pinned, diagnostics, required=True)
        expires = timestamp(pin, "pinExpiresAtTimestamp")
        _check_timestamp(expires, diagnostics)
        if "pinExpiresAtTimestamp" in pin and "pinNeverExpires" in pin:
            raise InvalidRecord("conflicting-pin-expiry")
        _typed_fields(pin, {"pinNeverExpires": "bool"}, diagnostics)
        payload["pin_details"] = {"pinned": pinned, "expires": expires,
                                  "never_expires": pin.get("pinNeverExpires")}
    if variant == "standardMessage":
        item = obj[variant]
        _fields(item, {"text", "attachments", "longText", "reactions", "quote", "linkPreview"}, diagnostics)
        if "text" in item:
            payload["body"], payload["body_ranges"] = _text(item["text"], diagnostics)
        payload["attachments"] = _attachments(item, entity_id, diagnostics)
        payload["reactions"] = _reactions(item, entity_id, namespace, diagnostics)
        if "quote" in item:
            payload["quote"] = _quote(item["quote"], entity_id, namespace, diagnostics)
        if "linkPreview" in item:
            previews = []
            for index, value in enumerate(_array(item, "linkPreview")):
                preview = _object(value)
                _fields(preview, {"url", "title", "image", "description", "date"}, diagnostics)
                typed = _typed_fields(preview, {"url": "string", "title": "string",
                                               "description": "string", "date": "uint64"}, diagnostics)
                if "image" in preview:
                    typed["image"] = _attachment(preview["image"],
                                                 f"{entity_id}:preview-image:{index}", diagnostics)
                previews.append(typed)
            payload["link_previews"] = previews
    elif variant == "poll":
        item = obj[variant]
        _fields(item, {"question", "options", "allowMultiple", "hasEnded", "reactions"}, diagnostics)
        question = _optional_string(item, "question")
        options = _array(item, "options")
        if question is None or len(options) < 2:
            diagnostics.add("invalid-or-incomplete-poll")
        typed_options = []
        for oi, option in enumerate(options):
            option = _object(option)
            _fields(option, {"option", "votes"}, diagnostics)
            label = _optional_string(option, "option")
            if label is None:
                diagnostics.add("missing-poll-option")
            votes = []
            voters = set()
            for vi, vote in enumerate(_array(option, "votes")):
                vote = _object(vote)
                _fields(vote, {"voterId", "voteCount"}, diagnostics)
                voter = _identifier(vote, "voterId")
                count = _typed_fields(vote, {"voteCount": "uint32"}, diagnostics).get("voteCount")
                if count is None:
                    diagnostics.add("missing-poll-vote-count")
                if voter in voters:
                    diagnostics.add("duplicate-poll-voter")
                voters.add(voter)
                votes.append({"entity_id": f"{entity_id}:option:{oi}:vote:{vi}",
                              "voter_ref": f"{namespace}:recipient:{voter}", "vote_count": count})
            typed_options.append({"option": label, "votes": votes})
        _typed_fields(item, {"allowMultiple": "bool", "hasEnded": "bool"}, diagnostics)
        payload["poll"] = {"question": question, "options": typed_options,
                           "allow_multiple": item.get("allowMultiple"),
                           "has_ended": item.get("hasEnded")}
        payload["reactions"] = _reactions(item, entity_id, namespace, diagnostics)
    elif variant == "updateMessage":
        update = obj[variant]
        event = _oneof(update, UPDATES, diagnostics)
        _fields(update, UPDATES, diagnostics)
        payload["event"] = {"entity_id": f"{entity_id}:event:0", "type": event,
                            "source": update.get(event) if event else None}
        if event in {"individualCall", "groupCall"}:
            call = update[event]
            _fields(call, {"callId", "type", "direction", "state", "startedCallTimestamp",
                           "endedCallTimestamp", "ringerRecipientId", "startedCallRecipientId", "read"},
                    diagnostics)
            payload["event"].update({"call_id": _uint64(call.get("callId")),
                                    "started": timestamp(call, "startedCallTimestamp"),
                                    "ended": timestamp(call, "endedCallTimestamp"),
                                    "direction": call.get("direction"), "state": call.get("state"),
                                    "ringer_id": call.get("ringerRecipientId"),
                                    "started_by_id": call.get("startedCallRecipientId")})
            _check_timestamp(payload["event"]["started"], diagnostics, required=True)
            _check_timestamp(payload["event"]["ended"], diagnostics)
            _typed_fields(call, {"callId": "uint64", "type": "enum", "direction": "enum",
                                 "state": "enum", "ringerRecipientId": "uint64",
                                 "startedCallRecipientId": "uint64", "read": "bool"}, diagnostics)
            individual = event == "individualCall"
            if individual:
                _fields(call, {"callId", "type", "direction", "state", "startedCallTimestamp", "read"}, diagnostics)
                payload["event"]["call_type"] = _enum_value(call.get("type"),
                    ("UNKNOWN_TYPE", "AUDIO_CALL", "VIDEO_CALL"), diagnostics)
                payload["event"]["direction"] = _enum_value(call.get("direction"),
                    ("UNKNOWN_DIRECTION", "INCOMING", "OUTGOING"), diagnostics)
                names = ("UNKNOWN_STATE", "ACCEPTED", "NOT_ACCEPTED", "MISSED", "MISSED_NOTIFICATION_PROFILE")
            else:
                _fields(call, {"callId", "state", "ringerRecipientId", "startedCallRecipientId",
                               "startedCallTimestamp", "endedCallTimestamp", "read"}, diagnostics)
                names = ("UNKNOWN_STATE", "GENERIC", "JOINED", "RINGING", "ACCEPTED", "DECLINED",
                         "MISSED", "MISSED_NOTIFICATION_PROFILE", "OUTGOING_RING")
            payload["event"]["state"] = _enum_value(call.get("state"), names, diagnostics)
        elif event in {"pinMessage", "pollTerminate"}:
            value = update[event]
            _fields(value, {"targetSentTimestamp", "authorId"} if event == "pinMessage"
                    else {"targetSentTimestamp", "question"}, diagnostics)
            target = timestamp(value, "targetSentTimestamp")
            _check_timestamp(target, diagnostics, required=True)
            payload["event"]["target_sent"] = target
            if event == "pinMessage":
                author_id = _identifier(value, "authorId")
                payload["event"].update({"target_author_id": author_id,
                    "target_author_ref": f"{namespace}:recipient:{author_id}"})
            else:
                question = _optional_string(value, "question")
                if question is None:
                    diagnostics.add("missing-poll-target-question")
                payload["event"]["target_question"] = question
        elif event == "groupChange":
            group = update[event]
            _fields(group, {"updates"}, diagnostics)
            updates = []
            for index, value in enumerate(_array(group, "updates")):
                entry = _object(value)
                if len(entry) != 1:
                    raise InvalidRecord("invalid-group-update-envelope")
                key, data = next(iter(entry.items()))
                data = _object(data)
                schema = GROUP_UPDATE_FIELDS.get(key)
                if schema is None:
                    diagnostics.add("uninterpreted-group-update-type")
                    actors, details = [], {}
                else:
                    actors, details = _group_details(data, schema, diagnostics)
                updates.append({"entity_id": f"{entity_id}:group-update:{index}",
                                "type": key, "source": data, "actors": actors,
                                "details": details, "supported": schema is not None})
            payload["event"]["updates"] = updates
            if not updates:
                diagnostics.add("empty-group-update")
        elif event == "simpleUpdate":
            data = update[event]
            _fields(data, {"type"}, diagnostics)
            payload["event"]["details"] = _typed_fields(data, {"type": "enum"}, diagnostics)
            payload["event"]["simple_type"] = _enum_value(data.get("type"),
                ("UNKNOWN", "JOINED_SIGNAL", "IDENTITY_UPDATE", "IDENTITY_VERIFIED", "IDENTITY_DEFAULT",
                 "CHANGE_NUMBER", "RELEASE_CHANNEL_DONATION_REQUEST", "END_SESSION", "CHAT_SESSION_REFRESH",
                 "BAD_DECRYPT", "PAYMENTS_ACTIVATED", "PAYMENT_ACTIVATION_REQUEST", "UNSUPPORTED_PROTOCOL_MESSAGE",
                 "REPORTED_SPAM", "BLOCKED", "UNBLOCKED", "MESSAGE_REQUEST_ACCEPTED"), diagnostics)
        elif event in {"expirationTimerChange", "profileChange", "threadMerge",
                       "sessionSwitchover", "learnedProfileChange"}:
            schemas = {"expirationTimerChange": {"expiresInMs": "uint64"},
                       "profileChange": {"previousName": "string", "newName": "string"},
                       "threadMerge": {"previousE164": "uint64"},
                       "sessionSwitchover": {"e164": "uint64"},
                       "learnedProfileChange": {"e164": "uint64", "username": "string", "sharedName": "string"}}
            data = update[event]
            schema = schemas[event]
            _fields(data, set(schema), diagnostics)
            if event == "learnedProfileChange" and len(set(schema).intersection(data)) > 1:
                raise InvalidRecord("conflicting-learned-profile")
            payload["event"]["details"] = _typed_fields(data, schema, diagnostics)
        else:
            diagnostics.add("uninterpreted-update")
    elif variant == "viewOnceMessage":
        item = obj[variant]
        _fields(item, {"attachment", "reactions"}, diagnostics)
        if "attachment" in item:
            wrapper = _object(item["attachment"])
            payload["attachments"].append(_attachment(wrapper.get("pointer"),
                f"{entity_id}:attachment:0", diagnostics, wrapper))
        payload["reactions"] = _reactions(item, entity_id, namespace, diagnostics)
    elif variant == "adminDeletedMessage":
        item = obj[variant]
        _fields(item, {"adminId"}, diagnostics)
        payload["event"] = {"entity_id": f"{entity_id}:event:0",
                            "type": "adminDeletedMessage", "admin_id": _identifier(item, "adminId")}
    elif variant == "remoteDeletedMessage":
        _fields(obj[variant], set(), diagnostics)
    else:
        diagnostics.add("uninterpreted-message-variant")
    payload["body_status"] = "known" if payload["body"] is not None else "not-exported"
    for index, value in enumerate(_array(obj, "revisions")):
        revision = _message(_object(value), f"{entity_id}:revision:{index}", namespace, diagnostics)
        revision["original_message_ref"] = entity_id
        revision["revision_index"] = index
        # A revision cannot import another conversation or author into its parent.
        same_context = revision["chat_id"] == chat and revision["author_id"] == author
        revision["revision_context_status"] = "consistent" if same_context else "conflict"
        if not same_context:
            diagnostics.add("revision-context-conflict")
        payload["revisions"].append(revision)
    return payload


def _inventory(name: str, stream: BinaryIO) -> InventoryEntry:
    stream.seek(0)
    digest = sha256()
    size = 0
    while block := stream.read(1024 * 1024):
        if not isinstance(block, bytes):
            raise TypeError("binary stream required")
        digest.update(block)
        size += len(block)
    stream.seek(0)
    return InventoryEntry(name, size, digest.hexdigest())


FRAME_NAMES = {"account", "recipient", "chat", "chatItem", "installedStickerPack",
               "adHocCall", "notificationProfile", "chatFolder", "hiddenStickerPack",
               "favoriteStickerList"}
RECIPIENT_VARIANTS = {"contact", "group", "distributionList", "self", "releaseNotes", "callLink", "deletedContact"}


def _version_description(obj):
    """Only bounded version numbers and types; never echo arbitrary strings."""
    if obj is None:
        return "invalid-object"
    if "version" not in obj:
        return "missing"
    value=obj["version"]
    if type(value) is int:
        return f"integer:{value}" if 0<=value<=999 else "integer:out-of-range"
    if isinstance(value,str):
        return "decimal-string:"+value if re.fullmatch(r"[0-9]{1,3}",value) else "other-string"
    if type(value) is bool:
        return "boolean"
    if value is None:
        return "null"
    if isinstance(value,Decimal):
        return "noninteger-number"
    return "non-scalar"


class CanonicalReader:
    """Single-use streaming adapter. No complete summary until fully consumed."""

    def __init__(self, metadata: BinaryIO, main: BinaryIO):
        if metadata is main:
            raise ValueError("distinct source streams required")
        self._metadata, self._main = metadata, main
        self.inventory = (_inventory("metadata.json", metadata), _inventory("main.jsonl", main))
        encoded = "".join(f"{f.name}\t{f.length}\t{f.sha256}\n" for f in self.inventory)
        self.namespace = sha256(encoded.encode("ascii")).hexdigest()
        self._started = False
        self._summary: ScanSummary | None = None
        self.profile = None
        self._native: set[str] = set()

    @property
    def summary(self) -> ScanSummary:
        if self._summary is None:
            raise RuntimeError("canonical scan not complete")
        return self._summary

    def _record(self, entry: InventoryEntry, offset: int, ordinal: int, raw: bytes,
                kind: str, disposition: str, source: Any, payload=None,
                diagnostics=()) -> CanonicalRecord:
        return CanonicalRecord(SCHEMA_VERSION, self.namespace,
                               f"{self.namespace}:record:{entry.name}:{ordinal}", kind,
                               RawRecordRef(entry.name, entry.sha256, offset, len(raw),
                                            ordinal, sha256(raw).hexdigest()),
                               disposition, tuple(sorted(set(diagnostics))), source, payload)

    def _frame(self, source: dict[str, Any], ordinal: int):
        if len(source) != 1:
            raise InvalidRecord("invalid-frame-envelope")
        kind, value = next(iter(source.items()))
        if kind not in FRAME_NAMES:
            return kind, "retained-unknown", None, ("unknown-frame",)
        obj = _object(value)
        diagnostics: set[str] = set()
        namespace = self.namespace
        payload: dict[str, Any] | None = None
        if kind == "chat":
            native = _identifier(obj, "id")
            recipient = _identifier(obj, "recipientId")
            entity = f"{namespace}:conversation:{native}"
            payload = {"entity_id": entity, "source_id": native, "recipient_id": recipient,
                       "recipient_ref": f"{namespace}:recipient:{recipient}"}
            schema = {key: "bool" for key in (
                "archived", "markedUnread", "dontNotifyForMentionsIfMuted", "notifyForCallsIfMuted",
                "notifyForMentionsIfMuted", "notifyForRepliesIfMuted", "showUnreadReminders")}
            schema.update({"pinnedOrder": "uint32", "expirationTimerMs": "uint64",
                           "muteUntilMs": "uint64", "expireTimerVersion": "uint32"})
            _fields(obj, set(schema) | {"id", "recipientId", "style"}, diagnostics)
            payload["settings"] = _typed_fields(obj, schema, diagnostics)
            if "style" in obj:
                _object(obj["style"])
                diagnostics.add("uninterpreted-chat-style")
        elif kind == "recipient":
            native = _identifier(obj, "id")
            variant = _oneof(obj, RECIPIENT_VARIANTS, diagnostics)
            entity = f"{namespace}:recipient:{native}"
            payload = {"entity_id": entity, "source_id": native, "variant": variant,
                       "profile": _recipient_profile(variant, obj.get(variant, {}), diagnostics)}
            _fields(obj, {"id"} | RECIPIENT_VARIANTS, diagnostics)
        elif kind == "chatItem":
            entity = f"{namespace}:message:{ordinal}"
            payload = _message(obj, entity, namespace, diagnostics)
        elif kind == "account":
            entity = f"{namespace}:account:0"
            payload = {"entity_id": entity, "profile": _account_profile(obj, diagnostics)}
        elif kind == "adHocCall":
            entity = f"{namespace}:call:{ordinal}"
            _fields(obj, {"callId", "recipientId", "state", "callTimestamp"}, diagnostics)
            payload = {"entity_id": entity, "call_id": _identifier(obj, "callId"),
                       "recipient_id": _identifier(obj, "recipientId"),
                       "state": _enum_value(obj.get("state"), ("UNKNOWN_STATE", "GENERIC"), diagnostics), "started": timestamp(obj, "callTimestamp")}
            _typed_fields(obj, {"state": "enum"}, diagnostics)
            _check_timestamp(payload["started"], diagnostics, required=True)
        else:
            return kind, "unsupported", None, ("uninterpreted-frame",)
        if kind in {"chat", "recipient", "account"}:
            duplicate = entity in self._native
            self._native.add(entity)
            if duplicate:
                diagnostics.add("duplicate-native-id")
                return kind, "duplicate", payload, diagnostics
        return kind, "unsupported" if diagnostics else "interpreted", payload, diagnostics

    def records(self) -> Iterator[CanonicalRecord]:
        if self._started:
            raise RuntimeError("canonical reader is single-use")
        self._started = True
        metadata_entry, main_entry = self.inventory
        counts: Counter[str] = Counter()
        metadata_raw = self._metadata.read()
        if len(metadata_raw) != metadata_entry.length or sha256(metadata_raw).hexdigest() != metadata_entry.sha256:
            raise SourceChangedError("metadata stream changed")
        metadata = None
        metadata_missing = False
        try:
            metadata = _object(decode_json(metadata_raw))
            metadata_ok = type(metadata.get("version")) is int and metadata["version"] == 1
            metadata_missing = "version" not in metadata
            metadata_error = (None if metadata_ok else "missing-metadata-version" if metadata_missing
                              else "unsupported-metadata-version")
        except InvalidRecord as exc:
            metadata_ok = False
            metadata_error = str(exc)
        first = self._main.readline()
        header = None
        try:
            header = _object(decode_json(first))
            header_ok = header.get("version") == "1"
        except InvalidRecord:
            header_ok = False
        # Signal versions the local wrapper separately from the BackupInfo stream.
        # An absent wrapper version permits only explicitly incomplete recovery.
        supported = metadata_ok and header_ok
        recoverable = metadata_missing and header_ok
        compatible = supported or recoverable
        self.profile={"metadata_version":_version_description(metadata),
                      "header_version":_version_description(header),"supported":supported}
        if recoverable:
            self.profile["recoverable"] = True
        metadata_disposition = ("interpreted" if supported and metadata.keys() == {"version"} else
                                "malformed" if metadata is None else "unsupported")
        diagnostics = () if metadata_disposition == "interpreted" else (
            metadata_error or "unsupported-header-or-metadata-fields",)
        counts[metadata_disposition] += 1
        yield self._record(metadata_entry, 0, 1, metadata_raw, "metadata",
                           metadata_disposition, metadata, diagnostics=diagnostics)
        digest = sha256()
        offset = 0
        for ordinal, raw in enumerate(chain((first,) if first else (), self._main), 1):
            digest.update(raw)
            source = None
            payload = None
            kind = "backupInfo" if ordinal == 1 else "unknown"
            diagnostics = ()
            try:
                if not raw.strip(b" \t\r\n"):
                    disposition = "blank"
                else:
                    source = _object(decode_json(raw))
                    if not compatible:
                        disposition, diagnostics = "unsupported", ("unsupported-source-profile",)
                    elif ordinal == 1:
                        extra: set[str] = set()
                        _fields(source, {"version", "backupTimeMs", "currentAppVersion",
                                         "firstAppVersion", "mediaRootBackupKey", "debugInfo"}, extra)
                        _typed_fields(source, {"currentAppVersion": "string", "firstAppVersion": "string",
                                               "mediaRootBackupKey": "string", "debugInfo": "string"}, extra)
                        payload = {"backup_time": timestamp(source, "backupTimeMs")}
                        _check_timestamp(payload["backup_time"], extra)
                        disposition = "unsupported" if extra else "interpreted"
                        diagnostics = extra
                    else:
                        kind, disposition, payload, diagnostics = self._frame(source, ordinal)
            except (InvalidRecord, RecursionError) as exc:
                disposition, diagnostics = "malformed", (
                    str(exc) if isinstance(exc, InvalidRecord) else "record-depth-exhaustion",)
                payload = None
            counts[disposition] += 1
            yield self._record(main_entry, offset, ordinal, raw, kind, disposition,
                               source, payload, diagnostics)
            offset += len(raw)
        if offset != main_entry.length or digest.hexdigest() != main_entry.sha256:
            raise SourceChangedError("JSONL stream changed")
        self._summary = ScanSummary(sum(counts.values()), dict(sorted(counts.items())),
                                    compatible and not (counts.keys() - {"interpreted", "blank"}))
