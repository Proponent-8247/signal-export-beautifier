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
ADAPTER_ID = "desktop-plaintext-v1"
ADAPTER_VERSION = "v1.0.0"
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
        if "style" in item and item["style"] not in (
                "NONE", "BOLD", "ITALIC", "SPOILER", "STRIKETHROUGH", "MONOSPACE",
                0, 1, 2, 3, 4, 5):
            diagnostics.add("unsupported-body-style")
    return body, ranges


def _attachment(pointer: Any, entity_id: str, diagnostics: set[str],
                wrapper: dict[str, Any] | None = None) -> dict[str, Any]:
    obj = _object(pointer)
    locator = _object(obj.get("locatorInfo", {}))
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
        attachments.append({"name": _optional_string(item, "fileName"),
                            "mime": _optional_string(item, "contentType"),
                            "thumbnail": thumbnail})
    return {"entity_id": f"{owner}:quote:0", "author_id": author,
            "author_ref": f"{namespace}:recipient:{author}" if author is not None else None,
            "target_sent": target, "body": body, "body_ranges": ranges,
            "attachments": attachments, "type": obj.get("type"),
            "private_reply_group_recipient_id": obj.get("privateReplyGroupRecipientId"),
            "unknown_private_reply": obj.get("unknownPrivateReply"),
            "resolution": "unresolved", "target_ref": None}


MESSAGE_VARIANTS = {"standardMessage", "contactMessage", "stickerMessage",
                    "remoteDeletedMessage", "updateMessage", "paymentNotification",
                    "giftBadge", "viewOnceMessage", "directStoryReplyMessage", "poll",
                    "adminDeletedMessage"}
DIRECTIONS = {"incoming", "outgoing", "directionless"}
UPDATES = {"simpleUpdate", "groupChange", "expirationTimerChange", "profileChange",
           "threadMerge", "sessionSwitchover", "individualCall", "groupCall",
           "learnedProfileChange", "pollTerminate", "pinMessage"}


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
               "attachments": [], "reactions": [], "quote": None, "revisions": []}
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
            payload["link_previews"] = _array(item, "linkPreview")
            diagnostics.add("uninterpreted-link-preview")
    elif variant == "poll":
        item = obj[variant]
        _fields(item, {"question", "options", "allowMultiple", "hasEnded", "reactions"}, diagnostics)
        question = _optional_string(item, "question")
        options = _array(item, "options")
        if question is None or len(options) < 2:
            diagnostics.add("invalid-or-incomplete-poll")
        for option in options:
            option = _object(option)
            _fields(option, {"option", "votes"}, diagnostics)
            _optional_string(option, "option")
            for vote in _array(option, "votes"):
                _object(vote)
            if option.get("votes"):
                diagnostics.add("uninterpreted-poll-votes")
        payload["poll"] = {"question": question, "options": options,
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
        else:
            diagnostics.add("uninterpreted-update")
    elif variant == "remoteDeletedMessage":
        _fields(obj[variant], set(), diagnostics)
    else:
        diagnostics.add("uninterpreted-message-variant")
    for index, value in enumerate(_array(obj, "revisions")):
        revision = _message(_object(value), f"{entity_id}:revision:{index}", namespace, diagnostics)
        revision["original_message_ref"] = entity_id
        revision["revision_index"] = index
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
RECIPIENT_VARIANTS = {"contact", "group", "distributionList", "self", "releaseNotes", "callLink"}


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
            _fields(obj, {"id", "recipientId"}, diagnostics)
        elif kind == "recipient":
            native = _identifier(obj, "id")
            variant = _oneof(obj, RECIPIENT_VARIANTS, diagnostics)
            entity = f"{namespace}:recipient:{native}"
            payload = {"entity_id": entity, "source_id": native, "variant": variant,
                       "profile": obj.get(variant) if variant else None}
            _fields(obj, {"id"} | RECIPIENT_VARIANTS, diagnostics)
            if variant and obj[variant]:
                diagnostics.add("uninterpreted-recipient-profile")
        elif kind == "chatItem":
            entity = f"{namespace}:message:{ordinal}"
            payload = _message(obj, entity, namespace, diagnostics)
        elif kind == "account":
            entity = f"{namespace}:account:0"
            payload = {"entity_id": entity}
            if obj:
                diagnostics.add("uninterpreted-account")
        elif kind == "adHocCall":
            entity = f"{namespace}:call:{ordinal}"
            _fields(obj, {"callId", "recipientId", "state", "callTimestamp"}, diagnostics)
            payload = {"entity_id": entity, "call_id": _identifier(obj, "callId"),
                       "recipient_id": _identifier(obj, "recipientId"),
                       "state": obj.get("state"), "started": timestamp(obj, "callTimestamp")}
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
        try:
            metadata = _object(decode_json(metadata_raw))
            metadata_ok = type(metadata.get("version")) is int and metadata["version"] == 1
            metadata_error = None if metadata_ok else "unsupported-metadata-version"
        except InvalidRecord as exc:
            metadata_ok = False
            metadata_error = str(exc)
        first = self._main.readline()
        try:
            header = _object(decode_json(first))
            header_ok = header.get("version") == "1"
        except InvalidRecord:
            header_ok = False
        compatible = metadata_ok and header_ok
        metadata_disposition = ("interpreted" if compatible and metadata.keys() == {"version"} else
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
