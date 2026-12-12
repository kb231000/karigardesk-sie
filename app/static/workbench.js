"use strict";
let STATE, ACTIVE_PROPOSAL, BUSY=false, dirty=false, ACTIVE_TAB="all", mixMode="value";
let route="overview", pageKey="", noticeTimer;
const el=id=>document.getElementById(id);
const esc=value=>String(value??"").replace(/[&<>"']/g, c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const money=(n, precise=true)=>Number(n).toLocaleString("en-IN",{style:"currency",currency:"INR",minimumFractionDigits:precise?2:0,maximumFractionDigits:2});
const inr=n=>money(n,false);
const kg=n=>Number(n).toLocaleString("en-IN",{maximumFractionDigits:3})+" kg";
const sum=(list, fn)=>list.reduce((total,item)=>total+(fn(item)??0),0);
const qty=(n,word)=>n+" "+word+(n===1?"":"s");
const initials=name=>name.trim().split(/\s+/).slice(0,2).map(w=>w[0]).join("").toUpperCase();
const statuses={
  AWAITING_APPROVAL:"Awaiting approval", HELD_BY_RULE:"On hold", NEEDS_CLARIFICATION:"Needs details",
  APPROVED_AND_POSTED:"Posted", REJECTED:"Rejected", DUPLICATE_IGNORED:"Duplicate", BLOCKED_NEVER_OP:"Blocked"
};
const formats={text:"Message",voice:"Voice note",photo:"Photo",pdf:"PDF"};
const editable=p=>["AWAITING_APPROVAL","NEEDS_CLARIFICATION","HELD_BY_RULE"].includes(p.decision)
  && p.guard_verdict?.safe!==false && p.input_guard_verdict?.safe!==false;
const outstanding=()=>STATE.challans.filter(c=>c.status!=="CLOSED"&&c.remaining_raw_kg>0).sort((a,b)=>a.days_remaining-b.days_remaining);
const party=id=>STATE.karigars.find(k=>k.id===id)?.legal_name || "Unknown karigar";
const pName=p=>p.karigar_resolution?.matched_label || p.extracted.karigar_mention || p.source_name;
const pRef=p=>p.challan_resolution?.matched_id || p.extracted.challan_or_lot_mention || p.proposal_id;
const waiting=()=>STATE.proposals.filter(p=>p.decision==="AWAITING_APPROVAL");
const tone=id=>["purple","blue","teal","orange","rose"][STATE.karigars.findIndex(k=>k.id===id)] || "purple";
const avatar=(id,name)=>`<span class="avatar ${tone(id)}" aria-hidden="true">${esc(initials(name))}</span>`;
const badge=(text,color="neutral")=>`<span class="badge ${color}">${esc(text)}</span>`;
function decisionPill(key) {
  return badge(statuses[key],{APPROVED_AND_POSTED:"teal",AWAITING_APPROVAL:"purple",HELD_BY_RULE:"rose",NEEDS_CLARIFICATION:"orange",BLOCKED_NEVER_OP:"rose"}[key]);
}
function dueLabel(days){
  return days<0?qty(-days,"day")+" overdue":days===0?"Due today":qty(days,"day")+" left";
}
function deadline(c) {
  const n=c.days_remaining;
  if (c.status==="CLOSED") return badge("Closed");
  return badge(dueLabel(n),n<0?"rose":n<=35?"orange":"teal");
}
const kv=(name,value)=>`<div class="kv"><span>${esc(name)}</span><span class="num">${esc(value)}</span></div>`;
const heading=(title,note,actions="")=>`<div class="heading"><div><h1>${esc(title)}</h1>${note?`<p>${esc(note)}</p>`:""}</div><div class="actions">${actions}</div></div>`;
const panelTitle=(title,action="")=>`<div class="panelhead"><h2>${esc(title)}</h2>${action}</div>`;
const showAll=dest=>`<a class="btn link" href="#${dest}">View all ${icon("arrow",15)}</a>`;
const newButton=()=>`<button class="primary new" onclick="newSettlement()" ${BUSY?"disabled":""}>${icon("plus")}New settlement</button>`;
const demoButton=()=>`<a class="btn" href="#demos">${icon("play")}Try a demo</a>`;
const empty=(title,note,actions="")=>`<div class="empty"><span class="tile purple">${icon("inbox")}</span><div><h3>${title}</h3><p>${note}</p></div>${actions?`<div class="actions">${actions}</div>`:""}</div>`;
const noResults=()=>empty("No matches","Try another name or clear the filters.",`<button onclick="clearFilters()">Clear filters</button>`);
function clearFilters(){
  el("search").value="";
  if (el("filter")) el("filter").value="";
  filterList();
}
function notice(message) {
  clearTimeout(noticeTimer);
  el("notice").textContent=message;
  el("notice").hidden=false;
  noticeTimer=setTimeout(()=>el("notice").hidden=true,5500);
}
function updateTheme(){
  const dark=document.documentElement.classList.contains("dark");
  el("theme").innerHTML=icon(dark?"sun":"moon",19);
  el("theme").title=dark?"Switch to light theme":"Switch to dark theme";
  el("theme").setAttribute("aria-label",el("theme").title);
}
function changeTheme(){
  const dark=document.documentElement.classList.toggle("dark");
  localStorage.setItem("kd-theme",dark?"dark":"light");
  updateTheme();
}
function menu(show){
  document.body.classList.toggle("menu",show);
  document.querySelector(".shade").hidden=!show;
  el("menuButton").setAttribute("aria-expanded",String(show));
  el("workspace").inert=show;
  if(show) el("sidebar").querySelector("button").focus();
}
function chromeState(){
  el("companyName").textContent=STATE.company.name.split(" & ")[0];
  el("companyName").title=STATE.company.name;
  el("companyMark").textContent=initials(STATE.company.name);
  el("reset").hidden=!STATE.allow_reset;
  const count=STATE.proposals.filter(editable).length;
  el("queueCount").hidden=!count;
  el("queueCount").textContent=count;
  el("notifications").classList.toggle("dot",Boolean(count || outstanding().some(c=>c.days_remaining<=35)));
  document.querySelectorAll("nav a").forEach(a=>{
    if (a.hash==="#"+(route==="review"?"settlements":route)) a.setAttribute("aria-current","page");
    else a.removeAttribute("aria-current");
  });
}
function stat(label,value,note,symbol,color,href="") {
  const tag=href?"a":"div";
  const wave=color==="feature"?`<svg aria-hidden="true" class="weave" viewBox="0 0 210 150" preserveAspectRatio="none" fill="none" stroke="white" stroke-opacity=".22" stroke-width=".85">${Array.from({length:24},(_,i)=>`<path d="M${-10+i*2} 160 C 100 ${125-i*2} 116 ${207-i*5} 167 ${75+i*2} S 235 50 250 20"/>`).join("")}</svg>`:"";
  return `<${tag} class="stat ${color==="feature"?"feature":""}" ${href?`href="#${href}"`:""}>
    ${wave}<span class="row"><span class="tile ${color==="feature"?"":color}">${icon(symbol,19)}</span>${label}</span>
    <strong>${value}</strong><small>${note}</small>${href?`<span class="corner">${icon("arrow",15)}</span>`:""}</${tag}>`;
}
function overview(){
  const open=outstanding(), pending=waiting(), late=open.filter(c=>c.days_remaining<0);
  const soon=open.filter(c=>c.days_remaining>=0 && c.days_remaining<=35);
  const current=STATE.proposals.slice(0,5);
  const tb=STATE.trial_balance;
  return heading("Overview",STATE.company.name,demoButton()+newButton())+
    `<section class="stats" aria-label="Job work summary">
      ${stat("Material outstanding",inr(sum(open,c=>c.material_value)),kg(sum(open,c=>c.remaining_raw_kg))+" with "+qty(new Set(open.map(c=>c.karigar_id)).size,"karigar"),"box","feature","challans")}
      ${stat("Open challans",open.length,soon.length+" due within 35 days","file","blue","challans")}
      ${stat("Awaiting approval",pending.length,inr(sum(pending,p=>p.tax_tds?.net_payable_inr))+" payable","clock","orange","settlements/pending")}
      ${stat("Overdue returns",late.length,inr(sum(late,c=>c.material_value))+" in material","alert","rose","challans/overdue")}
    </section>
    <div class="dashboard">
      <div class="split">
        <section class="panel schedule">${panelTitle("Return schedule",showAll("challans"))}
          ${open.length?challanHead()+open.slice(0,5).map(c=>challanRow(c)).join(""):empty("All caught up","No materials are outstanding.")}
        </section>
        <section class="panel mix">
          ${panelTitle("Material mix",`<select aria-label="Group material by" onchange="mixMode=this.value;renderMix()"><option value="value">By value</option><option value="weight" ${mixMode==="weight"?"selected":""}>By weight</option></select>`)}
          <div class="ring" id="ring"></div><div class="legend" id="legend"></div>
        </section>
      </div>
      <section class="panel recent settlements">
        ${panelTitle(STATE.proposals.length>current.length?"Latest settlement outcomes":"Settlement outcomes",showAll("settlements"))}
        ${current.length?settlementRows(current,true):empty("No settlements yet","Start with a message, voice note, photo or PDF.",`<button class="link new" onclick="newSettlement()">Create settlement ${icon("arrow",16)}</button>`)}
      </section>
      <div class="booklink">${balanceLink(tb.balanced,"Trial balance","balanced")}${balanceLink(tb.mass_balance_summary_kg.reconciled,"Material","reconciled")}</div>
    </div>`;
}
function balanceLink(ok,label,status){
  return `<a href="#ledger" class="${ok?"":"bad"}">${icon(ok?"shield":"alert",16)}${label} ${ok?status:"mismatch"}</a>`;
}
function renderMix(){
  const names={"BOM-BRASS-VALVE":"Brass rods","BOM-POPLIN-60":"Cotton poplin","BOM-RAW-SILK":"Raw silk","BOM-COTTON-GREY":"Grey cotton","BOM-ZARI-SAREE":"Zari sarees"};
  const list=outstanding(), byValue=mixMode==="value";
  const groups=STATE.boms.map(b=>({
    name:names[b.id]||b.raw_material_name,
    total:sum(list.filter(c=>c.bom_id===b.id),c=>byValue?c.material_value:c.remaining_raw_kg)
  })).filter(g=>g.total>0).sort((a,b)=>b.total-a.total);
  const total=sum(groups,g=>g.total), fmt=byValue?inr:kg;
  const parts=[], rows=[];
  let offset=0;
  groups.forEach((g,i)=>{
    const fraction=100*g.total/total;
    const color=`var(--chart${1+i%5})`;
    const gap=groups.length>1?Math.min(.62,fraction*.12):0;
    parts.push(`<circle cx="60" cy="60" r="51" stroke="${color}" pathLength="100" stroke-dasharray="${fraction-gap} ${100-fraction+gap}" stroke-dashoffset="${-offset}" />`);
    rows.push(`<div><span class="row"><i class="key" style="background:${color}"></i>${esc(g.name)}</span><span><strong>${fmt(g.total)}</strong> <small>${Math.round(fraction)}%</small></span></div>`);
    offset+=fraction;
  });
  el("ring").innerHTML=`<svg viewBox="0 0 120 120" aria-hidden="true" stroke-width="15" fill="none"><circle stroke="var(--soft)" cx="60" cy="60" r="51"/>${parts.join("")}</svg><div class="ringcenter"><b>${groups.length}</b><small>Material types</small></div>`;
  el("legend").innerHTML=rows.join("") || "No open materials";
}
function challanHead(){
  return `<div class="listhead"><span>Karigar / Challan</span><span class="num weight">Open qty</span><span class="num">Value</span><span class="num">Return due</span></div>`;
}
function challanRow(c,full=false) {
  const name=party(c.karigar_id);
  const shortName=full?name:name.replace(/ (Pvt Ltd|Works|Unit)$/i,"");
  return `<button class="entry" onclick="showChallan(${STATE.challans.indexOf(c)})">
    <span class="record">${avatar(c.karigar_id,name)}<span style="min-width:0"><b title="${esc(name)}">${esc(shortName)}</b><small>${esc(c.challan_no)}${full?" · "+esc(c.lot_label):""}</small></span></span>
    <span class="num weight">${kg(c.remaining_raw_kg)}</span><span class="num amount">${inr(c.material_value)}</span>${deadline(c)}${icon("next",15)}</button>`;
}
function settlementOutcome(p){
  const m=p.mass_balance, e=p.extracted;
  switch(p.decision){
    case "NEEDS_CLARIFICATION":
      return [p.karigar_resolution?.matched_id?"Confirm the batch":"Confirm the karigar",
        p.reply_text.trim()?"Reply drafted":"Check the source"];
    case "HELD_BY_RULE":
      if(m?.process_loss_kg<0) return [`Check the ${kg(-m.process_loss_kg)} excess`,
        `${kg(m.finished_weight_kg+m.scrap_weight_kg)} against ${kg(m.raw_accounted_kg)} issued`];
      if(p.section_143?.status==="BREACHED") return ["Check the return deadline","Return window exceeded"];
      if(m?.excess_shrinkage_kg>0) return ["Check material loss",`${m.loss_pct}% loss · ${m.allowed_loss_pct}% allowed`];
      if(p.guard_verdict?.safe===false) return ["Check the draft reply","Reply blocked"];
      if(p.tax_tds?.taxable_labour_inr<=0) return ["Verify the bill total","Check quantity and rate"];
      return ["Review hold reasons","Posting paused"];
    case "BLOCKED_NEVER_OP": return ["Blocked by safeguards","No voucher created"];
    case "REJECTED": return ["Rejected by reviewer","No voucher created"];
    case "DUPLICATE_IGNORED": return ["Duplicate skipped",p.posted_voucher_no||"No new voucher"];
    case "AWAITING_APPROVAL": return [p.pricing_warnings.length?"Verify pricing":"Review against source",
      p.tax_tds?inr(p.tax_tds.net_payable_inr)+" proposed":"Check the figures"];
    case "APPROVED_AND_POSTED": break;
    default: return ["Review settlement",""];
  }
  const last=p.review_history.at(-1);
  const changes=last?.changes||{}, amount=changes.claimed_labour_total, count=changes.finished_qty;
  const note=m?`${m.loss_pct}% process loss`:"";
  if(amount?.after!=null) return [amount.before==null?"Bill total added":"Bill total corrected",
    (amount.before==null?"":inr(amount.before)+" → ")+inr(amount.after)];
  if(count?.after!=null) return ["Quantity corrected",
    `${count.before==null?"":count.before+" → "}${count.after} ${e.finished_unit||""}`.trim()];
  if(changes.labour_rate_per_unit?.after!=null) return ["Unit rate corrected",inr(e.labour_rate_per_unit)+" per unit"];
  if(changes.finished_weight_kg?.after!=null) return ["Weight corrected",kg(e.finished_weight_kg)];
  if(changes.scrap_weight_kg?.after!=null) return ["Scrap corrected",kg(e.scrap_weight_kg)];
  if(!last) return ["Approved without edits",e.claimed_labour_total!=null?inr(e.claimed_labour_total)+" before tax":note];
  if(last.previous_challan!==last.challan) return ["Batch confirmed",last.challan];
  return ["Approved after review",note];
}
function settlementRows(list,overview=false){
  const posted=list.filter(p=>p.decision==="APPROVED_AND_POSTED");
  const total=sum(posted,p=>p.tax_tds.net_payable_inr);
  const head=`<div class="listhead"><span>${overview?"Return / Source":"Karigar / Reference"}</span><span>Status</span><span>Result or next step</span><span class="num">Net posted</span></div>`;
  const footer=`<div class="outcome-total"><span>${posted.length} of ${list.length} posted</span><span>Net posted <strong>${money(total)}</strong></span></div>`;
  return head+list.map(p=>proposalRow(p,overview)).join("")+footer;
}
function proposalRow(p,overview) {
  const name=pName(p), posted=p.decision==="APPROVED_AND_POSTED";
  const lot=STATE.challans.find(c=>c.challan_no===p.challan_resolution?.matched_id)?.lot_label.split(" (")[0];
  const title=overview?(lot||p.extracted.challan_or_lot_mention||name):name;
  const ref=overview&&title!==name?name:pRef(p);
  const [result,detail]=settlementOutcome(p);
  return `<a class="entry" href="#review/${encodeURIComponent(p.proposal_id)}">
    <span class="record"><span class="avatar ${tone(p.karigar_resolution?.matched_id)}">${icon(p.input_format,18)}</span>
      <span><b>${esc(title)}</b><small>${formats[p.input_format]} · ${esc(ref)}</small></span></span>
    ${decisionPill(p.decision)}
    <span class="outcome"><b>${esc(result)}</b><small>${esc(detail)}</small></span>
    <span class="num amount">${posted?money(p.tax_tds.net_payable_inr)+"<small>"+esc(p.posted_voucher_no)+"</small>":"—"}</span>${icon("next",15)}</a>`;
}
function karigarRow(k){
  const cases=STATE.proposals.filter(p=>p.karigar_resolution?.matched_id===k.id);
  const posted=cases.filter(p=>p.decision==="APPROVED_AND_POSTED");
  const raw=sum(posted,p=>p.mass_balance.raw_accounted_kg), loss=sum(posted,p=>p.mass_balance.process_loss_kg);
  const amount=sum(outstanding().filter(c=>c.karigar_id===k.id),c=>c.material_value);
  return `<button class="entry" onclick="showParty(${STATE.karigars.indexOf(k)})"><span class="record">${avatar(k.id,k.legal_name)}<span style="min-width:0"><b>${esc(k.legal_name)}</b><small>${esc(k.trade_specialty)}</small></span></span>
    <span class="num" data-label="Posted">${posted.length}</span><span class="num" data-label="Held">${cases.filter(p=>p.decision==="HELD_BY_RULE").length}</span>
    <span class="num" data-label="Loss">${raw?(100*loss/raw).toFixed(2)+"%":"—"}</span>
    <span class="num amount" data-label="Material">${inr(amount)}</span>
    <span class="num" data-label="Net posted">${inr(sum(posted,p=>p.tax_tds.net_payable_inr))}</span></button>`;
}
const listConfig={
  settlements:["Settlements","Review incoming work and find posted vouchers.","Search by karigar, challan, bill or voucher"],
  challans:["Challans","Track material with each karigar and check return deadlines.","Search by karigar, challan or lot"],
  karigars:["Karigars","Compare open material, posted amounts and process loss by karigar.","Search by name or specialty"]
};
function listPage(param){
  const [title,note,placeholder]=listConfig[route];
  const filters=route==="settlements"?{"":"All statuses",...statuses}:route==="challans"?{"":"Open challans",overdue:"Overdue",soon:"Due within 35 days",closed:"Closed",all:"All challans"}:null;
  const selected=param==="pending"?"AWAITING_APPROVAL":param;
  const csv=route==="settlements"?`<button onclick="exportCSV()">${icon("download")}Export CSV</button>`:"";
  return heading(title,note,csv+newButton())+
    `<section class="panel ${route}"><div class="controls">
      <div class="search">${icon("search")}<input id="search" type="search" oninput="filterList()" aria-label="${placeholder}" placeholder="${placeholder}"></div>
      ${filters?`<select id="filter" aria-label="Filter by status" onchange="filterList()">${Object.entries(filters).map(([key,label])=>`<option value="${key}" ${key===selected?"selected":""}>${label}</option>`).join("")}</select>`:""}</div>
      <div id="records"></div></section>`;
}
function matches(q,...parts){return parts.join(" ").toLowerCase().includes(q)}
const findChallan=(c,q)=>matches(q,c.challan_no,c.lot_label,party(c.karigar_id));
const findSettlement=(p,q)=>matches(q,pName(p),pRef(p),p.source_name,p.proposal_id,p.posted_voucher_no,p.extracted.bill_number);
function filterList(){
  const q=el("search").value.toLowerCase().trim(), filter=el("filter")?.value;
  let html="";
  if (route==="settlements"){
    const list=STATE.proposals.filter(p=>(!filter || filter===p.decision)&&findSettlement(p,q));
    if (list.length) html=settlementRows(list);
    else if(!STATE.proposals.length) html=empty("No settlements yet","Submit a message or file, or explore a sample from the demo library.",demoButton());
  } else if(route==="challans"){
    const groups={"":outstanding(),overdue:outstanding().filter(c=>c.days_remaining<0),soon:outstanding().filter(c=>c.days_remaining>=0&&c.days_remaining<=35),closed:STATE.challans.filter(c=>c.status==="CLOSED"),all:STATE.challans};
    const list=groups[filter].filter(c=>findChallan(c,q));
    if(list.length) html=challanHead()+list.map(c=>challanRow(c,true)).join("");
  } else {
    const list=STATE.karigars.filter(k=>matches(q,k.legal_name,k.trade_specialty,...k.aliases));
    if(list.length) html=`<div class="listhead"><span>Karigar</span>${["Posted","Held","Loss","Open value","Net posted"].map(v=>`<span class="num">${v}</span>`).join("")}</div>`+list.map(karigarRow).join("");
  }
  el("records").innerHTML=html||noResults();
}
function ledger(){
  const t=STATE.trial_balance,m=t.mass_balance_summary_kg;
  const corrections=STATE.learned_corrections || [];
  return heading("Ledger","Posted vouchers, account balances and material reconciliation.",newButton())+
    `<section class="stats">
    ${stat("Vouchers posted",t.vouchers_posted,"View posted settlements","book","purple","settlements/APPROVED_AND_POSTED")}
    ${stat("Total debit",money(t.total_debit_inr),"Processing and tax","file","blue")}
    ${stat("Total credit",money(t.total_credit_inr),"Payables and adjustments","file","teal")}
    ${stat("Raw settled",kg(m.raw_settled_kg),m.reconciled?"Material reconciled":"Material mismatch","box",m.reconciled?"teal":"rose")}
    </section>
    <div id="proofPanel" class="stack"><section class="panel">${panelTitle("Trial balance",badge(t.balanced?"Balanced":"Unbalanced",t.balanced?"teal":"rose"))}
      <div class="horizontal"><table><thead><tr><th>Account</th><th class="num">Debit</th><th class="num">Credit</th></tr></thead><tbody>
      ${t.accounts.map(a=>`<tr><td>${esc(a.account)}</td><td class="num">${money(a.debit_inr)}</td><td class="num">${money(a.credit_inr)}</td></tr>`).join("")}
      <tr class="total"><td>Total</td><td class="num">${money(t.total_debit_inr)}</td><td class="num">${money(t.total_credit_inr)}</td></tr></tbody></table></div>
      <div class="controls"><small>Difference · ${t.difference_paise} paise</small></div>
    </section>
    <section class="panel">${panelTitle("Material balance",badge(m.reconciled?"Reconciled":"Mismatch",m.reconciled?"teal":"rose"))}
      <div class="panelbody">${kv("Raw material settled",kg(m.raw_settled_kg))}${kv("Finished goods",kg(m.buckets.FINISHED_GOODS_IN||0))}${kv("Scrap returned",kg(m.buckets.SCRAP_IN||0))}${kv("Process loss",kg(m.buckets.PROCESS_LOSS||0))}${kv("Total accounted for",kg(m.finished_plus_scrap_plus_loss_kg))}</div>
    </section>
    <section id="learnedCorrections" class="panel">${panelTitle("Learned corrections")}
      <div class="panelbody"><p>Approved corrections help flag repeat mistakes. New bills still need your approval.</p></div>
      ${corrections.length?`<div class="horizontal"><table>
        <thead><tr><th>Karigar</th><th>Field</th><th>Original reading</th><th>Approved value</th><th>Voucher</th></tr></thead>
        <tbody>${corrections.map(row=>`<tr>
          <td>${esc(party(row.karigar))}</td><td>${esc(row.field)}</td>
          <td>${esc(row.original)}</td><td>${esc(row.approved)}</td>
          <td><a href="#review/${encodeURIComponent(row.proposal)}">${esc(row.voucher)}</a></td>
        </tr>`).join("")}</tbody></table></div>
        <div class="controls"><small>Up to 50 recent corrections. Open a voucher to see its source and revision history.</small></div>`:
        '<div class="panelbody"><small>No approved corrections yet.</small></div>'}
    </section></div>`;
}
function modal(title,body) {
  menu(false);
  el("modalTitle").textContent=title;
  el("dialogbody").innerHTML=body;
  if (!el("modal").open) el("modal").showModal();
  el("modal").scrollTop=0;
}
const hit=(label,caption,handler)=>`<button class="hit" onclick="${handler}"><span>${esc(label)}<small>${esc(caption)}</small></span>${icon("next")}</button>`;
const hitParty=k=>hit(k.legal_name,k.trade_specialty,`showParty(${STATE.karigars.indexOf(k)})`);
const hitChallan=c=>hit(c.challan_no+" · "+party(c.karigar_id),c.lot_label+" · "+kg(c.remaining_raw_kg),`showChallan(${STATE.challans.indexOf(c)})`);
const hitSettlement=p=>hit(pName(p),pRef(p)+" · "+statuses[p.decision],`openReview(${STATE.proposals.indexOf(p)})`);
function showChallan(i){
  const c=STATE.challans[i];
  const records=STATE.proposals.filter(p=>p.challan_resolution?.matched_id===c.challan_no);
  modal(c.challan_no,`<div class="row">${deadline(c)} ${esc(c.status)}</div><p>${esc(c.lot_label)}</p>
    ${kv("Karigar",party(c.karigar_id))}${kv("Issued on",c.issue_date)}${kv("Issued material",kg(c.issued_raw_kg))}
    ${kv("Settled material",kg(c.settled_raw_kg))}${kv("Outstanding",kg(c.remaining_raw_kg))}${kv("Material value",money(c.material_value))}
    ${records.length?"<hr><h3>Related settlements</h3>"+records.map(hitSettlement).join(""):""}
    <div class="actions"><button onclick="showParty(${STATE.karigars.findIndex(k=>k.id===c.karigar_id)})">View karigar</button>${c.status!=="CLOSED"?newButton():""}</div>`);
}
function showParty(i){
  const k=STATE.karigars[i];
  const list=outstanding().filter(c=>c.karigar_id===k.id);
  const records=STATE.proposals.filter(p=>p.karigar_resolution?.matched_id===k.id);
  modal(k.legal_name,`<p>${esc(k.trade_specialty)}</p>${kv("Open material",kg(sum(list,c=>c.remaining_raw_kg)))}${kv("Material value",money(sum(list,c=>c.material_value)))}
    <hr><h3>Open challans</h3>${list.map(hitChallan).join("")||"<p>No open challans.</p>"}
    <hr><h3>Settlements</h3>${records.map(hitSettlement).join("")||"<p>No settlements yet.</p>"}`);
}
function showAlerts(){
  const due=outstanding().filter(c=>c.days_remaining<=35), queue=STATE.proposals.filter(editable);
  modal("Needs attention",`<h3>Return deadlines</h3>${due.map(c=>hit(party(c.karigar_id),c.challan_no+" · "+dueLabel(c.days_remaining),`showChallan(${STATE.challans.indexOf(c)})`)).join("")||"<p>Nothing due within 35 days.</p>"}
    <hr><h3>Settlement reviews</h3>${queue.map(hitSettlement).join("")||"<p>You're up to date.</p>"}`);
}
function showGuide(){
  modal("Quick guide",`<div class="guide">
    <section><h3>1. Check the challan</h3><p>A challan tracks the material sent to a karigar. Open a row to see what is still outstanding. The return schedule uses the book’s 365-day return window.</p></section>
    <section><h3>2. Submit a return</h3><p>Choose New settlement and add one message, voice note, photo or PDF. For examples, visit the demo library. Demo results appear in this book.</p></section>
    <section><h3>3. Check the figures</h3><p>Compare the source with the proposed batch, quantities and pay. Give a reason for any changes, then save and recalculate. Resolve any hold before posting.</p></section>
    <section><h3>4. Post to the ledger</h3><p>Choose Review &amp; approve, check the final amounts, then confirm. Approval records stock and a voucher. It does not transfer funds or send a message. Open a posted settlement to download its Tally XML.</p></section>
    </div><div class="actions">${demoButton()}${newButton()}</div>`);
}
function showSearch(){
  modal("Search workspace",`<div class="search">${icon("search")}<input type="search" id="query" aria-label="Search workspace" placeholder="Name, lot, challan, bill or voucher" oninput="searchAll()"></div><div id="results"></div>`);
  searchAll();
  el("query").focus();
}
function searchAll(){
  const q=el("query").value.trim().toLowerCase();
  const parties=STATE.karigars.filter(k=>matches(q,k.legal_name,k.trade_specialty,...k.aliases));
  const settlements=STATE.proposals.filter(p=>findSettlement(p,q));
  const challans=STATE.challans.filter(c=>findChallan(c,q));
  el("results").innerHTML=(settlements.length?"<h3>Settlements</h3>"+settlements.map(hitSettlement).join(""):"")+
    (parties.length?"<h3>Karigars</h3>"+parties.map(hitParty).join(""):"")+
    (challans.length?"<h3>Challans</h3>"+challans.map(hitChallan).join(""):"") || "<p>No records found.</p>";
}
function openReview(i){
  el("modal").close();
  location.hash="review/"+encodeURIComponent(STATE.proposals[i].proposal_id);
}
function renderPage(){
  if(!STATE) return;
  const key=location.hash.slice(1)||"overview";
  if (dirty && pageKey!==key && !confirm("Discard unsaved corrections?")){
    history.replaceState(null,"","#"+pageKey);
    return;
  }
  if (dirty && pageKey===key) return;
  menu(false);
  document.querySelectorAll("dialog[open]").forEach(d=>d.close());
  dirty=false;
  pageKey=key;
  const [section,param]=key.split("/");
  const sections={overview,review:()=>'<div id="activeProposalCard"></div>',ledger,demos:demoPage};
  route=Object.hasOwn(sections,section)||Object.hasOwn(listConfig,section)?section:"overview";
  ACTIVE_PROPOSAL=route==="review"?STATE.proposals.find(p=>encodeURIComponent(p.proposal_id)===param):null;
  el("page").innerHTML=Object.hasOwn(listConfig,route)?listPage(param):sections[route]();
  if(route==="overview") renderMix();
  if(route==="review") renderActiveProposal();
  if(route==="demos") renderCases();
  if(Object.hasOwn(listConfig,route)) filterList();
  chromeState();
  busy(BUSY);
  document.title=(document.querySelector("h1")?.textContent||"Workspace")+" · KarigarDesk";
  window.scrollTo(0,0);
}
async function init(){
  updateTheme();
  el("today").append(new Date().toLocaleDateString("en-IN",{weekday:"short",day:"numeric",month:"short",year:"numeric",timeZone:"Asia/Kolkata"}));
  try {
    STATE=await request("/api/state");
    renderPage();
    if(sessionStorage.getItem("job")) runJob();
  } catch(error){
    el("page").innerHTML=empty("Unable to load the workspace",esc(error.message),'<button onclick="location.reload()">Try again</button>');
    console.error(error);
  }
}
window.addEventListener("hashchange",renderPage);
window.addEventListener("beforeunload",e=>{if(dirty){e.preventDefault();e.returnValue=true}});
window.addEventListener("keydown",e=>{
  if(e.key==="Escape"){
    const dialog=document.querySelector("dialog[open]");
    if(dialog){e.preventDefault(); dialog.close()}
    else menu(false);
  }
  if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==="k"&&STATE&&!el("submission").open){
    e.preventDefault(); showSearch();
  }
});
document.addEventListener("click",e=>{
  if (e.target.closest(".skip")) {e.preventDefault();el("main").focus();return}
  if (e.target.closest("nav a,.brand,#dialogbody a.btn")) { menu(false); el("modal").close(); }
});
window.matchMedia("(max-width:1020px)").addEventListener("change",()=>menu(false));
el("notice").onclick=()=>el("notice").hidden=true;
window.addEventListener("DOMContentLoaded",init);
