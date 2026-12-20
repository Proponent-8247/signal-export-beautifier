"use strict";
(() => {
  const view = window.SEB_VIEW;
  const index = window.SEB_SEARCH;
  const el = id => document.getElementById(id);
  const rows = el("messages"), attachments = el("attachments");
  const pageSize = 100;
  const recipients = new Map(view.recipients.map(r => [r.id, r.label]));
  const recipientRecords=new Map(view.recipients.map(r=>[r.id,r]));
  const location = new Map();
  for(const row of index) {
    location.set(row.id,row);
    for(const id of row.revision_ids)location.set(id,row);
  }
  const conversations = new Map(view.conversations.map(c => [c.id,c.title]));
  const conversationLabel=id=>id?(conversations.get(id)||"Unknown conversation")+" ["+id+"]":"All conversations";
  const conversationRecords=new Map(view.conversations.map(c=>[c.id,c]));
  const pane=el("conversation-pane"), sidebar=el("conversation-list");
  const scrollPosition=()=>window.matchMedia("(min-width:701px)").matches?pane.scrollTop:window.scrollY;
  const restorePosition=value=>window.matchMedia("(min-width:701px)").matches?pane.scrollTo(0,value):window.scrollTo(0,value);
  const cache = new Map();
  let loadQueue = Promise.resolve();
  let matches = [], page = 0, epoch = 0, formatter, dayFormatter, closeHistory = null, closePreview = null;
  let matchingRevisions=new Map();
  const chronological=index.slice().sort((a,b)=>{
    if(a.sent===b.sent)return 0;
    if(a.sent==null)return 1;if(b.sent==null)return -1;
    return a.sent.length-b.sent.length || (a.sent<b.sent?-1:1);
  });
  let activeView="messages", galleryGroups=[], galleryTotal=0, galleryPage=0, galleryReady=false, galleryPageSize=100;
  const text = (tag, value, cls) => {
    const node = document.createElement(tag);
    node.textContent = value == null ? "" : String(value);
    if (cls) node.className = cls;
    return node;
  };
  const option = (select,value,label) => {
    const item = text("option",label); item.value=value; select.append(item);
  };
  const sender = id => recipients.get(id) || "Unknown sender";
  let chatPage=0;
  const chatPageSize=100;
  const segmenter=new Intl.Segmenter(undefined,{granularity:"grapheme"});
  const initials=title=>title.trim().split(/\s+/u).slice(0,2).map(word=>segmenter.segment(word)[Symbol.iterator]().next().value?.segment||"").join("").toUpperCase()||"?";
  function updateSidebar() {
    const focused=sidebar.contains(document.activeElement)?document.activeElement.dataset.conversation:null;
    const scroll=sidebar.scrollTop;
    const chosen=el("conversation").value, search=el("conversation-search").value.trim().toLocaleLowerCase();
    const chats=[{id:"",title:"All conversations",message_count:view.header.message_count},
      ...view.conversations].filter(c=>!search||c.title.toLocaleLowerCase().includes(search)||c.id.toLowerCase().includes(search));
    const pages=Math.max(1,Math.ceil(chats.length/chatPageSize));
    chatPage=Math.min(chatPage,pages-1);
    const fragment=document.createDocumentFragment();
    for(const c of chats.slice(chatPage*chatPageSize,(chatPage+1)*chatPageSize)) {
      const button=text("button","","chat-row");button.type="button";
      button.dataset.conversation=c.id;button.setAttribute("aria-current",String(c.id===chosen));
      const avatar=text("span",initials(c.title),"avatar");avatar.setAttribute("aria-hidden","true");
      const label=text("span","","chat-label");
      label.append(text("strong",conversationLabel(c.id)),text("span",c.message_count+" messages","variant"));
      button.append(avatar,label);
      button.addEventListener("click",()=>{
        el("conversation").value=c.id;
        showView(activeView);
      });
      fragment.append(button);
    }
    if(!chats.length)fragment.append(text("p","No conversations match."));
    sidebar.replaceChildren(fragment);
    sidebar.scrollTop=scroll;
    if(focused!==null)[...sidebar.querySelectorAll(".chat-row")].find(row=>row.dataset.conversation===focused)?.focus({preventScroll:true});
    el("chat-previous").disabled=chatPage===0;el("chat-next").disabled=chatPage+1>=pages;
    el("chat-count").textContent=(chatPage+1)+" / "+pages;
    const current=conversationRecords.get(chosen);
    el("chat-title").textContent=conversationLabel(chosen);
    el("chat-avatar").textContent=initials(current?.title||"Signal archive");
    el("chat-subtitle").textContent=(current?.message_count??view.header.message_count)+" messages";
  }
  function updateViewButtons() {
    const calls=activeView==="messages"&&el("kind").value==="calls";
    const files=activeView==="attachments"&&el("attachment-type").value==="file";
    for(const [id,pressed] of [["show-messages",activeView==="messages"&&!calls],["show-calls",calls],
      ["show-attachments",activeView==="attachments"&&!files],["show-files",files],["show-profiles",activeView==="profiles"]])
      el(id).setAttribute("aria-pressed",String(pressed));
  }
  function dateOf(ms) {
    if (typeof ms !== "string" || !/^(0|[1-9][0-9]{0,19})$/.test(ms)) return null;
    const n = BigInt(ms);
    return n <= 8640000000000000n ? new Date(Number(n)) : null;
  }
  function setZone() {
    const zone=el("zone").value.trim();
    formatter = new Intl.DateTimeFormat("en-GB",{timeZone:zone,year:"numeric",month:"short",
      day:"2-digit",hour:"2-digit",minute:"2-digit",second:"2-digit",fractionalSecondDigits:3,
      timeZoneName:"short",hourCycle:"h23"});
    dayFormatter = new Intl.DateTimeFormat("en-CA",{timeZone:zone,year:"numeric",month:"2-digit",day:"2-digit"});
  }
  function day(ms) {
    const d=dateOf(ms); if (!d) return "";
    const p=Object.fromEntries(dayFormatter.formatToParts(d).map(x=>[x.type,x.value]));
    return p.year.padStart(4,"0")+"-"+p.month+"-"+p.day;
  }
  function stamp(value) {
    const ms=value && value.utc_ms, d=dateOf(ms);
    if(d)return formatter.format(d);
    if(ms)return "UTC milliseconds: "+ms;
    if(value?.status==="invalid")return "Invalid source timestamp";
    if(value?.status==="ambiguous")return "Ambiguous source timestamp";
    return "Time not exported";
  }
  function chunk(number) {
    if (!Number.isInteger(number)||number<0||number>=view.chunk_count) return Promise.reject(Error("Invalid chunk"));
    if (cache.has(number)) return cache.get(number);
    const job=loadQueue.catch(()=>{}).then(()=>new Promise((resolve,reject)=>{
      const script=document.createElement("script");
      script.src="chunk-"+number+".js";
      script.onload=()=>{
        const value=window.SEB_CHUNK;
        delete window.SEB_CHUNK;
        script.remove();
        if(!value||value.number!==number||!Array.isArray(value.messages)) reject(Error("Invalid message chunk"));
        else resolve(value.messages);
      };
      script.onerror=()=>{script.remove();reject(Error("Missing message chunk"));};
      document.head.append(script);
    }));
    loadQueue=job;
    cache.set(number,job);
    // Bound the live chunk cache. A pending promise is still held by its caller.
    if(cache.size>12)cache.delete(cache.keys().next().value);
    return job;
  }
  const previewTags = new Map([
    ["png","img"], ["jpeg","img"], ["gif","img"], ["webp","img"],
    ["mp3","audio"], ["ogg","audio"], ["wav","audio"],
    ["iso-base-media","video"], ["ebml","video"]
  ]);
  // At most twelve nearby passive media elements, plus one explicit full-size preview.
  const autoLimit=12, autoMeta=new WeakMap(), near=new Set(), activeMedia=new Map(), failedMedia=new WeakSet();
  const autoToggle=el("auto-media");
  function releaseElement(element) {
    if(element instanceof HTMLMediaElement){element.pause();element.removeAttribute("src");element.load();}
    else if(element instanceof HTMLImageElement)element.removeAttribute("src");
  }
  function unload(slot) {
    const element=activeMedia.get(slot);
    if(element){activeMedia.delete(slot);releaseElement(element);element.remove();}
  }
  function syncMedia() {
    const candidates=autoToggle.checked?[...near].filter(slot=>slot.isConnected&&!failedMedia.has(slot)):[];
    candidates.sort((a,b)=>Math.abs(a.getBoundingClientRect().top-window.innerHeight/2)-Math.abs(b.getBoundingClientRect().top-window.innerHeight/2));
    const wanted=new Set(candidates.slice(0,autoLimit));
    for(const slot of activeMedia.keys())if(!wanted.has(slot))unload(slot);
    for(const slot of wanted) {
      if(activeMedia.has(slot))continue;
      const {tag,url,label}=autoMeta.get(slot);
      const media=document.createElement(tag);
      if(tag==="img"){media.alt=label;media.decoding="async";}
      else {media.controls=true;media.preload=tag==="video"?"metadata":"none";media.autoplay=false;
        media.setAttribute("aria-label",label);if(tag==="video")media.playsInline=true;}
      activeMedia.set(slot,media);
      media.addEventListener("error",()=>{
        if(activeMedia.get(slot)!==media)return;
        failedMedia.add(slot);unload(slot);slot.textContent="Preview unavailable — download or open explicitly.";
        syncMedia();
      },{once:true});
      slot.replaceChildren(media);media.src=url;
    }
  }
  const visibility=new IntersectionObserver(entries=>{
    for(const entry of entries) {
      if(entry.isIntersecting&&entry.target.isConnected)near.add(entry.target);
      else near.delete(entry.target);
    }
    syncMedia();
  },{rootMargin:"160px"});
  function slots(node) {
    if(node.nodeType!==Node.ELEMENT_NODE)return [];
    return node.matches(".auto-media")?[node,...node.querySelectorAll(".auto-media")]:node.querySelectorAll(".auto-media");
  }
  const lifecycle=new MutationObserver(changes=>{
    for(const change of changes)for(const node of change.removedNodes)for(const slot of slots(node)){
      if(slot.isConnected)continue;
      visibility.unobserve(slot);near.delete(slot);unload(slot);
    }
    for(const change of changes)for(const node of change.addedNodes)for(const slot of slots(node))
      if(slot.isConnected&&autoMeta.has(slot))visibility.observe(slot);
    syncMedia();
  });
  lifecycle.observe(rows,{childList:true,subtree:true});lifecycle.observe(attachments,{childList:true,subtree:true});
  autoToggle.addEventListener("change",()=>{
    document.documentElement.classList.toggle("manual-media",!autoToggle.checked);
    syncMedia();
  });
  function automaticPreview(parent,attachment,url,tag) {
    const slot=text("div","","auto-media");slot.dataset.tag=tag;
    autoMeta.set(slot,{tag,url,label:attachment.label});
    parent.append(slot);
  }
  function preview(parent, attachment, url, tag, imageOffset=null) {
    const button=text("button","Preview "+attachment.label);
    button.type="button";
    button.setAttribute("aria-expanded","false");button.dataset.preview="";
    const panel=document.createElement("div");
    panel.className="media-preview";
    panel.setAttribute("aria-live","polite");
    const reset=()=>{
      const element=panel.firstElementChild;
      if(element)releaseElement(element);
      panel.replaceChildren();
      button.textContent="Preview "+attachment.label;
      button.setAttribute("aria-expanded","false");
      if(closePreview===reset)closePreview=null;
    };
    button.addEventListener("click",()=>{
      if(closePreview===reset){reset();return;}
      if(closePreview)closePreview();
      closePreview=reset;
      const element=document.createElement(tag);
      if(tag==="img"){element.alt=attachment.label;element.decoding="async";}
      else {
        element.controls=true;
        element.preload="metadata";
        element.autoplay=false;
        element.setAttribute("aria-label",attachment.label);
        if(tag==="video")element.playsInline=true;
      }
      element.addEventListener("error",()=>{
        if(closePreview!==reset || panel.firstElementChild!==element)return;
        reset();
        panel.append(text("p","Inline preview unavailable; download the original attachment.","warning"));
      },{once:true});
      button.textContent="Close preview";
      button.setAttribute("aria-expanded","true");
      panel.replaceChildren(element);
      if(tag==="img") {
        const nav=document.createElement("nav");nav.setAttribute("aria-label","Image preview controls");
        const zoom=text("button","Actual size");zoom.type="button";
        zoom.addEventListener("click",()=>{
          const full=element.classList.toggle("actual-size");zoom.textContent=full?"Fit image":"Actual size";
        });
        nav.append(zoom);
        if(imageOffset!==null) {
          const prev=text("button","Previous image"),next=text("button","Next image");prev.type=next.type="button";
          prev.disabled=imageOffset===0;next.disabled=imageOffset+1>=galleryTotal;
          prev.addEventListener("click",()=>openGalleryImage(imageOffset-1));
          next.addEventListener("click",()=>openGalleryImage(imageOffset+1));
          nav.append(prev,text("span","Image "+(imageOffset+1)+" of "+galleryTotal,"variant"),next);
        }
        panel.append(nav);
      }
      element.src=url;
    });
    panel.addEventListener("keydown",event=>{
      if(event.key==="Escape"){reset();button.focus();event.preventDefault();}
      if(imageOffset!==null&&closePreview===reset&&["ArrowLeft","ArrowRight"].includes(event.key)){
        event.preventDefault();openGalleryImage(imageOffset+(event.key==="ArrowLeft"?-1:1));
      }
    });
    parent.append(button,panel);
  }
  function download(parent,attachment,imageOffset=null) {
    const blob=attachment.blob;
    if(attachment.state==="resolved"&&blob&&typeof blob.sha256==="string"&&/^[0-9a-f]{64}$/.test(blob.sha256)) {
      const link=text("a",attachment.label+" ("+blob.size+" bytes; download)");
      link.href="media/"+blob.sha256+".bin"; link.download=blob.sha256+".bin";
      parent.append(link,text("br",""));
      const tag=previewTags.get(blob.signature);
      if(tag){
        automaticPreview(parent,attachment,link.getAttribute("href"),tag);
        preview(parent,attachment,link.getAttribute("href"),tag,imageOffset);
      }
    } else parent.append(text("p",attachment.label+" — "+attachment.state,"time"));
  }
  function attachmentKind(a) {
    if(a.state!=="resolved"||!a.blob)return "unavailable";
    return previewTags.get(a.blob.signature)||"file";
  }
  function* attachmentEntries(root,kind) {
    const pending=[root];
    while(pending.length) {
      const message=pending.pop();
      for(const attachment of message.attachments)
        if(!kind||attachmentKind(attachment)===kind)yield {message,attachment};
      for(let i=message.revisions.length-1;i>=0;i--)pending.push(message.revisions[i]);
    }
  }
  function attachmentCard(entry,parent,imageOffset=null) {
    const {message:m,attachment:a}=entry;
    const card=text("article","","attachment-card");
    card.append(text("h3",a.label),
      text("p",conversationLabel(parent.conversation_id),"sender"),
      text("p",sender(m.author_id)+" · "+stamp(m.sent),"time"));
    if(m.id!==parent.id)card.append(text("p","From revision history","variant"));
    if(a.state==="resolved"&&a.blob)card.append(text("p",a.blob.signature+" · "+a.blob.size+" bytes","variant"));
    download(card,a,imageOffset);
    const button=text("button","Jump to message");button.type="button";
    button.addEventListener("click",()=>jump(m.id));
    card.append(button);
    return card;
  }
  function galleryNav() {
    const pages=Math.max(1,Math.ceil(galleryTotal/galleryPageSize));
    el("attachment-previous").disabled=!galleryReady||galleryPage===0;
    el("attachment-next").disabled=!galleryReady||galleryPage+1>=pages;
    el("attachment-go").disabled=!galleryReady;
    el("attachment-page").disabled=!galleryReady;
    el("attachment-page").max=pages;
    el("attachment-page").value=galleryPage+1;
    if(galleryReady) {
      const first=galleryTotal?galleryPage*galleryPageSize+1:0;
      const last=Math.min((galleryPage+1)*galleryPageSize,galleryTotal);
      el("attachment-results").textContent=galleryTotal+" matching attachments · Page "+(galleryPage+1)+" of "+pages+
        " · Showing "+first+"–"+last+" of "+galleryTotal;
    }
  }
  function openGalleryImage(offset) {
    if(!galleryReady||el("attachment-type").value!=="img"||offset<0||offset>=galleryTotal)return;
    galleryPage=Math.floor(offset/galleryPageSize);renderGallery(offset);
  }
  async function renderGallery(openImage=null) {
    const token=++epoch;
    if(closePreview)closePreview();
    attachments.replaceChildren();
    galleryNav();
    const first=galleryPage*galleryPageSize,last=Math.min(first+galleryPageSize,galleryTotal);
    const kind=el("attachment-type").value;
    const fragment=document.createDocumentFragment();
    try {
      let lo=0,hi=galleryGroups.length;
      while(lo<hi){const mid=(lo+hi)>>1,g=galleryGroups[mid];if(g.start+g.count<=first)lo=mid+1;else hi=mid;}
      for(let position=lo;position<galleryGroups.length;position++) {
        const group=galleryGroups[position];
        if(group.start>=last)break;
        const values=await chunk(group.row.chunk);
        if(token!==epoch)return;
        const root=values[group.row.slot];
        if(!root||root.id!==group.row.id)throw Error("Index mismatch");
        let offset=group.start;
        for(const entry of attachmentEntries(root,kind)) {
          if(offset>=last)break;
          if(offset>=first)fragment.append(attachmentCard(entry,group.row,kind==="img"?offset:null));
          offset++;
        }
      }
      if(token!==epoch)return;
      if(fragment.childElementCount!==last-first)throw Error("Attachment count mismatch");
      if(!galleryTotal)fragment.append(text("p","No attachments match this selection."));
      attachments.replaceChildren(fragment);
      if(openImage!==null){
        const button=attachments.children[openImage-first]?.querySelector("button[data-preview]");
        if(button){button.click();button.scrollIntoView({block:"center"});button.focus();}
      }
    } catch(error) {
      if(token===epoch)attachments.replaceChildren(text("p","Unable to load a verified attachment page.","warning"));
    }
  }
  async function scanGallery() {
    updateViewButtons();
    const token=++epoch;
    if(closePreview)closePreview();
    galleryReady=false;galleryGroups=[];galleryTotal=0;galleryPage=0;
    attachments.replaceChildren();galleryNav();
    el("attachment-results").textContent="Indexing scoped attachment references…";
    try{setZone();el("zone").setCustomValidity("");}
    catch(error){
      el("zone").setCustomValidity("Use a valid IANA time zone");el("zone").reportValidity();
      el("attachment-results").textContent="Choose a valid IANA time zone.";
      return;
    }
    const chat=el("conversation").value,kind=el("attachment-type").value;
    const groups=[];
    let total=0,processed=0;
    try {
      // Counts are part of the verified search index. No chunk load is
      // necessary to filter or count the entire archive.
      for(const row of index) {
        if(token!==epoch)return;
        if(++processed%8192===0){await new Promise(resolve=>setTimeout(resolve,0));if(token!==epoch)return;}
        if((chat&&row.conversation_id!==chat)||!row.attachment_counts)continue;
        const count=kind?(row.attachment_counts[kind]||0):Object.values(row.attachment_counts).reduce((a,b)=>a+b,0);
        if(count){groups.push({row,start:total,count});total+=count;}
      }
      if(token!==epoch)return;
      galleryGroups=groups;galleryTotal=total;galleryReady=true;
      renderGallery();
    } catch(error) {
      if(token===epoch) {
        galleryReady=false;galleryGroups=[];galleryTotal=0;galleryNav();
        el("attachment-results").textContent="Attachment index could not be loaded.";
        attachments.replaceChildren(text("p","Unable to enumerate all verified attachment references.","warning"));
      }
    }
  }
  let historyChat=null,historyScroll=0;
  function showView(name,refresh=true) {
    const switched=activeView!==name;
    const restore=switched&&name==="messages"&&historyChat===el("conversation").value;
    if(switched) {
      if(activeView==="messages"){historyChat=el("conversation").value;historyScroll=scrollPosition();}
      ++epoch;
      if(closePreview)closePreview();
      if(closeHistory)closeHistory();
      rows.replaceChildren();attachments.replaceChildren();el("profile-content").replaceChildren();
      galleryGroups=[];galleryReady=false;
      activeView=name;
      el("message-panel").hidden=name!=="messages";
      el("attachment-panel").hidden=name!=="attachments";
      el("profile-panel").hidden=name!=="profiles";
      updateViewButtons();
    }
    updateSidebar();updateViewButtons();
    if(refresh) {
      if(name==="messages")filters(!restore,null,restore?historyScroll:null);
      else if(name==="attachments")scanGallery();
      else renderProfiles();
    }
  }
  function revisionOrder(root) {
    const ordered=[], pending=[];
    const push=(items,depth)=>{
      for(let i=items.length-1;i>=0;i--)pending.push({item:items[i],depth});
    };
    push(root.revisions,1);
    while(pending.length) {
      const entry=pending.pop();
      ordered.push(entry);
      push(entry.item.revisions,entry.depth+1);
    }
    return ordered;
  }
  function history(node,m,highlight) {
    const details=document.createElement("details");
    details.append(text("summary","Revision history"));
    const panel=document.createElement("div"), nav=document.createElement("nav");
    nav.setAttribute("aria-label","Revision pages");
    const previous=text("button","Previous revisions"), next=text("button","Next revisions");
    previous.type=next.type="button";
    const status=text("span","");
    status.setAttribute("role","status");
    nav.append(previous,status,next);
    const cards=document.createElement("div");
    details.append(panel);
    let ordered=null, historyPage=0;
    const close=()=>{
      details.open=false;
      if(closePreview)closePreview();
      cards.replaceChildren();
      panel.replaceChildren();
      ordered=null;
      if(closeHistory===close)closeHistory=null;
    };
    function show(index) {
      if(closeHistory&&closeHistory!==close)closeHistory();
      closeHistory=close;
      if(!ordered)ordered=revisionOrder(m);
      historyPage=index;
      const start=index*pageSize, pages=Math.ceil(ordered.length/pageSize);
      previous.disabled=index===0;
      next.disabled=index+1>=pages;
      status.textContent=ordered.length+" revisions · Page "+(index+1)+" of "+pages;
      const fragment=document.createDocumentFragment();
      ordered.slice(start,start+pageSize).forEach(({item,depth},i)=>{
        const card=message(item,true);
        card.prepend(text("div","Revision "+(start+i+1)+" · depth "+depth,"variant"));
        fragment.append(card);
      });
      if(closePreview)closePreview();
      cards.replaceChildren(fragment);
      if(!panel.children.length)panel.append(nav,cards);
    }
    previous.addEventListener("click",()=>show(historyPage-1));
    next.addEventListener("click",()=>show(historyPage+1));
    details.addEventListener("toggle",()=>{
      if(!details.isConnected)return;
      if(details.open){if(closeHistory!==close)show(0);}
      else close();
    });
    if(highlight&&highlight!==m.id&&location.get(highlight)?.id===m.id) {
      ordered=revisionOrder(m);
      const index=ordered.findIndex(entry=>entry.item.id===highlight);
      if(index>=0){details.open=true;show(Math.floor(index/pageSize));}
    }
    node.append(details);
  }
  const formatStyles = new Map([
    ["BOLD","format-bold"],["ITALIC","format-italic"],["STRIKETHROUGH","format-strikethrough"],
    ["MONOSPACE","format-monospace"],["SPOILER","format-spoiler"]
  ]);
  function formattedBody(body,ranges) {
    const node=text("p","","body");
    const edges=new Map();
    const add=(offset,style,delta)=>{
      if(!edges.has(offset))edges.set(offset,new Map());
      const group=edges.get(offset);
      group.set(style,(group.get(style)||0)+delta);
    };
    // JavaScript string offsets are UTF-16 code units, matching the source.
    for(const range of ranges) {
      const style=formatStyles.get(range.style),start=range.start,end=Math.min(body.length,start+range.length);
      if(!style||!Number.isSafeInteger(start)||!Number.isSafeInteger(end)||start<0||start>=end)continue;
      add(start,style,1);add(end,style,-1);
    }
    const counts=new Map();
    let start=0;
    const append=end=>{
      if(end<=start)return;
      const classes=[...formatStyles.values()].filter(style=>(counts.get(style)||0)>0);
      if(classes.length)node.append(text("span",body.slice(start,end),classes.join(" ")));
      else node.append(document.createTextNode(body.slice(start,end)));
      start=end;
    };
    for(const offset of [...edges.keys()].sort((a,b)=>a-b)) {
      append(offset);
      for(const [style,delta] of edges.get(offset))counts.set(style,(counts.get(style)||0)+delta);
    }
    append(body.length);
    return node;
  }
  function collection(parent,label,items,render,alwaysLazy=false) {
    if(!items.length)return;
    const limit=16;
    if(items.length<=limit&&!alwaysLazy){for(const item of items)render(parent,item);return;}
    const details=document.createElement("details");
    details.className="collection";
    details.append(text("summary",label+" ("+items.length+")"));
    const panel=document.createElement("div");
    details.append(panel);parent.append(details);
    let page=0;
    function show() {
      if(closePreview)closePreview();
      panel.replaceChildren();
      const start=page*limit,end=Math.min(start+limit,items.length);
      const nav=document.createElement("nav");
      nav.setAttribute("aria-label",label+" pages");
      const previous=text("button","Previous "+label.toLowerCase()),next=text("button","Next "+label.toLowerCase());
      previous.type=next.type="button";previous.disabled=page===0;next.disabled=end===items.length;
      previous.addEventListener("click",()=>{page--;show();});
      next.addEventListener("click",()=>{page++;show();});
      const status=text("span",(start+1)+"–"+end+" of "+items.length,"variant");
      status.setAttribute("role","status");nav.append(previous,status,next);
      panel.append(nav);
      for(const item of items.slice(start,end))render(panel,item);
    }
    details.addEventListener("toggle",()=>{
      if(!details.isConnected)return;
      if(details.open)show();
      else {if(closePreview)closePreview();panel.replaceChildren();}
    });
  }
  function fieldList(host,fields) {
    const list=document.createElement("dl");list.className="field-list";
    for(const [key,value] of Object.entries(fields||{})) {
      list.append(text("dt",key),text("dd",value==null?"Not available":String(value)));
    }
    if(list.children.length)host.append(list);
  }
  function profileCard(host,record,includeMembers=false) {
    const card=document.createElement("article");card.className="profile-card";
    card.append(text("h3",record.label),text("p",record.kind+" · "+record.id,"variant"));
    if(record.profile)fieldList(card,record.profile);
    if(includeMembers&&record.members) {
      card.append(text("h4","Group membership ("+record.members.length+")"));
      collection(card,"Membership entries",record.members,(target,entry)=>{
        const member=document.createElement("div");member.className="member-card";
        member.append(text("strong",sender(entry.recipient_id)+" · "+entry.state));
        fieldList(member,{"Recipient status":entry.recipient_status,"Role":entry.role,
          "Joined at version":entry.joined_at_version,"Label":entry.label,"Label emoji":entry.label_emoji,
          "Timestamp":entry.timestamp_ms,"Invited by":entry.inviter_id?sender(entry.inviter_id):entry.inviter_status});
        const profile=recipientRecords.get(entry.recipient_id);
        if(profile&&profile.profile) {
          const details=document.createElement("details");details.append(text("summary","Member profile"));
          const content=document.createElement("div");details.append(content);
          details.addEventListener("toggle",()=>{content.replaceChildren();if(details.open)fieldList(content,profile.profile);});
          member.append(details);
        }
        target.append(member);
      },true);
    }
    host.append(card);
  }
  function renderProfiles() {
    const host=el("profile-content");host.replaceChildren();
    const privateView=view.header.mode==="private-viewer";
    host.append(text("p",privateView?"Sensitive selected-conversation metadata. Source keys and unrelated records are excluded.":"This share export contains scoped labels only. Use a private-viewer export for detailed profiles and membership."));
    const selected=el("conversation").value;
    const chats=view.conversations.filter(c=>!selected||c.id===selected);
    collection(host,"Conversations",chats,(target,chat)=>{
      const card=document.createElement("section");
      card.append(text("h3",conversationLabel(chat.id)),text("p",chat.message_count+" history records","variant"));
      if(chat.settings)fieldList(card,chat.settings);
      const peer=recipientRecords.get(chat.recipient_id);
      if(peer)profileCard(card,peer,true);
      target.append(card);
    });
    if(!selected)collection(host,"Scoped participant profiles",view.recipients,(target,record)=>profileCard(target,record),true);
  }
  function messageInfo(node,m) {
    const info=document.createElement("details");info.className="message-info";
    info.append(text("summary","Message information"));
    const list=document.createElement("dl");
    info.append(list);
    info.addEventListener("toggle",()=>{
      if(!info.isConnected)return;
      list.replaceChildren();
      if(!info.open)return;
      const add=(label,value)=>list.append(text("dt",label),text("dd",value==null?"Not available":value));
      add("Scoped message ID",m.id);add("Conversation",conversationLabel(m.conversation_id));
      add("Sender",sender(m.author_id));add("Direction",m.direction);
      add("Record type",m.variant);add("Interpretation",m.interpretation||"See parent record");
      for(const [label,value] of [["Sent",m.sent],["Received",m.received],["Server sent",m.server_sent]]) {
        if(value){add(label,stamp(value));if(value.utc_ms!==null)add(label+" (UTC milliseconds)",value.utc_ms);}
      }
      if(m.body_completeness)add("Body completeness",m.body_completeness);
      if(m.pin_details) {
        add("Pinned at",stamp(m.pin_details.pinned));
        add("Pin expires",m.pin_details.never_expires===true?"Never":stamp(m.pin_details.expires));
      }
      add("Attachments",m.attachments.length);add("Reactions",m.reactions.length);add("Revisions",m.revisions.length);
      if(m.quote?.target_id)add("Quoted message ID",m.quote.target_id);
      if(m.event?.target_id)add("Event target ID",m.event.target_id);
      if(m.audit) {
        add("Source record kind",m.audit.source_kind);add("Source record ordinal",m.audit.record_ordinal);
        add("Raw byte offset",m.audit.raw_offset);add("Raw byte length",m.audit.raw_length);
        add("Revision path",m.audit.revision_path.join(".")||"Root");
        add("Diagnostics",m.audit.diagnostics.join(", ")||"None");
      }
    });
    node.append(info);
  }
  function message(m,revision=false,highlight=null) {
    const node=document.createElement(revision?"div":"article");
    node.className=revision?"revision":"message"+(m.direction==="outgoing"?" outgoing":"");
    node.id=m.id;
    node.append(text("div",m.variant==="adHocCall"?"Call-link history":sender(m.author_id),"sender"),text("div",stamp(m.sent),"time"));
    if(m.variant!=="standardMessage")node.append(text("div",m.variant,"variant"));
    if(m.interpretation==="incomplete")node.append(text("p","Partially interpreted record","warning"));
    if(m.quote) {
      const q=text("blockquote",m.quote.body??"Quoted content unavailable","quote");
      if(m.quote.author_id||m.quote.sent)q.append(text("p",sender(m.quote.author_id)+" · "+stamp(m.quote.sent),"variant"));
      if(m.quote.target_id&&location.has(m.quote.target_id)) {
        const button=text("button","Jump to quoted message");button.type="button";
        button.addEventListener("click",()=>jump(m.quote.target_id));q.append(text("br",""),button);
      }
      node.append(q);
    }
    if(m.pin_details)node.append(text("p","Pinned message · "+stamp(m.pin_details.pinned),"variant"));
    if(m.body_completeness==="long-text-unavailable")node.append(text("p","Full text was not available; showing exported inline text only.","warning"));
    if(m.body!==null)node.append(formattedBody(m.body,m.body_ranges));
    if(m.poll) {
      node.append(text("p",m.poll.question));
      fieldList(node,{"Poll ended":m.poll.has_ended,"Multiple choices":m.poll.allow_multiple});
      const list=document.createElement("div");
      collection(list,"Poll options",m.poll.options.map((label,i)=>({label,votes:m.poll.votes[i]})),(host,option)=>{
        const entry=text("div",option.label,"poll-option");
        collection(entry,"Votes",option.votes,(target,vote)=>target.append(text("div",sender(vote.recipient_id)+": "+(vote.count===null?"Unknown":vote.count)+" vote(s)")));
        host.append(entry);
      });node.append(list);
    }
    if(m.event) {
      const eventCard=document.createElement("section");eventCard.className="event-card";
      const titles={individualCall:"Individual call",groupCall:"Group call",adHocCall:"Call-link history",
        groupChange:"Group change",expirationTimerChange:"Disappearing-message timer",profileChange:"Profile change",
        threadMerge:"Conversation merged",sessionSwitchover:"Session changed",learnedProfileChange:"Profile information learned",
        pollTerminate:"Poll ended",pinMessage:"Message pinned",adminDeletedMessage:"Administrator deleted message",
        simpleUpdate:"System update"};
      eventCard.append(text("h3",titles[m.event.type]||"Uninterpreted system event"));
      eventCard.append(text("p",[m.event.type,m.event.call_type,m.event.direction,m.event.state,m.event.simple_type,m.event.duration_ms===undefined?null:m.event.duration_ms+" ms"].filter(Boolean).join(" · "),"variant"));
      fieldList(eventCard,m.event.details);
      for(const actor of m.event.participants||[])eventCard.append(text("p",actor.role+": "+sender(actor.recipient_id)));
      node.append(eventCard);
      for(const [label,value] of [["Call started",m.event.started],["Call ended",m.event.ended]])if(value)node.append(text("p",label+": "+stamp(value),"variant"));
    }
    if(m.event&&m.event.target_status) {
      if(m.event.target_id&&location.has(m.event.target_id)) {
        const button=text("button","Jump to event target");button.type="button";
        button.addEventListener("click",()=>jump(m.event.target_id));node.append(button);
      }else node.append(text("p","Event target unavailable","warning"));
    }
    if(m.event?.updates)collection(node,"Group updates",m.event.updates,(host,update)=>{
      const details=text("div",update.type,"event-card");
      fieldList(details,update.details);
      collection(details,"Participants",update.actors,(target,actor)=>target.append(text("div",actor.role+": "+sender(actor.recipient_id))));
      host.append(details);
    });
    collection(node,"Attachments",m.attachments,download);
    collection(node,"Reactions",m.reactions,(host,reaction)=>{
      const chip=text("span",(reaction.emoji??"Unknown reaction")+" · "+sender(reaction.author_id)+" · "+stamp(reaction.sent),"reaction");
      host.append(chip);
    });
    if(m.delivery) {
      const states=new Map();
      for(const item of m.delivery)if(item.state)states.set(item.state,(states.get(item.state)||0)+1);
      if(states.size)node.append(text("div",[...states].map(([state,count])=>state+" ("+count+")").join(" · "),"delivery-summary"));
      collection(node,"Delivery details",m.delivery,(host,d)=>host.append(text("p",sender(d.recipient_id)+": "+(d.state||"Unknown")+" · "+stamp(d.time))),true);
    }
    messageInfo(node,m);
    if(!revision&&m.revisions.length)history(node,m,highlight);
    return node;
  }
  function updateNav() {
    const pages=Math.max(1,Math.ceil(matches.length/pageSize));
    el("previous").disabled=page===0;el("next").disabled=page+1>=pages;
    el("newest").disabled=!matches.length;
    el("page").max=pages;el("page").value=page+1;
    el("results").textContent=matches.length+" matching messages · Page "+(page+1)+" of "+pages;
  }
  async function render(highlight=null,restoreScroll=null) {
    const token=++epoch;if(closePreview)closePreview();if(closeHistory)closeHistory();rows.replaceChildren();updateNav();
    const slice=matches.slice(page*pageSize,(page+1)*pageSize);
    const fragment=document.createDocumentFragment();
    let priorDay=null;
    try {
      // Serialize chunk requests: the classic chunk assignment is one shared slot.
      for(const item of slice) {
        if(token!==epoch)return;
        const values=await chunk(item.chunk);
        if(token!==epoch)return;
        const m=values[item.slot];
        if(!m||m.id!==item.id)throw Error("Index mismatch");
        const date=day(item.sent)||"Unknown date";
        if(date!==priorDay){fragment.append(text("div",date,"date-divider"));priorDay=date;}
        const card=message(m,false,highlight);
        const revisionHits=matchingRevisions.get(m.id);
        if(revisionHits?.length){
          const hits=document.createElement("div");hits.append(text("p",revisionHits.length+" matching revisions","variant"));
          collection(hits,"Matching revisions",revisionHits,(host,hit)=>{
            const button=text("button","Show matching revision · "+(hit.sent==null?"Unknown time":stamp({utc_ms:hit.sent})));button.type="button";
            button.addEventListener("click",()=>render(hit.id));host.append(button);
          });card.append(hits);
        }
        fragment.append(card);
      }
      if(token!==epoch)return;
      rows.replaceChildren(fragment);
      if(highlight){const target=document.getElementById(highlight);if(target){target.classList.add("highlight");target.scrollIntoView({block:"center"});target.tabIndex=-1;target.focus();}}
      else if(restoreScroll!==null)restorePosition(restoreScroll);
    }catch(error){if(token===epoch)rows.replaceChildren(text("p","Unable to load a verified message page.","warning"));}
  }
  function filters(reset=true,highlight=null,restoreScroll=null) {
    updateSidebar();updateViewButtons();
    try{setZone();el("zone").setCustomValidity("");}catch(error){el("zone").setCustomValidity("Use a valid IANA time zone");el("zone").reportValidity();return;}
    const query=el("query").value.toLocaleLowerCase(),chat=el("conversation").value,author=el("sender").value;
    const from=el("from-date").value,to=el("to-date").value,kind=el("kind").value;
    const active=Boolean(query||author||from||to||kind);
    const match=r=>{
      if(author&&r.author_id!==author)return false;
      if(kind&&!r.kinds.includes(kind))return false;
      if(query&&!r.text.toLocaleLowerCase().includes(query))return false;
      if(from||to){const d=day(r.sent);if(!d||from&&d<from||to&&d>to)return false;}
      return true;
    };
    matchingRevisions=new Map();
    matches=chronological.filter(r=>{
      if(chat&&r.conversation_id!==chat)return false;
      if(!active)return true;
      const hits=(r.revision_search||[]).filter(match);
      if(hits.length)matchingRevisions.set(r.id,hits);
      return match(r)||hits.length>0;
    });
    if(reset)page=0;
    else page=Math.min(page,Math.max(0,Math.ceil(matches.length/pageSize)-1));
    if(highlight){const pos=matches.findIndex(r=>r.id===highlight||r.revision_ids.includes(highlight));if(pos>=0)page=Math.floor(pos/pageSize);}
    render(highlight,restoreScroll);
  }
  function jump(id) {
    const target=location.get(id);if(!target)return;
    showView("messages",false);
    el("conversation").value=target.conversation_id;
    for(const id of ["query","sender","from-date","to-date","kind"])el(id).value="";
    filters(true,id);
  }
  const spoilerToggle=el("conceal-spoilers");
  const updateSpoilers=()=>document.documentElement.classList.toggle("conceal-spoilers",spoilerToggle.checked);
  spoilerToggle.addEventListener("change",updateSpoilers);updateSpoilers();
  option(el("conversation"),"","All conversations");
  for(const c of view.conversations)option(el("conversation"),c.id,conversationLabel(c.id)+" ("+c.message_count+")");
  option(el("sender"),"","All senders");
  for(const r of view.recipients)option(el("sender"),r.id,r.label);
  el("notice").textContent=(view.header.complete?"Verified scoped view. ":"Incomplete interpretation. ")+view.header.notices.join(" ");
  el("summary").textContent=view.header.message_count+" messages · "+view.conversations.length+" conversations";
  el("apply").addEventListener("click",()=>filters());
  el("clear").addEventListener("click",()=>{for(const id of ["query","sender","from-date","to-date","kind"])el(id).value="";filters();});
  el("conversation").addEventListener("change",()=>showView(activeView));
  el("conversation-search").addEventListener("input",()=>{chatPage=0;updateSidebar();});
  el("chat-previous").addEventListener("click",()=>{chatPage--;updateSidebar();});
  el("chat-next").addEventListener("click",()=>{chatPage++;updateSidebar();});
  el("appearance").addEventListener("change",event=>document.documentElement.dataset.appearance=event.target.value);
  el("show-messages").addEventListener("click",()=>{if(el("kind").value==="calls")el("kind").value="";showView("messages");});
  el("show-calls").addEventListener("click",()=>{el("kind").value="calls";showView("messages");});
  el("show-attachments").addEventListener("click",()=>{if(el("attachment-type").value==="file")el("attachment-type").value="";showView("attachments");});
  el("show-files").addEventListener("click",()=>{el("attachment-type").value="file";showView("attachments");});
  el("show-profiles").addEventListener("click",()=>showView("profiles"));
  el("attachment-type").addEventListener("change",()=>scanGallery());
  el("attachment-page-size").addEventListener("change",event=>{
    const size=Number(event.target.value);
    if(![25,50,100,250,500].includes(size)){event.target.value=String(galleryPageSize);return;}
    if(size===galleryPageSize)return;
    galleryPage=Math.floor(galleryPage*galleryPageSize/size);
    galleryPageSize=size;
    if(galleryReady)renderGallery();
  });
  el("attachment-previous").addEventListener("click",()=>{if(galleryReady&&galleryPage>0){galleryPage--;renderGallery();}});
  el("attachment-next").addEventListener("click",()=>{if(galleryReady&&(galleryPage+1)*galleryPageSize<galleryTotal){galleryPage++;renderGallery();}});
  el("attachment-go").addEventListener("click",()=>{
    const value=Number(el("attachment-page").value);
    if(galleryReady&&Number.isInteger(value)&&value>=1&&value<=Math.max(1,Math.ceil(galleryTotal/galleryPageSize))){galleryPage=value-1;renderGallery();}
  });
  el("zone").addEventListener("change",()=>{
    if(activeView==="profiles"){renderProfiles();return;}
    if(activeView!=="attachments")return;
    try{setZone();el("zone").setCustomValidity("");if(galleryReady)renderGallery();else scanGallery();}
    catch(error){el("zone").setCustomValidity("Use a valid IANA time zone");el("zone").reportValidity();}
  });
  el("attachment-notice").textContent=(view.header.media_included?
    "Only scoped attachments are shown. Nearby supported media load automatically; open full-size previews or download originals.":
    "Media was not included in this export. Attachment references are listed; no media bytes are available.");

  el("query").addEventListener("keydown",event=>{if(event.key==="Enter")filters();});
  el("previous").addEventListener("click",()=>{if(page>0){page--;render();}});
  el("next").addEventListener("click",()=>{if((page+1)*pageSize<matches.length){page++;render();}});
  el("newest").addEventListener("click",()=>{
    if(!matches.length)return;
    let pos=matches.length-1;
    while(pos>0&&matches[pos].sent===null)pos--;
    if(matches[pos].sent===null)pos=matches.length-1;
    page=Math.floor(pos/pageSize);render(matches[pos].id);
  });
  el("go").addEventListener("click",()=>{const value=Number(el("page").value);if(Number.isInteger(value)&&value>=1&&value<=Math.max(1,Math.ceil(matches.length/pageSize))){page=value-1;render();}});
  filters();
})();
