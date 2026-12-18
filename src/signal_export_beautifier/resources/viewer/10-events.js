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
