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
