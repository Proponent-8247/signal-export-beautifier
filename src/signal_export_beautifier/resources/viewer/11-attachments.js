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
