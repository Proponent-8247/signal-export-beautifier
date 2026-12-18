  const MESSAGE_GROUP_BREAK_SECONDS = 10 * 60;

  function isSpecialMessageKind(kind) {
    return new Set(['pin_message', 'start_chat', 'block_status', 'message_request_accepted', 'safety_verified', 'autodelete', 'group_update', 'group_creation', 'call', 'deleted']).has(kind);
  }

  function sameSpeaker(a, b) {
    if (!a || !b) return false;
    if (a.authorId && b.authorId) return a.authorId === b.authorId;
    return (a.direction || 'directionless') === (b.direction || 'directionless');
  }

  function canGroupMessages(a, b) {
    if (!a || !b) return false;
    if (isSpecialMessageKind(a.kind) || isSpecialMessageKind(b.kind)) return false;
    if ((a.direction || 'directionless') === 'directionless' || (b.direction || 'directionless') === 'directionless') return false;
    if ((a.date || '') !== (b.date || '')) return false;
    if (!sameSpeaker(a, b)) return false;
    const delta = Math.abs((Number(b.ts) || 0) - (Number(a.ts) || 0));
    return delta < MESSAGE_GROUP_BREAK_SECONDS;
  }

  function groupPosition(messages, index) {
    const current = messages[index];
    const joinsPrev = canGroupMessages(messages[index - 1], current);
    const joinsNext = canGroupMessages(current, messages[index + 1]);
    if (joinsPrev && joinsNext) return 'middle';
    if (joinsPrev) return 'end';
    if (joinsNext) return 'start';
    return 'single';
  }

  function shouldShowInlineTime(messages, index) {
    return !canGroupMessages(messages[index], messages[index + 1]);
  }

  function attachmentSrc(a) {
    return String(a?.src || a?.src_root || '').trim();
  }

  function isPreviewableImageAttachment(a) {
    const src = attachmentSrc(a);
    return Boolean(src && !a?.broken && a?.kind === 'image');
  }

  function imageAttachments(atts) {
    return (atts || []).filter(isPreviewableImageAttachment);
  }

  function isPreviewableMediaAttachment(a) {
    const src = attachmentSrc(a);
    return Boolean(src && !a?.broken && (a?.kind === 'image' || a?.kind === 'video'));
  }

  function previewableMediaAttachments(atts) {
    return (atts || []).filter(isPreviewableMediaAttachment);
  }

  function isPreviewableAudioAttachment(a) {
    const src = attachmentSrc(a);
    return Boolean(src && !a?.broken && a?.kind === 'audio');
  }

  function isAttachmentAutoLabel(m) {
    const atts = m?.attachments || [];
    const text = String(m?.text || '').trim().toLowerCase();
    if (!atts.length || !text) return false;
    const expected = `${atts.length} attachment${atts.length === 1 ? '' : 's'}`.toLowerCase();
    return text === expected;
  }

  function displayMessageText(m) {
    return isAttachmentAutoLabel(m) ? '' : String(m?.text || '');
  }

  function messageBodyRanges(m) {
    return Array.isArray(m?.bodyRanges) ? m.bodyRanges : [];
  }

  function normalizeBodyRanges(text, ranges) {
    const max = String(text || '').length;
    return (Array.isArray(ranges) ? ranges : [])
      .map(r => {
        const start = Math.max(0, Math.min(max, Number(r?.start || 0)));
        const length = Math.max(0, Number(r?.length || 0));
        const end = Math.max(start, Math.min(max, start + length));
        const style = String(r?.style || '').toUpperCase();
        return {start, end, style};
      })
      .filter(r => r.end > r.start && ['BOLD', 'ITALIC', 'STRIKETHROUGH', 'SPOILER', 'MONOSPACE'].includes(r.style));
  }

  function wrapFormattedSegment(html, styles) {
    const ordered = ['MONOSPACE', 'STRIKETHROUGH', 'ITALIC', 'BOLD', 'SPOILER'];
    let out = html;
    for (const style of ordered) {
      if (!styles.has(style)) continue;
      if (style === 'BOLD') out = `<strong>${out}</strong>`;
      else if (style === 'ITALIC') out = `<em>${out}</em>`;
      else if (style === 'STRIKETHROUGH') out = `<s>${out}</s>`;
      else if (style === 'MONOSPACE') out = `<code class="msg-mono">${out}</code>`;
      else if (style === 'SPOILER') out = `<span class="msg-spoiler" tabindex="0">${out}</span>`;
    }
    return out;
  }

  function renderFormattedText(text, q, ranges = []) {
    const raw = String(text || '').replace(/\r\n?/g, '\n');
    const normalized = normalizeBodyRanges(raw, ranges);
    if (!normalized.length) return highlight(raw, q);
    const points = new Set([0, raw.length]);
    normalized.forEach(r => { points.add(r.start); points.add(r.end); });
    const sorted = Array.from(points).sort((a, b) => a - b);
    let html = '';
    for (let i = 0; i < sorted.length - 1; i++) {
      const start = sorted[i];
      const end = sorted[i + 1];
      if (end <= start) continue;
      const active = new Set(normalized.filter(r => r.start < end && r.end > start).map(r => r.style));
      html += wrapFormattedSegment(highlight(raw.slice(start, end), q), active);
    }
    return html;
  }

  function shouldCollapseLongMessage(text) {
    const raw = String(text || '').replace(/\r\n?/g, '\n');
    const logicalLines = raw.split('\n').length;
    return logicalLines > 17 || raw.length > 950;
  }

  function renderMessageText(text, q, ranges = []) {
    const formatted = renderFormattedText(text, q, ranges);
    if (!shouldCollapseLongMessage(text)) return `<div class="msg-text">${formatted}</div>`;
    return `<div class="msg-text msg-long-text"><span class="msg-long-preview">${formatted}</span><button type="button" class="msg-read-more" data-action="read-more-message">Read more</button><span class="msg-long-full" hidden>${formatted}</span></div>`;
  }

  function isImageGalleryMessage(m) {
    const atts = m?.attachments || [];
    return Boolean(atts.length && previewableMediaAttachments(atts).length === atts.length && !m?.quote);
  }

  function isImageGalleryOnlyMessage(m) {
    return Boolean(isImageGalleryMessage(m) && !displayMessageText(m).trim());
  }

  function isStickerMessage(m) {
    return String(m?.kind || '') === 'sticker';
  }

  function renderStickerBody(m, showTime) {
    const atts = Array.isArray(m?.attachments) ? m.attachments : [];
    const first = atts.find(a => isPreviewableImageAttachment(a) || isPreviewableMediaAttachment(a));
    const src = attachmentSrc(first || {});
    const emoji = String(m?.stickerEmoji || '').trim();
    const effectiveShowTime = true;
    const timeLabel = displayMessageTime(m);
    const timeHtml = effectiveShowTime && timeLabel ? `<span class="msg-time">${esc(timeLabel)}</span>` : '';
    const statusHtml = timeHtml ? renderMessageStatus(m) : '';
    const metaHtml = timeHtml ? `<div class="sticker-meta"><span class="msg-time-group">${timeHtml}${statusHtml}</span></div>` : '';
    const mediaHtml = src
      ? `<div class="sticker-frame"><img loading="lazy" src="${esc(src)}" alt="${esc(first?.filename || 'Sticker')}"></div>`
      : `<div class="sticker-frame sticker-fallback" title="Sticker embed failed">
          <div class="sticker-fallback-emoji">${esc(emoji || '□')}</div>
          <div class="sticker-fallback-text">Sticker embed failed${emoji ? ` ${esc(emoji)}` : ''}</div>
        </div>`;
    return `${mediaHtml}${metaHtml}${renderReactions(m.reactions || [])}`;
  }

  function renderBubbleBody(m, q, showTime) {
    const displayText = displayMessageText(m);
    const textHtml = displayText ? renderMessageText(displayText, q, messageBodyRanges(m)) : '';
    const quoteHtml = renderQuote(m.quote);
    const attachmentsHtml = renderAttachments(m.attachments || [], m);
    const reactionsHtml = renderReactions(m.reactions || []);
    const hasReactions = Boolean((m.reactions || []).length);
    const wasEdited = Boolean(m?.edited);
    const wasPinned = Boolean(m?.isPinnedTarget);
    const effectiveShowTime = showTime || hasReactions || wasEdited || wasPinned;
    const pinHtml = effectiveShowTime && wasPinned ? `<img class="msg-pin-icon" src="${NEW_PIN_ICON}" alt="Pinned" title="Pinned">` : '';
    const editedHtml = effectiveShowTime && wasEdited ? `<span class="msg-edited">Edited</span>` : '';
    const timeLabel = displayMessageTime(m);
    const timeHtml = effectiveShowTime && timeLabel ? `<span class="msg-time">${esc(timeLabel)}</span>` : '';
    const statusHtml = timeHtml ? renderMessageStatus(m) : '';
    const timeGroupHtml = (timeHtml || editedHtml || pinHtml) ? `<span class="msg-time-group">${pinHtml}${editedHtml}${timeHtml}${statusHtml}</span>` : '';

    if (isImageGalleryMessage(m)) {
      if (displayText) {
        const captionMetaHtml = timeGroupHtml || '';
        return `${attachmentsHtml}<div class="media-caption">${renderMessageText(displayText, q, messageBodyRanges(m))}${captionMetaHtml}</div>${reactionsHtml}`;
      }
      const mediaMetaHtml = timeGroupHtml ? `<div class="media-meta-overlay">${timeGroupHtml}</div>` : '';
      return `${attachmentsHtml}${mediaMetaHtml}${reactionsHtml}`;
    }

    const hasRichContent = Boolean(quoteHtml || attachmentsHtml);
    const prefersInlineTime = effectiveShowTime && timeGroupHtml && !hasRichContent && displayText && !displayText.includes('\\n') && displayText.length <= 38;
    const bodyText = prefersInlineTime ? `<div class="msg-inline">${textHtml}${timeGroupHtml}</div>` : textHtml;
    const metaHtml = effectiveShowTime && timeGroupHtml && !prefersInlineTime ? `<div class="msg-meta">${timeGroupHtml}</div>` : '';
    return `${quoteHtml}${attachmentsHtml}${bodyText}${metaHtml}${reactionsHtml}`;
  }

  function renderMessages(messages) {
    let lastDate = null;
    const q = state.search.trim();
    const out = [];
    for (let i = 0; i < messages.length; i++) {
      const m = messages[i];
      const currentDateLabel = displayMessageDate(m);
      if (currentDateLabel !== lastDate) {
        out.push(`<div class="date-sep">${esc(currentDateLabel || 'N/A')}</div>`);
        lastDate = currentDateLabel;
      }
      if (m.kind === 'profile_change') {
        const run = [m];
        while (i + 1 < messages.length && messages[i + 1].kind === 'profile_change' && messages[i + 1].date === m.date) {
          run.push(messages[++i]);
        }
        out.push(renderProfileChangeStack(run, q));
        continue;
      }
      if (m.kind === 'pin_message') {
        const run = [m];
        while (i + 1 < messages.length && messages[i + 1].kind === 'pin_message' && messages[i + 1].date === m.date) {
          run.push(messages[++i]);
        }
        out.push(run.length >= 2 ? renderPinMessageStack(run, q) : renderPinMessage(m, q));
        continue;
      }
      if (m.kind === 'start_chat') {
        const run = [m];
        while (i + 1 < messages.length && messages[i + 1].kind === 'start_chat' && messages[i + 1].date === m.date) {
          run.push(messages[++i]);
        }
        out.push(run.length >= 2 ? renderStartChatStack(run, q) : renderStartChatMessage(m, q));
        continue;
      }
      if (m.kind === 'block_status') {
        const run = [m];
        while (i + 1 < messages.length && messages[i + 1].kind === 'block_status' && messages[i + 1].date === m.date) {
          run.push(messages[++i]);
        }
        out.push(run.length >= 2 ? renderBlockStatusStack(run, q) : renderBlockStatusMessage(m, q));
        continue;
      }
      if (m.kind === 'message_request_accepted') {
        const run = [m];
        while (i + 1 < messages.length && messages[i + 1].kind === 'message_request_accepted' && messages[i + 1].date === m.date) {
          run.push(messages[++i]);
        }
        out.push(run.length >= 2 ? renderMessageRequestAcceptedStack(run, q) : renderMessageRequestAcceptedMessage(m, q));
        continue;
      }
      if (m.kind === 'safety_verified') {
        const run = [m];
        while (i + 1 < messages.length && messages[i + 1].kind === 'safety_verified' && messages[i + 1].date === m.date) {
          run.push(messages[++i]);
        }
        out.push(run.length >= 2 ? renderSafetyNumberStack(run, q) : renderSafetyNumberMessage(m, q));
        continue;
      }
      if (m.kind === 'autodelete') {
        const run = [m];
        while (i + 1 < messages.length && messages[i + 1].kind === 'autodelete' && messages[i + 1].date === m.date) {
          run.push(messages[++i]);
        }
        out.push(run.length >= 2 ? renderAutodeleteStack(run, q) : renderAutodeleteMessage(m, q));
        continue;
      }
      if (m.kind === 'group_update') {
        const run = [m];
        while (i + 1 < messages.length && messages[i + 1].kind === 'group_update' && messages[i + 1].date === m.date) {
          run.push(messages[++i]);
        }
        out.push(run.length >= 2 ? renderGroupUpdateStack(run, q) : renderGroupUpdateMessage(m, q));
        continue;
      }
      if (m.kind === 'group_creation') {
        const run = [m];
        while (i + 1 < messages.length && messages[i + 1].kind === 'group_creation' && messages[i + 1].date === m.date) {
          run.push(messages[++i]);
        }
        out.push(run.length >= 2 ? renderGroupCreationStack(run, q) : renderGroupCreationMessage(m, q));
        continue;
      }
      if (m.kind === 'call') {
        const run = [m];
        while (i + 1 < messages.length && messages[i + 1].kind === 'call' && messages[i + 1].date === m.date) {
          run.push(messages[++i]);
        }
        out.push(run.length >= 2 ? renderCallStack(run, q) : renderCallMessage(m, q));
        continue;
      }
      if (m.kind === 'deleted') {
        out.push(renderDeletedMessage(m, q));
        continue;
      }
      if (m.kind === 'sticker') {
        const cls = m.direction || 'directionless';
        const pos = groupPosition(messages, i);
        const gapClass = canGroupMessages(messages[i - 1], m) ? '' : ' group-gap';
        const reactionClass = (m.reactions || []).length ? ' has-reactions' : '';
        out.push(`<div class="msg-wrap ${esc(cls)} sticker-message${gapClass}${reactionClass}" ${msgAttrs(m)}><div class="sticker-shell group-${esc(pos)}">${renderStickerBody(m, shouldShowInlineTime(messages, i))}</div>${renderMessageActions(m)}</div>`);
        continue;
      }
      const cls = m.direction || 'directionless';
      const pos = groupPosition(messages, i);
      const gapClass = canGroupMessages(messages[i - 1], m) ? '' : ' group-gap';
      const reactionClass = (m.reactions || []).length ? ' has-reactions' : '';
      const mediaMessage = isImageGalleryMessage(m);
      const mediaOnly = isImageGalleryOnlyMessage(m);
      const contentClass = mediaMessage ? `media-shell group-${esc(pos)}` : `bubble group-${esc(pos)}`;
      const mediaClass = mediaMessage ? (mediaOnly ? ' media-only' : ' media-card') : '';
      out.push(`<div class="msg-wrap ${esc(cls)}${gapClass}${reactionClass}${mediaClass}" ${msgAttrs(m)}><div class="${contentClass}">${renderBubbleBody(m, q, shouldShowInlineTime(messages, i))}</div>${renderMessageActions(m)}</div>`);
    }
    return out.join('');
  }
