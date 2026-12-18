  function msgAttrs(m, extra = '') {
    return `data-msg="${esc(m.id || '')}" data-ts="${Number(m.ts) || 0}" data-chat="${esc(m.chatId || '')}"${extra ? ' ' + extra : ''}`;
  }

  function isMessageActionable(m) {
    if (!m || !m.id || !m.chatId) return false;
    if ((m.kind || 'message') !== 'message') return false;
    const hasText = Boolean(displayMessageText(m).trim());
    const hasAttachments = Array.isArray(m.attachments) && m.attachments.length > 0;
    return hasText || hasAttachments;
  }

  function renderMessageActions(m) {
    if (!isMessageActionable(m)) return '';
    return `<div class="message-hover-actions" data-message-actions data-chat="${esc(m.chatId || '')}" data-msg="${esc(m.id || '')}">
      <button type="button" class="message-menu-trigger" data-action="message-menu" aria-label="Message options" title="Message options"><span class="message-menu-dots" aria-hidden="true"><span></span><span></span><span></span></span></button>
      <div class="message-menu" role="menu">
        <button type="button" class="message-menu-item" data-action="copy-message" role="menuitem"><img class="message-menu-icon" src="${CLIPBOARD_ICON}" alt="" aria-hidden="true"><span>Copy text</span></button>
        <button type="button" class="message-menu-item" data-action="message-info" role="menuitem"><img class="message-menu-icon" src="${INFORMATION_ICON}" alt="" aria-hidden="true"><span>Info</span></button>
      </div>
    </div>`;
  }

  function closeMessageMenus(except = null) {
    document.querySelectorAll('.message-hover-actions.open, .message-hover-actions:focus-within').forEach(menu => {
      if (except && menu === except) return;
      menu.classList.remove('open');
      menu.querySelectorAll('button, [tabindex]').forEach(el => {
        try { el.blur?.(); } catch (_) {}
      });
    });
  }

  function messageFromActionElement(el) {
    const carrier = el?.closest?.('[data-message-actions], .msg-wrap[data-msg]');
    const chatId = carrier?.getAttribute('data-chat') || carrier?.closest?.('.msg-wrap')?.getAttribute('data-chat') || state.selectedChatId;
    const msgId = carrier?.getAttribute('data-msg') || carrier?.closest?.('.msg-wrap')?.getAttribute('data-msg');
    if (!chatId || !msgId) return {chat: null, message: null, chatId: '', msgId: ''};
    return {chat: chatById(chatId), message: findMessageById(chatId, msgId), chatId, msgId};
  }

  function messageCopyText(m) {
    if (!m) return '';
    const text = displayMessageText(m).trim();
    const atts = Array.isArray(m.attachments) ? m.attachments : [];
    const fileLike = atts.filter(a => !['image', 'video', 'audio'].includes(String(a?.kind || '').toLowerCase()));
    if (fileLike.length) return fileLike.map(a => String(a?.filename || 'Attachment').trim()).filter(Boolean).join('\n');
    if (text) return text;
    if (atts.length) return atts.map(a => String(a?.filename || 'Attachment').trim()).filter(Boolean).join('\n');
    return String(m.text || m.callListText || m.kind || '').trim();
  }

  async function copyTextToClipboard(text) {
    const value = String(text || '');
    if (!value) return false;
    if (navigator.clipboard?.writeText) {
      try {
        await navigator.clipboard.writeText(value);
        return true;
      } catch (_) {}
    }
    const textarea = document.createElement('textarea');
    textarea.value = value;
    textarea.setAttribute('readonly', '');
    textarea.style.position = 'fixed';
    textarea.style.left = '-9999px';
    document.body.appendChild(textarea);
    textarea.select();
    let ok = false;
    try { ok = document.execCommand('copy'); } catch (_) { ok = false; }
    textarea.remove();
    return ok;
  }

  function openAudioAttachment(src) {
    const url = String(src || '').trim();
    if (!url) return;
    const win = window.open(url, '_blank', 'noopener');
    if (win) win.focus?.();
  }

  function bindMessageActionControls(scope) {
    if (!scope) return;
    scope.querySelectorAll('[data-action="message-menu"]').forEach(btn => btn.addEventListener('click', event => {
      event.preventDefault();
      event.stopPropagation();
      const menu = btn.closest('[data-message-actions]');
      if (!menu) return;
      const open = menu.classList.contains('open');
      closeMessageMenus(menu);
      menu.classList.toggle('open', !open);
    }));
    scope.querySelectorAll('[data-action="copy-message"]').forEach(btn => btn.addEventListener('click', async event => {
      event.preventDefault();
      event.stopPropagation();
      const {message} = messageFromActionElement(btn);
      const actions = btn.closest('[data-message-actions]');
      closeMessageMenus();
      if (actions) {
        actions.classList.remove('open');
        actions.querySelectorAll('button, [tabindex]').forEach(el => {
          try { el.blur?.(); } catch (_) {}
        });
      }
      await copyTextToClipboard(messageCopyText(message));
    }));
    scope.querySelectorAll('[data-action="message-info"]').forEach(btn => btn.addEventListener('click', event => {
      event.preventDefault();
      event.stopPropagation();
      const {chatId, msgId} = messageFromActionElement(btn);
      closeMessageMenus();
      openMessageInfoPanel(chatId, msgId);
    }));
    scope.querySelectorAll('[data-action="open-audio"]').forEach(btn => btn.addEventListener('click', event => {
      event.preventDefault();
      event.stopPropagation();
      openAudioAttachment(btn.getAttribute('data-audio-src'));
    }));
    if (!messageGlobalClickBound) {
      document.addEventListener('click', event => {
        if (event.target?.closest?.('[data-message-actions]')) return;
        closeMessageMenus();
      });
      messageGlobalClickBound = true;
    }
  }

  function messageInfoStatusTitle(m) {
    if ((m?.direction || '') === 'incoming') return 'From';
    if (m?.sendStatus === 'read') return 'Read by';
    if (m?.sendStatus === 'delivered') return 'Delivered to';
    return 'Sent to';
  }

  function messageInfoStatusIcons(m) {
    if ((m?.direction || '') !== 'outgoing') return '';
    const status = m?.sendStatus || 'sent';
    const icon = renderStatusIcon(status, '');
    return icon ? icon.replace('class=""', 'class="message-info-status-icon"') : '';
  }

  function messageInfoParticipant(chat, m) {
    if ((m?.direction || '') === 'outgoing' && chat?.isNoteToSelf) {
      const owner = data.ownerProfile || {};
      return {
        title: owner.title || chat.title || 'You',
        subtitle: owner.subtitle || owner.phoneNumber || owner.username || 'Signal account',
        avatar: renderAvatar({
          title: owner.title || chat.title || 'You',
          avatar: owner.avatar || chat.avatar,
          avatarImage: chat.avatarImage,
          avatarBg: owner.avatarBg || chat.avatarBg,
          avatarFg: owner.avatarFg || chat.avatarFg,
        }),
      };
    }
    return {
      title: chat?.title || 'Unknown',
      subtitle: chat?.profileMeta?.phoneNumber || chat?.profileMeta?.username || chat?.profileMeta?.accountType || (chat?.isGroup ? 'Signal group chat' : 'Signal contact'),
      avatar: renderAvatar(chat || {}),
    };
  }

  function messageInfoPrimaryRows(m) {
    const rows = [];
    const dateLabel = displayMessageDate(m);
    const timeLabel = displayMessageTime(m) || 'N/A';
    if ((m?.direction || '') === 'incoming') rows.push(['Received', `${dateLabel || 'N/A'} · ${timeLabel}`]);
    else rows.push(['Sent', `${dateLabel || 'N/A'} · ${timeLabel}`]);
    if (m?.autodeleteDurationMs) rows.push(['Disappears in', `${m.autodeleteDurationMs} ms`]);
    return rows;
  }

  function meaningfulInfoValue(value) {
    const s = String(value ?? '').trim();
    return Boolean(s && s !== '0' && s !== 'false' && s !== '[]' && s !== '{}');
  }

  function fileExtension(filename) {
    const name = String(filename || '').trim();
    const m = name.match(/\.([^.\\/]+)$/);
    return m ? m[1].toUpperCase() : '';
  }

  function mediaProbeAttrs(kind, src, probe) {
    if (!src) return '';
    return `data-media-probe="${esc(probe)}" data-kind="${esc(kind || '')}" data-src="${esc(src)}"`;
  }

  function messageInfoAttachmentRows(m) {
    const atts = Array.isArray(m?.attachments) ? m.attachments : [];
    const rows = [];
    atts.forEach((a, index) => {
      const prefix = atts.length === 1 ? 'Attachment' : `Attachment ${index + 1}`;
      const kind = String(a?.kind || 'file').toLowerCase();
      const src = attachmentSrc(a);
      const ext = fileExtension(a?.filename);
      rows.push([`${prefix} name`, a?.filename || 'Attachment']);
      rows.push([`${prefix} type`, [kind || 'file', ext].filter(Boolean).join(' · ')]);
      rows.push([`${prefix} MIME`, a?.mime || '']);
      rows.push([`${prefix} size`, fileMeta(a, false)]);
      if ((kind === 'image' || kind === 'video') && src && !a?.broken) rows.push([`${prefix} dimensions`, 'Loading…', mediaProbeAttrs(kind, src, 'dimensions')]);
      if ((kind === 'video' || kind === 'audio') && src && !a?.broken) rows.push([`${prefix} duration`, 'Loading…', mediaProbeAttrs(kind, src, 'duration')]);
      rows.push([`${prefix} resolved`, a?.broken ? 'No' : 'Yes']);
    });
    return rows;
  }

  function messageInfoMetadataRows(chat, m) {
    const rows = [];
    const add = (key, value, attrs = '') => {
      if (meaningfulInfoValue(value)) rows.push([key, value, attrs]);
    };
    const reactions = Array.isArray(m?.reactions) && m.reactions.length ? m.reactions.map(r => `${r.emoji || ''}${r.author ? ` by ${r.author}` : ''}`).join(', ') : '';
    const receiptDetails = Array.isArray(m?.sendStatusDetails) && m.sendStatusDetails.length ? JSON.stringify(m.sendStatusDetails) : '';
    const timestampMeta = m?.timestampMeta && Object.keys(m.timestampMeta || {}).length ? JSON.stringify(m.timestampMeta) : '';
    add('Message ID', m?.id);
    add('Chat ID', m?.chatId);
    add('Chat title', chat?.title);
    add('Export line', m?.line);
    if ((m?.kind || 'message') !== 'message') add('Kind', m?.kind);
    add('Direction', m?.direction);
    add('Author ID', m?.authorId);
    add('Author name', m?.authorName);
    add('Send status', m?.sendStatus);
    add('Receipt details', receiptDetails);
    add('Timestamp metadata', timestampMeta);
    add('Unix timestamp', m?.ts);
    add('Date label', displayMessageDate(m));
    add('Time label', displayMessageTime(m));
    if (m?.edited) {
      add('Edited', 'Yes');
      add('Edit target timestamp', m?.editTargetTs);
      add('Edit timestamp', m?.editTimestamp);
    }
    add('Quote target timestamp', m?.quote?.targetTs);
    add('Reactions', reactions);
    if (Array.isArray(m?.attachments) && m.attachments.length) add('Attachment count', m.attachments.length);
    messageInfoAttachmentRows(m).forEach(row => {
      const [key, value, attrs] = row;
      add(key, value, attrs || '');
    });
    return rows;
  }

  function previousEditHistoryEntries(m) {
    const currentText = displayMessageText(m).trim();
    const currentTs = Number(m?.ts || 0);
    const currentEditTs = Number(m?.editTimestamp || 0);
    const entries = Array.isArray(m?.editHistory) ? m.editHistory : [];
    const out = [];
    const seen = new Set();
    entries.forEach((entry, index) => {
      const text = String(entry?.text || '').trim();
      const ts = Number(entry?.ts || 0);
      const attachments = Array.isArray(entry?.attachments) ? entry.attachments : [];
      if (!text && !attachments.length) return;
      if (text === currentText && (ts === currentTs || ts === currentEditTs)) return;
      const key = `${text}\n${ts}`;
      if (seen.has(key)) return;
      seen.add(key);
      out.push({...entry, text, ts, attachments, bodyRanges: messageBodyRanges(entry), _order: index});
    });
    return out.sort((a, b) => (Number(b.ts || 0) - Number(a.ts || 0)) || (Number(b._order || 0) - Number(a._order || 0)));
  }

  function hasEditHistoryButton(m) {
    return Boolean(m?.edited);
  }

  function renderMessageInfoPreview(m) {
    const cls = m?.direction || 'directionless';
    const isMedia = isImageGalleryMessage(m);
    const contentClass = isMedia ? 'media-shell' : 'bubble';
    return `<section class="message-info-preview-section"><div class="message-info-preview-wrap ${esc(cls)}"><div class="${contentClass}">${renderBubbleBody(m, '', true)}</div></div></section>`;
  }

  function renderEditHistoryButton(m) {
    if (!hasEditHistoryButton(m)) return '';
    return `<div class="message-info-edit-action-wrap"><button type="button" class="message-info-edit-action" data-action="view-edit-history"><img src="${EDIT_HISTORY_ICON}" alt="" aria-hidden="true"><span>View edit history</span></button></div>`;
  }

  function renderInfoMetaRows(rows) {
    if (!rows.length) return '<div class="message-info-meta-row"><div class="message-info-meta-key">Metadata</div><div class="message-info-meta-value">No extra metadata</div></div>';
    return rows.map(([key, value, attrs]) => `<div class="message-info-meta-row"><div class="message-info-meta-key">${esc(key)}</div><div class="message-info-meta-value"${attrs ? ` ${attrs}` : ''}>${esc(value)}</div></div>`).join('');
  }

  function renderMessageInfoPanel(chat, m) {
    const title = messageInfoStatusTitle(m);
    const participant = messageInfoParticipant(chat, m);
    const primaryRows = messageInfoPrimaryRows(m);
    const metadataRows = messageInfoMetadataRows(chat, m);
    return `<div class="profile-panel-backdrop" data-message-info-close></div>
      <aside class="profile-panel message-info-panel" role="dialog" aria-modal="true" aria-label="Message info">
        <button type="button" class="profile-back" data-message-info-close aria-label="Back">${profileSvg('back')}</button>
        <div class="profile-panel-scroll">
          ${renderMessageInfoPreview(m)}
          <section class="message-info-status-block">
            ${primaryRows.map(([key, value]) => `<div class="message-info-status-row"><div class="message-info-status-key">${esc(key)}</div><div class="message-info-status-value">${esc(value)}</div></div>`).join('')}
          </section>
          ${renderEditHistoryButton(m)}
          <div class="message-info-receipt-head"><div class="message-info-receipt-title">${esc(title)}</div><div class="message-info-receipt-icons">${messageInfoStatusIcons(m)}</div></div>
          <div class="message-info-person-row">
            ${participant.avatar}
            <div class="message-info-person-main"><div class="message-info-person-title">${esc(participant.title)}</div><div class="message-info-person-subtitle">${esc(participant.subtitle)}</div></div>
            <div class="message-info-person-time">${esc(displayMessageTime(m))}</div>
          </div>
          <section class="message-info-meta-section">
            <h3 class="message-info-meta-heading">Message metadata</h3>
            <div class="message-info-meta-table">${renderInfoMetaRows(metadataRows)}</div>
          </section>
        </div>
      </aside>`;
  }

  function editHistoryBubbleMessage(entry, baseMessage, forceEdited = false) {
    const ts = Number(entry?.ts || 0);
    return {
      ...baseMessage,
      id: `${baseMessage?.id || 'message'}-edit-${ts || Math.random()}`,
      text: String(entry?.text || ''),
      attachments: Array.isArray(entry?.attachments) ? entry.attachments : [],
      bodyRanges: Array.isArray(entry?.bodyRanges) ? entry.bodyRanges : [],
      quote: null,
      reactions: [],
      time: entry?.time || (ts ? formatTimestampTime(ts) : ''),
      date: entry?.date || (ts ? formatTimestampDate(ts) : ''),
      edited: Boolean(forceEdited),
    };
  }

  function formatTimestampTime(ts) {
    return formatInTimeZone(ts, {hour: 'numeric', minute: '2-digit'}, '');
  }

  function formatTimestampDate(ts) {
    return formatInTimeZone(ts, {weekday: 'short', month: 'short', day: 'numeric'}, '');
  }

  function renderEditHistoryModal(m) {
    const history = previousEditHistoryEntries(m);
    const currentTs = Number(m?.editTimestamp || m?.ts || 0);
    const current = editHistoryBubbleMessage({text: displayMessageText(m), bodyRanges: messageBodyRanges(m), attachments: m?.attachments || [], ts: currentTs, time: currentTs ? formatTimestampTime(currentTs) : m?.time, date: currentTs ? formatTimestampDate(currentTs) : m?.date}, m, true);
    const currentClass = isImageGalleryMessage(current) ? 'media-shell' : 'bubble';
    const list = history.length
      ? history.map(entry => {
          const oldMsg = editHistoryBubbleMessage(entry, m, false);
          const cls = isImageGalleryMessage(oldMsg) ? 'media-shell' : 'bubble';
          return `<div class="${cls}">${renderBubbleBody(oldMsg, '', true)}</div>`;
        }).join('')
      : '<div class="edit-history-empty">No previous message body was exported.</div>';
    return `<div class="edit-history-layer" data-edit-history-close>
      <section class="edit-history-card" role="dialog" aria-modal="true" aria-label="Edit history" data-edit-history-card>
        <button type="button" class="edit-history-close" data-edit-history-close aria-label="Close">×</button>
        <div class="edit-history-scroll">
          <div class="edit-history-date">${esc(m?.date || 'Today')}</div>
          <div class="edit-history-preview"><div class="${currentClass}">${renderBubbleBody(current, '', true)}</div></div>
          <div class="edit-history-divider"></div>
          <h3 class="edit-history-title">Edit history</h3>
          <div class="edit-history-list">${list}</div>
        </div>
      </section>
    </div>`;
  }

  function openEditHistoryModal(m) {
    const panel = document.querySelector('#messageInfoPanelLayer .message-info-panel');
    if (!panel || !m) return;
    const existing = panel.querySelector('.edit-history-layer');
    if (existing) existing.remove();
    panel.insertAdjacentHTML('beforeend', renderEditHistoryModal(m));
    const layer = panel.querySelector('.edit-history-layer');
    if (!layer) return;
    layer.addEventListener('click', event => {
      event.preventDefault();
      event.stopPropagation();
      layer.remove();
    });
    bindMessageActionControls(layer);
  }

  function setupMessageInfoMediaMetadata(rootEl) {
    if (!rootEl) return;
    rootEl.querySelectorAll('[data-media-probe]').forEach(cell => {
      const src = cell.getAttribute('data-src') || '';
      const kind = cell.getAttribute('data-kind') || '';
      const probe = cell.getAttribute('data-media-probe') || '';
      if (!src) return;
      const fail = () => { cell.textContent = 'Unavailable'; };
      if (probe === 'dimensions' && kind === 'image') {
        const img = new Image();
        img.onload = () => { cell.textContent = img.naturalWidth && img.naturalHeight ? `${img.naturalWidth} × ${img.naturalHeight} px` : 'Unavailable'; };
        img.onerror = fail;
        img.src = src;
        return;
      }
      if (probe === 'dimensions' && kind === 'video') {
        const video = document.createElement('video');
        video.preload = 'metadata';
        video.onloadedmetadata = () => { cell.textContent = video.videoWidth && video.videoHeight ? `${video.videoWidth} × ${video.videoHeight} px` : 'Unavailable'; };
        video.onerror = fail;
        video.src = src;
        return;
      }
      if (probe === 'duration' && (kind === 'video' || kind === 'audio')) {
        const media = document.createElement(kind === 'audio' ? 'audio' : 'video');
        media.preload = 'metadata';
        media.onloadedmetadata = () => { cell.textContent = Number.isFinite(media.duration) && media.duration > 0 ? formatDuration(media.duration) : 'Unavailable'; };
        media.onerror = fail;
        media.src = src;
      }
    });
  }

  function closeMessageInfoPanel() {
    const layer = document.getElementById('messageInfoPanelLayer');
    if (!layer) return;
    layer.classList.remove('open');
    if (messageInfoKeydownHandler) {
      document.removeEventListener('keydown', messageInfoKeydownHandler);
      messageInfoKeydownHandler = null;
    }
    window.setTimeout(() => layer.remove(), 360);
  }

  function openMessageInfoPanel(chatId, msgId) {
    const chat = chatById(chatId);
    const message = findMessageById(chatId, msgId);
    const main = document.getElementById('mainPane');
    if (!chat || !message || !main || !isMessageActionable(message)) return;
    closeProfilePanel();
    const existing = document.getElementById('messageInfoPanelLayer');
    if (existing) existing.remove();
    main.insertAdjacentHTML('beforeend', `<div class="profile-panel-layer message-info-layer" id="messageInfoPanelLayer">${renderMessageInfoPanel(chat, message)}</div>`);
    const layer = document.getElementById('messageInfoPanelLayer');
    if (!layer) return;
    layer.querySelectorAll('[data-message-info-close]').forEach(el => el.addEventListener('click', closeMessageInfoPanel));
    layer.querySelectorAll('[data-action="view-edit-history"]').forEach(btn => btn.addEventListener('click', event => {
      event.preventDefault();
      event.stopPropagation();
      openEditHistoryModal(message);
    }));
    bindMessageActionControls(layer);
    setupMessageInfoMediaMetadata(layer);
    messageInfoKeydownHandler = event => {
      if (event.key === 'Escape') {
        const editLayer = layer.querySelector('.edit-history-layer');
        if (editLayer) editLayer.remove();
        else closeMessageInfoPanel();
      }
    };
    document.addEventListener('keydown', messageInfoKeydownHandler);
    requestAnimationFrame(() => layer.classList.add('open'));
  }
