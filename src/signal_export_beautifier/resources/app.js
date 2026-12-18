
(() => {
  const data = window.SIGNAL_EXPORT_DATA || {chats: [], chatFolders: [], ownerProfile: {}, settingsMeta: {}, messagesByChat: {}, calls: [], exportInfo: {}};
  data.chatFolders = Array.isArray(data.chatFolders) ? data.chatFolders : [];
  const state = {
    view: 'chats',
    settingsSection: 'profile',
    selectedChatId: null,
    selectedFolderId: sessionStorage.getItem(storageKey('selectedFolderId')) || 'all',
    search: '',
    visibleCounts: {},
    pendingOlderRestore: null,
    pendingJumpToMessage: null,
    allMediaVisibleCounts: {},
    allMediaActiveTabs: {},
    allMediaSorts: {},
    exportTimeZone: localStorage.getItem(storageKey('exportTimeZone')) || 'UTC',
    exportAppearanceMode: localStorage.getItem(storageKey('exportAppearanceMode')) || 'dark',
  };
  const root = document.getElementById('app');
  const maxInitial = Number(data.exportInfo?.maxInitialMessages || 120);
  if (data.exportInfo?.mode === 'single' && data.chats.length) state.selectedChatId = data.chats[0].id;

  const IMAGE_ROOT = data.exportInfo?.mode === 'single' ? '../../resources/images' : 'resources/images';
  function imageAsset(section, file) {
    return `${IMAGE_ROOT}/${section}/${file}`;
  }
  function iconAsset(file) {
    return imageAsset('icons', file);
  }

  const SIGNAL_CHAT_EXPORT_ICON = iconAsset('signal-chat-logo.png');

  function storageKey(k) {
    const mode = (window.SIGNAL_EXPORT_DATA?.exportInfo?.mode || 'root');
    return `sigexport:${mode}:${location.pathname}:${k}`;
  }

  function railIconSrc(view) {
    const iconSet = RAIL_ICONS[view] || {};
    return iconSet[state.view === view ? 'filled' : 'hollow'] || '';
  }

  function renderRailButton(view, label) {
    return `<button class="rail-btn ${state.view === view ? 'active' : ''}" data-view="${esc(view)}" aria-label="${esc(label)}" title="${esc(label)}"><img class="rail-icon" src="${railIconSrc(view)}" alt=""></button>`;
  }

  const AUTODELETE_TIMER_ICONS = {
    on: iconAsset('autodelete-timer-on.png'),
    off: iconAsset('autodelete-timer-off.png'),
  };

  const RAIL_ICONS = {
    chats: {
      filled: iconAsset('chat-bubble-filled.png'),
      hollow: iconAsset('chat-bubble-hollow.png'),
    },
    calls: {
      filled: iconAsset('phone-filled.png'),
      hollow: iconAsset('phone-hollow.png'),
    },
    settings: {
      filled: iconAsset('gear-filled.png'),
      hollow: iconAsset('gear-hollow.png'),
    },
  };

  const CHAT_ACTION_ICONS = {
    settings: iconAsset('gear-hollow.png'),
    allMedia: iconAsset('all-media.png'),
    openSingle: iconAsset('top-right-arrow.png'),
  };

  const SAFETY_NUMBER_VERIFIED_ICON = iconAsset('safety-num-verified.png');
  const MESSAGE_REQUEST_ACCEPTED_ICON = iconAsset('accept-message-request.png');
  const BLOCKED_ICON = iconAsset('blocked.png');
  const UNBLOCKED_ICON = iconAsset('accept-message-request.png');
  const START_CHAT_ICON = iconAsset('accept-message-request.png');
  const PERSON_ICON = iconAsset('person.png');
  const NEW_PIN_ICON = iconAsset('pin.png');
  const GROUP_UPDATE_SUMMARY_ICON = iconAsset('people.png');
  const GROUP_UPDATE_DEFAULT_ICON = iconAsset('megaphone.png');
  const CIRCLED_X_ICON = iconAsset('circled-x.png');
  const FILE_ICON = iconAsset('file.png');
  const AUDIO_ICON = iconAsset('audio.png');
  const ATTACHMENT_FILE_ICON = iconAsset('attachment-file.png');
  const LINK_ICON = iconAsset('link.png');
  const AUDIO_ATTACHMENT_IMAGE = iconAsset('audio-attachment.png');
  const CLIPBOARD_ICON = iconAsset('clipboard.png');
  const INFORMATION_ICON = iconAsset('information.png');
  const EDIT_HISTORY_ICON = iconAsset('pencil.png');
  const SORT_ICON = iconAsset('sort.png');
  const CHECKMARK_ICON = iconAsset('checkmark.png');
  const GO_TO_MESSAGE_ICON = iconAsset('go-to-message.png');
  const LIST_ICON = iconAsset('list.png');
  const APPEARANCE_ICON = iconAsset('appearance.png');
  const NOTIFICATION_ICON = iconAsset('notification.png');
  const LOCK_ICON = iconAsset('lock.png');
  const PIE_CHART_ICON = iconAsset('pie-chart.png');
  const GITHUB_ICON = iconAsset('github.png');
  const FOLDER_ICON = iconAsset('folder.png');
  const KEY_ICON = iconAsset('key.png');

  const MESSAGE_STATUS_ICONS = {
    sent: iconAsset('message-check-one-hollow.png'),
    delivered: iconAsset('message-check-two-hollow.png'),
    read: iconAsset('message-check-two-filled.png'),
  };

  const PHONE_ICON_HOLLOW = iconAsset('phone-hollow.png');
  const RED_PHONE_ICON_HOLLOW = iconAsset('phone-hollow-red.png');
  const NOTE_TO_SELF_CERTIFIED_CHECKMARK_ICON = iconAsset('signal-certified-checkmark.png');

  function esc(s) {
    return String(s ?? '').replace(/[&<>'"]/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[ch]));
  }
  function avatarStyle(chat) {
    const bg = /^#[0-9a-f]{6}$/i.test(chat?.avatarBg || '') ? chat.avatarBg : '#d7d7d9';
    const fg = /^#[0-9a-f]{6}$/i.test(chat?.avatarFg || '') ? chat.avatarFg : '#5c5c5c';
    return `--avatar-bg:${bg};--avatar-fg:${fg}`;
  }
  function resolveImageSrc(value) {
    const src = String(value || '').trim();
    if (!src) return '';
    if (/^data:image\/(?:png|svg\+xml);base64,[A-Za-z0-9+/=]+$/i.test(src)) return src;
    if (/^(?:https?:|file:|javascript:)/i.test(src)) return '';
    if (src.startsWith('resources/images/')) {
      return data.exportInfo?.mode === 'single'
        ? src.replace(/^resources\/images\//, '../../resources/images/')
        : src;
    }
    if (src.startsWith('_assets/images/')) {
      return data.exportInfo?.mode === 'single'
        ? src
        : src.replace(/^_assets\/images\//, 'resources/images/');
    }
    if (/^(?:icons|avatars)\//.test(src)) return `${IMAGE_ROOT}/${src}`;
    if (/^images\/(?:icons|avatars)\//.test(src)) return `${IMAGE_ROOT}/${src.replace(/^images\//, '')}`;
    return '';
  }
  function avatarImageSrc(chat) {
    return resolveImageSrc(chat?.avatarImage);
  }
  function renderAvatar(chat) {
    const src = avatarImageSrc(chat);
    if (src) {
      return `<div class="avatar avatar-image"><img src="${esc(src)}" alt="${esc(chat?.title || 'avatar')}"></div>`;
    }
    return `<div class="avatar" style="${avatarStyle(chat)}">${esc(chat?.avatar || '?')}</div>`;
  }
  function renderCallIcon(failed = false) {
    const icon = failed ? RED_PHONE_ICON_HOLLOW : PHONE_ICON_HOLLOW;
    return `<div class="call-icon" aria-hidden="true"><img src="${esc(icon)}" alt=""></div>`;
  }
  function renderNoteToSelfBadge(chat, className = 'note-self-badge') {
    if (!chat?.isNoteToSelf) return '';
    return `<img class="${esc(className)}" src="${NOTE_TO_SELF_CERTIFIED_CHECKMARK_ICON}" alt="" aria-hidden="true">`;
  }
  function renderChatTitle(chat, q) {
    return `<span class="chat-title-text">${highlight(chat?.title || '', q)}</span>${renderNoteToSelfBadge(chat)}`;
  }
  function renderEventStackSummary(icon, label) {
    return `<summary><img class="event-icon event-stack-summary-icon" src="${icon}" alt="" aria-hidden="true"><span>${label}</span><span class="call-stack-arrow">⌄</span></summary>`;
  }
  function callRowClass(c) {
    const label = norm(c?.callListLabel);
    const display = norm(c?.callSidebarLabel || c?.callDisplayLabel || '');
    if (label === 'missed' || display === 'missed') return 'missed';
    if (label === 'declined' || display === 'declined') return 'declined';
    if (label === 'unanswered' || display === 'unanswered') return 'missed';
    return '';
  }
  function fmtCount(n) { return new Intl.NumberFormat().format(n || 0); }
  function norm(s) { return String(s || '').toLowerCase(); }
  function fullDateFromIso(value) {
    const d = value ? new Date(value) : null;
    if (!d || Number.isNaN(d.getTime())) return 'N/A';
    return new Intl.DateTimeFormat(undefined, {month: 'long', day: 'numeric', year: 'numeric'}).format(d);
  }
  function exportInfoDateText(key, fallbackIsoKey = '') {
    const value = String(data.exportInfo?.[key] || '').trim();
    if (value) return value;
    return fallbackIsoKey ? fullDateFromIso(data.exportInfo?.[fallbackIsoKey]) : 'N/A';
  }

  function renderArchiveFooter() {
    const repoUrl = String(data.exportInfo?.repoUrl || 'https://github.com/').trim();
    const release = String(data.exportInfo?.releaseVersion || 'v1.0.0').trim();
    return `<div class="export-created-footer">Export created using ${esc(repoUrl)} | Release ${esc(release)}</div>`;
  }

  const TIME_ZONE_OPTIONS = [
    ['Pacific/Midway', 'UTC-11: Samoa Standard Time'],
    ['Pacific/Honolulu', 'UTC-10: Hawaii Standard Time'],
    ['America/Anchorage', 'UTC-9: Alaska Standard Time'],
    ['America/Los_Angeles', 'UTC-8: Pacific Standard Time'],
    ['America/Denver', 'UTC-7: Mountain Standard Time'],
    ['America/Chicago', 'UTC-6: Central Standard Time'],
    ['America/New_York', 'UTC-5: Eastern Standard Time'],
    ['America/Halifax', 'UTC-4: Atlantic Standard Time'],
    ['America/Sao_Paulo', 'UTC-3: Brasilia Standard Time'],
    ['Atlantic/South_Georgia', 'UTC-2: South Georgia Time'],
    ['Atlantic/Azores', 'UTC-1: Azores Time'],
    ['UTC', 'UTC+0: Greenwich Mean Time'],
    ['Europe/Paris', 'UTC+1: Central European Time'],
    ['Europe/Athens', 'UTC+2: Eastern European Time'],
    ['Europe/Moscow', 'UTC+3: Moscow Standard Time'],
    ['Asia/Dubai', 'UTC+4: Gulf Standard Time'],
    ['Asia/Karachi', 'UTC+5: Pakistan Standard Time'],
    ['Asia/Dhaka', 'UTC+6: Bangladesh Standard Time'],
    ['Asia/Bangkok', 'UTC+7: Indochina Time'],
    ['Asia/Shanghai', 'UTC+8: China Standard Time'],
    ['Asia/Tokyo', 'UTC+9: Japan Standard Time'],
    ['Australia/Sydney', 'UTC+10: Australian Eastern Time'],
    ['Pacific/Noumea', 'UTC+11: New Caledonia Time'],
    ['Pacific/Auckland', 'UTC+12: New Zealand Standard Time'],
  ];

  function supportedTimeZones() {
    return TIME_ZONE_OPTIONS.filter(([tz]) => {
      try {
        new Intl.DateTimeFormat(undefined, {timeZone: tz}).format(new Date());
        return true;
      } catch (_) {
        return tz === 'UTC';
      }
    });
  }

  function currentTimeZone() {
    const tz = String(state.exportTimeZone || '').trim() || 'UTC';
    try {
      new Intl.DateTimeFormat(undefined, {timeZone: tz}).format(new Date());
      return tz;
    } catch (_) {
      state.exportTimeZone = 'UTC';
      localStorage.setItem(storageKey('exportTimeZone'), 'UTC');
      return 'UTC';
    }
  }

  function formatInTimeZone(ts, options, fallback = '') {
    const n = Number(ts || 0);
    if (!n) return fallback || '';
    const d = new Date(n * 1000);
    if (Number.isNaN(d.getTime())) return fallback || '';
    try { return new Intl.DateTimeFormat(undefined, {...options, timeZone: currentTimeZone()}).format(d); }
    catch (_) { return fallback || ''; }
  }

  function displayMessageTime(m, fallback = '') {
    return formatTimestampTime(Number(m?.ts || 0)) || fallback || (m?.time && m.time !== 'N/A' ? String(m.time) : '');
  }

  function displayMessageDate(m, fallback = '') {
    return formatTimestampDate(Number(m?.ts || 0)) || fallback || (m?.date && m.date !== 'N/A' ? String(m.date) : 'N/A');
  }

  function displayShortDate(ts, fallback = 'N/A') {
    return formatInTimeZone(ts, {month: 'short', day: 'numeric'}, fallback);
  }

  function displayMonthYear(ts, fallback = 'Unknown date') {
    return formatInTimeZone(ts, {month: 'long', year: 'numeric'}, fallback);
  }

  function renderExportOverview() {
    const exportedOn = exportInfoDateText('generatedDateText', 'generatedAt');
    const firstMessage = exportInfoDateText('firstMessageDateText');
    const lastMessage = exportInfoDateText('lastMessageDateText');
    return `<div class="welcome"><div class="export-overview">
      <img class="export-overview-icon" src="${SIGNAL_CHAT_EXPORT_ICON}" alt="" aria-hidden="true">
      <h2 class="export-overview-title">Signal Chat Export</h2>
      <p class="export-overview-line">Export created on ${esc(exportedOn)}</p>
      <div class="export-overview-spacer" aria-hidden="true"></div>
      <p class="export-overview-line">First message ... ${esc(firstMessage)}</p>
      <p class="export-overview-line">Last message ... ${esc(lastMessage)}</p>
    </div></div>`;
  }
  function highlight(s, q) {
    const safe = esc(s);
    if (!q) return safe;
    const terms = q.trim().split(/\s+/).filter(Boolean).slice(0, 8).map(t => t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
    if (!terms.length) return safe;
    return safe.replace(new RegExp(`(${terms.join('|')})`, 'ig'), '<mark>$1</mark>');
  }
  function chatById(id) { return data.chats.find(c => c.id === id); }
  function messagesFor(id) { return data.messagesByChat[id] || []; }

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

  function formatMonthYear(ts) {
    return displayMonthYear(ts, 'Unknown date');
  }

  function shortDateFromTs(ts) {
    return displayShortDate(ts, 'N/A');
  }

  function monthKeyFromTs(ts) {
    const n = Number(ts || 0);
    if (!n) return 'unknown';
    try {
      const parts = new Intl.DateTimeFormat('en-CA', {year: 'numeric', month: '2-digit', timeZone: currentTimeZone()}).formatToParts(new Date(n * 1000));
      const year = parts.find(p => p.type === 'year')?.value || '0000';
      const month = parts.find(p => p.type === 'month')?.value || '00';
      return `${year}-${month}`;
    } catch (_) {
      const d = new Date(n * 1000);
      if (Number.isNaN(d.getTime())) return 'unknown';
      return `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, '0')}`;
    }
  }

  function allMediaVisibleKey(chatId, tab = 'media') {
    return `${chatId}:${tab}`;
  }

  function activeAllMediaTab(chatId) {
    return state.allMediaActiveTabs[chatId] || 'media';
  }
  function allMediaSortKey(chatId, tab = 'media') {
    return String(chatId || '');
  }

  function activeAllMediaSort(chatId, tab = 'media') {
    return state.allMediaSorts[allMediaSortKey(chatId, tab)] || 'date';
  }

  function attachmentItemSize(item) {
    return Number(item?.attachment?.size || item?.link?.size || 0) || 0;
  }

  function sortAttachmentItems(items, chatId, tab = 'media') {
    const mode = activeAllMediaSort(chatId, tab);
    const out = Array.isArray(items) ? items.slice() : [];
    if (mode === 'size') {
      out.sort((a, b) => (attachmentItemSize(b) - attachmentItemSize(a)) || (Number(b.ts || 0) - Number(a.ts || 0)) || (Number(b.line || 0) - Number(a.line || 0)));
    } else {
      out.sort((a, b) => (Number(b.ts || 0) - Number(a.ts || 0)) || (Number(b.line || 0) - Number(a.line || 0)) || (Number(a.attachmentIndex || 0) - Number(b.attachmentIndex || 0)) || (Number(a.linkIndex || 0) - Number(b.linkIndex || 0)));
    }
    return out;
  }


  function attachmentItemsForChat(chatId, predicate) {
    const items = [];
    for (const m of messagesFor(chatId)) {
      const atts = Array.isArray(m.attachments) ? m.attachments : [];
      let typedIndex = 0;
      atts.forEach((a, attachmentIndex) => {
        if (!predicate(a)) return;
        items.push({
          chatId,
          messageId: String(m.id || ''),
          attachmentIndex,
          mediaIndex: typedIndex,
          ts: Number(m.ts || 0),
          line: Number(m.line || 0),
          monthKey: monthKeyFromTs(m.ts),
          monthLabel: formatMonthYear(m.ts),
          shortDate: shortDateFromTs(m.ts),
          authorName: messageAuthorLabel(m, chatById(chatId)),
          message: m,
          attachment: a,
        });
        typedIndex += 1;
      });
    }
    items.sort((a, b) => (b.ts - a.ts) || (b.line - a.line) || (a.attachmentIndex - b.attachmentIndex));
    return items;
  }

  function allMediaItemsForChat(chatId) {
    return attachmentItemsForChat(chatId, isPreviewableMediaAttachment);
  }

  function allAudioItemsForChat(chatId) {
    return attachmentItemsForChat(chatId, isPreviewableAudioAttachment);
  }

  function isFileAttachment(a) {
    return String(a?.kind || '').toLowerCase() === 'file';
  }

  function allFileItemsForChat(chatId) {
    return attachmentItemsForChat(chatId, isFileAttachment);
  }

  function urlHostname(value) {
    const raw = String(value || '').trim();
    if (!raw) return '';
    try {
      return new URL(raw).hostname;
    } catch (_) {
      return raw.replace(/^https?:\/\//i, '').split(/[/?#]/)[0];
    }
  }

  function linkDisplayUrl(link) {
    const explicit = String(link?.displayUrl || '').trim();
    if (explicit) return explicit;
    const raw = String(link?.url || '').trim();
    if (!raw) return '';
    try {
      const u = new URL(raw);
      return `${u.hostname}${u.pathname}${u.search}${u.hash}`.replace(/\/$/, '');
    } catch (_) {
      return raw.replace(/^https?:\/\//i, '').replace(/\/$/, '');
    }
  }

  function allLinkItemsForChat(chatId) {
    const items = [];
    for (const m of messagesFor(chatId)) {
      const links = Array.isArray(m.links) ? m.links : [];
      links.forEach((link, linkIndex) => {
        const url = String(link?.url || '').trim();
        if (!url) return;
        items.push({
          chatId,
          messageId: String(m.id || ''),
          linkIndex,
          ts: Number(m.ts || 0),
          line: Number(m.line || 0),
          monthKey: monthKeyFromTs(m.ts),
          monthLabel: formatMonthYear(m.ts),
          shortDate: shortDateFromTs(m.ts),
          authorName: messageAuthorLabel(m, chatById(chatId)),
          message: m,
          link,
        });
      });
    }
    items.sort((a, b) => (b.ts - a.ts) || (b.line - a.line) || (a.linkIndex - b.linkIndex));
    return items;
  }

  function allMediaItemsForTab(chatId, tab = 'media') {
    let items = [];
    if (tab === 'audio') items = allAudioItemsForChat(chatId);
    else if (tab === 'links') items = allLinkItemsForChat(chatId);
    else if (tab === 'files') items = allFileItemsForChat(chatId);
    else if (tab === 'media') items = allMediaItemsForChat(chatId);
    return sortAttachmentItems(items, chatId, tab);
  }

  function messageAuthorLabel(m, chat) {
    const explicit = String(m?.authorName || '').trim();
    if (explicit) return explicit;
    if ((m?.direction || '') === 'outgoing') return 'You';
    return String(chat?.title || 'Someone');
  }

  function fileSizeLabel(size) {
    const n = Number(size);
    if (!Number.isFinite(n) || n < 0) return '';
    const units = ['bytes', 'kB', 'MB', 'GB'];
    let value = n;
    let unit = units[0];
    for (let i = 1; i < units.length && value >= 1000; i++) {
      value = value / 1000;
      unit = units[i];
    }
    const digits = unit === 'bytes' ? 0 : (value >= 10 ? 1 : 1);
    return `${new Intl.NumberFormat(undefined, {maximumFractionDigits: digits}).format(value)} ${unit}`;
  }

  function audioTypeLabel(a) {
    const filename = String(a?.filename || '').trim();
    const mime = String(a?.mime || '').trim();
    if (/^signal-\d{4}-\d{2}-\d{2}-/i.test(filename) || /voice/i.test(`${filename} ${mime}`)) return 'Voice Message';
    return 'Audio';
  }

  function mediaAspectMetrics(a, maxW = 390, maxH = 540) {
    const w = Number(a?.width || 0);
    const h = Number(a?.height || 0);
    if (!Number.isFinite(w) || !Number.isFinite(h) || w <= 0 || h <= 0) return null;
    const safeW = Math.max(1, Math.round(w));
    const safeH = Math.max(1, Math.round(h));
    const ratio = safeW / safeH;
    let displayW = maxW;
    let displayH = displayW / ratio;
    if (displayH > maxH) {
      displayH = maxH;
      displayW = displayH * ratio;
    }
    displayW = Math.max(96, Math.min(maxW, Math.round(displayW)));
    displayH = Math.max(96, Math.min(maxH, Math.round(displayH)));
    return {safeW, safeH, ratio, displayW, displayH};
  }

  function attachmentAspectStyle(a) {
    const metrics = mediaAspectMetrics(a);
    if (!metrics) return '';
    return ` style="--media-aspect:${metrics.safeW} / ${metrics.safeH};--media-w:${metrics.displayW}px"`;
  }

  function previewAspectStyle(a) {
    const metrics = mediaAspectMetrics(a, 390, 540);
    if (!metrics) return ' style="--media-aspect:1 / 1;--media-ratio:1"';
    return ` style="--media-aspect:${metrics.safeW} / ${metrics.safeH};--media-ratio:${metrics.ratio}"`;
  }

  function renderAllMediaItem(item, sortMode = 'date') {
    const a = item.attachment || {};
    const src = attachmentSrc(a);
    const label = a.kind === 'video' ? 'Open video' : 'Open photo';
    const showSize = sortMode === 'size';
    const sizeLabel = fileSizeLabel(a.size) || fileMeta(a, true) || 'Unknown size';
    const overlay = showSize
      ? `<span class="all-media-duration all-media-size">${esc(sizeLabel)}</span>`
      : (a.kind === 'video' ? `<span class="all-media-duration" data-video-duration>0:00</span>` : '');
    const thumb = a.kind === 'video'
      ? `<video class="all-media-video-thumb" muted playsinline preload="metadata" src="${esc(src)}"></video>${overlay}`
      : `<img loading="lazy" src="${esc(src)}" alt="${esc(a.filename || 'media')}">${overlay}`;
    return `<button type="button" class="all-media-item ${a.kind === 'video' ? 'is-video' : 'is-image'}" data-gallery-chat="${esc(item.chatId)}" data-gallery-msg="${esc(item.messageId)}" data-gallery-index="${Number(item.mediaIndex || 0)}" aria-label="${esc(label)}"${attachmentAspectStyle(a)}>${thumb}</button>`;
  }

  function renderAllAudioItem(item) {
    const a = item.attachment || {};
    const src = attachmentSrc(a);
    const filename = String(a.filename || 'Audio').trim() || 'Audio';
    const author = String(item.authorName || 'Someone').trim() || 'Someone';
    const size = fileSizeLabel(a.size);
    const kind = audioTypeLabel(a);
    const metaPrefix = [size, kind].filter(Boolean).join(' · ');
    const probe = src ? `<audio class="all-audio-probe" preload="metadata" src="${esc(src)}" data-audio-duration></audio>` : '';
    const rowTag = src ? 'a' : 'div';
    const href = src ? ` href="${esc(src)}"` : '';
    return `<${rowTag} class="all-audio-row"${href}>
      <span class="all-audio-icon-box"><img src="${AUDIO_ICON}" alt="" aria-hidden="true"></span>
      <span class="all-audio-main">
        <span class="all-audio-title">${esc(filename)} · ${esc(author)}</span>
        <span class="all-audio-meta"><span>${esc(metaPrefix)}</span><span data-audio-duration-label> · 0:00</span></span>
      </span>
      <span class="all-audio-date">${esc(item.shortDate || 'N/A')}</span>${probe}
    </${rowTag}>`;
  }


  function renderAllLinkItem(item) {
    const link = item.link || {};
    const url = String(link.url || '').trim();
    const title = String(link.title || '').trim();
    const display = linkDisplayUrl(link) || url;
    const author = String(item.authorName || 'Someone').trim() || 'Someone';
    const site = String(link.site || '').trim() || urlHostname(url) || display;
    const titleHtml = title ? `<span class="all-link-title">${esc(title)}</span>` : '';
    return `<button type="button" class="all-link-row" data-jump-chat="${esc(item.chatId)}" data-jump-msg="${esc(item.messageId)}" data-target-ts="${Number(item.ts || 0)}" aria-label="Go to message containing ${esc(title || display)}">
      <span class="all-link-icon-box"><img src="${LINK_ICON}" alt="" aria-hidden="true"></span>
      <span class="all-link-main">
        ${titleHtml}
        <span class="all-link-url ${title ? '' : 'primary'}">${esc(display)}</span>
        <span class="all-link-meta">${esc(author)} · ${esc(site)}</span>
      </span>
      <span class="all-link-date">${esc(item.shortDate || 'N/A')}</span>
    </button>`;
  }

  function renderAllFileItem(item) {
    const a = item.attachment || {};
    const filename = String(a.filename || 'Attachment').trim() || 'Attachment';
    const author = String(item.authorName || 'Someone').trim() || 'Someone';
    const size = fileSizeLabel(a.size) || fileMeta(a, true) || 'Unknown size';
    return `<button type="button" class="all-file-row" data-jump-chat="${esc(item.chatId)}" data-jump-msg="${esc(item.messageId)}" data-target-ts="${Number(item.ts || 0)}" aria-label="Go to message containing ${esc(filename)}">
      <img class="all-file-icon" src="${ATTACHMENT_FILE_ICON}" alt="" aria-hidden="true">
      <span class="all-file-main">
        <span class="all-file-title">${esc(filename)} · ${esc(author)}</span>
        <span class="all-file-meta">${esc(size)}</span>
      </span>
      <span class="all-file-date">${esc(item.shortDate || 'N/A')}</span>
    </button>`;
  }

  function renderAttachmentMonthSections(items, limit, renderItem, emptyText, listClass) {
    const shown = items.slice(0, Math.max(0, Number(limit) || 0));
    if (!items.length) return `<div class="archive-empty">${esc(emptyText)}</div>`;
    let html = '';
    let open = false;
    let currentKey = '';
    for (const item of shown) {
      if (item.monthKey !== currentKey) {
        if (open) html += `</div></section>`;
        currentKey = item.monthKey;
        open = true;
        html += `<section class="all-media-month"><h3>${esc(item.monthLabel)}</h3><div class="${esc(listClass)}">`;
      }
      html += renderItem(item);
    }
    if (open) html += `</div></section>`;
    if (shown.length < items.length) html += `<div class="archive-loading" data-all-media-more>Loading more…</div>`;
    return html;
  }

  function renderAttachmentFlatSections(items, limit, renderer, emptyText, listClass) {
    if (!items.length) return `<div class="archive-empty">${esc(emptyText)}</div>`;
    const shown = items.slice(0, limit);
    let html = `<section class="all-media-month"><div class="${esc(listClass)}">${shown.map(renderer).join('')}</div></section>`;
    if (shown.length < items.length) html += `<div class="archive-loading" data-all-media-more>Loading more…</div>`;
    return html;
  }

  function renderSortedAttachmentSections(chat, tab, rawItems, limit, renderer, emptyText, listClass) {
    const mode = activeAllMediaSort(chat.id, tab);
    const items = sortAttachmentItems(rawItems, chat.id, tab);
    const renderWithSort = item => renderer(item, mode, tab);
    if (mode === 'size') return renderAttachmentFlatSections(items, limit, renderWithSort, emptyText, listClass);
    return renderAttachmentMonthSections(items, limit, renderWithSort, emptyText, listClass);
  }

  function renderAllMediaContent(chat, limit) {
    return renderSortedAttachmentSections(chat, 'media', allMediaItemsForChat(chat.id), limit, renderAllMediaItem, 'No photos or videos were found in this chat.', 'all-media-grid');
  }

  function renderAllAudioContent(chat, limit) {
    return renderSortedAttachmentSections(chat, 'audio', allAudioItemsForChat(chat.id), limit, renderAllAudioItem, 'No audio files were found in this chat.', 'all-audio-list');
  }

  function renderAllLinksContent(chat, limit) {
    return renderSortedAttachmentSections(chat, 'links', allLinkItemsForChat(chat.id), limit, renderAllLinkItem, 'No links were found in this chat.', 'all-link-list');
  }

  function renderAllFilesContent(chat, limit) {
    return renderSortedAttachmentSections(chat, 'files', allFileItemsForChat(chat.id), limit, renderAllFileItem, 'No files were found in this chat.', 'all-file-list');
  }

  function renderAllMediaTabContent(chat, tab, limit) {
    if (tab === 'audio') return renderAllAudioContent(chat, limit);
    if (tab === 'links') return renderAllLinksContent(chat, limit);
    if (tab === 'files') return renderAllFilesContent(chat, limit);
    return renderAllMediaContent(chat, limit);
  }

  function renderAllMediaSortMenu(chatId, tab) {
    const current = activeAllMediaSort(chatId, tab);
    const row = (value, label) => `<button type="button" class="all-media-sort-choice ${current === value ? 'active' : ''}" data-media-sort-choice="${value}" role="menuitemradio" aria-checked="${current === value ? 'true' : 'false'}"><span>${current === value ? `<img class="all-media-sort-check" src="${CHECKMARK_ICON}" alt="" aria-hidden="true">` : ''}</span><span>${label}</span></button>`;
    return `<div class="all-media-sort-menu" role="menu" aria-label="Sort media"><div class="all-media-sort-title">Sort by</div>${row('date', 'Date')}${row('size', 'Size')}</div>`;
  }

  function updateAllMediaSortMenu(layer, chat) {
    const wrap = layer?.querySelector('[data-all-media-sort-wrap]');
    if (!wrap || !chat) return;
    const tab = activeAllMediaTab(chat.id);
    const menu = wrap.querySelector('.all-media-sort-menu');
    if (menu) menu.outerHTML = renderAllMediaSortMenu(chat.id, tab);
    bindAllMediaSortControls(layer, chat);
  }

  function bindAllMediaSortControls(layer, chat) {
    const wrap = layer?.querySelector('[data-all-media-sort-wrap]');
    if (!wrap || !chat) return;
    const toggle = wrap.querySelector('[data-all-media-sort-toggle]');
    if (toggle && !toggle.dataset.boundSortToggle) {
      toggle.dataset.boundSortToggle = '1';
      toggle.addEventListener('click', event => {
        event.preventDefault();
        event.stopPropagation();
        wrap.classList.toggle('open');
      });
    }
    wrap.querySelectorAll('[data-media-sort-choice]').forEach(btn => {
      if (btn.dataset.boundSortChoice) return;
      btn.dataset.boundSortChoice = '1';
      btn.addEventListener('click', event => {
        event.preventDefault();
        event.stopPropagation();
        const tab = activeAllMediaTab(chat.id);
        const value = btn.getAttribute('data-media-sort-choice') || 'date';
        state.allMediaSorts[allMediaSortKey(chat.id, tab)] = value === 'size' ? 'size' : 'date';
        const scroll = layer.querySelector('.all-media-scroll');
        if (scroll) scroll.scrollTop = 0;
        wrap.classList.remove('open');
        updateAllMediaContent(layer, chat);
        updateAllMediaSortMenu(layer, chat);
      });
    });
  }

  function renderAllMediaPage(chat) {
    const key = String(chat?.id || '');
    const activeTab = activeAllMediaTab(key);
    const visible = state.allMediaVisibleCounts[allMediaVisibleKey(key, activeTab)] || 80;
    return `<div class="archive-page-backdrop" data-all-media-close></div>
      <section class="archive-page all-media-page" role="dialog" aria-modal="true" aria-label="All media">
        <header class="archive-page-head all-media-head">
          <button type="button" class="archive-page-back" data-all-media-close aria-label="Back">${profileSvg('back')}</button>
          <nav class="all-media-tabs" aria-label="Attachment types">
            <button type="button" class="all-media-tab ${activeTab === 'media' ? 'active' : ''}" data-media-tab="media">Media</button>
            <button type="button" class="all-media-tab ${activeTab === 'audio' ? 'active' : ''}" data-media-tab="audio">Audio</button>
            <button type="button" class="all-media-tab ${activeTab === 'links' ? 'active' : ''}" data-media-tab="links">Links</button>
            <button type="button" class="all-media-tab ${activeTab === 'files' ? 'active' : ''}" data-media-tab="files">Files</button>
          </nav>
          <div class="all-media-sort-wrap" data-all-media-sort-wrap>
            <button type="button" class="all-media-sort" data-all-media-sort-toggle aria-label="Sort media"><img src="${SORT_ICON}" alt="" aria-hidden="true"></button>
            ${renderAllMediaSortMenu(key, activeTab)}
          </div>
        </header>
        <div class="archive-page-scroll all-media-scroll"><div class="all-media-content" id="allMediaContent">${renderAllMediaTabContent(chat, activeTab, visible)}</div></div>
      </section>`;
  }

  function formatDuration(seconds) {
    if (!Number.isFinite(seconds) || seconds <= 0) return '0:00';
    const total = Math.floor(seconds);
    const h = Math.floor(total / 3600);
    const m = Math.floor((total % 3600) / 60);
    const s = total % 60;
    if (h > 0) return `${h}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
    return `${m}:${String(s).padStart(2, '0')}`;
  }

  function setupAllMediaVideoDurations(rootEl) {
    rootEl.querySelectorAll('.all-media-item video').forEach(video => {
      const label = video.parentElement?.querySelector('[data-video-duration]');
      if (!label) return;
      const update = () => { label.textContent = formatDuration(video.duration); };
      if (Number.isFinite(video.duration) && video.duration > 0) update();
      else video.addEventListener('loadedmetadata', update, { once: true });
    });
  }

  function setupAllMediaAudioDurations(rootEl) {
    rootEl.querySelectorAll('.all-audio-probe').forEach(audio => {
      const row = audio.closest('.all-audio-row');
      const label = row?.querySelector('[data-audio-duration-label]');
      if (!label) return;
      const update = () => { label.textContent = ` · ${formatDuration(audio.duration)}`; };
      if (Number.isFinite(audio.duration) && audio.duration > 0) update();
      else audio.addEventListener('loadedmetadata', update, { once: true });
    });
  }


  function bindAllMediaJumpRows(rootEl, chat) {
    rootEl.querySelectorAll('[data-jump-msg]').forEach(row => row.addEventListener('click', event => {
      event.preventDefault();
      const chatId = row.getAttribute('data-jump-chat') || chat?.id || state.selectedChatId;
      const msgId = row.getAttribute('data-jump-msg') || '';
      const ts = Number(row.getAttribute('data-target-ts') || 0);
      closeAllMediaPage();
      jumpToMessageId(chatId, msgId, ts);
    }));
  }

  function updateAllMediaContent(layer, chat) {
    const scroller = layer.querySelector('.all-media-scroll');
    const content = layer.querySelector('#allMediaContent');
    if (!scroller || !content) return;
    const oldTop = scroller.scrollTop;
    const tab = activeAllMediaTab(chat.id);
    const visible = state.allMediaVisibleCounts[allMediaVisibleKey(chat.id, tab)] || 80;
    content.innerHTML = renderAllMediaTabContent(chat, tab, visible);
    if (tab === 'media') {
      setupAllMediaVideoDurations(content);
      content.querySelectorAll('.all-media-item[data-gallery-msg]').forEach(tile => tile.addEventListener('click', event => {
        event.preventDefault();
        openMediaPreview(tile.dataset.galleryChat || chat.id, tile.dataset.galleryMsg || '', Number(tile.dataset.galleryIndex || 0));
      }));
    } else if (tab === 'audio') {
      setupAllMediaAudioDurations(content);
    } else if (tab === 'links' || tab === 'files') {
      bindAllMediaJumpRows(content, chat);
    }
    scroller.scrollTop = oldTop;
  }

  function closeAllMediaPage() {
    const layer = document.getElementById('allMediaLayer');
    if (!layer) return;
    layer.classList.remove('open');
    window.setTimeout(() => layer.remove(), 260);
  }

  function openAllMediaPage(chatId = state.selectedChatId) {
    const chat = chatById(chatId);
    const main = document.getElementById('mainPane');
    if (!chat || !main) return;
    const existing = document.getElementById('allMediaLayer');
    if (existing) existing.remove();
    const activeTab = activeAllMediaTab(chat.id);
    const visibleKey = allMediaVisibleKey(chat.id, activeTab);
    if (!state.allMediaVisibleCounts[visibleKey]) state.allMediaVisibleCounts[visibleKey] = 80;
    main.insertAdjacentHTML('beforeend', `<div class="archive-page-layer all-media-layer" id="allMediaLayer">${renderAllMediaPage(chat)}</div>`);
    const layer = document.getElementById('allMediaLayer');
    if (!layer) return;
    const scroller = layer.querySelector('.all-media-scroll');
    layer.querySelectorAll('[data-all-media-close]').forEach(el => el.addEventListener('click', closeAllMediaPage));
    updateAllMediaContent(layer, chat);
    bindAllMediaSortControls(layer, chat);
    layer.addEventListener('click', event => {
      const wrap = layer.querySelector('[data-all-media-sort-wrap]');
      if (wrap && !event.target.closest('[data-all-media-sort-wrap]')) wrap.classList.remove('open');
    });
    if (scroller) {
      scroller.addEventListener('scroll', () => {
        const tab = activeAllMediaTab(chat.id);
        const key = allMediaVisibleKey(chat.id, tab);
        const total = allMediaItemsForTab(chat.id, tab).length;
        const visible = state.allMediaVisibleCounts[key] || 80;
        if (visible >= total) return;
        if (scroller.scrollTop + scroller.clientHeight >= scroller.scrollHeight - 260) {
          state.allMediaVisibleCounts[key] = Math.min(total, visible + 60);
          updateAllMediaContent(layer, chat);
        }
      });
    }
    layer.querySelectorAll('.all-media-tab').forEach(tab => tab.addEventListener('click', event => {
      event.preventDefault();
      const nextTab = tab.getAttribute('data-media-tab') || 'media';
      state.allMediaActiveTabs[chat.id] = nextTab;
      const key = allMediaVisibleKey(chat.id, nextTab);
      if (!state.allMediaVisibleCounts[key]) state.allMediaVisibleCounts[key] = 80;
      layer.querySelectorAll('.all-media-tab').forEach(t => t.classList.toggle('active', t === tab));
      updateAllMediaSortMenu(layer, chat);
      const scroll = layer.querySelector('.all-media-scroll');
      if (scroll) scroll.scrollTop = 0;
      updateAllMediaContent(layer, chat);
    }));
    requestAnimationFrame(() => layer.classList.add('open'));
  }

  let profilePanelKeydownHandler = null;
  let messageInfoKeydownHandler = null;
  let messageGlobalClickBound = false;

  function profileSvg(kind) {
    const icons = {
      back: '<path d="M15 6 9 12l6 6"/>',
      video: '<path d="M4 7.5A2.5 2.5 0 0 1 6.5 5h7A2.5 2.5 0 0 1 16 7.5v9A2.5 2.5 0 0 1 13.5 19h-7A2.5 2.5 0 0 1 4 16.5v-9Z"/><path d="m16 10 4-2.5v9L16 14"/>',
      audio: '<path d="M22 16.9v2.4a2 2 0 0 1-2.2 2 19.8 19.8 0 0 1-8.6-3.1A19.4 19.4 0 0 1 5.1 12 19.8 19.8 0 0 1 2 3.4 2 2 0 0 1 4 1.2h2.5a2 2 0 0 1 2 1.7c.1.9.3 1.7.6 2.5a2 2 0 0 1-.45 2.1L7.6 8.6a16 16 0 0 0 6 6l1.1-1.1a2 2 0 0 1 2.1-.45c.8.27 1.6.48 2.5.6a2 2 0 0 1 1.7 2Z"/>',
      mute: '<path d="M18 8a6 6 0 0 1-12 0V5a6 6 0 0 1 12 0v3Z"/><path d="M4 10a8 8 0 0 0 16 0"/><path d="M12 18v4"/><path d="M8 22h8"/>',
      search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-4-4"/>',
      timer: '<path d="M12 8v5l3 2"/><circle cx="12" cy="13" r="8"/><path d="M9 2h6"/>',
      edit: '<path d="M4 20h4L19 9a2.8 2.8 0 0 0-4-4L4 16v4Z"/><path d="m13.5 6.5 4 4"/>',
      palette: '<path d="M12 3a9 9 0 0 0 0 18h1.2a2 2 0 0 0 1.2-3.6 1.4 1.4 0 0 1 .9-2.5H17a4 4 0 0 0 4-4C21 6.6 17 3 12 3Z"/><circle cx="7.5" cy="10" r=".8"/><circle cx="10" cy="7" r=".8"/><circle cx="14" cy="7" r=".8"/>',
      shield: '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10Z"/><path d="m9 12 2 2 4-5"/>',
      group: '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/>',
      plus: '<path d="M12 5v14"/><path d="M5 12h14"/>',
      block: '<circle cx="12" cy="12" r="9"/><path d="m5.7 18.3 12.6-12.6"/>',
      report: '<path d="M12 22a9 9 0 0 0 9-9V5l-9-3-9 3v8a9 9 0 0 0 9 9Z"/><path d="M12 8v5"/><path d="M12 17h.01"/>',
      info: '<circle cx="12" cy="12" r="9"/><path d="M12 10v6"/><path d="M12 7h.01"/>'
    };
    return `<svg viewBox="0 0 24 24" aria-hidden="true">${icons[kind] || icons.info}</svg>`;
  }

  function profileValue(value, fallback = 'Not found in export') {
    const clean = String(value ?? '').trim();
    return clean || fallback;
  }

  function profilePrimarySubtitle(chat) {
    const meta = chat?.profileMeta || {};
    if (chat?.isNoteToSelf) return 'Your Signal account';
    if (chat?.isGroup || meta.isGroup) {
      const count = Number(meta.memberCount || 0);
      return count > 0 ? `${fmtCount(count)} member${count === 1 ? '' : 's'}` : 'Signal group chat';
    }
    return profileValue(meta.phoneNumber || meta.username || meta.profileName || meta.accountType, 'Signal contact');
  }

  function renderProfileAction(kind, label) {
    return `<button type="button" class="profile-action" aria-disabled="true" tabindex="-1">${profileSvg(kind)}<span>${esc(label)}</span></button>`;
  }

  function renderProfileRow(kind, title, subtitle = '', trailing = '', extraClass = '') {
    const sub = subtitle ? `<div class="profile-row-subtitle">${esc(subtitle)}</div>` : '';
    const trail = trailing ? `<div class="profile-row-trailing">${trailing}</div>` : '';
    return `<div class="profile-row disabled ${esc(extraClass)}" aria-disabled="true">
      <div class="profile-row-icon">${profileSvg(kind)}</div>
      <div class="profile-row-main"><div class="profile-row-title">${esc(title)}</div>${sub}</div>
      ${trail}
    </div>`;
  }

  function profileColorStyle(chat) {
    const bg = /^#[0-9a-f]{6}$/i.test(chat?.avatarBg || '') ? chat.avatarBg : '#6d6a86';
    return `--profile-chat-color:${bg}`;
  }

  function renderProfileMetaRows(chat) {
    const meta = chat?.profileMeta || {};
    const rows = [
      ['Account type', meta.accountType || (chat?.isNoteToSelf ? 'Note to Self' : 'Signal contact')],
      ['Local nickname', meta.nickname],
      ['Signal profile name', meta.profileName],
      ['Username', meta.username],
      ['Chat start username', meta.chatStartUsername],
      ['Phone number', meta.phoneNumber],
      ['Recipient ID', meta.recipientId || chat?.recipientId],
      ['Group members', meta.memberCount ? fmtCount(meta.memberCount) : ''],
      ['Group admins', meta.adminCount ? fmtCount(meta.adminCount) : ''],
      ['Avatar color', chat?.avatarColor],
      ['Messages', fmtCount(chat?.messageCount || 0)],
      ['Calls', fmtCount(chat?.callCount || 0)],
      ['Attachments', fmtCount(chat?.attachmentCount || 0)],
      ['First message', chat?.firstMessageDate],
      ['Last message', chat?.lastFullDate],
      ['Message request', chat?.messageRequestAccepted ? 'Accepted' : 'No accepted-request event found'],
    ].filter(([, value]) => String(value ?? '').trim());
    return `<div class="profile-meta-table">${rows.map(([key, value]) => `<div class="profile-meta-row"><div class="profile-meta-key">${esc(key)}</div><div class="profile-meta-value">${esc(value)}</div></div>`).join('')}</div>`;
  }

  function profilePanelDisplayName(chat) {
    const meta = chat?.profileMeta || {};
    return String(meta.nickname || chat?.title || meta.profileName || meta.displayName || 'Unknown').trim();
  }

  function commonGroupsForChat(chat) {
    return Array.isArray(chat?.profileMeta?.commonGroups) ? chat.profileMeta.commonGroups : [];
  }

  function groupsInCommonHeading(chat) {
    const groups = commonGroupsForChat(chat);
    if (!groups.length) return 'No groups in common';
    return `${fmtCount(groups.length)} group${groups.length === 1 ? '' : 's'} in common`;
  }

  function profileAboutGroupText(chat) {
    const groups = commonGroupsForChat(chat);
    if (!groups.length) return 'No groups in common';
    if (groups.length === 1) {
      const first = groups[0] || {};
      const role = String(first.role || 'Member').toLowerCase() === 'admin' ? 'Admin' : 'Member';
      return `${role} of ${first.title || 'group'}`;
    }
    return groupsInCommonHeading(chat);
  }

  function renderSensitiveMetadataRows(chat) {
    const rows = Array.isArray(chat?.profileMeta?.sensitiveMetadata) ? chat.profileMeta.sensitiveMetadata : [];
    const cleaned = rows.filter(row => String(row?.key || '').trim() && String(row?.value || '').trim());
    if (!cleaned.length) return '';
    return `<section class="profile-section">
      <div class="profile-section-heading">Sensitive metadata</div>
      <div class="profile-meta-table profile-sensitive-table">${cleaned.map(row => `<div class="profile-meta-row"><div class="profile-meta-key">${esc(row.key)}</div><div class="profile-meta-value">${esc(row.value)}</div></div>`).join('')}</div>
    </section>`;
  }

  function profileAboutIcon(file) {
    return `<img class="profile-about-row-icon" src="${esc(iconAsset(file))}" alt="" aria-hidden="true">`;
  }

  function renderProfileAboutRow(iconFile, text, options = {}) {
    const muted = Boolean(options.muted);
    const tooltip = String(options.tooltip || '').trim();
    const tooltipAttr = tooltip ? ` data-tooltip="${esc(tooltip)}"` : '';
    const rowClass = `profile-about-row ${String(options.className || '').trim()}`.trim();
    const rowAttrs = String(options.rowAttrs || '').trim();
    const textHtml = `<div class="profile-about-row-text ${muted ? 'profile-about-muted' : ''}"${tooltipAttr}>${esc(text)}</div>`;
    const inner = `<div>${profileAboutIcon(iconFile)}</div>${textHtml}`;
    if (options.button) {
      return `<button type="button" class="${esc(rowClass)} profile-about-row-button" ${rowAttrs}>${inner}</button>`;
    }
    return `<div class="${esc(rowClass)}" ${rowAttrs}>${inner}</div>`;
  }

  function signalConnectionText(chat) {
    const meta = chat?.profileMeta || {};
    if (chat?.isNoteToSelf) return 'Signal Connection';
    if (chat?.isGroup || meta.isGroup) return 'Signal group';
    return meta.signalConnection ? 'Signal Connection' : 'Not a Signal Connection';
  }

  function renderProfileAboutCard(chat) {
    const meta = chat?.profileMeta || {};
    const signalDisplay = String(meta.profileName || meta.displayName || chat?.title || '').trim();
    const nickname = String(meta.nickname || '').trim();
    const username = String(meta.chatStartUsername || '').trim();
    const note = String(meta.contactNote || chat?.contactNote || '').trim();
    const rows = [];
    if (nickname) {
      rows.push(renderProfileAboutRow('pencil.png', nickname, {
        tooltip: `"${nickname}" is the nickname the account owner gave this person in Signal.`
      }));
    }
    if (username) {
      rows.push(renderProfileAboutRow('username.png', username, {
        tooltip: `"${username}" is the username this person set for themselves in Signal that the account owner used to start this chat with.`
      }));
    }
    rows.push(renderProfileAboutRow('person.png', signalDisplay || 'Signal display not found', {
      tooltip: `"${signalDisplay || 'Signal display not found'}" is the profile name this person set for themselves in Signal.`
    }));
    rows.push(renderProfileAboutRow('signal-connection.png', signalConnectionText(chat), {
      tooltip: "Signal Connections are people you've chosen to trust, either by starting a chat, accepting a message request, or having them in your system contacts."
    }));
    rows.push(renderProfileAboutRow('people.png', profileAboutGroupText(chat)));
    if (note) rows.push(renderProfileAboutRow('notepad.png', note, { button: true, className: 'profile-about-row-note', rowAttrs: 'data-about-note-open' }));
    return `<div class="profile-about-layer" id="profileAboutLayer" data-about-close>
      <div class="profile-about-card" role="dialog" aria-modal="true" aria-label="About ${esc(profilePanelDisplayName(chat))}" data-about-card>
        <button type="button" class="profile-about-close" data-about-close aria-label="Close">×</button>
        <div class="profile-about-avatar">${renderAvatar(chat)}</div>
        <h3 class="profile-about-heading">About</h3>
        <div class="profile-about-rows">${rows.join('')}</div>
      </div>
    </div>`;
  }

  function closeProfileAboutCard() {
    const about = document.getElementById('profileAboutLayer');
    if (about) about.remove();
  }

  function profileNoteText(chat) {
    return String(chat?.profileMeta?.contactNote || chat?.contactNote || '').trim();
  }

  function renderProfileNoteCardContent(chat, note) {
    return `<div class="profile-note-card" role="dialog" aria-modal="true" aria-label="Note" data-note-card>
      <button type="button" class="profile-note-close" data-note-back aria-label="Back to About">×</button>
      <h3 class="profile-note-title">Note</h3>
      <div class="profile-note-body">${esc(note)}</div>
      <div class="profile-note-actions"><button type="button" class="profile-note-done" data-note-back>Done</button></div>
    </div>`;
  }

  function bindProfileAboutCardEvents(about, chat) {
    if (!about) return;
    about.onclick = event => {
      if (event.target.closest('[data-about-card]') && !event.target.closest('[data-about-close]')) return;
      event.preventDefault();
      closeProfileAboutCard();
    };
    about.querySelectorAll('[data-about-note-open]').forEach(el => el.addEventListener('click', event => {
      event.preventDefault();
      event.stopPropagation();
      openProfileNoteCard(chat);
    }));
  }

  function bindProfileNoteCardEvents(about, chat) {
    if (!about) return;
    about.onclick = event => {
      if (event.target.closest('[data-note-card]') && !event.target.closest('[data-note-back]')) return;
      event.preventDefault();
      if (!chat?.isNoteToSelf) openProfileAboutCard(chat);
    };
  }

  function openProfileNoteCard(chat) {
    const about = document.getElementById('profileAboutLayer');
    const note = profileNoteText(chat);
    if (!about || !note) return;
    about.innerHTML = renderProfileNoteCardContent(chat, note);
    bindProfileNoteCardEvents(about, chat);
  }

  function openProfileAboutCard(chat) {
    const panel = document.querySelector('#profilePanelLayer .profile-panel');
    if (!panel || !chat) return;
    closeProfileAboutCard();
    panel.insertAdjacentHTML('beforeend', renderProfileAboutCard(chat));
    const about = document.getElementById('profileAboutLayer');
    bindProfileAboutCardEvents(about, chat);
  }

  function closeDescriptionModal() {
    const layer = document.getElementById('descriptionModalLayer');
    if (layer) layer.remove();
  }

  function openDescriptionModal(title, text) {
    const body = String(text || '').trim();
    if (!body) return;
    closeDescriptionModal();
    const host = document.querySelector('#profilePanelLayer .profile-panel') || document.getElementById('mainPane') || document.body;
    host.insertAdjacentHTML('beforeend', `<div class="profile-about-layer" id="descriptionModalLayer" data-description-close>
      <div class="profile-note-card" role="dialog" aria-modal="true" aria-label="${esc(title || 'Description')}" data-description-card>
        <button type="button" class="profile-note-close" data-description-close aria-label="Close">×</button>
        <h3 class="profile-note-title">${esc(title || 'Description')}</h3>
        <div class="profile-note-body">${esc(body)}</div>
      </div>
    </div>`);
    const layer = document.getElementById('descriptionModalLayer');
    if (!layer) return;
    layer.addEventListener('click', event => {
      if (event.target.closest('[data-description-card]') && !event.target.closest('[data-description-close]')) return;
      event.preventDefault();
      closeDescriptionModal();
    });
  }

  function groupDescriptionForChat(chat) {
    return String(chat?.profileMeta?.groupDescription || '').trim();
  }

  function renderGroupDescriptionSummary(chat) {
    const desc = groupDescriptionForChat(chat);
    if (!desc) return '';
    const needsReadMore = desc.length > 120 || desc.split(/\n/).length > 2;
    return `<div class="profile-group-description-wrap"><p class="profile-group-description ${needsReadMore ? 'clamped' : ''}">${esc(desc)}</p>${needsReadMore ? `<button type="button" class="profile-group-description-read-more" data-group-description-open data-description="${esc(desc)}">Read more</button>` : ''}</div>`;
  }

  function groupMembersForChat(chat) {
    return Array.isArray(chat?.profileMeta?.groupMembers) ? chat.profileMeta.groupMembers : [];
  }

  function renderProfileImageRow(iconSrc, title, subtitle = '', trailing = '', extraClass = '') {
    const sub = subtitle ? `<div class="profile-row-subtitle">${esc(subtitle)}</div>` : '';
    const trail = trailing ? `<div class="profile-row-trailing">${trailing}</div>` : '';
    return `<div class="profile-row disabled ${esc(extraClass)}" aria-disabled="true">
      <div class="profile-row-icon"><img class="profile-image-row-icon" src="${esc(iconSrc)}" alt="" aria-hidden="true"></div>
      <div class="profile-row-main"><div class="profile-row-title">${esc(title)}</div>${sub}</div>
      ${trail}
    </div>`;
  }

  function renderProfileImageButtonRow(iconSrc, title, subtitle = '', trailing = '', extraClass = '', attrs = '') {
    const sub = subtitle ? `<div class="profile-row-subtitle">${esc(subtitle)}</div>` : '';
    const trail = trailing ? `<div class="profile-row-trailing">${trailing}</div>` : '';
    return `<button type="button" class="profile-row profile-row-button ${esc(extraClass)}" ${attrs}>
      <div class="profile-row-icon"><img class="profile-image-row-icon" src="${esc(iconSrc)}" alt="" aria-hidden="true"></div>
      <div class="profile-row-main"><div class="profile-row-title">${esc(title)}</div>${sub}</div>
      ${trail}
    </button>`;
  }

  function renderGroupMemberRow(member) {
    const role = String(member?.role || '').toLowerCase() === 'admin' ? 'Admin' : '';
    const label = String(member?.label || '').trim();
    return `<div class="profile-member-row">
      ${renderAvatar(member || {})}
      <div class="profile-member-main"><div class="profile-member-name">${esc(member?.title || 'Unknown member')}</div>${label ? `<div class="profile-member-label">${esc(label)}</div>` : ''}</div>
      ${role ? `<div class="profile-member-role">${esc(role)}</div>` : '<span></span>'}
    </div>`;
  }

  function renderCommonGroupsProfileSection(chat) {
    if (chat?.isGroup || chat?.profileMeta?.isGroup) {
      const members = groupMembersForChat(chat);
      const count = members.length || Number(chat?.profileMeta?.memberCount || 0);
      const rows = members.length ? members.map(renderGroupMemberRow).join('') : renderProfileRow('group', 'Members', profilePrimarySubtitle(chat));
      return `<section class="profile-section">
        <div class="profile-section-heading">${count ? `${fmtCount(count)} member${count === 1 ? '' : 's'}` : 'Members'}</div>
        <div class="profile-member-list">${rows}</div>
      </section>
      <section class="profile-section">
        ${renderProfileImageButtonRow(KEY_ICON, 'Permissions', '', '', '', 'data-group-permissions-open')}
      </section>`;
    }
    const groups = commonGroupsForChat(chat);
    const rows = groups.map(group => {
      const groupChat = chatById(group.chatId) || {
        id: group.chatId,
        title: group.title || 'Group',
        avatar: '👥',
        avatarBg: '#d2d2dc',
        avatarFg: '#4f4f6d'
      };
      return `<button type="button" class="profile-common-group-row" data-common-group-chat="${esc(group.chatId || '')}" title="Open ${esc(groupChat.title || group.title || 'group')}">
        ${renderAvatar(groupChat)}
        <span class="profile-common-group-title">${esc(groupChat.title || group.title || 'Group')}</span>
      </button>`;
    }).join('');
    return `<section class="profile-section">
      <div class="profile-section-heading">${esc(groupsInCommonHeading(chat))}</div>
      ${groups.length ? `<div class="profile-common-groups">${rows}</div>` : ''}
    </section>`;
  }

  function renderUserProfilePanel(chat) {
    const disappearingLabel = profileValue(chat?.expirationTimerText, 'Off');
    const chatColorLabel = profileValue(chat?.chatColorPreset || settingsMeta().bubbleColorPreset || 'Default', 'Default');
    const nicknameText = chat?.isGroup ? 'Group names cannot be edited in this static export' : (chat?.profileMeta?.nickname ? `Local nickname: ${chat.profileMeta.nickname}` : 'No local nickname was found in the export');
    const note = String(chat?.profileMeta?.contactNote || chat?.contactNote || '').trim();
    const displayName = profilePanelDisplayName(chat);
    return `<div class="profile-panel-backdrop" data-profile-close></div>
      <aside class="profile-panel" role="dialog" aria-modal="true" aria-label="${esc(chat?.title || 'Profile')}">
        <button type="button" class="profile-back" data-profile-close aria-label="Back">${profileSvg('back')}</button>
        <div class="profile-panel-scroll">
          <section class="profile-hero">
            ${renderAvatar(chat)}
            ${chat?.isNoteToSelf
              ? `<div class="profile-name-static"><span class="profile-name">${esc(displayName)}</span>${renderNoteToSelfBadge(chat, 'profile-note-self-badge')}</div>`
              : chat?.isGroup
                ? `<div class="profile-name-static"><span class="profile-name">${esc(displayName)}</span></div>${renderGroupDescriptionSummary(chat)}`
                : `<button type="button" class="profile-name-button" data-profile-about-open title="View profile details"><span class="profile-name">${esc(displayName)}</span><span class="profile-name-arrow" aria-hidden="true">›</span></button>`}
          </section>
          <section class="profile-section">
            ${renderProfileRow('timer', 'Disappearing messages', "When enabled, messages sent and received in this chat disappear after they've been seen.", `<span class="profile-pill">${esc(disappearingLabel)}</span>`)}
            ${chat?.isGroup ? '' : renderProfileRow('edit', 'Nickname', nicknameText)}
            ${renderProfileRow('palette', 'Chat color', '', `<span class="profile-color-trailing"><span class="profile-color-label">${esc(chatColorLabel)}</span><span class="profile-color-dot" style="${profileColorStyle(chat)}"></span></span>`)}
          </section>
          ${renderCommonGroupsProfileSection(chat)}
          <section class="profile-section">
            <div class="profile-section-heading">Export metadata</div>
            ${renderProfileMetaRows(chat)}
          </section>
          ${renderSensitiveMetadataRows(chat)}
        </div>
      </aside>`;
  }

  function renderGroupPermissionsPanel(chat) {
    const who = chat?.profileMeta?.groupWhoCanSendMessages || (chat?.profileMeta?.groupAnnouncementsOnly ? 'Only Admins' : 'Everyone');
    return `<div class="profile-panel-backdrop" data-profile-close></div>
      <aside class="profile-panel profile-group-permissions-page" role="dialog" aria-modal="true" aria-label="Permissions">
        <button type="button" class="profile-back" data-profile-permissions-back aria-label="Back">${profileSvg('back')}</button>
        <div class="profile-panel-scroll">
          <section class="profile-hero profile-permissions-hero">
            <div class="profile-name-static"><span class="profile-name">Permissions</span></div>
          </section>
          <section class="profile-section profile-permissions-section">
            <h3 class="profile-permissions-heading">Who can send messages</h3>
            <div class="profile-permission-row"><span>Who can send messages</span><span class="profile-permission-value">${esc(who)}</span></div>
          </section>
        </div>
      </aside>`;
  }

  function openGroupPermissionsPanel(chat) {
    const layer = document.getElementById('profilePanelLayer');
    if (!layer || !chat) return;
    closeDescriptionModal();
    closeProfileAboutCard();
    layer.innerHTML = renderGroupPermissionsPanel(chat);
    layer.querySelectorAll('[data-profile-close]').forEach(el => el.addEventListener('click', closeProfilePanel));
    layer.querySelectorAll('[data-profile-permissions-back]').forEach(btn => btn.addEventListener('click', event => {
      event.preventDefault();
      openProfilePanel(chat.id || state.selectedChatId);
    }));
  }

  function closeProfilePanel() {
    saveCurrentChatScroll();
    closeProfileAboutCard();
    closeDescriptionModal();
    const layer = document.getElementById('profilePanelLayer');
    if (!layer) return;
    layer.classList.remove('open');
    if (profilePanelKeydownHandler) {
      document.removeEventListener('keydown', profilePanelKeydownHandler);
      profilePanelKeydownHandler = null;
    }
    window.setTimeout(() => layer.remove(), 360);
  }

  function openProfilePanel(chatId = state.selectedChatId) {
    saveCurrentChatScroll();
    const chat = chatById(chatId);
    const main = document.getElementById('mainPane');
    if (!chat || !main) return;
    const existing = document.getElementById('profilePanelLayer');
    if (existing) existing.remove();
    main.insertAdjacentHTML('beforeend', `<div class="profile-panel-layer" id="profilePanelLayer">${renderUserProfilePanel(chat)}</div>`);
    const layer = document.getElementById('profilePanelLayer');
    if (!layer) return;
    layer.querySelectorAll('[data-profile-close]').forEach(el => el.addEventListener('click', closeProfilePanel));
    layer.querySelectorAll('[data-profile-about-open]').forEach(el => el.addEventListener('click', event => {
      event.preventDefault();
      event.stopPropagation();
      if (!chat?.isNoteToSelf) openProfileAboutCard(chat);
    }));
    layer.querySelectorAll('[data-group-description-open]').forEach(el => el.addEventListener('click', event => {
      event.preventDefault();
      event.stopPropagation();
      openDescriptionModal('Group description', el.getAttribute('data-description') || groupDescriptionForChat(chat));
    }));
    layer.querySelectorAll('[data-group-permissions-open]').forEach(el => el.addEventListener('click', event => {
      event.preventDefault();
      event.stopPropagation();
      openGroupPermissionsPanel(chat);
    }));
    layer.querySelectorAll('[data-common-group-chat]').forEach(el => el.addEventListener('click', event => {
      const targetChat = el.getAttribute('data-common-group-chat');
      if (!targetChat) return;
      event.preventDefault();
      closeProfilePanel();
      selectChat(targetChat);
    }));
    profilePanelKeydownHandler = event => {
      if (event.key !== 'Escape') return;
      if (document.getElementById('profileAboutLayer')) {
        closeProfileAboutCard();
        return;
      }
      if (document.getElementById('descriptionModalLayer')) {
        closeDescriptionModal();
        return;
      }
      closeProfilePanel();
    };
    document.addEventListener('keydown', profilePanelKeydownHandler);
    requestAnimationFrame(() => layer.classList.add('open'));
  }
  function renderChatExpiration(chat) {
    if (chat?.isNoteToSelf) {
      return `<p class="chat-expiration"><span>Official chat</span></p>`;
    }
    const ms = Number(chat?.expirationTimerMs || 0);
    const label = String(chat?.expirationTimerText || '').trim();
    if (!ms || !label || label === 'off') return '';
    return `<p class="chat-expiration"><img src="${AUTODELETE_TIMER_ICONS.on}" alt="" aria-hidden="true"><span>${esc(label)}</span></p>`;
  }
  function renderChatActions(chat) {
    const openSingleItem = data.exportInfo?.mode === 'root' && chat?.singlePath
      ? `<a class="chat-menu-item" href="${esc(chat.singlePath)}" role="menuitem"><img class="chat-menu-icon" src="${CHAT_ACTION_ICONS.openSingle}" alt="" aria-hidden="true"><span>Open single-chat export</span></a>`
      : '';
    return `<div class="chat-actions">
      <button class="chat-menu-trigger" type="button" aria-label="Chat options" aria-haspopup="true">
        <span class="chat-menu-dots" aria-hidden="true"><span></span><span></span><span></span></span>
      </button>
      <div class="chat-menu" role="menu" aria-label="Chat options">
        <button class="chat-menu-item" type="button" role="menuitem" data-action="chat-settings"><img class="chat-menu-icon" src="${CHAT_ACTION_ICONS.settings}" alt="" aria-hidden="true"><span>Chat settings</span></button>
        <button class="chat-menu-item" type="button" role="menuitem" data-action="all-media"><img class="chat-menu-icon" src="${CHAT_ACTION_ICONS.allMedia}" alt="" aria-hidden="true"><span>All media</span></button>
        ${openSingleItem}
      </div>
    </div>`;
  }
  function allFolders() {
    return [{id: 'all', name: 'All chats'}, ...data.chatFolders.filter(f => f && f.id && f.name)];
  }
  function currentFolderId() {
    const ids = new Set(allFolders().map(f => f.id));
    if (!ids.has(state.selectedFolderId)) state.selectedFolderId = 'all';
    return state.selectedFolderId || 'all';
  }
  function chatInCurrentFolder(chat) {
    const folderId = currentFolderId();
    if (folderId === 'all') return true;
    return Array.isArray(chat.folderIds) && chat.folderIds.includes(folderId);
  }
  function renderFolderTabs() {
    if (state.view !== 'chats' || !data.chatFolders.length) return '';
    const activeId = currentFolderId();
    return `<div class="folder-tabs" id="folderTabs">${allFolders().map(folder => `
      <button class="folder-tab ${folder.id === activeId ? 'active' : ''}" data-folder="${esc(folder.id)}" title="${esc(folder.name)}">${esc(folder.name)}</button>
    `).join('')}</div>`;
  }
  function searchDirectionTitle(chat, message) {
    if (chat?.isNoteToSelf) return 'Note to Self';
    const peer = String(chat?.title || 'Unknown').trim() || 'Unknown';
    const direction = String(message?.direction || '').toLowerCase();
    return direction === 'outgoing' ? `You to ${peer}` : `${peer} to You`;
  }

  function searchMessageExcerpt(message) {
    const body = String(displayMessageText(message) || message?.text || '').replace(/\s+/g, ' ').trim();
    return body || ((message?.attachments || []).length ? '[attachment]' : '');
  }

  function searchHitsForChat(chat, q) {
    if (!q) {
      return {match: true, snippet: chat.lastPreview || '', titleOverride: '', msgId: '', targetTs: 0};
    }

    const terms = norm(q).split(/\s+/).filter(Boolean);
    for (const m of messagesFor(chat.id)) {
      if (String(m?.kind || 'message') !== 'message') continue;
      const hay = norm(`${displayMessageText(m) || ''} ${(m.attachments || []).map(a => a.filename).join(' ')}`);
      if (!terms.length || !terms.every(t => hay.includes(t))) continue;
      return {
        match: true,
        snippet: searchMessageExcerpt(m),
        titleOverride: searchDirectionTitle(chat, m),
        msgId: String(m?.id || ''),
        targetTs: Number(m?.ts || 0),
      };
    }

    if (norm(chat.title || '').includes(norm(q))) {
      return {match: true, snippet: chat.lastPreview || '', titleOverride: '', msgId: '', targetTs: 0};
    }

    return {match: false, snippet: '', titleOverride: '', msgId: '', targetTs: 0};
  }

  function noResultsText(query) {
    const raw = String(query || '').replace(/\s+/g, ' ').trim();
    if (!raw) return 'No results.';
    const clipped = raw.length > 92 ? `${raw.slice(0, 89)}…` : raw;
    return `No results for “${clipped}”`;
  }

  const SETTINGS_ITEMS = [
    ['general', 'General', iconAsset('gear-hollow.png')],
    ['appearance', 'Appearance', APPEARANCE_ICON],
    ['chats', 'Chats', iconAsset('chat-bubble-hollow.png')],
    ['notifications', 'Notifications', NOTIFICATION_ICON],
    ['privacy', 'Privacy', LOCK_ICON],
    ['data', 'Data usage', PIE_CHART_ICON],
    ['export', 'Export', GITHUB_ICON],
  ];

  function ownerProfile() {
    const owner = data.ownerProfile || {};
    const nts = data.chats.find(c => c && c.isNoteToSelf);
    return {
      title: String(owner.title || nts?.title || 'You'),
      subtitle: String(owner.subtitle || owner.username || owner.phoneNumber || 'Signal account'),
      avatar: String(owner.avatar || nts?.avatar || 'Y'),
      avatarBg: owner.avatarBg || nts?.avatarBg || '#d7d7d9',
      avatarFg: owner.avatarFg || nts?.avatarFg || '#5c5c5c',
      avatarImage: owner.avatarImage || '',
      username: String(owner.username || ''),
      phoneNumber: String(owner.phoneNumber || ''),
      about: String(owner.about || ''),
    };
  }

  function settingsMeta() {
    return data.settingsMeta || {};
  }

  function settingValue(value, fallback = 'N/A') {
    const s = String(value ?? '').trim();
    return s || fallback;
  }

  function boolLabel(value) {
    if (value === true) return 'On';
    if (value === false) return 'Off';
    return 'Not exported';
  }

  function renderSettingsSidebar() {
    const owner = ownerProfile();
    return `<div class="settings-side">
      <h1 class="settings-side-title">Settings</h1>
      <button type="button" class="settings-account-card ${state.settingsSection === 'profile' ? 'active' : ''}" data-settings-section="profile">
        ${renderAvatar(owner)}
        <span class="settings-account-main"><span class="settings-account-title">${esc(owner.title)}</span><span class="settings-account-subtitle">${esc(owner.subtitle)}</span></span>
      </button>
      <nav class="settings-nav" aria-label="Settings sections">
        ${SETTINGS_ITEMS.map(item => `<button type="button" class="settings-nav-item ${state.settingsSection === item[0] ? 'active' : ''}" data-settings-section="${esc(item[0])}"><img class="settings-nav-icon" src="${esc(item[2])}" alt="" aria-hidden="true"><span>${esc(item[1])}</span></button>`).join('')}
      </nav>
    </div>`;
  }

  function renderSettingsRow(title, value = '', subtitle = '') {
    return `<div class="settings-row"><div class="settings-row-main"><div class="settings-row-title">${esc(title)}</div>${subtitle ? `<div class="settings-row-subtitle">${esc(subtitle)}</div>` : ''}</div><div class="settings-row-value">${value}</div></div>`;
  }

  function renderSettingsCheckbox(title, checked, subtitle = '') {
    return `<div class="settings-row settings-checkbox-row"><span class="settings-checkbox ${checked === true ? 'checked' : ''}" aria-hidden="true">${checked === true ? '✓' : ''}</span><div class="settings-row-main"><div class="settings-row-title">${esc(title)}</div>${subtitle ? `<div class="settings-row-subtitle">${esc(subtitle)}</div>` : ''}</div></div>`;
  }

  function renderSettingsSelect(title, value, subtitle = '') {
    return `<div class="settings-row"><div class="settings-row-main"><div class="settings-row-title">${esc(title)}</div>${subtitle ? `<div class="settings-row-subtitle">${esc(subtitle)}</div>` : ''}</div><div class="settings-row-value"><span class="settings-select-fake"><span>${esc(settingValue(value))}</span><span aria-hidden="true">⌄</span></span></div></div>`;
  }

  function renderSettingsClickableRow(title, value = '', subtitle = '', target = '') {
    return `<button type="button" class="settings-row settings-click-row" ${target ? `data-settings-section="${esc(target)}"` : ''}><div class="settings-row-main"><div class="settings-row-title">${esc(title)}</div>${subtitle ? `<div class="settings-row-subtitle">${esc(subtitle)}</div>` : ''}</div><div class="settings-row-value">${value}</div></button>`;
  }

  function renderSettingsActionRow(title, buttonLabel = 'View', subtitle = '', target = '') {
    return `<div class="settings-row settings-action-row"><div class="settings-row-main"><div class="settings-row-title">${esc(title)}</div>${subtitle ? `<div class="settings-row-subtitle">${esc(subtitle)}</div>` : ''}</div><div class="settings-row-value"><button type="button" class="settings-pill-button" ${target ? `data-settings-section="${esc(target)}"` : ''}>${esc(buttonLabel)}</button></div></div>`;
  }

  function renderSettingsSubPage(title, parentSection, body) {
    return `<div class="settings-main settings-sub-main"><button type="button" class="settings-back" data-settings-section="${esc(parentSection)}" aria-label="Back">${profileSvg('back')}</button><div class="settings-page"><h2 class="settings-page-title">${esc(title)}</h2>${body}</div></div>`;
  }

  function renderSettingsRadio(label, selected) {
    return `<div class="settings-radio-row"><span class="settings-radio ${selected ? 'selected' : ''}" aria-hidden="true"></span><span>${esc(label)}</span></div>`;
  }

  function settingBoolText(value) {
    return value === true ? 'On' : 'Off';
  }

  function settingsAvatarRow(row, extraClass = '') {
    const id = String(row?.id || '');
    const clickable = Boolean(id) && !String(extraClass || '').includes('static-only');
    const tag = clickable ? 'button' : 'div';
    const attrs = clickable ? ` type="button" data-open-chat="${esc(id)}"` : '';
    return `<${tag}${attrs} class="settings-person-row ${extraClass} ${clickable ? 'clickable' : ''}">${renderAvatar(row || {})}<span class="settings-person-title">${esc(row?.title || 'Unknown')}</span></${tag}>`;
  }

  function renderNotificationProfileAvatar(profile, className = 'settings-profile-emoji') {
    return `<span class="${esc(className)}">${esc(profile?.emoji || '🔕')}</span>`;
  }

  function renderSensitiveMetadataSection(meta) {
    const rows = Array.isArray(meta.sensitiveMetadata) ? meta.sensitiveMetadata : [];
    const body = rows.length
      ? rows.map(row => renderSettingsRow(row.key || 'Field', esc(row.value || ''), '')).join('')
      : `<div class="settings-empty-note">No sensitive fields were selected for display.</div>`;
    return `<section class="settings-section"><h3 class="settings-section-title">Sensitive metadata</h3>${body}</section>`;
  }

  function renderSettingsProfile() {
    const owner = ownerProfile();
    const about = owner.about || 'About';
    const username = owner.username || '';
    return `<div class="settings-main">
      <h2 class="settings-profile-title">Profile</h2>
      <div class="settings-profile-hero">${renderAvatar(owner)}</div>
      <section class="settings-profile-block">
        <div class="settings-profile-row"><img src="${PERSON_ICON}" alt="" aria-hidden="true"><span>${esc(owner.title)}</span></div>
        <div class="settings-profile-row"><img src="${iconAsset('pencil.png')}" alt="" aria-hidden="true"><span>${esc(about)}</span></div>
        <p class="settings-profile-note">Your profile and changes to it will be visible to people you message, contacts and groups.</p>
      </section>
      ${username ? `<section class="settings-profile-block"><div class="settings-profile-row"><img src="${iconAsset('username.png')}" alt="" aria-hidden="true"><span>${esc(username)}</span></div><p class="settings-profile-note">Your username isn’t visible on your profile. Only share it with people you trust.</p></section>` : ''}
    </div>`;
  }

  function renderSettingsGeneral() {
    const meta = settingsMeta();
    return `<div class="settings-main"><div class="settings-page">
      <h2 class="settings-page-title">General</h2>
      <section class="settings-section">
        <h3 class="settings-section-title">Export metadata</h3>
        ${renderSettingsRow('Backup time', esc(`${settingValue(meta.backupDateText)} ${settingValue(meta.backupTimeText, '')}`.trim()))}
        ${renderSettingsRow('Signal Desktop version', esc(settingValue(meta.currentAppVersion)))}
        ${renderSettingsRow('Chats exported', esc(meta.chatCount ?? 'N/A'))}
        ${renderSettingsRow('Items parsed', esc(meta.messageCount ?? meta.totalLines ?? 'N/A'))}
      </section>
      ${renderSensitiveMetadataSection(meta)}
    </div></div>`;
  }

  function renderSettingsAppearance() {
    const meta = settingsMeta();
    return `<div class="settings-main"><div class="settings-page">
      <h2 class="settings-page-title">Appearance</h2>
      <section class="settings-section">
        ${renderSettingsSelect('Theme', meta.appTheme)}
        ${renderSettingsRow('Chat color', `<span class="settings-color-preview" title="${esc(settingValue(meta.bubbleColorPreset))}"></span>`, settingValue(meta.bubbleColorPreset))}
      </section>
    </div></div>`;
  }

  function renderSettingsChats() {
    const meta = settingsMeta();
    return `<div class="settings-main"><div class="settings-page">
      <h2 class="settings-page-title">Chats</h2>
      <section class="settings-section">
        <h3 class="settings-section-title">Chats</h3>
        ${renderSettingsCheckbox('Generate link previews', meta.linkPreviews, 'Retrieve link previews directly from websites for messages you send.')}
        ${renderSettingsCheckbox('Use address book photos', meta.preferContactAvatars, 'Display contact photos from your address book if available.')}
        ${renderSettingsCheckbox('Keep muted chats archived', meta.keepMutedChatsArchived, 'Muted chats that are archived will remain archived when a new message arrives.')}
      </section>
      <section class="settings-section">
        <h3 class="settings-section-title">Chat folders</h3>
        ${renderSettingsActionRow('Add or edit folders', 'Manage', meta.chatFolderSummary || `${Number(meta.chatFolderCount || 0)} folders`, 'chat-folders')}
      </section>
    </div></div>`;
  }

  function renderSettingsChatFoldersPage() {
    const folders = (data.chatFolders || []).filter(f => f && f.id && f.name);
    const rows = folders.map(folder => `<button type="button" class="settings-folder-row" data-settings-section="chat-folder:${esc(folder.id)}"><span class="settings-folder-icon"><img src="${FOLDER_ICON}" alt="" aria-hidden="true"></span><span>${esc(folder.name)}</span></button>`).join('');
    return renderSettingsSubPage('Chat folders', 'chats', `<section class="settings-section settings-folder-section"><p class="settings-page-subtitle">Organize your chats into folders and quickly switch between them on your chat list</p><h3 class="settings-section-title">Folders</h3><div class="settings-folder-list">${rows || '<div class="settings-empty-note">No custom folders were found in this export.</div>'}</div></section>`);
  }

  function folderById(id) {
    return (data.chatFolders || []).find(f => String(f.id || '') === String(id || '')) || null;
  }

  function renderFolderDetailRows(title, rows, emptyText) {
    const body = Array.isArray(rows) && rows.length ? rows.map(row => settingsAvatarRow(row, 'static-only')).join('') : `<div class="settings-empty-note">${esc(emptyText)}</div>`;
    return `<section class="settings-section"><h3 class="settings-section-title">${esc(title)}</h3><div class="settings-person-list">${body}</div></section>`;
  }

  function renderSettingsFolderDetailPage(folderId) {
    const folder = folderById(folderId);
    if (!folder) return renderSettingsChatFoldersPage();
    const title = folder.name || 'Edit folder';
    const body = `<section class="settings-section settings-folder-edit-section"><h3 class="settings-section-title">Folder name</h3><div class="settings-input-fake"><span>${esc(title)}</span></div></section>
      ${renderFolderDetailRows('Included chats', folder.includedChats || [], 'No included chats were exported for this folder.')}
      ${renderFolderDetailRows('Exceptions', folder.excludedChats || [], 'No excluded chats were exported for this folder.')}
      <section class="settings-section">
        ${renderSettingsCheckbox('Only show unread chats', folder.showOnlyUnread === true, 'Only chats with unread messages will be shown in this folder.')}
        ${renderSettingsCheckbox('Include muted chats', folder.showMutedChats === true, '')}
      </section>`;
    return renderSettingsSubPage('Edit folder', 'chat-folders', body);
  }

  function renderNotificationProfile(profile) {
    return `<button type="button" class="settings-profile-item settings-profile-button" data-settings-section="notification-profile:${esc(profile.id || '')}">
      ${renderNotificationProfileAvatar(profile)}
      <span class="settings-row-main"><span class="settings-row-title">${esc(profile.name || 'Notification profile')}</span></span>
    </button>`;
  }

  function renderSettingsNotifications() {
    const meta = settingsMeta();
    const profiles = Array.isArray(meta.notificationProfiles) ? meta.notificationProfiles : [];
    const summary = profiles.length ? meta.notificationProfileSummary || `${profiles.length} profiles` : 'None';
    return `<div class="settings-main"><div class="settings-page">
      <h2 class="settings-page-title">Notifications</h2>
      <section class="settings-section">
        ${renderSettingsClickableRow('Notification profiles', `<span>${esc(summary)}</span>`, 'Add or edit notification profiles', 'notification-profiles')}
      </section>
    </div></div>`;
  }

  function notificationProfileById(id) {
    return (settingsMeta().notificationProfiles || []).find(p => String(p.id || '') === String(id || '')) || null;
  }

  function renderNotificationProfilesPage() {
    const profiles = Array.isArray(settingsMeta().notificationProfiles) ? settingsMeta().notificationProfiles : [];
    const rows = profiles.map(renderNotificationProfile).join('');
    return renderSettingsSubPage('Notification Profiles', 'notifications', `<section class="settings-section settings-folder-section"><h3 class="settings-section-title">Profiles</h3><div class="settings-profile-list">${rows || '<div class="settings-empty-note">No notification profiles were found in this export.</div>'}</div></section>`);
  }

  function renderNotificationAllowedRows(profile) {
    const members = Array.isArray(profile?.allowedMembers) ? profile.allowedMembers : [];
    const rows = members.map(row => settingsAvatarRow(row)).join('');
    return rows || '<div class="settings-empty-note">No specific people or groups were included.</div>';
  }

  function renderNotificationProfileDetailPage(profileId) {
    const profile = notificationProfileById(profileId);
    if (!profile) return renderNotificationProfilesPage();
    const scheduleLine = profile.scheduleEnabled ? [profile.scheduleStart, profile.scheduleEnd].filter(Boolean).join(' to ') || 'On' : 'Off';
    const dayLine = profile.scheduleEnabled ? (profile.scheduleDays || '') : '';
    const body = `<section class="settings-section notification-profile-hero-row">
        ${renderNotificationProfileAvatar(profile, 'settings-profile-emoji large')}
        <span class="notification-profile-title">${esc(profile.name || 'Notification profile')}</span>
      </section>
      <section class="settings-section"><h3 class="settings-section-title">Allowed notifications</h3><div class="settings-person-list">${renderNotificationAllowedRows(profile)}</div></section>
      <section class="settings-section"><h3 class="settings-section-title">Schedule</h3>${renderSettingsRow(scheduleLine || 'Off', profile.scheduleEnabled ? 'On' : 'Off', dayLine)}</section>
      <section class="settings-section"><h3 class="settings-section-title">Exceptions</h3>${renderSettingsCheckbox('Allow all calls', profile.allowAllCalls === true, '')}${renderSettingsCheckbox('Notify for all mentions', profile.allowAllMentions === true, '')}</section>`;
    return renderSettingsSubPage(profile.name || 'Notification Profile', 'notification-profiles', body);
  }

  function renderSettingsPrivacy() {
    const meta = settingsMeta();
    return `<div class="settings-main"><div class="settings-page">
      <h2 class="settings-page-title">Privacy</h2>
      <section class="settings-section">
        ${renderSettingsActionRow('Phone Number', 'View', 'Choose who can see your phone number and who can contact you on Signal with it.', 'privacy-phone')}
      </section>
      <section class="settings-section">
        ${renderSettingsActionRow('Blocked', 'View', `${Number(meta.blockedCount || 0)} user${Number(meta.blockedCount || 0) === 1 ? '' : 's'}`, 'privacy-blocked')}
      </section>
      <section class="settings-section">
        <h3 class="settings-section-title">Disappearing messages</h3>
        ${renderSettingsSelect('Default timer for new chats', meta.universalExpireTimerText, `${Number(meta.activeDisappearingChatCount || 0)} chats currently have a disappearing-message timer.`)}
      </section>
      <section class="settings-section">
        <h3 class="settings-section-title">Stories</h3>
        ${renderSettingsRow('Share & View Stories', esc(settingBoolText(meta.storiesEnabled)), '')}
      </section>
      <section class="settings-section">
        <h3 class="settings-section-title">Advanced</h3>
        ${renderSettingsCheckbox('Show status icon', meta.displayBadgesOnProfile, 'Show an icon in message details when they were delivered using sealed sender.')}
      </section>
    </div></div>`;
  }

  function renderPhoneNumberPrivacyPage() {
    const meta = settingsMeta();
    const sharing = String(meta.phoneNumberSharingMode || 'Everyone');
    const discovery = String(meta.phoneNumberDiscoverability || 'Everyone');
    const body = `<section class="settings-section privacy-radio-section"><h3 class="settings-section-title">Who can see my number</h3>${renderSettingsRadio('Everyone', sharing !== 'Nobody')}${renderSettingsRadio('Nobody', sharing === 'Nobody')}<p class="settings-help-text">Your phone number will ${sharing === 'Nobody' ? 'not ' : ''}be visible to ${sharing === 'Nobody' ? 'anyone' : 'everyone'}.</p></section>
      <section class="settings-section privacy-radio-section"><h3 class="settings-section-title">Who can find me by number</h3>${renderSettingsRadio('Everyone', discovery !== 'Nobody')}${renderSettingsRadio('Nobody', discovery === 'Nobody')}<p class="settings-help-text">${discovery === 'Nobody' ? "Nobody will be able to see you're on Signal unless you message them or have an existing chat with them." : 'Anyone with your phone number can find you on Signal.'}</p></section>`;
    return renderSettingsSubPage('Phone Number', 'privacy', body);
  }

  function renderBlockedPrivacyPage() {
    const blocked = Array.isArray(settingsMeta().blockedUsers) ? settingsMeta().blockedUsers : [];
    const rows = blocked.map(row => settingsAvatarRow(row, 'static-only')).join('');
    const body = `<section class="settings-section"><p class="settings-page-subtitle">Blocked users will not be able to call you or send you messages</p></section><section class="settings-section"><h3 class="settings-section-title">Blocked Users</h3><div class="settings-person-list">${rows || '<div class="settings-empty-note">No blocked users were found in this export.</div>'}</div></section>`;
    return renderSettingsSubPage('Blocked', 'privacy', body);
  }

  function renderSettingsDataUsage() {
    const meta = settingsMeta();
    return `<div class="settings-main"><div class="settings-page">
      <h2 class="settings-page-title">Data usage</h2>
      <section class="settings-section">
        ${renderSettingsSelect('Sent media quality', meta.defaultSentMediaQuality, 'Sending high quality media will use more data.')}
      </section>
    </div></div>`;
  }

  function renderSettingsExport() {
    const zones = supportedTimeZones();
    const current = currentTimeZone();
    const options = zones.map(([tz, label]) => `<option value="${esc(tz)}" ${tz === current ? 'selected' : ''}>${esc(label)}</option>`).join('');
    return `<div class="settings-main"><div class="settings-page">
      <h2 class="settings-page-title">Export</h2>
      <section class="settings-section">
        <h3 class="settings-section-title">Customize</h3>
        <div class="settings-row"><div class="settings-row-main"><div class="settings-row-title">Display timezone</div><div class="settings-row-subtitle">Changes how timestamps are displayed in this local archive.</div></div><div class="settings-row-value"><select class="settings-select-real" data-setting="export-timezone">${options}</select></div></div>
      </section>
    </div></div>`;
  }

  function renderSettingsMain() {
    const section = state.settingsSection || 'profile';
    if (section === 'general') return renderSettingsGeneral();
    if (section === 'appearance') return renderSettingsAppearance();
    if (section === 'chats') return renderSettingsChats();
    if (section === 'chat-folders') return renderSettingsChatFoldersPage();
    if (section.startsWith('chat-folder:')) return renderSettingsFolderDetailPage(section.slice('chat-folder:'.length));
    if (section === 'notifications') return renderSettingsNotifications();
    if (section === 'notification-profiles') return renderNotificationProfilesPage();
    if (section.startsWith('notification-profile:')) return renderNotificationProfileDetailPage(section.slice('notification-profile:'.length));
    if (section === 'privacy') return renderSettingsPrivacy();
    if (section === 'privacy-phone') return renderPhoneNumberPrivacyPage();
    if (section === 'privacy-blocked') return renderBlockedPrivacyPage();
    if (section === 'data') return renderSettingsDataUsage();
    if (section === 'export') return renderSettingsExport();
    return renderSettingsProfile();
  }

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
  function renderProfileChangeMessage(m, q) {
    const safetyText = m.profileChangeSafetyText || 'Safety Number has changed';
    const nameText = m.profileChangeNameText || `${m.profileChangePreviousName || 'This contact'} changed their profile name${m.profileChangeNewName ? ` to :${m.profileChangeNewName}` : ''}`;
    return `<div class="msg-wrap profile-change event-target" ${msgAttrs(m)}>
      <div class="profile-change-card">
        <div class="event-line profile-change-safety-line"><img class="event-icon" src="${SAFETY_NUMBER_VERIFIED_ICON}" alt="" aria-hidden="true"><span>${highlight(safetyText, q)}</span></div>
        <div class="event-line profile-change-name-line"><img class="event-icon" src="${PERSON_ICON}" alt="" aria-hidden="true"><span>${highlight(nameText, q)}</span></div>
      </div>
      ${renderMessageActions(m)}
    </div>`;
  }
  function renderProfileChangeStack(run, q) {
    const count = run.length * 2;
    return `<details open class="event-stack chat-update-stack">${renderEventStackSummary(MESSAGE_REQUEST_ACCEPTED_ICON, `${count} chat update${count === 1 ? '' : 's'}`)}<div class="event-stack-items">${run.map(m => renderProfileChangeMessage(m, q)).join('')}</div></details>`;
  }
  function renderPinMessage(m, q) {
    const targetTs = Number(m.pinTargetTs || 0);
    const targetAttrs = targetTs ? `data-target-ts="${targetTs}" data-chat="${esc(m.chatId || '')}"` : 'disabled';
    return `<div class="msg-wrap pin-message event-target" ${msgAttrs(m)}>
      <div class="pin-card">
        <div class="event-line pin-line"><img class="event-icon" src="${NEW_PIN_ICON}" alt="" aria-hidden="true"><span>${highlight(m.text || 'You pinned a message', q)}</span></div>
        <button type="button" class="pin-jump" ${targetAttrs}>Go to message</button>
      </div>
      ${renderMessageActions(m)}
    </div>`;
  }
  function renderPinMessageStack(run, q) {
    const count = run.length;
    return `<details class="event-stack pin-stack">${renderEventStackSummary(NEW_PIN_ICON, `${count} pinned message event${count === 1 ? '' : 's'}`)}<div class="event-stack-items">${run.map(m => renderPinMessage(m, q)).join('')}</div></details>`;
  }
  function renderStartChatMessage(m, q) {
    return `<div class="msg-wrap start-chat event-target" ${msgAttrs(m)}><div class="event-line start-chat-line"><img class="event-icon" src="${START_CHAT_ICON}" alt="" aria-hidden="true"><span>${highlight(m.text || 'You started this chat', q)}</span></div>${renderMessageActions(m)}</div>`;
  }
  function renderStartChatStack(run, q) {
    const count = run.length;
    return `<details class="event-stack start-chat-stack">${renderEventStackSummary(MESSAGE_REQUEST_ACCEPTED_ICON, `${count} start chat event${count === 1 ? '' : 's'}`)}<div class="event-stack-items">${run.map(m => renderStartChatMessage(m, q)).join('')}</div></details>`;
  }
  function renderBlockStatusMessage(m, q) {
    const blocked = Boolean(m.blockStatusBlocked);
    const icon = blocked ? BLOCKED_ICON : UNBLOCKED_ICON;
    const fallback = blocked ? 'You blocked this person' : 'You unblocked this person';
    return `<div class="msg-wrap block-status event-target" ${msgAttrs(m)}><div class="event-line block-status-line"><img class="event-icon" src="${icon}" alt="" aria-hidden="true"><span>${highlight(m.text || fallback, q)}</span></div>${renderMessageActions(m)}</div>`;
  }
  function renderBlockStatusStack(run, q) {
    const count = run.length;
    return `<details class="event-stack block-status-stack">${renderEventStackSummary(BLOCKED_ICON, `${count} block event${count === 1 ? '' : 's'}`)}<div class="event-stack-items">${run.map(m => renderBlockStatusMessage(m, q)).join('')}</div></details>`;
  }
  function renderMessageRequestAcceptedMessage(m, q) {
    return `<div class="msg-wrap message-request event-target" ${msgAttrs(m)}><div class="event-line message-request-line"><img class="event-icon" src="${MESSAGE_REQUEST_ACCEPTED_ICON}" alt="" aria-hidden="true"><span>${highlight(m.text || 'You accepted this contact\'s message request', q)}</span></div>${renderMessageActions(m)}</div>`;
  }
  function renderMessageRequestAcceptedStack(run, q) {
    const count = run.length;
    return `<details class="event-stack message-request-stack">${renderEventStackSummary(MESSAGE_REQUEST_ACCEPTED_ICON, `${count} message request event${count === 1 ? '' : 's'}`)}<div class="event-stack-items">${run.map(m => renderMessageRequestAcceptedMessage(m, q)).join('')}</div></details>`;
  }
  function renderSafetyNumberMessage(m, q) {
    return `<div class="msg-wrap safety event-target" ${msgAttrs(m)}><div class="event-line safety-line"><img class="event-icon" src="${SAFETY_NUMBER_VERIFIED_ICON}" alt="" aria-hidden="true"><span>${highlight(m.text || 'You marked your Safety Number as verified', q)}</span></div>${renderMessageActions(m)}</div>`;
  }
  function renderSafetyNumberStack(run, q) {
    const count = run.length;
    return `<details class="event-stack safety-stack">${renderEventStackSummary(SAFETY_NUMBER_VERIFIED_ICON, `${count} safety number event${count === 1 ? '' : 's'}`)}<div class="event-stack-items">${run.map(m => renderSafetyNumberMessage(m, q)).join('')}</div></details>`;
  }
  function renderAutodeleteMessage(m, q) {
    const icon = m.autodeleteEnabled ? AUTODELETE_TIMER_ICONS.on : AUTODELETE_TIMER_ICONS.off;
    return `<div class="msg-wrap autodelete event-target" ${msgAttrs(m)}><div class="event-line autodelete-line"><img class="event-icon" src="${icon}" alt="" aria-hidden="true"><span>${highlight(m.text || 'Disappearing message timer changed', q)}</span></div>${renderMessageActions(m)}</div>`;
  }
  function renderAutodeleteStack(run, q) {
    const count = run.length;
    return `<details class="event-stack autodelete-stack">${renderEventStackSummary(AUTODELETE_TIMER_ICONS.on, `${count} disappearing message event${count === 1 ? '' : 's'}`)}<div class="event-stack-items">${run.map(m => renderAutodeleteMessage(m, q)).join('')}</div></details>`;
  }
  function groupUpdateIconSrc(m) {
    const file = String(m?.groupUpdateIcon || '').trim();
    if (!/^[a-z0-9._-]+\.png$/i.test(file)) return GROUP_UPDATE_DEFAULT_ICON;
    return iconAsset(file);
  }
  function groupUpdateLinkedText(m, q) {
    let text = String(m?.text || 'Group update');
    const links = [
      {name: String(m?.groupUpdateActor || '').trim(), chatId: String(m?.groupUpdateActorChatId || '').trim()},
      {name: String(m?.groupUpdateTarget || '').trim(), chatId: String(m?.groupUpdateTargetChatId || '').trim()},
    ].filter(x => x.name && x.chatId && x.name !== 'You' && x.name !== 'you');
    if (!links.length) return highlight(text, q);
    const tokenMap = new Map();
    links.sort((a, b) => b.name.length - a.name.length).forEach((link, index) => {
      const escapedName = link.name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
      const re = new RegExp(`\\b${escapedName}\\b`, 'g');
      text = text.replace(re, match => {
        const token = `__GROUP_LINK_${index}_${tokenMap.size}__`;
        tokenMap.set(token, `<button type="button" class="group-update-contact-link" data-open-chat="${esc(link.chatId)}">${esc(match)}</button>`);
        return token;
      });
    });
    let html = highlight(text, q);
    tokenMap.forEach((value, token) => { html = html.replaceAll(esc(token), value).replaceAll(token, value); });
    return html;
  }

  function renderGroupUpdateMessage(m, q) {
    const desc = String(m.groupUpdateDescription || '').trim();
    const descButton = desc ? `<button type="button" class="group-description-view" data-description-open data-description="${esc(desc)}" title="${esc(desc)}" aria-label="View group description">View</button>` : '';
    return `<div class="msg-wrap group-update event-target" ${msgAttrs(m)}><div class="group-update-card"><div class="event-line group-update-line"><img class="event-icon" src="${groupUpdateIconSrc(m)}" alt="" aria-hidden="true"><span>${groupUpdateLinkedText(m, q)}</span></div>${descButton}</div>${renderMessageActions(m)}</div>`;
  }
  function renderGroupUpdateStack(run, q) {
    const count = run.length;
    return `<details open class="event-stack group-update-stack">${renderEventStackSummary(GROUP_UPDATE_SUMMARY_ICON, `${count} group update${count === 1 ? '' : 's'}`)}<div class="event-stack-items">${run.map(m => renderGroupUpdateMessage(m, q)).join('')}</div></details>`;
  }
  function renderGroupCreationMessage(m, q) {
    return `<div class="msg-wrap group-creation event-target" ${msgAttrs(m)}><div class="event-line group-creation-line"><span class="event-inline-svg" aria-hidden="true">${profileSvg('group')}</span><span>${highlight(m.text || 'Group created', q)}</span></div>${renderMessageActions(m)}</div>`;
  }
  function renderGroupCreationStack(run, q) {
    const count = run.length;
    return `<details class="event-stack group-creation-stack">${renderEventStackSummary(GROUP_UPDATE_SUMMARY_ICON, `${count} group creation event${count === 1 ? '' : 's'}`)}<div class="event-stack-items">${run.map(m => renderGroupCreationMessage(m, q)).join('')}</div></details>`;
  }
  function renderDeletedMessage(m, q) {
    const cls = m.direction || 'directionless';
    const timeLabel = displayMessageTime(m);
    const timeHtml = timeLabel ? `<span class="deleted-time">${esc(timeLabel)}</span>` : '';
    return `<div class="msg-wrap deleted ${esc(cls)} event-target" ${msgAttrs(m)}><div class="deleted-bubble"><img class="deleted-icon" src="${CIRCLED_X_ICON}" alt="" aria-hidden="true"><span class="deleted-text">${highlight(m.text || 'You deleted this message', q)}</span>${timeHtml}</div>${renderMessageActions(m)}</div>`;
  }

  function renderCallMessage(m, q) {
    const tone = m.callAccepted ? 'call-ok' : 'call-failed';
    const icon = m.callAccepted ? PHONE_ICON_HOLLOW : RED_PHONE_ICON_HOLLOW;
    return `<div class="msg-wrap call event-target" ${msgAttrs(m)}><div class="call-line ${tone}"><img class="call-event-icon" src="${icon}" alt="" aria-hidden="true"><span>${highlight(m.text || 'Call', q)}</span></div>${renderMessageActions(m)}</div>`;
  }
  function renderCallStack(run, q) {
    const count = run.length;
    return `<details class="call-stack">${renderEventStackSummary(PHONE_ICON_HOLLOW, `${count} call event${count === 1 ? '' : 's'}`)}<div class="call-stack-items">${run.map(m => renderCallMessage(m, q)).join('')}</div></details>`;
  }
  function quotePreview(text) {
    const raw = String(text || '').replace(/\r\n?/g, '\n').trim();
    if (!raw) return { text: '', more: false };
    const lines = raw.split('\n');
    let firstIndex = 0;
    while (firstIndex < lines.length && !lines[firstIndex].trim()) firstIndex += 1;
    const firstLine = (lines[firstIndex] || '').trimEnd();
    const laterText = lines.slice(firstIndex + 1).join('\n').trim();
    const maxChars = 120;
    const tooLong = firstLine.length > maxChars;
    const previewText = tooLong ? firstLine.slice(0, maxChars).trimEnd() : firstLine;
    return { text: previewText, more: Boolean(laterText || tooLong) };
  }

  function renderQuote(q) {
    if (!q) return '';
    const targetTs = Number(q.targetTs || 0);
    const targetAttrs = targetTs ? ` data-target-ts="${targetTs}" title="Go to message"` : '';
    const preview = quotePreview(q.text || '');
    return `<div class="quote"${targetAttrs}>${q.author ? `<div class="quote-author">${esc(q.author)}</div>` : ''}<div class="quote-text">${esc(preview.text)}</div>${preview.more ? '<div class="quote-more">...</div>' : ''}</div>`;
  }
  function renderReactions(reactions) {
    if (!reactions.length) return '';
    return `<div class="reactions" aria-label="Reactions">${reactions.map(r => `<span class="reaction" title="${esc(r.author || '')}">${esc(r.emoji || '')}</span>`).join('')}</div>`;
  }
  function humanFileSize(size) {
    const n = Number(size);
    if (!Number.isFinite(n) || n < 0) return '';
    if (n < 1024) return `${new Intl.NumberFormat().format(Math.round(n))} B`;
    const units = ['kB', 'MB', 'GB', 'TB'];
    let value = n / 1024;
    for (let i = 0; i < units.length; i++) {
      const isLast = i === units.length - 1;
      if (value < 1024 || isLast) {
        const rounded = value >= 10 ? Math.round(value) : Math.round(value * 10) / 10;
        return `${new Intl.NumberFormat(undefined, {maximumFractionDigits: value >= 10 ? 0 : 1}).format(rounded)} ${units[i]}`;
      }
      value /= 1024;
    }
    return '';
  }

  function fileMeta(a, compact = false) {
    const bits = [];
    const size = humanFileSize(a?.size);
    if (compact) {
      if (size) bits.push(size);
      else if (a?.mime) bits.push(a.mime);
    } else {
      if (a?.mime) bits.push(a.mime);
      if (size) bits.push(size);
      if (a?.size != null) bits.push(`${new Intl.NumberFormat().format(Number(a.size) || 0)} bytes`);
    }
    if (a?.broken) bits.push('not resolved');
    return bits.join(' · ');
  }

  function renderImageGallery(imageAtts, allAtts, message) {
    const total = imageAtts.length;
    const visible = imageAtts.slice(0, Math.min(total, 5));
    const countClass = total >= 6 ? 'media-count-more' : `media-count-${Math.min(total, 5)}`;
    const extra = total > 5 ? total - 5 : 0;
    const msgId = String(message?.id || '');
    const chatId = String(message?.chatId || '');
    const hasVideo = imageAtts.some(a => a?.kind === 'video');
    return `<div class="media-gallery ${countClass}${hasVideo ? ' media-has-video' : ''}" data-gallery-total="${total}">${visible.map((a, i) => {
      const src = attachmentSrc(a);
      const overlay = extra && i === 4 ? `<span class="media-more-overlay">+${extra}</span>` : '';
      const isVideo = a?.kind === 'video';
      const inner = isVideo
        ? `<video muted playsinline preload="metadata" src="${esc(src)}"></video><span class="video-play-overlay" aria-hidden="true"></span>`
        : `<img loading="lazy" src="${esc(src)}" alt="${esc(a.filename || `image ${i + 1}`)}">`;
      const label = isVideo ? `Open video ${i + 1} of ${total}` : `Open image ${i + 1} of ${total}`;
      return `<button type="button" class="media-tile ${isVideo ? 'is-video' : 'is-image'}" data-gallery-chat="${esc(chatId)}" data-gallery-msg="${esc(msgId)}" data-gallery-index="${i}" aria-label="${esc(label)}"${attachmentAspectStyle(a)}>${inner}${overlay}</button>`;
    }).join('')}</div>`;
  }

  function renderAudioAttachment(a) {
    const src = attachmentSrc(a);
    const disabled = !src || a?.broken;
    const attrs = disabled ? 'disabled aria-disabled="true"' : `data-action="open-audio" data-audio-src="${esc(src)}"`;
    const title = esc(a?.filename || 'Audio attachment');
    return `<div class="audio-card ${disabled ? 'is-broken' : ''}" title="${title}">
      <button type="button" class="audio-open audio-play" ${attrs} aria-label="Open audio attachment"></button>
      <button type="button" class="audio-open audio-wave" ${attrs} aria-label="Open audio attachment"><img src="${AUDIO_ATTACHMENT_IMAGE}" alt=""></button>
    </div>`;
  }

  function renderFileAttachment(a) {
    const src = attachmentSrc(a);
    if (a?.kind === 'video' && src && !a?.broken) return `<div class="attachment"><video controls preload="metadata" src="${esc(src)}"></video></div>`;
    if (a?.kind === 'audio') return renderAudioAttachment(a);
    const filename = esc(a?.filename || 'Attachment');
    const meta = esc(fileMeta(a, true));
    const inner = `<span class="file-icon-box"><img src="${ATTACHMENT_FILE_ICON}" alt="" aria-hidden="true"></span><span class="file-copy"><span class="file-title">${filename}</span><span class="file-meta">${meta}</span></span>`;
    if (!src || a?.broken) return `<div class="file-card is-broken">${inner}</div>`;
    return `<a class="file-card" href="${esc(src)}" target="_blank" rel="noopener">${inner}</a>`;
  }

  function renderAttachments(atts, message = null) {
    if (!atts.length) return '';
    const media = previewableMediaAttachments(atts);
    const nonMedia = atts.filter(a => !isPreviewableMediaAttachment(a));
    const pieces = [];
    if (media.length) pieces.push(renderImageGallery(media, atts, message || {}));
    pieces.push(...nonMedia.map(renderFileAttachment));
    const galleryClass = media.length && !nonMedia.length ? ' attachment-gallery-wrap' : '';
    return `<div class="attachments${galleryClass}">${pieces.join('')}</div>`;
  }

  function findMessageById(chatId, msgId) {
    const msgs = messagesFor(chatId);
    return msgs.find(m => String(m.id || '') === String(msgId || '')) || null;
  }

  function openMediaPreview(chatId, msgId, startIndex = 0) {
    const msg = findMessageById(chatId, msgId);
    const media = previewableMediaAttachments(msg?.attachments || []);
    if (!media.length) return;
    let index = Math.max(0, Math.min(Number(startIndex) || 0, media.length - 1));

    const existing = document.querySelector('.media-preview-dialog');
    if (existing) existing.remove();

    const dialog = document.createElement('dialog');
    dialog.className = 'media-preview-dialog';
    dialog.innerHTML = `<div class="media-preview-frame">
      <button type="button" class="media-preview-close" aria-label="Close preview">×</button>
      <button type="button" class="media-preview-nav media-preview-prev" aria-label="Previous attachment">‹</button>
      <div class="media-preview-slot"></div>
      <button type="button" class="media-preview-nav media-preview-next" aria-label="Next attachment">›</button>
      <div class="media-preview-thumbs-wrap"><div class="media-preview-thumbs"></div></div>
      <div class="media-preview-caption"></div>
    </div>`;
    document.body.appendChild(dialog);

    const frame = dialog.querySelector('.media-preview-frame');
    const slot = dialog.querySelector('.media-preview-slot');
    const caption = dialog.querySelector('.media-preview-caption');
    const prev = dialog.querySelector('.media-preview-prev');
    const next = dialog.querySelector('.media-preview-next');
    const close = dialog.querySelector('.media-preview-close');
    const thumbsWrap = dialog.querySelector('.media-preview-thumbs-wrap');
    const thumbs = dialog.querySelector('.media-preview-thumbs');

    function renderPreviewAttachment(a) {
      const src = attachmentSrc(a);
      const style = previewAspectStyle(a);
      if (a.kind === 'video') {
        return `<div class="media-preview-content-box"${style}><video class="media-preview-video" controls autoplay playsinline src="${esc(src)}"></video></div>`;
      }
      return `<div class="media-preview-content-box"${style}><img class="media-preview-img" src="${esc(src)}" alt="${esc(a.filename || 'image')}"></div>`;
    }
    function renderPreviewThumb(a, i) {
      const src = attachmentSrc(a);
      const label = a.kind === 'video' ? `Open video ${i + 1} of ${media.length}` : `Open image ${i + 1} of ${media.length}`;
      const inner = a.kind === 'video'
        ? `<video muted preload="metadata" src="${esc(src)}"></video><span class="video-play-overlay small" aria-hidden="true"></span>`
        : `<img loading="lazy" src="${esc(src)}" alt="">`;
      return `<button type="button" class="media-preview-thumb ${a.kind === 'video' ? 'is-video' : ''}" data-preview-index="${i}" aria-label="${esc(label)}">${inner}</button>`;
    }
    function updateThumbs() {
      if (!thumbs || !thumbsWrap) return;
      thumbsWrap.hidden = media.length <= 1;
      if (media.length <= 1) return;
      thumbs.querySelectorAll('.media-preview-thumb').forEach((btn, i) => {
        btn.classList.toggle('is-active', i === index);
        btn.setAttribute('aria-current', i === index ? 'true' : 'false');
      });
      const thumbSize = 46;
      const gap = 8;
      const selectedCenter = (index * (thumbSize + gap)) + (thumbSize / 2);
      thumbs.style.transform = `translateX(calc(50vw - ${selectedCenter}px))`;
    }
    if (thumbs) {
      thumbs.innerHTML = media.map(renderPreviewThumb).join('');
      thumbs.addEventListener('click', event => {
        const btn = event.target.closest('.media-preview-thumb');
        if (!btn) return;
        event.preventDefault();
        event.stopPropagation();
        index = Math.max(0, Math.min(Number(btn.dataset.previewIndex || 0), media.length - 1));
        update();
      });
    }
    function update() {
      const current = media[index];
      slot.innerHTML = renderPreviewAttachment(current);
      caption.textContent = media.length > 1 ? `${index + 1} / ${media.length}${current.filename ? ` · ${current.filename}` : ''}` : (current.filename || 'Attachment');
      prev.hidden = media.length <= 1;
      next.hidden = media.length <= 1;
      updateThumbs();
    }
    function move(delta) {
      index = (index + delta + media.length) % media.length;
      update();
    }

    prev.addEventListener('click', event => { event.preventDefault(); event.stopPropagation(); move(-1); });
    next.addEventListener('click', event => { event.preventDefault(); event.stopPropagation(); move(1); });
    close.addEventListener('click', event => { event.preventDefault(); event.stopPropagation(); dialog.close(); });
    frame.addEventListener('click', event => {
      const interactive = event.target?.closest?.('.media-preview-content-box, .media-preview-close, .media-preview-nav, .media-preview-thumbs, .media-preview-thumb');
      if (!interactive) dialog.close();
    });
    dialog.addEventListener('click', event => {
      if (event.target === dialog) dialog.close();
    });
    dialog.addEventListener('keydown', event => {
      if (event.key === 'ArrowLeft') { event.preventDefault(); move(-1); }
      if (event.key === 'ArrowRight') { event.preventDefault(); move(1); }
    });
    dialog.addEventListener('close', () => dialog.remove(), { once: true });
    update();
    if (typeof dialog.showModal === 'function') dialog.showModal();
    else dialog.setAttribute('open', '');
  }

  render();
})();
