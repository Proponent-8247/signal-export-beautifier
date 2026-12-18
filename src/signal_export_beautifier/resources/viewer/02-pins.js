  function srcForMode(rootSrc, singleSrc) {
    const mode = data.exportInfo?.mode === 'single' ? 'single' : 'root';
    return String((mode === 'single' ? singleSrc : rootSrc) || rootSrc || singleSrc || '').trim();
  }

  function pinnedThumbSrc(pin) {
    return srcForMode(pin?.thumbSrcRoot, pin?.thumbSrcSingle);
  }

  function renderPinnedPreviewThumb(pin, className = 'pinned-preview-thumb') {
    const kind = String(pin?.previewKind || 'text');
    const src = pinnedThumbSrc(pin);
    if ((kind === 'image' || kind === 'video') && src) {
      const inner = kind === 'video'
        ? `<video muted playsinline preload="metadata" src="${esc(src)}"></video>`
        : `<img loading="lazy" src="${esc(src)}" alt="">`;
      return `<span class="${esc(className)} ${kind === 'video' ? 'is-video' : 'is-image'}">${inner}</span>`;
    }
    if (kind === 'file' || kind === 'audio') {
      return `<span class="${esc(className)} is-file"><img src="${kind === 'audio' ? AUDIO_ICON : FILE_ICON}" alt="" aria-hidden="true"></span>`;
    }
    if (kind === 'deleted') {
      return `<span class="${esc(className)} is-file"><img src="${CIRCLED_X_ICON}" alt="" aria-hidden="true"></span>`;
    }
    return '';
  }

  function pinnedPreviewIcon(pin) {
    const kind = String(pin?.previewKind || 'text');
    if (kind === 'file') return FILE_ICON;
    if (kind === 'deleted') return CIRCLED_X_ICON;
    if (kind === 'audio') return AUDIO_ICON;
    if (kind === 'image' || kind === 'video') return '';
    return '';
  }

  function pinnedTopLabel(pin) {
    return '#';
  }

  function renderPinnedMessageBarInner(pin) {
    const thumb = renderPinnedPreviewThumb(pin);
    const preview = String(pin?.previewText || 'Pinned message').trim() || 'Pinned message';
    const inlineIcon = !thumb && pinnedPreviewIcon(pin)
      ? `<img class="pinned-inline-icon" src="${esc(pinnedPreviewIcon(pin))}" alt="" aria-hidden="true">`
      : '';
    return `
      <button type="button" class="pinned-main" data-action="pinned-go" data-target-ts="${Number(pin?.targetTs || 0)}" data-target-msg="${esc(pin?.targetMsgId || '')}" title="Go to pinned message">
        <span class="pinned-rail" aria-hidden="true"><span></span><span></span></span>
        <span class="pinned-copy">
          <span class="pinned-author">${esc(pinnedTopLabel(pin))}</span>
          <span class="pinned-snippet">${thumb || inlineIcon}<span>${esc(preview)}</span></span>
        </span>
      </button>
      <div class="pinned-actions">
        <button class="pinned-menu-trigger" type="button" aria-label="Pinned message options" aria-haspopup="true"><img src="${NEW_PIN_ICON}" alt="" aria-hidden="true"></button>
        <div class="chat-menu pinned-menu" role="menu" aria-label="Pinned message options">
          <button class="chat-menu-item pinned-menu-item" type="button" role="menuitem" data-action="pinned-go" data-target-ts="${Number(pin?.targetTs || 0)}" data-target-msg="${esc(pin?.targetMsgId || '')}"><img class="pinned-menu-icon" src="${GO_TO_MESSAGE_ICON}" alt="" aria-hidden="true"><span>Go to message</span></button>
          <button class="chat-menu-item pinned-menu-item" type="button" role="menuitem" data-action="pinned-all"><img class="pinned-menu-icon" src="${LIST_ICON}" alt="" aria-hidden="true"><span>See all messages</span></button>
        </div>
      </div>`;
  }

  function renderPinnedMessageBar(chat) {
    const pins = pinnedMessagesForChat(chat);
    if (!pins.length) return '';
    const pin = pins[0];
    return `<section class="pinned-message-bar" id="pinnedMessageBar" data-target-ts="${Number(pin.targetTs || 0)}" data-target-msg="${esc(pin.targetMsgId || '')}" aria-label="Pinned message">${renderPinnedMessageBarInner(pin)}</section>`;
  }

  function messageElementForTs(pane, ts) {
    if (!pane || !ts) return null;
    return pane.querySelector(`[data-ts="${Number(ts)}"]`);
  }

  function activePinnedMessage(chat, pane) {
    const pins = pinnedMessagesForChat(chat).slice().sort((a, b) => Number(a.targetTs || 0) - Number(b.targetTs || 0));
    if (!pins.length) return null;
    if (!pane) return pins[pins.length - 1];
    let best = null;
    let bestTop = -Infinity;
    const threshold = pane.scrollTop + 8;
    for (const pin of pins) {
      const el = messageElementForTs(pane, Number(pin.targetTs || 0));
      if (!el) continue;
      const top = el.offsetTop;
      if (top <= threshold && top > bestTop) {
        best = pin;
        bestTop = top;
      }
    }
    return best || pins[0];
  }

  function bindPinnedBarActions(chat, bar = document.getElementById('pinnedMessageBar')) {
    if (!bar) return;
    bar.querySelectorAll('[data-action="pinned-go"][data-target-ts]').forEach(btn => btn.addEventListener('click', event => {
      event.preventDefault();
      event.stopPropagation();
      const msgId = btn.getAttribute('data-target-msg') || '';
      const ts = Number(btn.getAttribute('data-target-ts') || 0);
      jumpToMessageId(chat.id, msgId, ts);
    }));
    bar.querySelectorAll('[data-action="pinned-all"]').forEach(btn => btn.addEventListener('click', event => {
      event.preventDefault();
      event.stopPropagation();
      openPinnedMessagesPage(chat.id);
    }));
  }

  function updatePinnedMessageBar(chat, pane) {
    const bar = document.getElementById('pinnedMessageBar');
    if (!bar) return;
    const pin = activePinnedMessage(chat, pane);
    if (!pin) return;
    const targetTs = String(Number(pin.targetTs || 0));
    const targetMsg = String(pin.targetMsgId || '');
    if (bar.getAttribute('data-target-ts') === targetTs && bar.getAttribute('data-target-msg') === targetMsg) return;
    bar.setAttribute('data-target-ts', targetTs);
    bar.setAttribute('data-target-msg', targetMsg);
    bar.innerHTML = renderPinnedMessageBarInner(pin);
    bindPinnedBarActions(chat, bar);
  }

  function setupPinnedMessageBar(chat, pane) {
    const bar = document.getElementById('pinnedMessageBar');
    if (!bar || !pane) return;
    bindPinnedBarActions(chat, bar);
    const update = () => updatePinnedMessageBar(chat, pane);
    pane.addEventListener('scroll', update, { passive: true });
    requestAnimationFrame(update);
  }

  function pinnedMessagesForChat(chat) {
    return Array.isArray(chat?.pinnedMessages) ? chat.pinnedMessages.filter(p => p && Number(p.targetTs || 0)) : [];
  }

  function pinnedMessageTargetsForChat(chat) {
    const messages = messagesFor(chat?.id || '');
    const pins = pinnedMessagesForChat(chat);
    const seen = new Set();
    const out = [];
    for (const pin of pins) {
      const msgId = String(pin?.targetMsgId || '');
      const ts = Number(pin?.targetTs || 0);
      const target = (msgId ? messages.find(m => String(m.id || '') === msgId) : null)
        || (ts ? messages.find(m => Number(m.ts || 0) === ts) : null);
      if (!target) continue;
      const key = String(target.id || `${target.ts || ''}:${target.line || ''}`);
      if (seen.has(key)) continue;
      seen.add(key);
      out.push(target);
    }
    return out.sort((a, b) => (Number(a.ts || 0) - Number(b.ts || 0)) || (Number(a.line || 0) - Number(b.line || 0)));
  }

  function bindPinnedPageMessageControls(layer, chat) {
    if (!layer || !chat) return;
    layer.querySelectorAll('.quote[data-target-ts]').forEach(quote => quote.addEventListener('click', event => {
      event.preventDefault();
      event.stopPropagation();
      closePinnedMessagesPage();
      jumpToMessage(chat.id, Number(quote.dataset.targetTs || 0));
    }));
    layer.querySelectorAll('.media-tile[data-gallery-msg]').forEach(tile => tile.addEventListener('click', event => {
      event.preventDefault();
      event.stopPropagation();
      openMediaPreview(tile.dataset.galleryChat || chat.id, tile.dataset.galleryMsg || '', Number(tile.dataset.galleryIndex || 0));
    }));
    layer.querySelectorAll('[data-action="read-more-message"]').forEach(btn => btn.addEventListener('click', event => {
      event.preventDefault();
      const wrap = btn.closest('.msg-long-text');
      if (!wrap) return;
      const preview = wrap.querySelector('.msg-long-preview');
      const full = wrap.querySelector('.msg-long-full');
      if (preview) preview.hidden = true;
      if (full) full.hidden = false;
      btn.hidden = true;
    }));
    bindMessageActionControls(layer);
  }

  function renderPinnedMessagesPage(chat) {
    const targets = pinnedMessageTargetsForChat(chat);
    const rows = targets.length
      ? `<div class="pinned-conversation">${renderMessages(targets)}</div>`
      : `<div class="archive-empty">No pinned messages found in this export.</div>`;
    return `<div class="archive-page-backdrop" data-pinned-page-close></div>
      <section class="archive-page pinned-page" role="dialog" aria-modal="true" aria-label="Pinned messages">
        <header class="archive-page-head">
          <button type="button" class="archive-page-back" data-pinned-page-close aria-label="Back">${profileSvg('back')}</button>
          <h2>Pinned messages</h2>
          <span class="archive-page-spacer"></span>
        </header>
        <div class="archive-page-scroll pinned-page-scroll">${rows}</div>
      </section>`;
  }

  function closePinnedMessagesPage() {
    const layer = document.getElementById('pinnedMessagesLayer');
    if (!layer) return;
    layer.classList.remove('open');
    window.setTimeout(() => layer.remove(), 260);
  }

  function openPinnedMessagesPage(chatId = state.selectedChatId) {
    const chat = chatById(chatId);
    const main = document.getElementById('mainPane');
    if (!chat || !main) return;
    const existing = document.getElementById('pinnedMessagesLayer');
    if (existing) existing.remove();
    main.insertAdjacentHTML('beforeend', `<div class="archive-page-layer pinned-page-layer" id="pinnedMessagesLayer">${renderPinnedMessagesPage(chat)}</div>`);
    const layer = document.getElementById('pinnedMessagesLayer');
    if (!layer) return;
    layer.querySelectorAll('[data-pinned-page-close]').forEach(el => el.addEventListener('click', closePinnedMessagesPage));
    bindPinnedPageMessageControls(layer, chat);
    layer.querySelectorAll('[data-action="pinned-list-go"]').forEach(btn => btn.addEventListener('click', event => {
      event.preventDefault();
      const ts = Number(btn.getAttribute('data-target-ts') || 0);
      const msgId = btn.getAttribute('data-target-msg') || '';
      closePinnedMessagesPage();
      jumpToMessageId(chat.id, msgId, ts);
    }));
    requestAnimationFrame(() => layer.classList.add('open'));
  }

