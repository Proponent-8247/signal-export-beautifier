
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

