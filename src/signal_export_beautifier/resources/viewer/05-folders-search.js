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

