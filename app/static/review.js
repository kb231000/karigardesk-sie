"use strict";
function paymentBreakdown(t) {
  if (!t) return "";
  const amounts = [
    ["Labour",t.taxable_labour_inr],
    ["GST ("+t.gst_rate_pct+"%)",t.cgst_inr+t.sgst_inr+t.igst_inr],
    ["Rounding",t.round_off_inr],
    ["Gross bill",t.gross_bill_inr],
    ["TDS ("+t.tds_rate_pct+"%)",-t.tds_amount_inr],
    ["Net payable",t.net_payable_inr]
  ];
  return `<table class="breakdown"><tbody>${amounts.map(([name,amount])=>
    `<tr><td>${name}</td><td class="num">${money(amount || 0)}</td></tr>`).join("")}</tbody></table>`;
}


function sourcePanel(p){
  const fixture=STATE.demo_cases.find(c=>c.filename===p.source_name && p.is_fixture);
  const url=fixture?"/api/fixtures/"+encodeURIComponent(fixture.filename):previews.get(p.proposal_id);
  let media="";
  if(url && p.input_format==="photo") media=`<a href="${url}" target="_blank" rel="noopener"><img src="${url}" alt="Open original slip"></a>`;
  if(url && p.input_format==="voice") media=`<audio controls src="${url}"></audio>`;
  if(url && p.input_format==="pdf") media=`<a href="${url}" target="_blank" rel="noopener">Open original PDF ${icon("arrow",16)}</a>`;
  return `<section class="panel">${panelTitle("Source",`<span class="muted">${icon(p.input_format,16)} ${formats[p.input_format]}</span>`)}
    <div class="panelbody"><div class="media">${media}</div>
    <div class="source">${esc(p.extracted.raw_text||"No text extracted.")}</div></div></section>`;
}
function fieldsPanel(p){
  const e=p.extracted, canEdit=editable(p);
  if(!canEdit&&!p.tax_tds) return "";
  const options=outstanding();
  const ch=p.challan_resolution?.matched_id;
  const fields=[
    ["finished_qty","Finished quantity"],["finished_weight_kg","Finished weight (kg)"],
    ["scrap_weight_kg","Scrap (kg)"],["labour_rate_per_unit","Rate per unit (₹)"],
    ["claimed_labour_total","Pre-tax bill total (₹)"],["gst_rate","GST (%)"]
  ];
  const open=p.decision==="NEEDS_CLARIFICATION" || p.decision==="HELD_BY_RULE";
  const editableFields=`<form id="edit" ${open?"":"hidden"} oninput="dirty=true;syncApproval()" onsubmit="submitEdit(event)">
    <label>Challan<select required name="challan_no"><option value="">Choose confirmed batch</option>
      ${options.map(c=>`<option value="${esc(c.challan_no)}" ${ch===c.challan_no?"selected":""}>${esc(c.challan_no)} · ${esc(party(c.karigar_id))} · ${esc(c.lot_label)} · ${c.remaining_raw_kg} kg</option>`).join("")}
    </select></label>
    <div class="fields">${fields.map(([key,name])=>`<label>${name}<input type="number" step="any" min="0" name="${key}" value="${esc(e[key])}" ${key==="scrap_weight_kg"?"required":""} placeholder="—"></label>`).join("")}</div>
    <small>Entered weight takes priority over estimated weight. A bill total takes priority over quantity × rate.</small>
    <label>Return scope<select name="return_scope"><option value="partial">Partial return</option><option value="full" ${e.return_scope==="full"?"selected":""}>Full lot</option></select></label>
    <label>Reason for change<input name="reason" required minlength="3" maxlength="300" placeholder="e.g. Batch confirmed by phone"></label>
    <div class="actions"><button type="button" class="link" onclick="discard()">Discard changes</button><button>Save &amp; recalculate</button></div>
  </form>`;
  const toggle=canEdit?'<button id="editToggle" class="link" aria-controls="edit" onclick="toggleEdit()">Edit details</button>':"";
  return `<section class="panel">${panelTitle("Settlement details",open?"":toggle)}
    <div class="panelbody">
      <div id="summary" ${canEdit&&open?"hidden":""}>
        ${kv("Challan",ch||"Unconfirmed")}
        ${fields.map(([key,name])=>kv(name,e[key]??"—")).join("")}
        ${kv("Return scope",e.return_scope==="full"?"Full lot":"Partial return")}
        <small>Revision ${p.revision}</small>
      </div>
      ${canEdit?editableFields:""}
    </div></section>`;
}
function toggleEdit(){
  const form=el("edit");
  if(!form.hidden) return discard();
  form.hidden=false;
  el("summary").hidden=true;
  el("editToggle").hidden=true;
  form.querySelector("select").focus();
}
function reviewIntro(p){
  if(p.decision==="HELD_BY_RULE"){
    const reason=p.decision_reasons.filter(r=>/HOLD|blocked|verify/i.test(r)).join(" ");
    return `<div class="decision-intro callout rose"><b>Posting is on hold</b>${esc(reason||p.decision_reasons[0])}</div>`;
  }
  if(p.decision==="NEEDS_CLARIFICATION"){
    return '<div class="decision-intro callout orange"><b>Confirm the batch</b>Check the source, choose the correct challan and save the updated figures.</div>';
  }
  if(p.decision==="APPROVED_AND_POSTED"){
    return '<div class="decision-intro callout teal">Voucher posted. <a href="#ledger">View ledger</a></div>';
  }
  return "";
}
function paymentPanel(p){
  const e=p.extracted,t=p.tax_tds;
  const bom=STATE.boms.find(b=>b.id===STATE.challans.find(c=>c.challan_no===p.challan_resolution?.matched_id)?.bom_id);
  const amountSource=e.claimed_labour_total?"Pre-tax bill total":e.labour_rate_per_unit?"Quantity × unit rate":bom?"Quantity × default rate of "+money(bom.default_labour_rate):"Choose a challan";
  const awaiting=p.decision==="AWAITING_APPROVAL";
  const rejectable=["AWAITING_APPROVAL","HELD_BY_RULE","NEEDS_CLARIFICATION"].includes(p.decision);

  return `<section class="panel verify">
    ${t?`<div class="tally">Net payable<strong>${money(t.net_payable_inr)}</strong></div>`:panelTitle("Decision")}
    <div class="panelbody">
      ${t?paymentBreakdown(t)+`<small>Calculated from · ${esc(amountSource)}</small>`:""}
      <div id="stale" class="callout orange" hidden>Unsaved changes. Recalculate to refresh these figures.</div>

      ${["BLOCKED_NEVER_OP","REJECTED","DUPLICATE_IGNORED"].includes(p.decision)?p.decision_reasons.map(r=>`<p class="reason">${esc(r)}</p>`).join(""):""}
      ${p.pricing_warnings.length?`<div class="callout orange">
        ${p.pricing_warnings.map(w=>`<p class="warntext">${esc(w)}</p>`).join("")}
        ${awaiting?'<label class="checkline"><input type="checkbox" id="confirmPricing" onchange="syncApproval()">I verified these amounts against the source.</label>':""}
        ${p.pricing_confirmed?"Verified on approval.":""}</div>`:""}
      ${awaiting?'<p class="confirmNote">Approval posts a voucher and updates stock. No payment is sent.</p>':""}
      <div class="actions">
        ${rejectable?'<button class="danger" onclick="action(\'reject\')">Reject</button>':""}
        ${awaiting?`<button class="approve" id="approve" aria-haspopup="dialog" onclick="reviewApproval()">${icon("check")}Review &amp; approve</button>`:""}
        ${p.tally_xml?`<button class="primary" onclick="download(ACTIVE_PROPOSAL.posted_voucher_no+'.xml','application/xml',ACTIVE_PROPOSAL.tally_xml)">${icon("download")}Download Tally XML</button>`:""}
      </div>
      <p id="reviewError" role="alert"></p>
    </div></section>`;
}
function materialPanel(p){
  const m=p.mass_balance, section=p.section_143;
  if(!m)return "";
  const ok=m.within_tolerance&&m.reconciled;
  return `<section class="panel">${panelTitle("Material check",badge(ok?"Within limits":"Review required",ok?"teal":"rose"))}
    <div class="panelbody">
    ${kv("Raw material",kg(m.raw_accounted_kg))}${kv("Finished goods",kg(m.finished_weight_kg))}${kv("Scrap returned",kg(m.scrap_weight_kg))}
    ${kv("Process loss",kg(m.process_loss_kg)+" · "+m.loss_pct+"%")}${kv("Allowed loss",m.allowed_loss_pct+"%")}
    ${kv("Excess shrinkage",kg(m.excess_shrinkage_kg)+" · "+money(m.material_exposure_inr))}
    ${section?kv("Return window",section.days_elapsed+" / 365 days"):""}
    ${section&&section.status!=="OK"?`<div class="callout ${section.status==="BREACHED"?"rose":"orange"}">${esc(section.note)}</div>`:""}
    </div></section>`;
}
function candidate(title,r){
  if(!r) return "";
  return `<h3>${title} · ${esc(r.status)}</h3><p>${esc(r.reason)}</p>
    ${kv("Confidence / margin",r.confidence.toFixed(2)+" / "+r.margin.toFixed(2))}
    ${r.candidates.map(c=>`<div class="kv"><span>${esc(c.label)}<small>Fuzzy ${c.fuzzy_score.toFixed(2)} · Rerank ${c.rerank_score.toFixed(2)} · Dense ${c.embed_score.toFixed(2)} · Sparse ${c.sparse_score.toFixed(2)}</small></span><b>${c.combined_score.toFixed(2)}</b></div>`).join("")}`;
}
function auditPanel(p){
  return `<section class="panel">
    ${p.review_history.length?`<details><summary>Correction history (${p.review_history.length})</summary>
      ${p.review_history.slice().reverse().map(h=>`<h3>${esc(h.reason)}</h3><small>${esc(new Date(h.at).toLocaleString("en-IN"))}</small>${kv("Challan", (h.previous_challan||"—")+" → "+h.challan)}
        ${Object.entries(h.changes).map(([k,v])=>kv(k.replaceAll("_"," "), (v.before??"—")+" → "+(v.after??"—"))).join("")}`).join("")}</details>`:""}
    ${p.proposed_legs.length?`<details><summary>Journal entries</summary><div class="horizontal"><table><thead><tr><th>Account</th><th class="num">Debit</th><th class="num">Credit</th></tr></thead><tbody>
      ${p.proposed_legs.map(l=>`<tr><td>${esc(l.account)}</td><td class="num">${l.debit_inr?money(l.debit_inr):"—"}</td><td class="num">${l.credit_inr?money(l.credit_inr):"—"}</td></tr>`).join("")}</tbody></table></div></details>`:""}
    <details><summary>Decision and matching details</summary>
      ${p.decision_reasons.map(r=>`<p>${esc(r)}</p>`).join("")}
      ${candidate("Karigar",p.karigar_resolution)}${candidate("Challan",p.challan_resolution)}
    </details>
    <details><summary>Reply draft · ${esc(p.reply_language)}</summary>
      <div class="source">${esc(p.reply_text||"No current reply draft.")}</div>
      ${p.input_guard_verdict?kv("Input guard",p.input_guard_verdict.label):""}
      ${p.guard_verdict?kv("Reply guard",p.guard_verdict.label):""}
    </details>
    <details><summary>Processing steps (${p.sie_trace.length})</summary>
    ${p.sie_trace.map(s=>`<div class="kv"><div><b>${esc(s.stage.replaceAll("_"," "))}</b><small>${esc(s.model)}</small><p>${esc(s.summary)}</p></div><small>${s.latency_ms} ms</small></div>`).join("")}</details>
    <details><summary>Settlement JSON</summary><pre>${esc(JSON.stringify(p,null,2))}</pre></details>
    ${p.tally_xml?`<details><summary>Tally XML preview</summary><pre>${esc(p.tally_xml)}</pre></details>`:""}
  </section>`;
}
function renderActiveProposal(){
  dirty=false;
  const p=ACTIVE_PROPOSAL;
  if(!p) {
    el("activeProposalCard").innerHTML=empty("Settlement unavailable","Choose another record to review.",showAll("settlements"));
    return;
  }
  el("activeProposalCard").innerHTML=`<div class="reviewtop"><a class="btn link" href="#settlements">${icon("back",16)}Settlements</a>${decisionPill(p.decision)}</div>
    ${heading(pName(p),[p.proposal_id,p.challan_resolution?.matched_id,p.posted_voucher_no].filter(Boolean).join(" · "),newButton())}
    ${reviewIntro(p)}
    ${p.review_hints?.length?`<div class="decision-intro callout orange" id="pastCorrections"><b>Past corrections</b>${p.review_hints.map(h=>`<p>${esc(h)}</p>`).join("")}</div>`:""}
    <div class="reviewgrid">
      <div class="stack">${sourcePanel(p)}${fieldsPanel(p)}${auditPanel(p)}</div>
      <div class="stack reviewside">${paymentPanel(p)}${materialPanel(p)}</div>
    </div>`;
  syncApproval();
}
function discard(){
  if(!dirty||confirm("Discard unsaved corrections?")) renderActiveProposal();
}
function syncApproval() {
  if (el("stale")) el("stale").hidden = !dirty;
  const btn = el("approve");
  if (btn) btn.disabled = dirty || el("confirmPricing")?.checked === false;
  if (document.querySelector(".new")) document.querySelector(".new").disabled=dirty||BUSY;
}

