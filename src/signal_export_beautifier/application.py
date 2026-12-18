"""Application components of Signal Export Beautifier."""
from __future__ import annotations

import datetime as _dt
import html
import time
from typing import Any
from typing import Dict
from typing import List
from typing import Tuple

from .common import (
    as_str_id,
    choose_message_text,
    clean_text,
    date_full,
    date_full_from_dt,
    date_sep,
    extract_body_ranges,
    extract_links_for_message,
    extract_timestamp,
    find_first_key,
    format_duration_ms,
    short_hash_text,
    sidebar_date,
    time_short,
    unique_slug,
)
from .config import (
    BuildOptions,
)
from .constants import (
    APP_NAME,
    PROJECT_RELEASE,
    PROJECT_REPO,
)
from .media import (
    build_media_indexes,
    sticker_emoji_from_item,
    transform_attachments,
)
from .messages import (
    GROUP_UPDATE_DEFAULT_ICON,
    autodelete_display_info,
    block_status_display_info,
    build_edit_history,
    build_message_author_display_index,
    build_pinned_messages_for_chat,
    call_display_info,
    chat_expiration_timer_ms,
    coalesce_edited_messages,
    collect_calls,
    deleted_message_display_info,
    detect_item_kind,
    extract_call_timestamp,
    extract_direction,
    extract_edit_target_timestamp,
    extract_edit_timestamp,
    extract_outgoing_send_status,
    extract_pin_details,
    extract_quote,
    extract_reactions,
    extract_revision_latest_timestamp,
    extract_revision_original_timestamp,
    group_creation_display_info,
    group_update_display_infos,
    message_date_summary,
    message_has_edit_history,
    message_request_accepted_display_info,
    message_timestamp_metadata,
    outgoing_send_status_entries,
    pin_details_expires_at_ts,
    pin_details_pinned_at_ts,
    pin_message_display_info,
    preview_text,
    profile_change_display_info,
    safety_number_verified_display_info,
    source_message_author_display,
    start_chat_display_info,
)
from .models import (
    ParseResult,
)
from .privacy import (
    apply_owner_visibility_policy,
)
from .recipients import (
    avatar_color_key_from_record,
    avatar_colors_from_key,
    avatar_image_from_recipient,
    avatar_text_from_recipient,
    bool_or_none,
    build_chat_profile_metadata,
    build_owner_profile,
    build_recipient_lookup,
    build_settings_model,
    chat_folder_display_name,
    chat_folder_included_recipient_values,
    chat_folder_match_values,
    collect_group_membership_index,
    common_groups_for_profile,
    display_name_from_recipient,
    first_contact_note,
    folder_chat_rows_for_values,
    is_group_chat_record,
    is_pinned,
    is_self_recipient,
    iter_folder_member_values,
    normalize_avatar_color_key,
    normalize_match_values,
    own_match_values,
    pinned_order,
    profile_identity_values,
    recipient_blocked_timestamp,
    recipient_is_blocked,
    recipient_registration_info,
    resolve_chat_recipient,
    should_render_chat_folder,
)
from .terminal import (
    log,
)


