"""Fail-closed projection of private canonical records into scoped derivatives."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
import re
from typing import Any, Callable, Iterable, Iterator, Mapping

from .canonical import CanonicalRecord, SCHEMA_VERSION, canonical_json, GROUP_UPDATE_FIELDS
from .relationships import group_members

VIEW_SCHEMA = "v1.0.0"
POLICY_VERSION = "v1.0.0"
HEX_DIGEST = re.compile(r"[0-9a-f]{64}\Z")
KNOWN_VARIANTS = {"standardMessage", "contactMessage", "stickerMessage",
                  "remoteDeletedMessage", "updateMessage", "paymentNotification",
                  "giftBadge", "viewOnceMessage", "directStoryReplyMessage", "poll",
                  "adminDeletedMessage", "adHocCall"}
EVENT_TYPES = {"simpleUpdate", "groupChange", "expirationTimerChange", "profileChange",
               "threadMerge", "sessionSwitchover", "individualCall", "groupCall",
               "learnedProfileChange", "pollTerminate", "pinMessage", "adminDeletedMessage", "adHocCall"}
SIGNATURES = {"png", "jpeg", "gif", "webp", "pdf", "ogg", "mp3", "iso-base-media", "wav", "ebml", "unknown"}


# Rich details are permitted only in the explicit private-viewer policy.
PRIVATE_PROFILE_FIELDS = {
    "contact": {"username","e164","profileGivenName","profileFamilyName","note","systemGivenName",
                "systemFamilyName","systemNickname","blocked","profileSharing","hideStory","visibility",
                "identityState","avatarColor","blockedAtTimestamp","hiddenAtTimestamp",
                "nickname.given","nickname.family","sharedName.given","sharedName.family",
                "registration.type","registration.unregisteredTimestamp"},
    "self": {"avatarColor","givenName","familyName","username","bioText","bioEmoji"},
    "group": {"whitelisted","hideStory","storySendMode","blocked","avatarColor","blockedAtTimestamp",
              "deletedTombstone","snapshot.title","snapshot.description","snapshot.version",
              "snapshot.announcementsOnly","snapshot.terminated","snapshot.disappearingMessagesDuration",
              "snapshot.accessControl.attributes","snapshot.accessControl.members",
              "snapshot.accessControl.addFromInviteLink","snapshot.accessControl.memberLabel",
              "snapshot.members.exported","snapshot.membersPendingProfileKey.exported",
              "snapshot.membersPendingAdminApproval.exported","snapshot.membersBanned.exported"},
    "callLink": {"name","restrictions","expirationMs"},
}
GROUP_DETAIL_FIELDS = {name: {key for key, kind in fields.items()
                              if kind not in {'aci','pni','service','invitees'}}
                       for name, fields in GROUP_UPDATE_FIELDS.items()}
EVENT_DETAIL_FIELDS = {'profileChange': {'previousName','newName'},
                       'learnedProfileChange': {'sharedName'}, 'pollTerminate': {'question'}}
PRIVATE_EVENT_DETAIL_FIELDS = {'threadMerge': {'previousE164'},
                               'sessionSwitchover': {'e164'},
                               'learnedProfileChange': {'e164','username'},
                               'individualCall': {'read'}, 'groupCall': {'read'}}
PRIVATE_CHAT_FIELDS = {"archived","markedUnread","dontNotifyForMentionsIfMuted","notifyForCallsIfMuted",
                       "notifyForMentionsIfMuted","notifyForRepliesIfMuted","showUnreadReminders",
                       "pinnedOrder","expirationTimerMs","muteUntilMs","expireTimerVersion"}


class IncompleteProjection(ValueError):
    """A strict derivative cannot satisfy its completeness policy."""


@dataclass(frozen=True)
class ProjectionPolicy:
    conversation_ids: tuple[str, ...]
    mode: str = "share"
    include_media: bool = False
    hide_owner: bool = True
    redact_literals: tuple[str, ...] = ()
    best_effort: bool = False

    def __post_init__(self):
        if (self.mode not in {"share", "private-viewer"} or not self.conversation_ids
                or len(set(self.conversation_ids)) != len(self.conversation_ids)
                or any(not isinstance(v, str) or not v for v in self.conversation_ids)):
            raise ValueError("explicit unique conversation selection and mode required")
        if any(not isinstance(v, str) or not v for v in self.redact_literals):
            raise ValueError("redactions must be nonempty strings")
        if self.redact_literals and self.include_media:
            raise ValueError("literal redaction cannot sanitize media")


def conversation_sort_key(entity):
    # Canonical IDs have normalized decimal suffixes, including full uint64 values.
    prefix, _, number = entity.rpartition(":")
    namespace, _, kind = prefix.rpartition(":")
    return namespace, kind != "conversation", kind, len(number), number


def call_link_conversation(namespace, recipient_id):
    return f"{namespace}:call-link:{recipient_id}"


def _eligible_revisions(payload: dict[str, Any]):
    for revision in payload.get("revisions", []):
        if (revision.get("revision_context_status") == "consistent" and
                revision.get("conversation_ref") == payload.get("conversation_ref") and
                revision.get("author_ref") == payload.get("author_ref")):
            yield revision


def _walk_messages(payload: dict[str, Any]):
    yield payload
    for revision in _eligible_revisions(payload):
        yield from _walk_messages(revision)


def _attachment_refs(item: dict[str, Any]):
    # The exporter must receive only blobs actually referenced by this view.
    # Quote thumbnails and link previews are deliberately excluded.
    yield from item.get("attachments", [])


def _name(profile: dict[str, Any] | None, variant: str | None, account: dict[str, Any],
          hide_owner: bool) -> str:
    profile = profile or {}
    if variant == "self":
        if hide_owner:
            return "You"
        label = " ".join(v for v in (account.get("givenName"), account.get("familyName"))
                         if isinstance(v, str) and v)
        return label or "You"
    if variant == "group":
        title = (profile.get("snapshot") or {}).get("title")
        return title if isinstance(title, str) and title else "Group"
    if variant == "callLink":
        name = profile.get("name")
        return name if isinstance(name, str) and name else "Call link"
    if variant == "releaseNotes":
        return "Signal release notes"
    if variant == "deletedContact":
        return "Deleted contact"
    for alias in ("nickname", "sharedName"):
        values = profile.get(alias) or {}
        label = " ".join(v for v in (values.get("given"), values.get("family"))
                         if isinstance(v, str) and v)
        if label:
            return label
    for given, family in (("systemGivenName", "systemFamilyName"),
                          ("profileGivenName", "profileFamilyName")):
        label = " ".join(v for v in (profile.get(given), profile.get(family))
                         if isinstance(v, str) and v)
        if label:
            return label
    for key in ("systemNickname", "username"):
        if isinstance(profile.get(key), str) and profile[key]:
            return profile[key]
    return "Unknown recipient"


def _time(value: Any) -> dict[str, Any]:
    if isinstance(value, dict) and value.get("status") == "known":
        exact = value.get("utc_ms")
        if isinstance(exact, str) and re.fullmatch(r"(?:0|[1-9][0-9]{0,19})", exact):
            return {"status": "known", "utc_ms": exact}
    status = value.get("status") if isinstance(value, dict) else None
    return {"status": status if status in {"missing", "invalid", "ambiguous"} else "missing",
            "utc_ms": None}


def _valid_media(value: Any) -> bool:
    return (isinstance(value, dict) and value.get("status") == "resolved"
            and isinstance(value.get("sha256"), str) and HEX_DIGEST.fullmatch(value["sha256"])
            and type(value.get("size")) is int and value["size"] >= 0
            and value.get("signature") in SIGNATURES)


class Projection:
    """Plan a scoped view from a replayable verified private canonical stream.

    Stores only identity maps and counts, not the complete messages or raw
    source. The factory must replay the same records for all passes.
    """

    def __init__(self, records: Callable[[], Iterable[CanonicalRecord]], policy: ProjectionPolicy,
                 *, source_complete: bool, media: Mapping[str, dict[str, Any]] | None = None,
                 source_verification: str = "full", long_text_loader=None):
        if source_verification not in {"full", "records-and-selected-media"}:
            raise ValueError("unknown source verification coverage")
        self._factory = records
        self._redaction = (re.compile("|".join(re.escape(v) for v in sorted(set(policy.redact_literals),
                              key=lambda x: (-len(x), x)))) if policy.redact_literals else None)
        self.policy = policy
        self._media = media or {}
        self._long_text_loader = long_text_loader
        self._long_text_states = {}
        self._selected = {entity: f"chat-{i+1}" for i, entity in enumerate(sorted(policy.conversation_ids, key=conversation_sort_key))}
        self._message_ids: dict[str, str] = {}
        self._recipient_ids: dict[str, str] = {}
        self._profiles: dict[str, tuple[str | None, dict[str, Any] | None]] = {}
        self._chat_peers: dict[str, str] = {}
        self._chat_settings: dict[str, dict] = {}
        self._account: dict[str, Any] = {}
        self._counts = Counter()
        self._warnings: set[str] = set()
        self._blob_ids: dict[str, tuple[int, str]] = {}
        self._input_digest = None
        if not source_complete:
            self._warnings.add("source-not-fully-interpreted")
        self._prepare()
        self.complete = not self._warnings
        if not self.complete and not policy.best_effort:
            raise IncompleteProjection("strict scoped projection is incomplete")
        self.header = {
            "schema": VIEW_SCHEMA, "policy": POLICY_VERSION, "mode": policy.mode,
            "complete": self.complete, "conversation_count": len(self._selected),
            "message_count": sum(self._counts.values()), "media_included": policy.include_media,
            "owner_hidden": policy.hide_owner, "literal_redaction": bool(policy.redact_literals),
            "warnings": sorted(self._warnings),
            "notices": (["This view is not anonymized.",
                         "Included media may disclose identities in its contents or metadata."]
                        if policy.include_media else ["This view is not anonymized."]),
        }
        if policy.mode=="private-viewer":
            self.header["notices"].append("Private viewer: scoped profile, membership and audit details may identify people. Do not share without review.")
        if source_verification == "records-and-selected-media":
            self.header["notices"].append("Records and included media verified; other private source objects were not reverified. Run verify on the private archive for full integrity.")

    def _replay(self):
        digest = sha256()
        for record in self._factory():
            if record.schema != SCHEMA_VERSION:
                raise ValueError("unsupported private canonical schema")
            digest.update(canonical_json(record).encode("ascii") + b"\n")
            yield record
        result = digest.hexdigest()
        if self._input_digest is None:
            self._input_digest = result
        elif result != self._input_digest:
            raise ValueError("private canonical records changed during projection")

    def _add_recipient(self, ref: Any):
        if isinstance(ref, str) and ref not in self._recipient_ids:
            self._recipient_ids[ref] = f"recipient-{len(self._recipient_ids)+1}"

    def _prepare(self):
        for record in self._replay():
            payload = record.payload
            if not payload:
                continue
            if record.kind=="recipient" and payload.get("variant")=="callLink":
                key=call_link_conversation(record.namespace,payload["source_id"])
                if key in self._selected:
                    if key in self._chat_peers:
                        raise ValueError("ambiguous selected call link")
                    self._chat_peers[key]=payload["entity_id"]
                    self._add_recipient(payload["entity_id"])
                    if record.disposition!="interpreted":
                        self._warnings.add("selected-call-link-incomplete")
            elif record.kind=="adHocCall":
                key=call_link_conversation(record.namespace,payload["recipient_id"])
                if key in self._selected:
                    if record.disposition!="interpreted" or payload.get("recipient_status")!="resolved":
                        self._warnings.add("selected-call-history-incomplete")
                    if payload.get("recipient_status")=="resolved":
                        self._counts[key]+=1
                        entity=payload["entity_id"]
                        if entity in self._message_ids:
                            raise ValueError("duplicate selected call identity")
                        self._message_ids[entity]=f"message-{len(self._message_ids)+1}"
            elif record.kind == "chat" and payload.get("entity_id") in self._selected:
                chat = payload["entity_id"]
                if chat in self._chat_peers:
                    raise ValueError("ambiguous selected conversation")
                if record.disposition != "interpreted":
                    self._warnings.add("selected-conversation-incomplete")
                if payload.get("recipient_status") != "resolved":
                    self._warnings.add("selected-recipient-unresolved")
                self._chat_peers[chat] = payload["recipient_ref"]
                if self.policy.mode=="private-viewer":
                    self._chat_settings[chat]=payload.get("settings",{})
                self._add_recipient(payload["recipient_ref"])
            elif record.kind == "chatItem" and payload.get("conversation_ref") in self._selected:
                chat = payload["conversation_ref"]
                self._counts[chat] += 1
                if record.disposition != "interpreted":
                    self._warnings.add("selected-records-incomplete")
                for item in _walk_messages(payload):
                    if len(list(_eligible_revisions(item))) != len(item.get("revisions", [])):
                        self._warnings.add("revision-context-conflict")
                    entity = item["entity_id"]
                    if entity in self._message_ids:
                        raise ValueError("duplicate selected message identity")
                    self._message_ids[entity] = f"message-{len(self._message_ids)+1}"
                    if item.get("author_status") == "resolved":
                        self._add_recipient(item.get("author_ref"))
                    else:
                        self._warnings.add("selected-author-unresolved")
                    for reaction in item.get("reactions", []):
                        if reaction.get("author_status") == "resolved":
                            self._add_recipient(reaction.get("author_ref"))
                        else:
                            self._warnings.add("selected-reaction-author-unresolved")
                    for status in item.get("send_statuses", []):
                        if status.get("recipient_status") == "resolved":
                            self._add_recipient(status.get("recipient_ref"))
                    event = item.get("event") or {}
                    for role in ("ringer","started_by","admin"):
                        if event.get(role+"_status") == "resolved":
                            self._add_recipient(event.get(role+"_ref"))
                    for update in event.get("updates", []):
                        for actor in update["actors"]:
                            if actor.get("recipient_status") == "resolved":
                                self._add_recipient(actor.get("recipient_ref"))
                            else:
                                self._warnings.add("selected-group-actor-unresolved")
                    for option in (item.get("poll") or {}).get("options", []):
                        for vote in option["votes"]:
                            if vote.get("voter_status") == "resolved":
                                self._add_recipient(vote.get("voter_ref"))
                            else:
                                self._warnings.add("selected-poll-voter-unresolved")
                    long_ref = self._long_ref(item)
                    if long_ref is not None:
                        _,state = self._long_body(item,long_ref)
                        self._long_text_states[item["entity_id"]] = state
                        if state != "full-long-text":self._warnings.add("selected-long-text-unavailable")
                    if self.policy.include_media:
                        for ref in _attachment_refs(item):
                            value = self._media.get(ref["entity_id"])
                            if not _valid_media(value):
                                self._warnings.add("selected-media-unavailable")
                            else:
                                digest = value["sha256"]
                                info = (value["size"], value["signature"])
                                if digest in self._blob_ids and self._blob_ids[digest] != info:
                                    raise ValueError("conflicting verified media metadata")
                                self._blob_ids[digest] = info
        if set(self._chat_peers) != set(self._selected):
            raise ValueError("selected conversation not found")
        for record in self._replay():
            payload = record.payload
            if not payload:
                continue
            if record.kind == "recipient" and payload.get("entity_id") in self._recipient_ids:
                ref = payload["entity_id"]
                if ref in self._profiles:
                    raise ValueError("ambiguous selected recipient")
                if record.disposition != "interpreted":
                    self._warnings.add("selected-profile-incomplete")
                self._profiles[ref] = (payload.get("variant"), payload.get("profile"))
            elif record.kind == "account" and not self.policy.hide_owner:
                if record.disposition == "interpreted":
                    self._account = payload.get("profile") or {}
            elif record.kind == "chatItem" and payload.get("conversation_ref") in self._selected:
                for item in _walk_messages(payload):
                    quote = item.get("quote")
                    if quote and quote.get("resolution") == "resolved":
                        if quote.get("target_ref") not in self._message_ids:
                            # Intentionally do not leak cross-scope quoted text
                            # or the identity of its original author.
                            self._warnings.add("quote-context-outside-selection")
                        elif quote.get("author_status") == "resolved":
                            self._add_recipient(quote.get("author_ref"))
        if self.policy.mode=="private-viewer":
            for ref in sorted(set(self._chat_peers.values())):
                variant,profile=self._profiles.get(ref,(None,None))
                if variant!="group":
                    continue
                for state,member,entry in group_members(profile):
                    if member.get("recipient_status")=="resolved":
                        self._add_recipient(member.get("recipient_ref"))
                    if entry.get("inviter_status")=="resolved":
                        self._add_recipient(entry.get("inviter_ref"))
            missing=set(self._recipient_ids)-set(self._profiles)
            if missing:
                for record in self._replay():
                    payload=record.payload
                    if record.kind=="recipient" and payload and payload.get("entity_id") in missing:
                        ref=payload["entity_id"]
                        if ref in self._profiles:
                            raise ValueError("ambiguous selected membership identity")
                        self._profiles[ref]=(payload.get("variant"),payload.get("profile"))
                        if record.disposition!="interpreted":
                            self._warnings.add("selected-profile-incomplete")
        # Quote authors of resolved in-scope targets are already present in
        # the first-pass message author map. Any unexpected missing identity
        # is fail-closed, not guessed from raw data.
        if set(self._recipient_ids) - set(self._profiles):
            self._warnings.add("selected-profile-unavailable")

    def _redact(self, value: Any) -> str | None:
        if not isinstance(value, str):
            return None
        return self._redaction.sub("[redacted]", value) if self._redaction else value

    def _safe_fields(self, values, allowed):
        return {key:self._redact(values[key]) if isinstance(values[key],str) else values[key]
                for key in sorted(allowed & values.keys()) if type(values[key]) in (str,int,bool)}

    def _private_profile(self, variant, profile):
        profile=profile or {}
        values=dict(profile)
        if variant=="self" and not self.policy.hide_owner:
            values.update(self._account)
        for key in ("nickname","sharedName"):
            for name,value in (profile.get(key) or {}).items():
                values[key+"."+name]=value
        registration=profile.get("registration") or {}
        if registration:
            values["registration.type"]=registration.get("type")
            values["registration.unregisteredTimestamp"]=(registration.get("source") or {}).get("unregisteredTimestamp")
        snapshot=profile.get("snapshot") or {}
        for key,value in snapshot.items():
            values["snapshot."+key]=value
        for key,value in (snapshot.get("accessControl") or {}).items():
            values["snapshot.accessControl."+key]=value
        values["snapshot.disappearingMessagesDuration"]=(snapshot.get("disappearingMessagesTimer") or {}).get("disappearingMessagesDuration")
        for key in ("members","membersPendingProfileKey","membersPendingAdminApproval","membersBanned"):
            values["snapshot."+key+".exported"]=key in snapshot
        return self._safe_fields(values,PRIVATE_PROFILE_FIELDS.get(variant,set()))

    def _private_members(self, profile):
        roles=("UNKNOWN","DEFAULT","ADMINISTRATOR")
        for state,member,entry in group_members(profile):
            role=member.get("role")
            if type(role) is int:
                role=roles[role] if 0<=role<len(roles) else None
            yield {"state":state, "recipient_id":self._recipient(member.get("recipient_ref"),member.get("recipient_status")),
                   "recipient_status":member.get("recipient_status","unresolved"),
                   "inviter_id":self._recipient(entry.get("inviter_ref"),entry.get("inviter_status")),
                   "inviter_status":entry.get("inviter_status","not-exported"),
                   "role":role if role in roles else None, "joined_at_version":member.get("joinedAtVersion"),
                   "label":self._redact(member.get("labelString")), "label_emoji":self._redact(member.get("labelEmoji")),
                   "timestamp_ms":entry.get("timestamp")}

    @property
    def recipients(self) -> list[dict[str, Any]]:
        result = []
        selected_peers=set(self._chat_peers.values())
        for ref, local in self._recipient_ids.items():
            variant, profile = self._profiles.get(ref, (None, None))
            row={"id": local,
                           "label": self._redact(_name(profile, variant, self._account,
                                                       self.policy.hide_owner)),
                           "kind": variant if variant in {"contact", "self", "group",
                                                            "callLink", "releaseNotes", "deletedContact"} else "unknown"}
            if self.policy.mode=="private-viewer":
                selected_group=variant=="group" and ref in selected_peers
                row["profile"]={} if variant=="group" and not selected_group else self._private_profile(variant,profile)
                if variant=="group":
                    row["members"]=list(self._private_members(profile)) if selected_group else []
            result.append(row)
        return result

    @property
    def conversations(self) -> list[dict[str, Any]]:
        names = {record["id"]: record["label"] for record in self.recipients}
        result=[]
        for entity,local in self._selected.items():
            peer=self._recipient_ids.get(self._chat_peers[entity])
            row={"id":local,"recipient_id":peer,"title":names.get(peer,"Unknown conversation"),
                 "message_count":self._counts[entity]}
            if self.policy.mode=="private-viewer":
                row["settings"]=self._safe_fields(self._chat_settings.get(entity,{}),PRIVATE_CHAT_FIELDS)
            result.append(row)
        return result

    @property
    def blobs(self) -> dict[str, tuple[int, str]]:
        return dict(self._blob_ids)

    def _recipient(self, ref: Any, state: Any) -> str | None:
        return self._recipient_ids.get(ref) if state == "resolved" else None

    def _ranges(self, item, text, original):
        if text != original:
            return []
        result = []
        styles = ("NONE", "BOLD", "ITALIC", "SPOILER", "STRIKETHROUGH", "MONOSPACE")
        for value in item.get("body_ranges", []):
            if not isinstance(value, dict):
                continue
            style = value.get("style")
            if type(style) is int and 0 <= style < len(styles):
                style = styles[style]
            start, length = value.get("start", 0), value.get("length", 0)
            if (type(start) is int and type(length) is int and start >= 0 and length >= 0
                    and isinstance(style, str) and style in styles[1:]):
                result.append({"start": start, "length": length, "style": style})
        return result

    @staticmethod
    def _long_ref(item):
        return next((a for a in _attachment_refs(item) if a["entity_id"]==item["entity_id"]+":long-text:0"),None)

    def _long_body(self,item,ref):
        value=self._media.get(ref["entity_id"])
        if _valid_media(value) and self._long_text_loader is not None:
            body=self._long_text_loader(value)
            if body is not None:return body,"full-long-text"
        return item.get("body"),"long-text-unavailable"

    def _attachment(self, ref, index):
        label="Long text source" if ref["entity_id"].endswith(":long-text:0") else f"Attachment {index+1}"
        result = {"label": label, "state": "not-requested", "blob": None}
        if self.policy.include_media:
            value = self._media.get(ref["entity_id"])
            result["state"] = "unavailable"
            if _valid_media(value):
                result.update(state="resolved", blob={"sha256": value["sha256"],
                              "size": value["size"], "signature": value["signature"]})
        return result

    def _message(self, item, local_chat, audit=None, revision_path=()):
        original=item.get("body")
        long_ref=self._long_ref(item)
        if long_ref is not None:
            original,state=self._long_body(item,long_ref)
            if state!=self._long_text_states[item["entity_id"]]:
                raise ValueError("long-text availability changed during projection")
        text = self._redact(original)
        variant = item.get("variant")
        result = {
            "id": self._message_ids[item["entity_id"]], "conversation_id": local_chat,
            "author_id": self._recipient(item.get("author_ref"), item.get("author_status")),
            "sent": _time(item.get("sent")),
            "direction": item.get("direction") if item.get("direction") in {
                "incoming", "outgoing", "directionless"} else None,
            "variant": variant if variant in KNOWN_VARIANTS else "unsupported",
            "body": text, "body_ranges": self._ranges(item, text, original),
            "reactions": [], "attachments": [], "revisions": [], "quote": None,
        }
        if long_ref is not None:result["body_completeness"]=state
        if item.get("pin_details"):
            pin=item["pin_details"]
            result["pin_details"]={"pinned":_time(pin["pinned"]),"expires":_time(pin["expires"]),
                                   "never_expires":pin["never_expires"]}
        if self.policy.mode == "private-viewer":
            result["received"] = _time(item.get("received"))
            result["server_sent"] = _time(item.get("server_sent"))
            if audit is not None:
                result["audit"]={**audit,"revision_path":list(revision_path)}
        for reaction in item.get("reactions", []):
            result["reactions"].append({"emoji": self._redact(reaction.get("emoji")),
                "author_id": self._recipient(reaction.get("author_ref"), reaction.get("author_status")),
                "sent": _time(reaction.get("sent"))})
        for i, ref in enumerate(item.get("attachments", [])):
            result["attachments"].append(self._attachment(ref, i))
        quote = item.get("quote")
        if quote:
            if quote.get("resolution") == "resolved" and quote.get("target_ref") in self._message_ids:
                result["quote"] = {
                    "state": "resolved", "target_id": self._message_ids[quote["target_ref"]],
                    "author_id": self._recipient(quote.get("author_ref"), quote.get("author_status")),
                    "body": self._redact(quote.get("body")), "sent": _time(quote.get("target_sent"))}
            else:
                result["quote"] = {"state": "unavailable", "target_id": None, "body": None}
        poll = item.get("poll")
        if poll:
            result["poll"] = {"question": self._redact(poll.get("question")),
                              "options": [self._redact(option.get("option")) for option in poll["options"]],
                              "votes": [[{"recipient_id": self._recipient(v.get("voter_ref"), v.get("voter_status")),
                                          "count": v["vote_count"]} for v in option["votes"]]
                                        for option in poll["options"]],
                              "has_ended": poll.get("has_ended") if type(poll.get("has_ended")) is bool else None,
                              "allow_multiple": poll.get("allow_multiple") if type(poll.get("allow_multiple")) is bool else None}
        event = item.get("event")
        if event:
            event_type = event.get("type")
            view = {"type": event_type if event_type in EVENT_TYPES else "unsupported"}
            for key in ("started", "ended"):
                if key in event:
                    view[key] = _time(event[key])
            for key, values in (("direction", {"UNKNOWN_DIRECTION", "INCOMING", "OUTGOING"}),
                                ("state", {"UNKNOWN_STATE", "ACCEPTED", "NOT_ACCEPTED", "MISSED",
                                           "MISSED_NOTIFICATION_PROFILE", "GENERIC", "JOINED",
                                           "RINGING", "DECLINED", "OUTGOING_RING"})):
                value = event.get(key)
                if isinstance(value, str) and value in values:
                    view[key] = value
            if event.get("call_type") in {"UNKNOWN_TYPE", "AUDIO_CALL", "VIDEO_CALL"}:
                view["call_type"] = event["call_type"]
            # These values describe the selected event, not raw service identities.
            simple = event.get("simple_type")
            if isinstance(simple, str):
                view["simple_type"] = simple
            details = event.get("details", {})
            allowed = EVENT_DETAIL_FIELDS.get(event_type,set())
            if self.policy.mode == "private-viewer":
                allowed = allowed | PRIVATE_EVENT_DETAIL_FIELDS.get(event_type,set())
            safe = self._safe_fields({**(event.get("source") or {}), **details}, allowed)
            if safe:
                view["details"] = safe
            participants = [{"role":role,"recipient_id":self._recipient(event.get(role+"_ref"),event.get(role+"_status"))}
                            for role in ("ringer","started_by","admin") if event.get(role+"_id") is not None]
            if participants:
                view["participants"] = participants
            if event_type == "expirationTimerChange" and "expiresInMs" in details:
                view["duration_ms"] = details["expiresInMs"]
            if event_type == "groupChange":
                view["updates"] = [{"type": u["type"] if u["supported"] else "unsupported",
                    "details": self._safe_fields(u["details"], GROUP_DETAIL_FIELDS.get(u["type"],set())) if u["supported"] else {},
                    "actors": [{"role": a["role"], "recipient_id": self._recipient(a.get("recipient_ref"), a.get("recipient_status"))}
                               for a in u["actors"]]} for u in event.get("updates", [])]
            if event_type in {"pinMessage", "pollTerminate"}:
                target = self._message_ids.get(event.get("target_ref")) if event.get("target_status") == "resolved" else None
                view["target_id"] = target
                view["target_status"] = "resolved" if target is not None else "unavailable"
            result["event"] = view
        if item.get("send_statuses"):
            result["delivery"] = [{"recipient_id": self._recipient(v.get("recipient_ref"), v.get("recipient_status")),
                                   "time": _time(v.get("time")),
                                   "state": v.get("state") if v.get("state") in {
                                       "pending", "sent", "delivered", "read", "viewed", "skipped", "failed"} else None}
                                  for v in item["send_statuses"]]
        result["revisions"] = [self._message(v,local_chat,audit,revision_path+(v["revision_index"],))
                               for v in _eligible_revisions(item)]
        return result

    def _audit(self, record):
        return {"source_kind":record.kind,"record_ordinal":record.raw.ordinal,
                "raw_offset":record.raw.offset,"raw_length":record.raw.length,
                "diagnostics":list(record.diagnostics)}

    def _call(self, record, key):
        item=record.payload
        event={"type":"adHocCall", "started":_time(item["started"])}
        if item.get("state") in {"UNKNOWN_STATE","GENERIC"}:
            event["state"]=item["state"]
        result={"id":self._message_ids[item["entity_id"]], "conversation_id":self._selected[key],
                "author_id":None, "sent":_time(item["started"]), "direction":None,
                "variant":"adHocCall", "body":None, "body_ranges":[], "reactions":[],
                "attachments":[], "revisions":[], "quote":None, "event":event,
                "interpretation":"complete" if record.disposition=="interpreted" else "incomplete"}
        if self.policy.mode=="private-viewer":
            result["audit"]={**self._audit(record),"revision_path":[]}
        return result

    def messages(self) -> Iterator[dict[str, Any]]:
        for record in self._replay():
            payload = record.payload
            if record.kind=="adHocCall" and payload:
                key=call_link_conversation(record.namespace,payload["recipient_id"])
                if key in self._selected and payload.get("recipient_status")=="resolved":
                    yield self._call(record,key)
            elif record.kind == "chatItem" and payload and payload.get("conversation_ref") in self._selected:
                audit=self._audit(record) if self.policy.mode=="private-viewer" else None
                result = self._message(payload, self._selected[payload["conversation_ref"]],audit)
                result["interpretation"] = "complete" if record.disposition == "interpreted" else "incomplete"
                yield result