function reviewApproval(){
  const p=ACTIVE_PROPOSAL;
  if(!p || p.decision!=="AWAITING_APPROVAL" || dirty || el("approve")?.disabled) return;
  const t=p.tax_tds, m=p.mass_balance, e=p.extracted, revision=p.revision;
  const ch=STATE.challans.find(c=>c.challan_no===pRef(p));
  const bom=STATE.boms.find(b=>b.id===ch?.bom_id);
  const rate=e.labour_rate_per_unit ?? bom?.default_labour_rate;
  const pricing=e.claimed_labour_total ? "Bill total" :
    (e.labour_rate_per_unit?"Unit rate ":"Default rate ")+money(rate);
  modal("Final approval",`<form id="finalApproval">
    <h3>${esc(pName(p))}</h3><small>${esc(pRef(p))} · ${esc(ch?.lot_label)} · Revision ${revision}</small>
    <hr>
    ${e.bill_number?kv("Bill number",e.bill_number):""}
    ${e.finished_qty!=null?kv("Finished quantity",e.finished_qty+" "+(e.finished_unit||bom?.finished_unit||"")):""}
    ${kv("Finished goods / scrap",kg(m.finished_weight_kg)+" / "+kg(m.scrap_weight_kg))}
    ${kv("Process loss",kg(m.process_loss_kg)+" ("+m.loss_pct+"%)")}
    ${kv(pricing+" before GST",money(t.taxable_labour_inr))}
    ${kv("GST / TDS withheld",money(t.cgst_inr+t.sgst_inr+t.igst_inr)+" / "+money(t.tds_amount_inr))}
    ${kv("Gross bill after rounding",money(t.gross_bill_inr))}
    <div class="approvalNet">Net payable <strong>${money(t.net_payable_inr)}</strong></div>
    ${[...(p.review_hints||[]),...p.pricing_warnings].map(h=>`<p class="warntext">${esc(h)}</p>`).join("")}
    <p>This posts one voucher and updates stock. No payment or message will be sent.</p>
    <label class="checkline"><input type="checkbox" id="verifiedSource" required>I checked the batch and figures against the source.</label>
    <div class="actions"><button id="backToReview" type="button">Back to review</button>
      <button class="approve" id="confirmPost" disabled>Approve &amp; post</button></div>
  </form>`);
  el("backToReview").onclick=()=>el("modal").close();
  el("verifiedSource").onchange=event=>el("confirmPost").disabled=!event.target.checked;
  el("finalApproval").onsubmit=event=>{
    event.preventDefault();
    if(!el("modal").open || !el("verifiedSource").checked || el("confirmPost").disabled) return;
    el("confirmPost").disabled=true;
    el("modal").close();
    if(p!==ACTIVE_PROPOSAL || p.revision!==revision || dirty || el("approve")?.disabled)
      return notice("The settlement changed. Review it again.");
    action("approve");
  };
}

