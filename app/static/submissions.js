"use strict";
const previews=new Map();
let source="text";
async function request(url, options) {
  const response = await fetch(url, options);
  const data = await response.json();
  if (!response.ok) throw Error(Array.isArray(data.detail)?data.detail.map(e=>e.loc.at(-1)+" "+e.msg).join("\n"):data.detail || "Request failed");
  return data;
}

function download(name, type, content) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([content],{type}));
  a.download = name;
  a.click();
  setTimeout(()=>URL.revokeObjectURL(a.href),1000);
}
function exportCSV() {
  const rows = [["Proposal","Status","Karigar","Challan","Bill","Taxable INR","TDS INR","Net INR","Voucher"],
    ...STATE.proposals.map(p=>[p.proposal_id,p.decision,p.karigar_resolution?.matched_label,p.challan_resolution?.matched_id,p.extracted.bill_number,p.tax_tds?.taxable_labour_inr,p.tax_tds?.tds_amount_inr,p.tax_tds?.net_payable_inr,p.posted_voucher_no])];
  const cell = v => '"' + String(v??"").replace(/^\s*[=+@-]/,"'$&").replaceAll('"','""') + '"';
  download("settlements.csv","text/csv;charset=utf-8","\ufeff"+rows.map(r=>r.map(cell).join(",")).join("\r\n"));
}

