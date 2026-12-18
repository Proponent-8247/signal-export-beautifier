  function render() {
    const isSettings = state.view === 'settings';
    root.innerHTML = `
      <div class="app-shell">
        <nav class="rail">
          ${renderRailButton('chats', 'Chats')}
          ${renderRailButton('calls', 'Calls')}
          <span class="rail-spacer" aria-hidden="true"></span>
          ${renderRailButton('settings', 'Settings')}
        </nav>
        <aside class="sidebar">
          ${isSettings ? renderSettingsSidebar() : `<div class="sidebar-head">
            <div class="sidebar-title">
              <h1>${state.view === 'calls' ? 'Calls' : 'Chats'}</h1>
            </div>
            <input class="search" placeholder="Search" value="${esc(state.search)}" />
            ${renderFolderTabs()}
          </div>
          <div class="chat-list" id="sideList"></div>`}
        </aside>
        <main class="main" id="mainPane"></main>
      </div>`;
    root.querySelectorAll('.rail-btn').forEach(btn => btn.addEventListener('click', () => {
      saveCurrentChatScroll();
      state.view = btn.dataset.view || 'chats';
      if (state.view === 'settings') state.settingsSection = 'profile';
      state.selectedChatId = null;
      sessionStorage.removeItem(storageKey('selectedChatId'));
      render();
    }));
    root.querySelectorAll('[data-settings-section]').forEach(btn => btn.addEventListener('click', () => {
      state.settingsSection = btn.dataset.settingsSection || 'profile';
      render();
    }));
    root.querySelectorAll('[data-setting="export-timezone"]').forEach(select => select.addEventListener('change', event => {
      state.exportTimeZone = event.target.value || 'UTC';
      localStorage.setItem(storageKey('exportTimeZone'), state.exportTimeZone);
      render();
    }));
    const searchInput = root.querySelector('.search');
    if (searchInput) searchInput.addEventListener('input', e => { state.search = e.target.value; renderSideList(); });
    root.querySelectorAll('.folder-tab').forEach(btn => btn.addEventListener('click', () => {
      saveCurrentChatScroll();
      state.selectedFolderId = btn.dataset.folder || 'all';
      sessionStorage.setItem(storageKey('selectedFolderId'), state.selectedFolderId);
      render();
    }));
    renderSideList();
    renderMain();
  }


  function messageStatusLabel(status) {
    return status === 'sent' ? 'Sent' : status === 'delivered' ? 'Delivered' : status === 'read' ? 'Read' : '';
  }

  function renderStatusIcon(status, className) {
    const cleanStatus = String(status || '');
    const icon = MESSAGE_STATUS_ICONS[cleanStatus];
    if (!icon) return '';
    const label = messageStatusLabel(cleanStatus);
    return `<img class="${esc(className)}" src="${icon}" alt="${esc(label)}" title="${esc(label)}">`;
  }

  function renderChatStatus(chat) {
    return renderStatusIcon(chat?.lastStatus || '', 'chat-status-icon');
  }

  function renderChatPreview(chat, snippet, q) {
    if (chat?.blocked) {
      return `<span class="chat-preview-blocked"><img src="${BLOCKED_ICON}" alt="" aria-hidden="true"><span>Blocked</span></span>`;
    }
    return highlight(snippet || chat?.lastPreview || '', q);
  }

  function renderMessageStatus(m) {
    if ((m?.direction || '') !== 'outgoing') return '';
    return renderStatusIcon(m?.sendStatus || '', 'msg-status-icon');
  }

  function renderSideList() {
    if (state.view === 'settings') return;
    const side = document.getElementById('sideList');
    if (!side) return;
    if (state.view === 'calls') {
      const q = norm(state.search);
      const calls = (data.calls || []).filter(c => !q || norm(`${c.title} ${c.text} ${c.date} ${c.callListText}`).includes(q));
      side.innerHTML = calls.length ? `<div class="calls-list">${calls.map(c => {
        const chat = chatById(c.chatId) || c;
        const title = c.title || chat?.title || 'Unknown';
        const dateLabel = displayShortDate(c.ts, c.shortDate || 'N/A');
        const label = c.callSidebarLabel || c.callDisplayLabel || c.callListLabel;
        const meta = [c.callCount > 1 ? `(${c.callCount}) ${label}` : label, dateLabel].filter(Boolean).join(' ‧ ') || c.text || 'Call';
        return `<div class="call-row ${callRowClass(c)}" data-chat="${esc(c.chatId)}">
          ${renderAvatar(chat)}
          <div class="call-row-main"><div class="call-title">${esc(title)}</div><div class="call-meta">${esc(meta)}</div></div>
          ${renderCallIcon(callRowClass(c) !== '')}
        </div>`;
      }).join('')}</div>` : `<div class="empty-list">${esc(noResultsText(state.search))}</div>`;
      side.querySelectorAll('[data-chat]').forEach(row => row.addEventListener('click', () => selectChat(row.dataset.chat)));
      return;
    }
    const q = state.search.trim();
    const pinnedRows = [];
    const chatRows = [];
    for (const chat of data.chats) {
      if (!chatInCurrentFolder(chat)) continue;
      const hit = searchHitsForChat(chat, q);
      if (!hit.match) continue;
      const bucket = chat.pinned ? pinnedRows : chatRows;
      bucket.push({
        chat,
        snippet: hit.snippet,
        titleOverride: hit.titleOverride || '',
        msgId: hit.msgId || '',
        targetTs: Number(hit.targetTs || 0),
      });
    }

    pinnedRows.sort((a, b) => {
      const ao = Number.isFinite(Number(a.chat.pinnedOrder)) ? Number(a.chat.pinnedOrder) : 999;
      const bo = Number.isFinite(Number(b.chat.pinnedOrder)) ? Number(b.chat.pinnedOrder) : 999;
      return ao - bo || String(a.chat.title || '').localeCompare(String(b.chat.title || ''));
    });
    chatRows.sort((a, b) => (Number(b.chat.lastTimestamp || 0) - Number(a.chat.lastTimestamp || 0)) || String(a.chat.title || '').localeCompare(String(b.chat.title || '')));

    const renderChatRow = ({chat, snippet, titleOverride = '', msgId = '', targetTs = 0}) => {
      const visibleTitle = String(titleOverride || '').trim();
      const titleHtml = visibleTitle ? esc(visibleTitle) : renderChatTitle(chat, q);
      const jumpAttrs = msgId || targetTs ? ` data-jump-msg="${esc(msgId || '')}" data-target-ts="${Number(targetTs || 0)}"` : '';
      return `<div class="chat-row ${chat.id === state.selectedChatId ? 'active' : ''}" data-chat="${esc(chat.id)}"${jumpAttrs} title="${esc(chat.contactNote ? `${chat.title}\n${chat.contactNote}` : chat.title)}">
        ${renderAvatar(chat)}
        <div class="chat-mid">
          <div class="chat-top"><div class="chat-title">${titleHtml}</div></div>
          <div class="chat-preview">${renderChatPreview(chat, snippet, q)}</div>
        </div>
        <div class="chat-side-meta"><div class="chat-date">${esc(displayShortDate(chat.lastTimestamp, chat.lastDate || 'N/A'))}</div>${renderChatStatus(chat)}</div>
      </div>`;
    };

    const sections = [];
    if (pinnedRows.length) {
      sections.push(`<div class="chat-section"><div class="chat-section-title">Pinned</div>${pinnedRows.map(renderChatRow).join('')}</div>`);
    }
    if (chatRows.length) {
      sections.push(`<div class="chat-section"><div class="chat-section-title">Chats</div>${chatRows.map(renderChatRow).join('')}</div>`);
    }
    const emptyText = q ? noResultsText(q) : 'No results.';
    side.innerHTML = sections.length ? sections.join('') : `<div class="empty-list">${esc(emptyText)}</div>`;
    side.querySelectorAll('[data-chat]').forEach(row => row.addEventListener('click', () => {
      const chatId = row.dataset.chat || '';
      const msgId = row.getAttribute('data-jump-msg') || '';
      const targetTs = Number(row.getAttribute('data-target-ts') || 0);
      if ((state.search || '').trim() && (msgId || targetTs)) {
        jumpToMessageId(chatId, msgId, targetTs);
      } else {
        selectChat(chatId);
      }
    }));
  }

  function visibleAnchorForPane(pane) {
    if (!pane) return null;
    const paneRect = pane.getBoundingClientRect();
    const items = Array.from(pane.querySelectorAll('.msg-wrap[data-msg]'));
    for (const el of items) {
      const rect = el.getBoundingClientRect();
      if (rect.bottom < paneRect.top + 8) continue;
      if (rect.top > paneRect.bottom - 8) break;
      return {
        msgId: el.getAttribute('data-msg') || '',
        ts: Number(el.getAttribute('data-ts') || 0),
        offsetTop: rect.top - paneRect.top,
      };
    }
    return null;
  }

  function applyVisibleAnchor(pane, anchor) {
    if (!pane || !anchor || !anchor.msgId) return false;
    const target = findMessageElement(pane, anchor.msgId, anchor.ts || 0);
    if (!target) return false;
    const paneRect = pane.getBoundingClientRect();
    const rect = target.getBoundingClientRect();
    const wantedOffset = Number(anchor.offsetTop || 0);
    pane.scrollTop += (rect.top - paneRect.top) - wantedOffset;
    return true;
  }

  function chatScrollSnapshotFromPane(pane) {
    if (!pane) return null;
    const scrollTop = Math.max(0, Number(pane.scrollTop || 0));
    const bottomOffset = Math.max(0, Number(pane.scrollHeight || 0) - Number(pane.clientHeight || 0) - scrollTop);
    return {
      scrollTop,
      bottomOffset,
      atBottom: bottomOffset <= 8,
      scrollHeight: Number(pane.scrollHeight || 0),
      clientHeight: Number(pane.clientHeight || 0),
      anchor: visibleAnchorForPane(pane),
      savedAt: Date.now()
    };
  }

  function saveChatScrollSnapshot(chatId, pane) {
    if (!pane || !chatId) return;
    const snapshot = chatScrollSnapshotFromPane(pane);
    if (!snapshot) return;
    sessionStorage.setItem(storageKey(`scroll:${chatId}`), String(snapshot.scrollTop));
    sessionStorage.setItem(storageKey(`scrollState:${chatId}`), JSON.stringify(snapshot));
  }

  function readChatScrollSnapshot(chatId) {
    if (!chatId) return null;
    try {
      const raw = sessionStorage.getItem(storageKey(`scrollState:${chatId}`));
      if (raw) {
        const parsed = JSON.parse(raw);
        if (parsed && Number.isFinite(Number(parsed.scrollTop))) return parsed;
      }
    } catch (_err) {}
    const oldTop = sessionStorage.getItem(storageKey(`scroll:${chatId}`));
    if (oldTop === null) return null;
    const top = Number(oldTop);
    return Number.isFinite(top) ? {scrollTop: top, bottomOffset: null, atBottom: false, anchor: null} : null;
  }

  function applyChatScrollSnapshot(pane, chatId, snapshot) {
    if (!pane || !chatId) return;
    if (!snapshot) {
      pane.scrollTop = pane.scrollHeight;
      saveChatScrollSnapshot(chatId, pane);
      return;
    }
    if (snapshot.atBottom === true) {
      pane.scrollTop = pane.scrollHeight;
    } else {
      pane.scrollTop = Number(snapshot.scrollTop || 0);
      if (!applyVisibleAnchor(pane, snapshot.anchor)) {
        if (Number.isFinite(Number(snapshot.bottomOffset)) && Math.abs(Number(snapshot.bottomOffset || 0)) <= Math.max(120, pane.clientHeight * 0.35)) {
          pane.scrollTop = Math.max(0, Number(pane.scrollHeight || 0) - Number(pane.clientHeight || 0) - Number(snapshot.bottomOffset || 0));
        }
      }
    }
    saveChatScrollSnapshot(chatId, pane);
  }

  function stabilizeRestoredChatScroll(pane, chatId, snapshot, attempts = 12) {
    if (!pane || !chatId || !snapshot) return;
    let remaining = attempts;
    let userTouched = false;
    let resizeObserver = null;
    const markTouched = () => { userTouched = true; if (resizeObserver) resizeObserver.disconnect(); };
    pane.addEventListener('wheel', markTouched, {passive: true, once: true});
    pane.addEventListener('touchstart', markTouched, {passive: true, once: true});
    pane.addEventListener('pointerdown', markTouched, {passive: true, once: true});
    pane.addEventListener('keydown', markTouched, {passive: true, once: true});
    const step = () => {
      if (!pane.isConnected || userTouched) return;
      applyChatScrollSnapshot(pane, chatId, snapshot);
      updateJumpBottomButton(pane);
      remaining -= 1;
      if (remaining > 0) window.setTimeout(step, remaining > 7 ? 35 : 120);
    };
    if (typeof ResizeObserver === 'function') {
      resizeObserver = new ResizeObserver(() => {
        if (!userTouched && pane.isConnected) requestAnimationFrame(step);
      });
      resizeObserver.observe(pane);
      window.setTimeout(() => { if (resizeObserver) resizeObserver.disconnect(); }, 1800);
    }
    pane.querySelectorAll('img, video, audio').forEach(el => {
      el.addEventListener('load', step, {once: true});
      el.addEventListener('loadedmetadata', step, {once: true});
    });
    requestAnimationFrame(step);
  }

  function saveCurrentChatScroll(chatId = state.selectedChatId) {
    const pane = document.getElementById('messagesPane');
    saveChatScrollSnapshot(chatId, pane);
  }

  function selectChat(id) {
    saveCurrentChatScroll();
    closeProfilePanel();
    closeMessageInfoPanel();
    const wasChatsView = state.view === 'chats';
    state.view = 'chats';
    state.selectedChatId = id;
    state.visibleCounts[id] = state.visibleCounts[id] || maxInitial;
    sessionStorage.setItem(storageKey('selectedChatId'), id);

    if (wasChatsView) {
      document.querySelectorAll('#sideList [data-chat]').forEach(row => {
        row.classList.toggle('active', row.dataset.chat === id);
      });
      renderMain();
      return;
    }

    render();
  }

  function chatItemsHiddenBelowViewport(pane) {
    if (!pane) return 0;
    const paneRect = pane.getBoundingClientRect();
    const items = Array.from(pane.querySelectorAll('.msg-wrap'));
    let hidden = 0;
    for (const item of items) {
      const rect = item.getBoundingClientRect();
      if (rect.bottom > paneRect.bottom + 1) hidden += 1;
    }
    return hidden;
  }

  function updateJumpBottomButton(pane) {
    const btn = document.getElementById('jumpBottom');
    if (!btn || !pane) return;
    btn.hidden = chatItemsHiddenBelowViewport(pane) < 7;
  }

  function setupJumpBottomButton(pane, chatId) {
    const btn = document.getElementById('jumpBottom');
    if (!btn || !pane) return;
    btn.onclick = () => {
      pane.scrollTop = pane.scrollHeight;
      saveChatScrollSnapshot(chatId, pane);
      updateJumpBottomButton(pane);
    };
    requestAnimationFrame(() => updateJumpBottomButton(pane));
  }

  function unregisteredFooterText(chat) {
    const ts = Number(chat?.unregisteredTimestamp || 0);
    if (!ts) return "Signal Desktop does not support messaging non-Signal contacts. This person's Signal account is no longer registered.";
    const date = formatInTimeZone(ts, {month: 'long', day: 'numeric', year: 'numeric'}, 'unknown date');
    const time = formatInTimeZone(ts, {hour: 'numeric', minute: '2-digit'}, 'unknown time');
    return `Signal Desktop does not support messaging non-Signal contacts. This person's Signal account was unregistered on ${date} at ${time}.`;
  }

  function blockedFooterText(chat) {
    const ts = Number(chat?.blockedTimestamp || 0);
    if (!ts) return "This person's Signal account was blocked in this export.";
    const date = formatInTimeZone(ts, {month: 'long', day: 'numeric', year: 'numeric'}, 'unknown date');
    const time = formatInTimeZone(ts, {hour: 'numeric', minute: '2-digit'}, 'unknown time');
    return `This person's Signal account was blocked on ${date} at ${time}.`;
  }

  function renderUnregisteredFooter(chat) {
    if (!chat || chat.isGroup || chat.isNoteToSelf) return '';
    if (chat.blocked) return `<footer class="unregistered-footer"><strong>You blocked this person</strong><span>${esc(blockedFooterText(chat))}</span></footer>`;
    if (chat.registered !== false) return '';
    return `<footer class="unregistered-footer"><strong>This person isn’t using Signal</strong><span>${esc(unregisteredFooterText(chat))}</span></footer>`;
  }

  function bindSettingsContentControls(scope) {
    if (!scope) return;
    scope.querySelectorAll('[data-settings-section]').forEach(btn => btn.addEventListener('click', event => {
      event.preventDefault();
      event.stopPropagation();
      state.settingsSection = btn.getAttribute('data-settings-section') || 'profile';
      renderMain();
    }));
    scope.querySelectorAll('[data-setting="export-timezone"]').forEach(select => select.addEventListener('change', event => {
      state.exportTimeZone = event.target.value || 'UTC';
      localStorage.setItem(storageKey('exportTimeZone'), state.exportTimeZone);
      renderMain();
    }));
    scope.querySelectorAll('[data-open-chat]').forEach(el => el.addEventListener('click', event => {
      const targetChat = el.getAttribute('data-open-chat') || '';
      if (!targetChat) return;
      event.preventDefault();
      event.stopPropagation();
      selectChat(targetChat);
    }));
  }


  function paneBottomOffset(pane) {
    if (!pane) return 0;
    return Math.max(0, Number(pane.scrollHeight || 0) - Number(pane.clientHeight || 0) - Number(pane.scrollTop || 0));
  }

  function paneIsNearBottom(pane, threshold = 24) {
    return paneBottomOffset(pane) <= threshold;
  }

  function forceScrollPaneToBottom(pane, chatId, attempts = 8, shouldContinue = null) {
    if (!pane) return;
    let remaining = attempts;
    const canContinue = () => typeof shouldContinue !== 'function' || shouldContinue();
    const step = () => {
      if (!pane.isConnected || !canContinue()) return;
      pane.scrollTop = pane.scrollHeight;
      saveChatScrollSnapshot(chatId, pane);
      updateJumpBottomButton(pane);
      remaining -= 1;
      if (remaining > 0) window.setTimeout(step, remaining > 4 ? 35 : 140);
    };
    requestAnimationFrame(step);
  }

  function keepInitialChatPinnedToBottom(pane, chatId) {
    if (!pane || !chatId) return;
    let stopped = false;
    const stop = () => { stopped = true; };
    ['wheel', 'touchstart', 'pointerdown', 'keydown'].forEach(type => {
      pane.addEventListener(type, stop, {passive: true, once: true});
    });
    const shouldContinue = () => !stopped && pane.isConnected && paneIsNearBottom(pane, 96);
    const onLoad = () => {
      if (shouldContinue()) forceScrollPaneToBottom(pane, chatId, 4, shouldContinue);
    };
    pane.querySelectorAll('img, video, audio').forEach(el => {
      if (el.tagName === 'IMG' && el.complete) return;
      el.addEventListener('load', onLoad, {once: true});
      el.addEventListener('loadedmetadata', onLoad, {once: true});
    });
    forceScrollPaneToBottom(pane, chatId, 10, shouldContinue);
  }

  function renderMain() {
    const main = document.getElementById('mainPane');
    if (!main) return;
    if (state.view === 'settings') {
      main.innerHTML = renderSettingsMain();
      main.insertAdjacentHTML('beforeend', renderArchiveFooter());
      bindSettingsContentControls(main);
      return;
    }
    if (!state.selectedChatId || !chatById(state.selectedChatId)) {
      main.innerHTML = renderExportOverview();
      main.insertAdjacentHTML('beforeend', renderArchiveFooter());
      return;
    }
    const chat = chatById(state.selectedChatId);
    const messages = messagesFor(chat.id);
    const visible = state.visibleCounts[chat.id] || maxInitial;
    const start = Math.max(0, messages.length - visible);
    const shown = messages.slice(start);
    main.innerHTML = `
      <header class="chat-head">
        <button type="button" class="chat-profile-open" data-action="open-profile" title="View profile">
          ${renderAvatar(chat)}
          <div class="chat-head-main"><div class="chat-head-title-row"><h2>${esc(chat.title)}</h2>${renderNoteToSelfBadge(chat)}</div>${renderChatExpiration(chat)}</div>
        </button>
        ${renderChatActions(chat)}
      </header>
      ${renderPinnedMessageBar(chat)}
      <section class="messages" id="messagesPane">
        ${start > 0 ? `<button class="load-older" id="loadOlder">Load older messages</button>` : ''}
        ${renderMessages(shown)}
      </section>
      ${renderUnregisteredFooter(chat)}
      <button type="button" class="jump-bottom" id="jumpBottom" hidden aria-label="Jump to newest message" title="Jump to newest message">⌄</button>`;
    const pane = document.getElementById('messagesPane');
    const pendingOlder = state.pendingOlderRestore && state.pendingOlderRestore.chatId === chat.id ? state.pendingOlderRestore : null;
    if (pendingOlder) {
      const nextTop = Math.max(0, Number(pendingOlder.beforeTop || 0) + Number(pane.scrollHeight || 0) - Number(pendingOlder.beforeHeight || 0));
      pane.scrollTop = nextTop;
      saveChatScrollSnapshot(chat.id, pane);
      state.pendingOlderRestore = null;
      requestAnimationFrame(() => {
        pane.scrollTop = nextTop;
        saveChatScrollSnapshot(chat.id, pane);
        updateJumpBottomButton(pane);
        updatePinnedMessageBar(chat, pane);
      });
    } else {
      const priorSnapshot = readChatScrollSnapshot(chat.id);
      const hasPriorScroll = priorSnapshot !== null;
      applyChatScrollSnapshot(pane, chat.id, priorSnapshot);
      requestAnimationFrame(() => {
        applyChatScrollSnapshot(pane, chat.id, priorSnapshot);
        updateJumpBottomButton(pane);
        updatePinnedMessageBar(chat, pane);
      });
      const pendingJump = state.pendingJumpToMessage && state.pendingJumpToMessage.chatId === chat.id;
      if (!pendingJump && (!hasPriorScroll || priorSnapshot?.atBottom === true)) {
        keepInitialChatPinnedToBottom(pane, chat.id);
      } else if (!pendingJump) {
        stabilizeRestoredChatScroll(pane, chat.id, priorSnapshot);
      }
    }
    setupJumpBottomButton(pane, chat.id);
    setupPinnedMessageBar(chat, pane);
    pane.addEventListener('scroll', () => {
      saveChatScrollSnapshot(chat.id, pane);
      updateJumpBottomButton(pane);
    });
    const load = document.getElementById('loadOlder');
    if (load) load.addEventListener('click', () => {
      state.pendingOlderRestore = {
        chatId: chat.id,
        beforeHeight: Number(pane.scrollHeight || 0),
        beforeTop: Number(pane.scrollTop || 0),
      };
      state.visibleCounts[chat.id] = Math.min(messages.length, visible + maxInitial);
      renderMain();
    });
    main.querySelectorAll('[data-action="open-profile"], [data-action="chat-settings"]').forEach(btn => btn.addEventListener('click', event => {
      event.preventDefault();
      event.stopPropagation();
      openProfilePanel(chat.id);
    }));
    main.querySelectorAll('[data-action="all-media"]').forEach(btn => btn.addEventListener('click', event => {
      event.preventDefault();
      event.stopPropagation();
      openAllMediaPage(chat.id);
    }));
    main.querySelectorAll('.pin-jump[data-target-ts]').forEach(btn => btn.addEventListener('click', event => {
      event.preventDefault();
      jumpToMessage(btn.dataset.chat || chat.id, Number(btn.dataset.targetTs || 0));
    }));
    main.querySelectorAll('.quote[data-target-ts]').forEach(quote => quote.addEventListener('click', event => {
      event.preventDefault();
      jumpToMessage(chat.id, Number(quote.dataset.targetTs || 0));
    }));
    main.querySelectorAll('[data-open-chat]').forEach(link => link.addEventListener('click', event => {
      event.preventDefault();
      event.stopPropagation();
      const targetChat = link.getAttribute('data-open-chat') || '';
      if (targetChat) selectChat(targetChat);
    }));
    main.querySelectorAll('[data-description-open]').forEach(btn => btn.addEventListener('click', event => {
      event.preventDefault();
      event.stopPropagation();
      openDescriptionModal('Group description', btn.getAttribute('data-description') || '');
    }));
    main.querySelectorAll('.media-tile[data-gallery-msg]').forEach(tile => tile.addEventListener('click', event => {
      event.preventDefault();
      openMediaPreview(tile.dataset.galleryChat || chat.id, tile.dataset.galleryMsg || '', Number(tile.dataset.galleryIndex || 0));
    }));
    main.querySelectorAll('[data-action="read-more-message"]').forEach(btn => btn.addEventListener('click', event => {
      event.preventDefault();
      const wrap = btn.closest('.msg-long-text');
      if (!wrap) return;
      const preview = wrap.querySelector('.msg-long-preview');
      const full = wrap.querySelector('.msg-long-full');
      if (preview) preview.hidden = true;
      if (full) full.hidden = false;
      btn.hidden = true;
    }));
    bindMessageActionControls(main);
  }

  function ensureMessageWindowContains(chatId, targetIndex, bufferBefore = 80) {
    const messages = messagesFor(chatId);
    if (targetIndex < 0 || targetIndex >= messages.length) return false;
    const visible = state.visibleCounts[chatId] || maxInitial;
    const firstVisibleIndex = Math.max(0, messages.length - visible);
    const desiredFirstVisible = Math.max(0, targetIndex - bufferBefore);
    const desiredVisible = Math.max(maxInitial, messages.length - desiredFirstVisible);
    if (targetIndex < firstVisibleIndex + Math.min(20, bufferBefore) || visible < desiredVisible) {
      state.visibleCounts[chatId] = Math.min(messages.length, desiredVisible);
      return true;
    }
    return false;
  }

  function findMessageElement(pane, msgId = '', fallbackTs = 0) {
    if (!pane) return null;
    let target = null;
    if (msgId) {
      target = Array.from(pane.querySelectorAll('.msg-wrap[data-msg]')).find(el => el.getAttribute('data-msg') === String(msgId));
    }
    if (!target && fallbackTs) target = pane.querySelector(`[data-ts="${Number(fallbackTs)}"]`);
    return target;
  }

  function scrollMessageElementIntoView(chatId, msgId = '', fallbackTs = 0, attempt = 0) {
    const pane = document.getElementById('messagesPane');
    const target = findMessageElement(pane, msgId, fallbackTs);
    if (!pane || !target) {
      if (attempt < 10) window.setTimeout(() => scrollMessageElementIntoView(chatId, msgId, fallbackTs, attempt + 1), 45 + attempt * 35);
      return;
    }

    const top = Math.max(0, target.offsetTop - Math.max(0, (pane.clientHeight - target.offsetHeight) / 2));
    pane.scrollTop = top;
    saveChatScrollSnapshot(chatId, pane);
    updateJumpBottomButton(pane);
    updatePinnedMessageBar(chatById(chatId), pane);
    if (state.pendingJumpToMessage && state.pendingJumpToMessage.chatId === chatId) state.pendingJumpToMessage = null;

    if (!target.classList.contains('jump-flash')) {
      target.classList.add('jump-flash');
      window.setTimeout(() => target.classList.remove('jump-flash'), 1400);
    }
  }

  function jumpToMessage(chatId, targetTs) {
    if (!chatId || !targetTs) return;
    jumpToMessageId(chatId, '', targetTs);
  }

  function jumpToMessageId(chatId, msgId, fallbackTs = 0) {
    if (!chatId || (!msgId && !fallbackTs)) return;

    if (state.selectedChatId !== chatId) {
      saveCurrentChatScroll();
      state.selectedChatId = chatId;
      sessionStorage.setItem(storageKey('selectedChatId'), chatId);
    }

    const messages = messagesFor(chatId);
    let targetIndex = -1;
    if (msgId) targetIndex = messages.findIndex(m => String(m.id || '') === String(msgId || ''));
    if (targetIndex < 0 && fallbackTs) targetIndex = messages.findIndex(m => Number(m.ts || 0) === Number(fallbackTs));
    if (targetIndex < 0) return;

    state.pendingJumpToMessage = {chatId, msgId: String(msgId || ''), fallbackTs: Number(fallbackTs || 0)};
    const didExpand = ensureMessageWindowContains(chatId, targetIndex, 90);
    const pane = document.getElementById('messagesPane');
    const alreadyRendered = state.selectedChatId === chatId && pane && findMessageElement(pane, msgId, fallbackTs);
    if (didExpand || !alreadyRendered) renderMain();

    requestAnimationFrame(() => scrollMessageElementIntoView(chatId, msgId, fallbackTs));
  }

