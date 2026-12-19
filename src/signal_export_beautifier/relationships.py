"""Exact identity and relationship resolution over replayable canonical records."""
from __future__ import annotations

from collections import Counter
import base64
import binascii
from copy import deepcopy
from dataclasses import replace
from typing import Any, Iterable

from .canonical import CanonicalRecord, SCHEMA_VERSION


def _messages(payload: dict[str, Any], *, context_only=False):
    yield payload
    for revision in payload.get("revisions", []):
        if context_only and (revision.get("revision_context_status") != "consistent" or
                             revision.get("chat_id") != payload.get("chat_id") or
                             revision.get("author_id") != payload.get("author_id")):
            continue
        yield from _messages(revision, context_only=context_only)


def _service_key(kind, value):
    if kind != "service":
        return kind,value
    # libsignal's standard variable-width ServiceId: 16-byte ACI or 0x01 + 16-byte PNI.
    try:
        raw=base64.b64decode(value,validate=True)
        if base64.b64encode(raw).decode("ascii")!=value:
            return None
    except (ValueError,TypeError,binascii.Error):
        return None
    if len(raw)==16:
        return "aci",value
    if len(raw)==17 and raw[0]==1:
        return "pni",base64.b64encode(raw[1:]).decode("ascii")
    return None


def group_members(profile):
    """Yield membership state, member, and enclosing membership record."""
    group=(profile or {}).get("snapshot") or {}
    for key,state in (("members","member"),("membersPendingProfileKey","invited"),
                      ("membersPendingAdminApproval","pending-approval"),("membersBanned","banned")):
        for entry in group.get(key,[]):
            yield state,entry["member"] if state=="invited" else entry,entry