async function action(name,body){
  const p=ACTIVE_PROPOSAL, card=el("activeProposalCard");
  if(card.getAttribute("aria-busy")==="true")return;
  if(name==="reject"&&!confirm("Reject this settlement?"))return;
  const pricing=!!el("confirmPricing")?.checked;
  const opts={method:"POST"};
  if(body)Object.assign(opts,{headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
  card.setAttribute("aria-busy","true");
  card.inert=true;
  try {
    const data=await request(`/api/proposals/${encodeURIComponent(p.proposal_id)}/${name}?revision=${p.revision}&confirm_pricing=${pricing}`,opts);
    STATE=data.state;
    if(ACTIVE_PROPOSAL===p){
      ACTIVE_PROPOSAL=data.proposal;
      renderActiveProposal();
      if(name==="review")document.querySelector(".decision-intro,.verify").scrollIntoView({block:"nearest"});
      else window.scrollTo(0,0);
    }
    chromeState();
    notice(({review:"Changes saved. Check the recalculated figures.",approve:"Voucher posted to the ledger.",reject:"Settlement rejected."})[name]);
  } catch(e) {
    if(ACTIVE_PROPOSAL===p) {
      el("reviewError").textContent=e.message;
      el("reviewError").scrollIntoView({block:"nearest"});
    } else notice(e.message);
  } finally { card.inert=false;card.removeAttribute("aria-busy") }
}
function submitEdit(event) {
  event.preventDefault();
  const body = Object.fromEntries(new FormData(event.target));
  for (const key of Object.keys(body)) {
    if (!["reason","challan_no","return_scope"].includes(key)) body[key] = body[key]===""?null:Number(body[key]);
  }
  body.revision = ACTIVE_PROPOSAL.revision;
  const previous=ACTIVE_PROPOSAL.karigar_resolution?.matched_id;
  const chosen=STATE.challans.find(c=>c.challan_no===body.challan_no);
  if(previous && chosen && chosen.karigar_id!==previous){
    if(!confirm(`Change karigar from ${party(previous)} to ${party(chosen.karigar_id)}? Verify the source before saving.`))return;
    body.confirm_karigar_change=true;
  }
  action("review",body);
}