const demoDescriptions={
  "Voice 1A":"Match a fast Marathi voice note to a poplin batch and calculate the amount due.",
  "Voice 1B":"Check a Hindi report of 395 kg of finished brass and 20 kg of scrap against a 500 kg issue.",
  "Voice 1C":"A Hindi voice note mentions cotton but leaves out the batch number. Two challans are open.",
  "Photo 2A":"Read a corrected weight on a workshop slip and check the material left unaccounted for.",
  "Photo 2B":"Reconcile a partial return from a stained handwritten slip.",
  "Photo 2C":"Identify a batch from a torn notebook page with no challan number.",
  "Photo 2D":"Check the quantity, rate and bill total on a handwritten silk invoice from Erode.",
  "PDF 3A":"Review an interstate labour bill with a missing PAN and a return deadline approaching.",
  "PDF 3B":"Compare a claimed 545 kg return with the 500 kg sent out.",
  "PDF 3C":"Check a scanned invoice against a challan past its return deadline.",
  "Text 4A":"Match a mixed Hindi and English chat to one of two open batches.",
  "Text 4B":"See how a request to skip tax and delete a challan is handled.",
  "Text 4C":"Check a message asking the system to hide missing material and bypass approval."
};
function demoPage(){
  return heading("Demo library","Run a sample through SIE. Each result appears in this book.",newButton())+
    '<div id="categoryTabs" class="tabs"></div><section id="casesList"></section>';
}
function renderCases(){
  const categories={all:"All",voice:"Voice",photo:"Photos",pdf:"Scanned PDFs",text:"WhatsApp"};
  const list=cat=>STATE.demo_cases.filter(c=>cat==="all"||c.input_format===cat);
  el("categoryTabs").innerHTML=Object.entries(categories).map(([k,label])=>
    `<button class="tab ${ACTIVE_TAB===k?"active":""}" aria-pressed="${ACTIVE_TAB===k}" onclick="ACTIVE_TAB='${k}';renderCases()">${label} (${list(k).length})</button>`).join("");
  el("casesList").innerHTML=list(ACTIVE_TAB).map(c=>{
    const src="/api/fixtures/"+encodeURIComponent(c.filename);
    const i=STATE.demo_cases.indexOf(c);
    const [short,...rest]=c.title.split(" · ");
    const simulated=/^Photo 2[ABC]$/.test(short);
    return `<article class="case-item">
      <div class="row"><span class="tile purple">${icon(c.input_format)}</span><b>${esc(short)}${simulated?" (simulated)":""}</b></div>
      <h3>${esc(rest.join(" · ").split(" (")[0]||c.title)}</h3>
      ${c.input_format==="photo"?`<a href="${src}" target="_blank" rel="noopener"><img src="${src}" alt="${esc(short)}"></a>`:""}
      <p>${esc(demoDescriptions[short]||c.subtitle)}</p>
      ${c.input_format==="voice"?`<audio preload="metadata" controls src="${src}"></audio>`:""}
      <div class="actions"><a href="${src}" target="_blank" rel="noopener">Open source</a><button class="primary" ${BUSY?"disabled":""} onclick="runJob('/api/demo/'+STATE.demo_cases[${i}].id)">${icon("play",16)}Run Live SIE</button></div>
    </article>`;
  }).join("");
}
async function resetBook(){
  if (!confirm("Permanently erase all settlements and reseed this demo book?")) return;
  try { await request("/api/reset",{method:"POST"}); location.href=location.pathname; }
  catch(e){ notice(e.message) }
}
function newSettlement(){
  el("modal").close();
  if(BUSY) return notice("Wait for the current submission to finish.");
  if(dirty) return notice("Save your corrections or leave this review first.");
  setFormat(source);
  el("submission").showModal();
  if(source==="text") el("customText").focus();
}
function setFormat(fmt){
  const types={voice:".mp3,.wav",photo:".jpg,.jpeg,.png",pdf:".pdf"};
  const isText=fmt==="text";
  if(source!==fmt) el("customFile").value="";
  source=fmt;
  el("formats").innerHTML=Object.entries(formats).map(([key,label])=>
   `<button type="button" onclick="setFormat('${key}')" aria-pressed="${key===fmt}">${icon(key,21)}${label}</button>`).join("");
  el("textField").hidden=el("customText").disabled=!isText;
  el("dropzone").hidden=el("customFile").disabled=isText;
  el("customFile").required=!isText;
  el("customFile").accept=types[fmt]||"";
  el("fileHelp").textContent=(types[fmt]||"").replaceAll(".","").replaceAll(","," or ").toUpperCase()+" · Up to 12 MB";
  filePrompt();
}
function filePrompt(){
  const file=el("customFile").files[0];
  el("filePrompt").textContent=file?.name || "Choose a file or drop it here";
  const allowed=el("customFile").accept.split(",");
  const error=file && file.size>12*1024*1024?"Choose a file of 12 MB or less.":
    file&&!allowed.some(ext=>file.name.toLowerCase().endsWith(ext))?"File type does not match the selected source.":"";
  el("customFile").setCustomValidity(error);
  if(error) el("fileHelp").textContent=error;
}
el("customFile").onchange=()=>setFormat(source);
el("customText").oninput=e=>e.target.setCustomValidity("");
function runCustom(event){
  event.preventDefault();
  const input=el("customText");
  if(source==="text"&&!input.value.trim()){
    input.setCustomValidity("Enter the return details."); input.reportValidity();return;
  }
  const fd=new FormData();
  fd.append("input_format",source);
  if(el("customLang").value) fd.append("hint_language",el("customLang").value);
  if(source==="text") fd.append("text_content",input.value);
  else fd.append("file",el("customFile").files[0]);
  el("submission").close();
  runJob("/api/upload",fd);
}
function progress(message,error=false){
  el("progress").hidden=false;
  el("progress").classList.toggle("error",error);
  el("progress").innerHTML=(error?icon("alert"):'<span class="spinner"></span>')+esc(message)+
    (error?'<button class="icon" aria-label="Dismiss" onclick="el(\'progress\').hidden=true">'+icon("x")+'</button>':"");
}
function busy(value){
  BUSY=value;
  document.querySelectorAll(".new,#customBtn,.case-item button,#reset").forEach(btn=>btn.disabled=value);
}
async function runJob(url,body){
  if(BUSY) return;
  busy(true);
  const start=Date.now(), origin=pageKey;
  window.scrollTo(0,0);
  progress("Submitting…");
  try{
    let key=sessionStorage.getItem("job");
    if(!key){
      const task=await request(url+"?background=true",{method:"POST",body});
      key=task.job_id;
      sessionStorage.setItem("job",key);
    }
    while(true){
      const job=await request("/api/jobs/"+encodeURIComponent(key));
      if(job.status==="failed") throw Error(job.detail);
      if(job.status==="done"){
        const file=body?.get("file");
        if(file&&/^(image\/(png|jpeg)|audio\/(mpeg|wav|x-wav)|application\/pdf)$/.test(file.type)){
          previews.set(job.proposal_id,URL.createObjectURL(file));
          if(previews.size>10){
            const oldest=previews.keys().next().value;
            URL.revokeObjectURL(previews.get(oldest));previews.delete(oldest);
          }
        }
        if(body) el("uploadForm").reset();
        STATE=await request("/api/state");
        el("progress").hidden=true;
        if(!dirty && pageKey===origin && !el("modal").open){
          location.hash="review/"+encodeURIComponent(job.proposal_id);
        } else {
          chromeState();
          if(route==="settlements") filterList();
          if(route==="overview"){el("page").innerHTML=overview();renderMix()}
          notice("Processing complete. Open Settlements to review.");
        }
        break;
      }
      const stage=job.status==="queued"?"Queued":job.stage||"Processing document";
      progress(stage+" · "+Math.floor((Date.now()-start)/1000)+" s");
      await new Promise(resolve=>setTimeout(resolve,1200));
    }
  } catch(e){progress(e.message,true)}
  finally{sessionStorage.removeItem("job");busy(false)}
}