def build_archive_model(parsed: ParseResult, options: BuildOptions) -> Tuple[Dict[str, Any], Dict[str, List[Dict[str, Any]]], Dict[str, Any]]:
    log("Scanning files/ and indexing media by name, size, path, and hash...")
    media_indexes = build_media_indexes(parsed.input_dir)
    log(f"Indexed {len(media_indexes.files)} media file(s) from files/.")

    log(f"Building recipient lookup from {len(parsed.recipients)} recipient record(s)...")
    recipient_lookup = build_recipient_lookup(parsed.recipients)
    own_values = own_match_values(parsed.account, parsed.recipients)

    used_slugs: set[str] = set()
    chat_infos: List[Dict[str, Any]] = []
    messages_by_chat: Dict[str, List[Dict[str, Any]]] = {}
    media_failures: List[Dict[str, Any]] = []

    root_media_dir = options.output_dir / "resources" / "media"

    all_chat_ids = set(parsed.chats.keys()) | set(parsed.chat_items_by_chat_id.keys())
    if options.selected_chat_ids is not None:
        all_chat_ids = {cid for cid in all_chat_ids if cid in options.selected_chat_ids}
    chat_id_list = sorted(all_chat_ids)
    log(f"Preparing {len(chat_id_list)} chat(s) for the archive...")

    log("Building group membership index...")
    group_membership_index = collect_group_membership_index(parsed, all_chat_ids, recipient_lookup, own_values)

    direct_chat_by_value: Dict[str, str] = {}
    for lookup_chat_id in chat_id_list:
        lookup_chat = parsed.chats.get(lookup_chat_id, {"id": lookup_chat_id})
        lookup_items = parsed.chat_items_by_chat_id.get(lookup_chat_id, [])
        lookup_rec_id, lookup_recipient = resolve_chat_recipient(
            chat_id=lookup_chat_id,
            chat=lookup_chat,
            recipient_lookup=recipient_lookup,
            raw_items=lookup_items,
            own_values=own_values,
        )
        if is_group_chat_record(lookup_recipient, lookup_chat) or is_self_recipient(lookup_recipient):
            continue
        for value in profile_identity_values(lookup_rec_id, lookup_recipient, lookup_chat):
            direct_chat_by_value.setdefault(value, lookup_chat_id)

    chat_folder_defs: List[Dict[str, Any]] = []
    chat_folder_match_sets: Dict[str, set[str]] = {}
    used_folder_ids: set[str] = set()
    visible_folder_index = 0
    log(f"Resolving {len(parsed.chat_folders)} chat folder record(s)...")
    for folder_key, folder in parsed.chat_folders.items():
        if not isinstance(folder, dict):
            continue
        if not should_render_chat_folder(folder):
            continue
        visible_folder_index += 1
        name = chat_folder_display_name(folder, fallback=f"Folder {visible_folder_index}")
        folder_id = unique_slug(
            f"folder-{short_hash_text(str(folder_key) + ':' + name, 10)}",
            used_folder_ids,
            fallback=f"folder-{visible_folder_index}",
        )
        included_raw = chat_folder_included_recipient_values(folder)
        excluded_raw = list(iter_folder_member_values(folder.get("excludedRecipientIds"))) if "excludedRecipientIds" in folder else []
        included_values: set[str] = set()
        for raw_value in included_raw:
            included_values.update(normalize_match_values(raw_value))
        chat_folder_defs.append({
            "id": folder_id,
            "name": name,
            "includedRaw": [str(v) for v in included_raw],
            "excludedRaw": [str(v) for v in excluded_raw],
            "includedChats": [],
            "excludedChats": [],
            "showOnlyUnread": bool_or_none(folder.get("showOnlyUnread")),
            "showMutedChats": bool_or_none(folder.get("showMutedChats")),
        })
        chat_folder_match_sets[folder_id] = included_values

    for chat_index, chat_id in enumerate(chat_id_list, start=1):
        chat = parsed.chats.get(chat_id, {"id": chat_id})
        raw_items = parsed.chat_items_by_chat_id.get(chat_id, [])
        rec_id, recipient = resolve_chat_recipient(
            chat_id=chat_id,
            chat=chat,
            recipient_lookup=recipient_lookup,
            raw_items=raw_items,
            own_values=own_values,
        )
        title = display_name_from_recipient(recipient, chat, fallback=f"Chat {chat_id}")
        log(f"Processing chat {chat_index}/{len(chat_id_list)}: {title} ({len(raw_items)} item(s))")
        contact_note = first_contact_note(recipient, chat)
        chat_match_values = chat_folder_match_values(chat_id, chat, rec_id, recipient)
        folder_ids = [
            folder_def["id"]
            for folder_def in chat_folder_defs
            if chat_match_values & chat_folder_match_sets.get(folder_def["id"], set())
        ]
        avatar_text = avatar_text_from_recipient(recipient, chat, title)
        avatar_image = avatar_image_from_recipient(recipient, chat)
        avatar_color_key = normalize_avatar_color_key(avatar_color_key_from_record(recipient, chat))
        avatar_bg, avatar_fg = avatar_colors_from_key(avatar_color_key)
        raw_chat_color = chat.get("bubbleColorPreset") if isinstance(chat, dict) else None
        if raw_chat_color is None:
            raw_chat_color = find_first_key(chat, {"bubbleColorPreset"}) if isinstance(chat, dict) else None
        chat_color_preset = clean_text(raw_chat_color) or clean_text(parsed.global_settings.get("bubbleColorPreset")) or "Default"
        slug = unique_slug(title, used_slugs, fallback=f"chat-{short_hash_text(chat_id, 8)}")

        single_media_dir = options.output_dir / "chats" / slug / "_assets" / "media"
        message_author_by_ts = build_message_author_display_index(
            raw_items=raw_items,
            chat_id=chat_id,
            chat_title=title,
            recipient_lookup=recipient_lookup,
            own_values=own_values,
        )
        msg_out: List[Dict[str, Any]] = []
        for n, item in enumerate(raw_items, start=1):
            ts = extract_timestamp(item)
            raw_ts = ts or 0
            revision_original_ts = extract_revision_original_timestamp(item)
            revision_latest_ts = extract_revision_latest_timestamp(item) if revision_original_ts else 0
            edit_target_ts = revision_original_ts or extract_edit_target_timestamp(item)
            is_edited_message = message_has_edit_history(item)
            edit_timestamp = revision_latest_ts or (extract_edit_timestamp(item) if is_edited_message else 0)
            if edit_target_ts:
                ts = edit_target_ts
            direction = extract_direction(item)
            kind = detect_item_kind(item)
            call_info: Dict[str, Any] = {}
            autodelete_info: Dict[str, Any] = {}
            safety_info: Dict[str, Any] = {}
            message_request_info: Dict[str, Any] = {}
            block_status_info: Dict[str, Any] = {}
            start_chat_info: Dict[str, Any] = {}
            pin_message_info: Dict[str, Any] = {}
            deleted_info: Dict[str, Any] = {}
            profile_change_info: Dict[str, Any] = {}
            group_creation_info: Dict[str, Any] = {}
            group_update_infos: List[Dict[str, Any]] = []
            if kind == "call":
                ts = extract_call_timestamp(item) or ts
                call_info = call_display_info(item, direction, ts)
                text = str(call_info.get("text") or "Call")
            elif kind == "autodelete":
                autodelete_info = autodelete_display_info(item, chat_id, title, recipient_lookup, own_values)
                text = str(autodelete_info.get("text") or "Disappearing message timer changed")
            elif kind == "safety_verified":
                safety_info = safety_number_verified_display_info(item, chat_id, title, recipient_lookup, own_values)
                text = str(safety_info.get("text") or f"You marked your Safety Number with {title} as verified")
            elif kind == "message_request_accepted":
                message_request_info = message_request_accepted_display_info(item, chat_id, title, recipient_lookup, own_values)
                text = str(message_request_info.get("text") or f"You accepted {title}'s message request")
            elif kind == "block_status":
                block_status_info = block_status_display_info(item, chat_id, title, recipient_lookup, own_values)
                text = str(block_status_info.get("text") or "You updated this person's blocked status")
            elif kind == "start_chat":
                start_chat_info = start_chat_display_info(item, chat_id, title, recipient_lookup, own_values)
                text = str(start_chat_info.get("text") or "You started this chat")
            elif kind == "pin_message":
                pin_message_info = pin_message_display_info(item, chat_id, title, recipient_lookup, own_values)
                text = str(pin_message_info.get("text") or "You pinned a message")
            elif kind == "deleted":
                deleted_info = deleted_message_display_info(item, chat_id, title, recipient_lookup, own_values)
                text = str(deleted_info.get("text") or "You deleted this message")
            elif kind == "profile_change":
                profile_change_info = profile_change_display_info(item, chat_id, title, recipient_lookup, own_values)
                text = str(profile_change_info.get("text") or "Safety Number has changed")
            elif kind == "group_update":
                group_update_infos = group_update_display_infos(item, chat_id, title, recipient_lookup, own_values, direct_chat_by_value)
                text = str((group_update_infos[0].get("text") if group_update_infos else "") or "Group update")
            elif kind == "group_creation":
                group_creation_info = group_creation_display_info(item, chat_id, title, recipient_lookup, own_values)
                text = str(group_creation_info.get("text") or "Group created")
            else:
                text = choose_message_text(item)

            if kind == "group_update":
                base_msg_id = as_str_id(item.get("id")) or f"{chat_id}-{item.get('_line', n)}-{n}"
                send_status = extract_outgoing_send_status(item)
                if not group_update_infos:
                    group_update_infos = [{"type": "groupUpdate", "icon": GROUP_UPDATE_DEFAULT_ICON, "text": "Group update", "actor": "", "description": ""}]
                for update_index, group_update_info in enumerate(group_update_infos, start=1):
                    msg_out.append({
                        "id": f"{base_msg_id}-group-update-{update_index}",
                        "line": item.get("_line"),
                        "chatId": chat_id,
                        "authorId": as_str_id(item.get("authorId")) or as_str_id(find_first_key(item, {"authorId"})),
                        "authorName": source_message_author_display(item, chat_id, title, recipient_lookup, own_values),
                        "ts": ts or 0,
                        "date": date_sep(ts),
                        "time": time_short(ts) if ts else "N/A",
                        "direction": direction,
                        "kind": kind,
                        "sendStatus": send_status,
                        "sendStatusDetails": outgoing_send_status_entries(item),
                        "timestampMeta": message_timestamp_metadata(item),
                        "edited": False,
                        "editTargetTs": 0,
                        "editTimestamp": 0,
                        "callState": "",
                        "callDirection": "",
                        "callType": "",
                        "callAccepted": False,
                        "callListLabel": "",
                        "callListText": "",
                        "autodeleteEnabled": False,
                        "autodeleteDurationMs": 0,
                        "safetyVerified": False,
                        "messageRequestAccepted": False,
                        "blockStatusType": "",
                        "blockStatusBlocked": False,
                        "startChatUsername": "",
                        "pinTargetTs": 0,
                        "pinTargetAuthorId": "",
                        "isPinnedTarget": False,
                        "pinPinnedAtTs": 0,
                        "pinExpiresAtTs": 0,
                        "deletedBy": "",
                        "profileChangePreviousName": "",
                        "profileChangeNewName": "",
                        "profileChangeSafetyText": "",
                        "profileChangeNameText": "",
                        "groupCreationActor": "",
                        "groupUpdateType": str(group_update_info.get("type") or ""),
                        "groupUpdateIcon": str(group_update_info.get("icon") or GROUP_UPDATE_DEFAULT_ICON),
                        "groupUpdateActor": str(group_update_info.get("actor") or ""),
                        "groupUpdateActorId": str(group_update_info.get("actorId") or ""),
                        "groupUpdateActorChatId": str(group_update_info.get("actorChatId") or ""),
                        "groupUpdateTarget": str(group_update_info.get("target") or ""),
                        "groupUpdateTargetId": str(group_update_info.get("targetId") or ""),
                        "groupUpdateTargetChatId": str(group_update_info.get("targetChatId") or ""),
                        "groupUpdateDescription": str(group_update_info.get("description") or ""),
                        "text": str(group_update_info.get("text") or "Group update"),
                        "stickerEmoji": "",
                        "attachments": [],
                        "quote": None,
                        "reactions": [],
                        "links": [],
                        "bodyRanges": [],
                        "editHistory": [],
                    })
                continue

            attachments = transform_attachments(
                item=item,
                input_dir=parsed.input_dir,
                indexes=media_indexes,
                root_media_dir=root_media_dir,
                single_media_dir=single_media_dir,
                copy_media=options.copy_media,
                media_failures=media_failures,
            )

            if not text and kind in {"deleted", "unsupported", "system"}:
                text = kind.capitalize()

            msg_id = as_str_id(item.get("id")) or f"{chat_id}-{item.get('_line', n)}-{n}"
            send_status = extract_outgoing_send_status(item)
            msg_out.append({
                "id": msg_id,
                "line": item.get("_line"),
                "chatId": chat_id,
                "authorId": as_str_id(item.get("authorId")) or as_str_id(find_first_key(item, {"authorId"})),
                "authorName": source_message_author_display(item, chat_id, title, recipient_lookup, own_values),
                "ts": ts or 0,
                "date": date_sep(ts),
                "time": time_short(ts) if ts else "N/A",
                "direction": direction,
                "kind": kind,
                "sendStatus": send_status,
                "sendStatusDetails": outgoing_send_status_entries(item),
                "timestampMeta": message_timestamp_metadata(item),
                "edited": bool(is_edited_message),
                "editTargetTs": int(edit_target_ts or 0),
                "editTimestamp": int(edit_timestamp or raw_ts or 0),
                "callState": call_info.get("state", ""),
                "callDirection": call_info.get("callDirection", ""),
                "callType": call_info.get("callType", ""),
                "callAccepted": bool(call_info.get("accepted", False)),
                "callListLabel": call_info.get("listLabel", ""),
                "callListText": call_info.get("listText", ""),
                "autodeleteEnabled": bool(autodelete_info.get("enabled", False)),
                "autodeleteDurationMs": int(autodelete_info.get("durationMs") or 0),
                "safetyVerified": bool(safety_info),
                "messageRequestAccepted": bool(message_request_info),
                "blockStatusType": str(block_status_info.get("type") or ""),
                "blockStatusBlocked": bool(block_status_info.get("blocked", False)),
                "startChatUsername": str(start_chat_info.get("username") or ""),
                "pinTargetTs": int(pin_message_info.get("targetTs") or 0),
                "pinTargetAuthorId": str(pin_message_info.get("targetAuthorId") or ""),
                "isPinnedTarget": bool(extract_pin_details(item)),
                "pinPinnedAtTs": int(pin_details_pinned_at_ts(item) or 0),
                "pinExpiresAtTs": int(pin_details_expires_at_ts(item) or 0),
                "deletedBy": str(deleted_info.get("actor") or ""),
                "profileChangePreviousName": str(profile_change_info.get("previousName") or ""),
                "profileChangeNewName": str(profile_change_info.get("newName") or ""),
                "profileChangeSafetyText": str(profile_change_info.get("safetyText") or ""),
                "profileChangeNameText": str(profile_change_info.get("nameText") or ""),
                "groupCreationActor": str(group_creation_info.get("actor") or ""),
                "groupUpdateType": "",
                "groupUpdateIcon": "",
                "groupUpdateActor": "",
                "groupUpdateActorId": "",
                "groupUpdateActorChatId": "",
                "groupUpdateTarget": "",
                "groupUpdateTargetId": "",
                "groupUpdateTargetChatId": "",
                "groupUpdateDescription": "",
                "text": "" if kind == "sticker" and attachments else text,
                "stickerEmoji": sticker_emoji_from_item(item) if kind == "sticker" else "",
                "bodyRanges": extract_body_ranges(item) if text else [],
                "attachments": attachments,
                "quote": extract_quote(
                    item,
                    chat_id=chat_id,
                    chat_title=title,
                    recipient_lookup=recipient_lookup,
                    own_values=own_values,
                    message_author_by_ts=message_author_by_ts,
                ),
                "reactions": extract_reactions(item),
                "links": extract_links_for_message(item, text, attachments) if kind == "message" else [],
                "editHistory": build_edit_history(item),
            })

        msg_out = coalesce_edited_messages(msg_out)
        msg_out.sort(key=lambda m: (m.get("ts") or 0, m.get("line") or 0))
        messages_by_chat[chat_id] = msg_out
        pinned_messages = build_pinned_messages_for_chat(msg_out, chat_id, title, recipient_lookup, own_values)

        last_msg = msg_out[-1] if msg_out else None
        first_msg = msg_out[0] if msg_out else None
        last_ts = int(last_msg.get("ts") or 0) if last_msg else 0
        first_ts = int(first_msg.get("ts") or 0) if first_msg else 0
        last_preview = preview_text(last_msg) if last_msg else "No messages"
        last_status = str(last_msg.get("sendStatus") or "") if last_msg else ""
        chat_timer_ms = chat_expiration_timer_ms(chat, recipient)
        pin_order = pinned_order(chat)
        call_count = sum(1 for m in msg_out if m.get("kind") == "call")
        attachment_count = sum(len(m.get("attachments") or []) for m in msg_out)
        message_request_accepted = any(m.get("kind") == "message_request_accepted" for m in msg_out)
        profile_values = profile_identity_values(rec_id, recipient, chat)
        common_groups = common_groups_for_profile(profile_values, chat_id, group_membership_index)
        registration = recipient_registration_info(recipient)
        blocked_event_timestamps = [int(m.get("ts") or 0) for m in msg_out if m.get("kind") == "block_status" and m.get("blockStatusBlocked")]
        blocked_ts = max(blocked_event_timestamps) if blocked_event_timestamps else recipient_blocked_timestamp(recipient)

        chat_infos.append({
            "id": chat_id,
            "slug": slug,
            "title": title,
            "recipientId": rec_id,
            "contactNote": contact_note,
            "profileMeta": build_chat_profile_metadata(
                rec_id,
                recipient,
                chat,
                title,
                raw_items=raw_items,
                common_groups=common_groups,
                include_sensitive_fields=options.include_sensitive_fields,
                recipient_lookup=recipient_lookup,
                own_values=own_values,
                direct_chat_by_value=direct_chat_by_value,
            ),
            "isNoteToSelf": is_self_recipient(recipient),
            "isGroup": is_group_chat_record(recipient, chat),
            "blocked": recipient_is_blocked(recipient),
            "blockedTimestamp": int(blocked_ts or 0),
            "messageRequestAccepted": message_request_accepted,
            "avatar": avatar_text,
            "avatarImage": avatar_image,
            "avatarColor": avatar_color_key,
            "chatColorPreset": chat_color_preset,
            "avatarBg": avatar_bg,
            "avatarFg": avatar_fg,
            "pinned": is_pinned(chat),
            "pinnedOrder": pin_order,
            "pinnedMessage": pinned_messages[0] if pinned_messages else None,
            "pinnedMessages": pinned_messages,
            "folderIds": folder_ids,
            "matchValues": sorted(chat_match_values),
            "registered": bool(registration.get("registered", True)),
            "unregisteredTimestamp": int(registration.get("unregisteredTimestamp") or 0),
            "messageCount": len(msg_out),
            "callCount": call_count,
            "attachmentCount": attachment_count,
            "expirationTimerMs": int(chat_timer_ms or 0),
            "expirationTimerText": format_duration_ms(chat_timer_ms) if chat_timer_ms else "",
            "firstTimestamp": first_ts,
            "firstMessageDate": date_full(first_ts) if first_ts else "N/A",
            "lastTimestamp": last_ts,
            "lastDate": sidebar_date(last_ts),
            "lastFullDate": date_full(last_ts) if last_ts else "N/A",
            "lastPreview": last_preview,
            "lastStatus": last_status,
            "singlePath": f"chats/{slug}/chat-export.html",
        })

    chat_infos.sort(key=lambda c: (
        0 if c.get("pinned") else 1,
        c.get("pinnedOrder") if c.get("pinnedOrder") is not None else 999,
        -(c.get("lastTimestamp") or 0),
        c.get("title", "").lower(),
    ))

    for folder_def in chat_folder_defs:
        folder_def["includedChats"] = folder_chat_rows_for_values(folder_def.get("includedRaw") or [], chat_infos, own_values)
        folder_def["excludedChats"] = folder_chat_rows_for_values(folder_def.get("excludedRaw") or [], chat_infos, own_values)

    log("Building settings metadata and call history...")
    settings_meta = build_settings_model(parsed, options, chat_folder_defs, chat_infos, own_values)

    generated_at = _dt.datetime.now(_dt.timezone.utc)
    export_info = {
        "app": APP_NAME,
        "generatedAt": generated_at.isoformat(),
        "generatedDateText": date_full_from_dt(generated_at),
        "repoUrl": f"https://github.com/{PROJECT_REPO}",
        "releaseVersion": PROJECT_RELEASE,
        "totalLines": parsed.total_lines,
        "metadataKeys": sorted(parsed.metadata.keys()) if isinstance(parsed.metadata, dict) else [],
        "versionRecords": parsed.version_records,
        "chatFoldersPreserved": len(chat_folder_defs),
        "chatFoldersSkipped": len(parsed.chat_folders) - len(chat_folder_defs),
        "stickerPacksPreserved": len(parsed.sticker_packs),
        "maxInitialMessages": options.max_initial_messages,
        "mode": "root",
        **message_date_summary(messages_by_chat),
    }

    data = {
        "exportInfo": export_info,
        "chats": chat_infos,
        "chatFolders": chat_folder_defs,
        "ownerProfile": build_owner_profile(parsed),
        "settingsMeta": settings_meta,
        "messagesByChat": messages_by_chat,
        "calls": collect_calls(chat_infos, messages_by_chat),
    }
    data = apply_owner_visibility_policy(data, options.reveal_owner_details)
    debug = {
        "mediaFailures": media_failures,
        "mediaIndexed": len(media_indexes.files),
    }
    return data, messages_by_chat, debug
