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

