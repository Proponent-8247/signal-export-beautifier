"use strict";
(() => {
  const view = window.SEB_VIEW;
  const index = window.SEB_SEARCH;
  const el = id => document.getElementById(id);
  const rows = el("messages");
  const pageSize = 100;
  const recipients = new Map(view.recipients.map(r => [r.id, r.label]));
  const location = new Map();
  for(const row of index) {
    location.set(row.id,row);
    for(const id of row.revision_ids)location.set(id,row);
  }
  const cache = new Map();
  let loadQueue = Promise.resolve();
  let matches = [], page = 0, epoch = 0, formatter, dayFormatter;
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
    return d ? formatter.format(d) : ms ? "UTC milliseconds: "+ms : "Time not exported";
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
  function download(parent,attachment) {
    const blob=attachment.blob;
    if(attachment.state==="resolved"&&blob&&typeof blob.sha256==="string"&&/^[0-9a-f]{64}$/.test(blob.sha256)) {
      const link=text("a",attachment.label+" ("+blob.size+" bytes; download)");
      link.href="media/"+blob.sha256+".bin"; link.download=blob.sha256+".bin";
      parent.append(link,text("br",""));
    } else parent.append(text("p",attachment.label+" — "+attachment.state,"time"));
  }
  function contains(m,id) {
    return m.id===id||m.revisions.some(r=>contains(r,id));
  }
  function message(m,revision=false,highlight=null) {
    const node=document.createElement(revision?"div":"article");
    node.className=revision?"revision":"message"+(m.direction==="outgoing"?" outgoing":"");
    node.id=m.id;
    node.append(text("div",sender(m.author_id),"sender"),text("div",stamp(m.sent),"time"));
    if(m.variant!=="standardMessage")node.append(text("div",m.variant,"variant"));
    if(m.interpretation==="incomplete")node.append(text("p","Partially interpreted record","warning"));
    if(m.quote) {
      const q=text("blockquote",m.quote.body||"Quoted content unavailable","quote");
      if(m.quote.target_id&&location.has(m.quote.target_id)) {
        const button=text("button","Jump to quoted message");button.type="button";
        button.addEventListener("click",()=>jump(m.quote.target_id));q.append(text("br",""),button);
      }
      node.append(q);
    }
    if(m.body!==null)node.append(text("p",m.body,"body"));
    if(m.poll) {
      node.append(text("p",m.poll.question));
      const list=document.createElement("ul");
      m.poll.options.forEach((v,i)=>{
        const li=text("li",v);
        for(const vote of m.poll.votes[i])li.append(text("div",sender(vote.recipient_id)+": "+(vote.count===null?"Unknown":vote.count)+" vote(s)"));
        list.append(li);
      });node.append(list);
    }
    if(m.event)node.append(text("p",[m.event.type,m.event.call_type,m.event.direction,m.event.state,m.event.simple_type,m.event.duration_ms===undefined?null:m.event.duration_ms+" ms"].filter(Boolean).join(" · ")));
    if(m.event&&m.event.target_status) {
      if(m.event.target_id&&location.has(m.event.target_id)) {
        const button=text("button","Jump to event target");button.type="button";
        button.addEventListener("click",()=>jump(m.event.target_id));node.append(button);
      }else node.append(text("p","Event target unavailable","warning"));
    }
    if(m.event&&m.event.updates)for(const update of m.event.updates) {
      const details=text("p",update.type);
      for(const actor of update.actors)details.append(text("div",actor.role+": "+sender(actor.recipient_id)));
      node.append(details);
    }
    for(const a of m.attachments)download(node,a);
    for(const reaction of m.reactions)node.append(text("span",reaction.emoji+" · "+sender(reaction.author_id),"reaction"));
    if(m.delivery&&m.delivery.length) {
      const info=document.createElement("details");info.append(text("summary","Delivery details"));
      for(const d of m.delivery)info.append(text("p",sender(d.recipient_id)+": "+(d.state||"Unknown")));
      node.append(info);
    }
    if(m.revisions.length) {
      const info=document.createElement("details");info.append(text("summary",m.revisions.length+" revisions"));
      const expand=()=>{if(info.children.length===1)for(const r of m.revisions)info.append(message(r,true,highlight));};
      info.addEventListener("toggle",()=>{if(info.open)expand();});
      if(highlight&&m.revisions.some(r=>contains(r,highlight))){expand();info.open=true;}
      node.append(info);
    }
    return node;
  }
  function updateNav() {
    const pages=Math.max(1,Math.ceil(matches.length/pageSize));
    el("previous").disabled=page===0;el("next").disabled=page+1>=pages;
    el("page").max=pages;el("page").value=page+1;
    el("results").textContent=matches.length+" matching messages · Page "+(page+1)+" of "+pages;
  }
  async function render(highlight=null) {
    const token=++epoch;rows.replaceChildren();updateNav();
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
        fragment.append(message(m,false,highlight));
      }
      if(token!==epoch)return;
      rows.replaceChildren(fragment);
      if(highlight){const target=document.getElementById(highlight);if(target){target.classList.add("highlight");target.scrollIntoView({block:"center"});target.tabIndex=-1;target.focus();}}
    }catch(error){if(token===epoch)rows.replaceChildren(text("p","Unable to load a verified message page.","warning"));}
  }
  function filters(reset=true,highlight=null) {
    try{setZone();el("zone").setCustomValidity("");}catch(error){el("zone").setCustomValidity("Use a valid IANA time zone");el("zone").reportValidity();return;}
    const query=el("query").value.toLocaleLowerCase(),chat=el("conversation").value,author=el("sender").value;
    const from=el("from-date").value,to=el("to-date").value,kind=el("kind").value;
    matches=index.filter(r=>{
      if(chat&&r.conversation_id!==chat||author&&r.author_id!==author)return false;
      if(kind&&!r.kinds.includes(kind))return false;
      if(query&&!r.text.toLocaleLowerCase().includes(query))return false;
      if(from||to){const d=day(r.sent);if(!d||from&&d<from||to&&d>to)return false;}
      return true;
    });
    if(reset)page=0;
    if(highlight){const pos=matches.findIndex(r=>r.id===highlight||r.revision_ids.includes(highlight));if(pos>=0)page=Math.floor(pos/pageSize);}
    render(highlight);
  }
  function jump(id) {
    const target=location.get(id);if(!target)return;
    el("conversation").value=target.conversation_id;
    for(const id of ["query","sender","from-date","to-date","kind"])el(id).value="";
    filters(true,id);
  }
  option(el("conversation"),"","All conversations");
  for(const c of view.conversations)option(el("conversation"),c.id,c.title+" ("+c.message_count+")");
  option(el("sender"),"","All senders");
  for(const r of view.recipients)option(el("sender"),r.id,r.label);
  el("notice").textContent=(view.header.complete?"Verified scoped view. ":"Incomplete interpretation. ")+view.header.notices.join(" ");
  el("summary").textContent=view.header.message_count+" messages · "+view.conversations.length+" conversations";
  el("apply").addEventListener("click",()=>filters());
  el("clear").addEventListener("click",()=>{for(const id of ["query","sender","from-date","to-date","kind"])el(id).value="";filters();});
  el("conversation").addEventListener("change",()=>filters());
  el("query").addEventListener("keydown",event=>{if(event.key==="Enter")filters();});
  el("previous").addEventListener("click",()=>{if(page>0){page--;render();}});
  el("next").addEventListener("click",()=>{if((page+1)*pageSize<matches.length){page++;render();}});
  el("go").addEventListener("click",()=>{const value=Number(el("page").value);if(Number.isInteger(value)&&value>=1&&value<=Math.max(1,Math.ceil(matches.length/pageSize))){page=value-1;render();}});
  filters();
})();