class RelationshipIndex:
    """A derived index containing identity counts and exact quote candidates.

    Callers add all records before resolving any references. Never choose one
    candidate from multiple matches. The index is disposable, not source data.
    """

    def __init__(self, namespace: str):
        self.namespace = namespace
        self._entities: Counter[str] = Counter()
        self._recipient_kinds: dict[str, str | None] = {}
        self._call_ids: Counter[str] = Counter()
        self._services: dict[tuple[str,str], tuple[str,int]] = {}
        self._conversation_by_recipient: dict[str, tuple[str, int]] = {}
        self._targets: dict[tuple[str, str, str], tuple[str, int]] = {}
        self._poll_targets: dict[tuple[str, str, str], tuple[str, int]] = {}
        self._record_ids: set[str] = set()
        self._sealed = False

    def _check(self, record: CanonicalRecord) -> None:
        if record.schema != SCHEMA_VERSION or record.namespace != self.namespace:
            raise ValueError("incompatible canonical record")

    @staticmethod
    def _add(index: dict, key: Any, entity: str) -> None:
        first, count = index.get(key, (entity, 0))
        index[key] = (first, count + 1)

    def add(self, record: CanonicalRecord) -> None:
        if self._sealed:
            raise RuntimeError("relationship index is sealed")
        self._check(record)
        if record.id in self._record_ids:
            raise ValueError("duplicate raw record identity")
        self._record_ids.add(record.id)
        payload = record.payload
        if payload is None:
            return
        entity = payload.get("entity_id")
        if entity:
            self._entities[entity] += 1
        if record.kind == "recipient":
            self._recipient_kinds[entity] = payload.get("variant")
            if payload.get("variant") == "contact":
                for service in ("aci", "pni"):
                    value = (payload.get("profile") or {}).get(service)
                    if isinstance(value,str) and value:
                        self._add(self._services,(service,value),entity)
        if record.kind == "chat":
            self._add(self._conversation_by_recipient, payload["recipient_id"], entity)
        if record.kind == "adHocCall":
            self._call_ids[payload["call_id"]] += 1
        if record.kind == "chatItem":
            for item in _messages(payload, context_only=True):
                if item is not payload:
                    self._entities[item["entity_id"]] += 1
                sent = item["sent"]
                if sent["status"] == "known":
                    key = (item["chat_id"], item["author_id"], sent["utc_ms"])
                    self._add(self._targets, key, item["entity_id"])
                    poll = item.get("poll")
                    if poll and isinstance(poll.get("question"), str):
                        self._add(self._poll_targets, (item["chat_id"], sent["utc_ms"], poll["question"]), item["entity_id"])

    @classmethod
    def build(cls, namespace: str, records: Iterable[CanonicalRecord]) -> RelationshipIndex:
        result = cls(namespace)
        for record in records:
            result.add(record)
        result.seal()
        return result

    def seal(self) -> None:
        self._sealed = True

    def _status(self, entity: str | None) -> str:
        if entity is None:
            return "not-exported"
        count = self._entities.get(entity, 0)
        return "resolved" if count == 1 else "ambiguous" if count > 1 else "unresolved"

    def _required(self, payload: dict[str, Any], ref: str, status: str,
                  diagnostics: set[str]) -> None:
        state = self._status(payload.get(ref))
        payload[status] = state
        if state != "resolved":
            diagnostics.add(f"{ref.replace('_', '-')}-{state}")

    def _resolve_quote(self, quote: dict[str, Any], item: dict[str, Any],
                       diagnostics: set[str]) -> None:
        self._required(quote, "author_ref", "author_status", diagnostics)
        quote["target_ref"] = None
        target = quote["target_sent"]
        if target["status"] == "missing":
            quote["resolution"] = "not-exported"
            return
        chat_id = item["chat_id"]
        if quote.get("unknown_private_reply"):
            quote["resolution"] = "unresolved"
            diagnostics.add("quote-private-context-unresolved")
            return
        group = quote.get("private_reply_group_recipient_id")
        if group is not None:
            group_ref = f"{self.namespace}:recipient:{group}"
            state = self._status(group_ref)
            if state != "resolved" or self._recipient_kinds.get(group_ref) != "group":
                quote["resolution"] = "ambiguous" if state == "ambiguous" else "unresolved"
                diagnostics.add("quote-private-context-invalid-group")
                return
            candidate, count = self._conversation_by_recipient.get(group, ("", 0))
            if count != 1 or self._status(candidate) != "resolved":
                quote["resolution"] = "ambiguous" if count > 1 else "unresolved"
                diagnostics.add("quote-private-context-" + quote["resolution"])
                return
            chat_id = candidate.rsplit(":", 1)[1]
        if (target["status"] != "known" or quote["author_status"] != "resolved"
                or self._status(f"{self.namespace}:conversation:{chat_id}") != "resolved"):
            quote["resolution"] = "unresolved"
        else:
            candidate, count = self._targets.get((chat_id, quote["author_id"], target["utc_ms"]),
                                                 ("", 0))
            quote["resolution"] = "resolved" if count == 1 else "ambiguous" if count > 1 else "unresolved"
            if count == 1:
                quote["target_ref"] = candidate
        if quote["resolution"] != "resolved":
            diagnostics.add("quote-target-" + quote["resolution"])

    def _resolve_event_target(self, event, item, diagnostics):
        event["target_ref"] = None
        kind = event["type"]
        target = event["target_sent"]
        eligible = (target["status"] == "known" and item["conversation_status"] == "resolved")
        if kind == "pinMessage":
            self._required(event, "target_author_ref", "target_author_status", diagnostics)
            eligible = eligible and event["target_author_status"] == "resolved"
            key = (item["chat_id"], event["target_author_id"], target["utc_ms"])
            index = self._targets
        else:
            eligible = eligible and isinstance(event["target_question"], str)
            key = (item["chat_id"], target["utc_ms"], event["target_question"])
            index = self._poll_targets
        candidate, count = index.get(key, ("", 0)) if eligible else ("", 0)
        state = "ambiguous" if count > 1 else "unresolved"
        if count == 1 and candidate != item["entity_id"] and self._status(candidate) == "resolved":
            event["target_ref"] = candidate
            state = "resolved"
        event["target_status"] = state
        if state != "resolved":
            diagnostics.add("event-target-" + state)

    def _resolve_member(self, entry, kind, field, prefix, diagnostics):
        value=entry.get(field)
        key=_service_key(kind,value) if isinstance(value,str) and value else None
        candidate,count=self._services.get(key,("",0))
        state=self._status(candidate) if count==1 else "ambiguous" if count>1 else "unresolved"
        if state=="ambiguous":
            diagnostics.add("ambiguous-group-membership-identity")
        if value and key is None:
            diagnostics.add("invalid-group-membership-service-id")
        entry[prefix+"_status"]=state
        entry[prefix+"_ref"]=candidate if state=="resolved" else None

    def resolve(self, record: CanonicalRecord) -> CanonicalRecord:
        if not self._sealed:
            raise RuntimeError("relationship index is not sealed")
        self._check(record)
        if record.payload is None:
            return record
        payload = deepcopy(record.payload)
        diagnostics = set(record.diagnostics)
        if record.kind in {"chat", "recipient", "account"}:
            payload["identity_status"] = self._status(payload["entity_id"])
            if payload["identity_status"] != "resolved":
                diagnostics.add("native-identity-ambiguous")
        if record.kind=="recipient" and payload.get("variant")=="group":
            for state,member,entry in group_members(payload.get("profile")):
                self._resolve_member(member,"aci" if state in {"member","pending-approval"} else "service",
                                     "userId","recipient",diagnostics)
                if state=="invited" and "addedByUserId" in entry:
                    self._resolve_member(entry,"aci","addedByUserId","inviter",diagnostics)
        if record.kind == "chat":
            self._required(payload, "recipient_ref", "recipient_status", diagnostics)
        if record.kind == "adHocCall":
            payload["recipient_ref"] = f"{self.namespace}:recipient:{payload['recipient_id']}"
            self._required(payload, "recipient_ref", "recipient_status", diagnostics)
            if payload["recipient_status"]=="resolved" and self._recipient_kinds.get(payload["recipient_ref"])!="callLink":
                payload["recipient_status"]="invalid-kind"
                diagnostics.add("call-link-recipient-invalid-kind")
            payload["call_identity_status"]="resolved" if self._call_ids[payload["call_id"]]==1 else "ambiguous"
            if payload["call_identity_status"]!="resolved":
                diagnostics.add("duplicate-native-call-id")
        if record.kind == "chatItem":
            for item in _messages(payload):
                self._required(item, "conversation_ref", "conversation_status", diagnostics)
                self._required(item, "author_ref", "author_status", diagnostics)
                for reaction in item["reactions"]:
                    self._required(reaction, "author_ref", "author_status", diagnostics)
                for status in item.get("send_statuses", []):
                    self._required(status, "recipient_ref", "recipient_status", diagnostics)
                for option in (item.get("poll") or {}).get("options", []):
                    for vote in option["votes"]:
                        self._required(vote, "voter_ref", "voter_status", diagnostics)
                        if (vote["voter_status"] == "resolved" and
                                self._recipient_kinds.get(vote["voter_ref"]) not in {"self", "contact"}):
                            vote["voter_status"] = "invalid-kind"
                            diagnostics.add("poll-voter-invalid-kind")
                if item["quote"] is not None:
                    self._resolve_quote(item["quote"], item, diagnostics)
                event = item.get("event")
                if event:
                    if event["type"] in {"pinMessage", "pollTerminate"}:
                        self._resolve_event_target(event, item, diagnostics)
                    for update in event.get("updates", []):
                        for actor in update["actors"]:
                            candidate,count = self._services.get(_service_key(actor["service_kind"],actor["service_id"]),("",0))
                            state = self._status(candidate) if count==1 else "ambiguous" if count>1 else "unresolved"
                            actor["recipient_status"] = state
                            actor["recipient_ref"] = candidate if state=="resolved" else None
                            if state!="resolved":
                                diagnostics.add("group-actor-"+state)
                    for key in ("ringer_id", "started_by_id", "admin_id"):
                        if event.get(key) is not None:
                            ref = key.removesuffix("_id") + "_ref"
                            event[ref] = f"{self.namespace}:recipient:{event[key]}"
                            self._required(event, ref, key.removesuffix("_id") + "_status", diagnostics)
        disposition = record.disposition
        if disposition == "interpreted" and diagnostics:
            disposition = "unsupported"
        return replace(record, payload=payload, diagnostics=tuple(sorted(diagnostics)),
                       disposition=disposition)
