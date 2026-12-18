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

