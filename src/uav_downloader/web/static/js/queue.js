"use strict";
// ---- Google Drive folder for automatic exports ----
// Kept as the text the server is sent (driveTarget in pikpak.js); "" is the server's default folder.
function driveFolderPath(target) {
  const found = /^\{([^}]+)\}\//.exec(target);
  if (!found) return drivePath(target);
  const [above, ...below] = target.slice(found[0].length).split("//"), path = drivePath(above);
  if (path.length) path[path.length - 1].id = found[1];
  return path.concat(drivePath(below.join("/")));
}
function driveFolderName(target) {
  return target ? target.replace(/^\{[^}]+\}\//, "").split("/").filter(p => p.trim()).join("/") || "My Drive" : "";
}
// Makes btn the folder choice of the export menu sel; hides it (or wrap) while Drive is not chosen.
function driveFolderButton(btn, sel, wrap, target, onPick) {
  const show = () => {
    const name = driveFolderName(btn.dataset.folder);
    btn.textContent = wrap === btn ? "Drive folder: " + (name || "default") : name || "Default folder"; // no label beside it
    btn.title = (name ? "Google Drive: " + name : "The server's default Google Drive folder") + ". Actress folders are kept inside it.";
    btn.setAttribute("aria-label", "Google Drive folder: " + (name || "default") + ". Choose another");
    wrap.hidden = !/^(gdrive|both)/.test(sel.value);
  };
  btn.dataset.folder = target || "";
  sel.addEventListener("change", show);
  btn.onclick = async () => {
    const now = btn.dataset.folder;
    const to = await chooseDriveFolder({title: "Choose a Google Drive folder", okText: "Use this folder", what: "For new videos, sent when they are ready. Actress folders are kept inside it.", start: now ? driveFolderPath(now) : null});
    if (!to) return;
    btn.dataset.folder = to.folder; show();
    if (onPick) onPick();
  };
  show();
}
// Names of the steps a download goes through, taken from the Add form's own menus.
function optionText(id, value) {
  const el = $(id), opt = Array.from((el && el.options) || []).find(o => o.value === value);
  return opt ? opt.textContent : value;
}
function jobSteps(job) {
  const picked = key => job[key] && job[key] !== "none" ? job[key] : "";
  const steps = [["Download", 0]];
  if (picked("subtitle_mode")) steps.push([optionText("subtitle_mode", job.subtitle_mode) + " subtitles", 1]);
  if (picked("auto_enhance")) steps.push([optionText("auto_enhance", job.auto_enhance), 2]);
  if (picked("auto_mux")) steps.push([optionText("auto_mux", job.auto_mux), 2]);
  if (picked("auto_export")) steps.push([optionText("auto_export", job.auto_export) + (job.export_folder ? ": " + driveFolderName(job.export_folder) : ""), 2]);
  return steps;
}
// The queue only knows its own two steps; enhance, mux and upload report on the Tasks page.
function jobStepRow(job, subFailed) {
  const steps = jobSteps(job);
  if (steps.length < 2) return null;
  const now = job.status === "running" ? (job.unit === "subtitle" ? 1 : 0) : -1;
  const row = node("div", undefined, "steps");
  for (const [text, stage] of steps) {
    const done = stage < 2 && (job.status === "completed" || (now === 1 && stage === 0));
    const state = stage === now ? " now" : done ? (stage === 1 && subFailed ? " bad" : " done") : "";
    const chip = node("span", text, "step" + state);
    if (stage === 2) chip.title = "Follow this step on the Tasks page";
    row.append(chip);
  }
  return row;
}
function render(data) {
  const view=JSON.stringify(data);
  if(view===lastView)return;
  if($("dl-badge")){const n=(data.jobs||[]).filter(j=>j.status==="running"||j.status==="pending"||j.status==="cancelling").length;$("dl-badge").textContent=String(n);$("dl-badge").hidden=!n;}
  $("halted").hidden=!data.halted;
  if($("disk-wait")){const dw=data.disk_wait;$("disk-wait").hidden=!dw;if(dw&&$("disk-wait-text")){const gb=b=>(Number(b)/1073741824).toFixed(1);$("disk-wait-text").textContent=`Low disk space: ${gb(dw.free_bytes)} GB free, below the ${gb(dw.floor_bytes)} GB floor. New downloads are on hold and start again on their own once space is freed.`;}}
  const container=$("jobs"), fragment=document.createDocumentFragment();
  const openLogs=new Set(), active=document.activeElement;
  let focusedJob=null, focusedControl=null;
  for(const card of container.querySelectorAll(".job")) {
    if(card.querySelector("details").open)openLogs.add(card.dataset.jobId);
    if(card.contains(active)) {focusedJob=card.dataset.jobId;focusedControl=active.dataset.control;}
  }
  if(!data.jobs.length) fragment.append(node("p","Your queue is empty. Add a video URL to begin.","hint"));
  for(const job of data.jobs) {
    const card=node("article",undefined,"job"), head=node("div",undefined,"job-head");
    card.dataset.jobId=job.id;
    const scheduled=job.status==="pending"&&job.start_at>0;
    const title=node("p",job.url,"job-url"), label=scheduled?"Scheduled":(labels[job.status]||job.status);
    head.append(title,node("span",label,"status "+(scheduled?"scheduled":job.status)));card.append(head);
    if(Array.isArray(job.actresses)&&job.actresses.length){const tags=node("div");for(const a of job.actresses)tags.append(node("span",a,"actress-tag"));card.append(tags);}
    const progress=node("progress");progress.setAttribute("aria-label","Download progress");progress.max=job.total||1;if(job.total)progress.value=Math.min(job.done,job.total);else if(job.status!=="running")progress.value=job.status==="completed"?1:0;
    const stopped=["failed","interrupted","cancelled"].includes(job.status);
    if(stopped&&!job.total)progress.hidden=true;
    card.append(progress);
    const count=job.total&&job.unit==="subtitle" ? (job.status==="completed" ? "Done" : "Subtitles "+Math.floor(job.done/job.total*100)+"%") : job.total ? Math.floor(job.done)+" / "+Math.floor(job.total)+" "+job.unit : (job.status==="failed"||job.status==="interrupted" ? "No progress" : scheduled ? "Starts " + fmtTime(job.start_at) : job.status==="completed" ? "Done" : job.status==="queued" ? "Queued" : "Waiting for source/progress");
    const retryNote = (job.status === "failed" && job.next_retry_at > 0) ? (" · Auto-retry #" + (job.retry_count || 1) + "/" + (job.max_retries || 5) + " at " + fmtTime(job.next_retry_at)) : "";
    const speed=job.status==="running" ? " · "+(job.speed_bps/1048576).toFixed(2)+" MiB/s" : "";
    card.append(node("p",count+speed+" · "+job.resolution+retryNote,"meta"));
    // The reason is the newest log line that is not a bare status word or a retry note.
    const lastLog=(Array.isArray(job.logs) ? job.logs.slice().reverse().map(String).find(l=>l&&!(l in labels)&&l!==job.status&&!l.startsWith("Auto-retry")) : "")||"";
    if((job.status==="failed"||job.status==="interrupted")&&lastLog)card.append(node("p",lastLog,"job-error"));
    // A saved video whose subtitle step failed: show it without opening the log.
    const logs=Array.isArray(job.logs) ? job.logs.map(String) : [];
    const subWarn=job.status==="completed" ? logs.slice(logs.lastIndexOf("running")+1).find(l=>l.startsWith("Subtitles failed:")) : "";
    if(subWarn)card.append(node("p",subWarn,"job-error"));
    const stepRow=jobStepRow(job,!!subWarn);
    if(stepRow)card.append(stepRow);
    const actions=node("div",undefined,"actions");
    if(scheduled) {const nowBtn=node("button","Start now");nowBtn.dataset.control="start-now";nowBtn.onclick=()=>action("/api/start-now",{id:job.id});actions.append(nowBtn);}
    if(["pending","running"].includes(job.status)) {const button=node("button","Cancel");button.dataset.control="cancel";button.onclick=()=>action("/api/cancel",{id:job.id});actions.append(button);}
    if(["failed","cancelled","interrupted","completed"].includes(job.status)) {const button=node("button","Retry");button.dataset.control="retry";button.onclick=()=>action("/api/retry",{id:job.id});actions.append(button);const remBtn=node("button","Remove");remBtn.dataset.control="remove";remBtn.onclick=()=>action("/api/remove",{id:job.id});actions.append(remBtn);}
    if(job.status==="failed" && job.next_retry_at > 0) {const stopBtn=node("button","Stop auto-retry");stopBtn.dataset.control="stop-retry";stopBtn.onclick=()=>action("/api/cancel",{id:job.id});actions.append(stopBtn);}
    card.append(actions);
    const details=node("details"), summary=node("summary","Event log");
    details.open=openLogs.has(job.id);summary.dataset.control="log";
    details.append(summary,node("pre",job.logs.join("\n")));card.append(details);fragment.append(card);
  }
  container.replaceChildren(fragment);
  lastView=view;
  if(focusedJob) {
    const card=Array.from(container.querySelectorAll(".job")).find(item=>item.dataset.jobId===focusedJob);
    if(card) {
      const target=Array.from(card.querySelectorAll("[data-control]")).find(item=>item.dataset.control===focusedControl);
      (target||card.querySelector("summary")).focus({preventScroll:true});
    }
  }
}
function renderTaskBanner(el, text, isErr, cancelKind, pct, preview) {
  if (!el) return;
  if (!text) { el.hidden = true; el.replaceChildren(); return; }
  el.hidden = false;
  el.className = isErr ? "sub-banner error" : "sub-banner";
  const top = node("div", undefined, "b-top");
  top.append(node("span", text));
  if (cancelKind) {
    const btn = node("button", "Cancel", "danger");
    btn.type = "button";
    btn.onclick = async () => {
      // Cancel stops the running task AND clears everything queued behind it.
      const queued = / \(\+\d+ queued\)/.test(text);
      if (!confirm(queued ? "Stop the running task and clear its whole queue?" : "Stop the running task?")) return;
      try {
        await api("/api/library/cancel", {kind: cancelKind});
        refreshSystem();
        if (cancelKind === "pikpak") refreshPikPakStatus();
        else refreshLibrary();
      } catch (e) { notice(e.message); }
    };
    top.append(btn);
  }
  const parts = [top];
  if (pct !== undefined && pct !== null && !isErr) {
    const bar = node("div", undefined, "b-bar");
    const fill = node("div", undefined, "b-fill");
    fill.style.width = Math.max(0, Math.min(100, Number(pct || 0))) + "%";
    bar.append(fill);
    parts.push(bar);
  }
  if (Array.isArray(preview) && preview.length) {
    const pbox = node("div", undefined, "b-preview");
    for (const pair of preview) {
      const ln = node("div", undefined, "b-prev-line");
      ln.append(node("span", pair.src || "", "b-prev-src"), node("span", "→", "meta"), node("span", pair.dst || "", "b-prev-dst"));
      pbox.append(ln);
    }
    parts.push(pbox);
  }
  el.replaceChildren(...parts);
}
function updateLibBatchBar() {
  const bar = $("lib-batch"), cnt = $("lib-batch-count");
  if (!bar || !cnt) return;
  const n = libSelected.size;
  bar.hidden = n === 0 && !libBatchBusy;
  if (!libBatchBusy) cnt.textContent = n + " selected";
}
function updatePpBatchBar() {
  const bar = $("pp-batch"), cnt = $("pp-batch-count");
  if (!bar || !cnt) return;
  const n = ppSelected.size;
  bar.hidden = n === 0;
  cnt.textContent = n + " selected";
}
$("up-btn").onclick=()=>{
  const file=$("up-file").files && $("up-file").files[0];
  if(!file){notice("Please select a video file to upload");return;}
  const btn=$("up-btn"), prog=$("up-progress"), status=$("up-status");
  btn.disabled=true; prog.hidden=false; prog.value=0; notice("");
  status.textContent="Uploading " + file.name + " (" + fmtBytes(file.size) + ")…";
  const xhr=new XMLHttpRequest();
  xhr.open("POST","/api/library/upload",true);
  xhr.setRequestHeader("Authorization",authHeader());
  xhr.setRequestHeader("X-Requested-With","fetch");
  xhr.setRequestHeader("Content-Type","application/octet-stream");
  xhr.setRequestHeader("X-Filename",encodeURIComponent(file.name));
  xhr.setRequestHeader("X-Folder",encodeURIComponent($("up-folder").value.trim()));
  xhr.setRequestHeader("X-Subtitle-Mode",$("up-sub").value);
  xhr.upload.onprogress=ev=>{ if(ev.lengthComputable){ const pct=Math.round((ev.loaded/ev.total)*100); prog.value=pct; status.textContent="Uploading: " + pct + "% (" + fmtBytes(ev.loaded) + " / " + fmtBytes(ev.total) + ")"; } };
  xhr.onload=()=>{
    btn.disabled=false; prog.hidden=true;
    if(xhr.status===401){disconnect();notice("Session expired. Sign in again.");return;}
    let res={}; try{res=JSON.parse(xhr.responseText||"{}");}catch(_){}
    if(xhr.status>=200&&xhr.status<300){
      $("up-file").value=""; status.textContent="Uploaded: " + (res.uploaded || file.name);
      if(res.library){ libData=res.library; renderLibrary(); }
      if($("up-sub").value!=="none") refreshLibrary();
    }else{ status.textContent=""; notice(res.error||"Upload failed"); }
  };
  xhr.onerror=()=>{btn.disabled=false;prog.hidden=true;status.textContent="";notice("Upload network error");};
  xhr.send(file);
};
function scheduleStartAt() {
  const w = $("start_when") ? $("start_when").value : "now";
  if (w === "now") return 0;
  if (w === "at") {
    const m = /^(\d{1,2}):(\d{2})$/.exec(($("start_time") && $("start_time").value) || "");
    if (!m) throw new Error("Pick a start time");
    const d = new Date(); d.setHours(+m[1], +m[2], 0, 0);
    if (d.getTime() <= Date.now() + 30000) d.setDate(d.getDate() + 1);
    return Math.floor(d.getTime() / 1000);
  }
  return Math.floor(Date.now() / 1000) + Number(w) * 3600;
}
if ($("start_when")) $("start_when").onchange = () => { if ($("start_time_wrap")) $("start_time_wrap").hidden = $("start_when").value !== "at"; };
// The form keeps its settings between visits: a forgotten "Auto cloud export" leaves films on the server.
const FORM_KEY = "uav_download_form", FORM_IDS = ["resolution", "subtitle_mode", "organize_by_actress", "workers", "limit", "auto_enhance", "auto_mux", "auto_export", "delete_after_export"];
function loadForm() {
  let saved = null;
  try { saved = JSON.parse(localStorage.getItem(FORM_KEY) || "null"); } catch (_) {}
  if (!saved || typeof saved !== "object") return;
  if ($("export_folder") && typeof saved.export_folder === "string") $("export_folder").dataset.folder = saved.export_folder;
  for (const id of FORM_IDS) {
    const el = $(id), v = saved[id];
    if (!el || v === undefined) continue;
    if (el.type === "checkbox") { el.checked = v === true; continue; }
    const before = el.value;
    el.value = String(v);
    if (el.value === "" || !el.checkValidity()) el.value = before; // an option that no longer exists
  }
}
function saveForm() {
  const out = {};
  for (const id of FORM_IDS) {
    const el = $(id);
    if (el && el.type === "checkbox") out[id] = el.checked;
    else if (el && el.value !== "" && el.checkValidity()) out[id] = el.value;
  }
  if ($("export_folder")) out.export_folder = $("export_folder").dataset.folder || "";
  try { localStorage.setItem(FORM_KEY, JSON.stringify(out)); } catch (_) {}
}
function formDriveFolder() {
  const btn = $("export_folder"), sel = $("auto_export");
  return btn && sel && /^(gdrive|both)$/.test(sel.value) ? btn.dataset.folder || "" : "";
}
// Show every step each new download will go through.
function showPipeline() {
  const box = $("pipeline-note");
  if (!box) return;
  const chosen = id => { const el = $(id); return el && el.value && el.value !== "none" ? el.options[el.selectedIndex].textContent : ""; };
  const sub = chosen("subtitle_mode");
  const chips = [sub && sub + " subtitles", chosen("auto_enhance"), chosen("auto_mux")].filter(Boolean), dest = chosen("auto_export"), limit = $("limit") ? Number($("limit").value) : 0;
  if (dest) chips.push("Export: " + dest + (formDriveFolder() ? ": " + driveFolderName(formDriveFolder()) : ""));
  if (dest && $("delete_after_export") && $("delete_after_export").checked) chips.push("Delete local copy after export");
  if (limit > 0) chips.push("Limit: " + limit + " MiB/s");
  box.hidden = !chips.length;
  box.replaceChildren(node("span", "Download", "step"), ...chips.map(text => node("span", text, "step")));
}
loadForm();
if ($("export_folder") && $("auto_export")) driveFolderButton($("export_folder"), $("auto_export"), $("export_folder_wrap"), $("export_folder").dataset.folder, () => { saveForm(); showPipeline(); });
showPipeline();
for (const id of FORM_IDS) if ($(id)) $(id).onchange = () => { saveForm(); showPipeline(); };
$("add").onclick=async()=>{
  const urls=$("urls").value.split(/\r?\n/).map(value=>value.trim().replace(/^http:\/\/((?:www\.)?supjav\.com\/)/i,"https://$1")).filter(Boolean);
  if(!urls.length||urls.length>100){notice("Enter 1 to 100 URLs");return;}
  if(busy)return;
  const isSet=id=>$(id)&&$(id).value&&$(id).value!=="none";
  if(isSet("auto_mux")&&!isSet("subtitle_mode")&&!confirm("Subtitles is set to None, so there is nothing to put in the video. That step will fail"+(isSet("auto_export")?" and the video will not be sent to the cloud":"")+".\n\nAdd anyway?"))return;
  const active=session;
  busy=true;
  try{
    const autoEnh=$("auto_enhance")?$("auto_enhance").value:"none";
    const autoMux=$("auto_mux")?$("auto_mux").value:"none";
    const autoExp=$("auto_export")?$("auto_export").value:"none";
    const delAfter=$("delete_after_export")?$("delete_after_export").checked:false;
    const startAt=scheduleStartAt();
    const jobs=urls.map(url=>({url,resolution:$("resolution").value,max_workers:Number($("workers").value),speed_limit_mib:Number($("limit").value),organize_by_actress:$("organize_by_actress").checked,subtitle_mode:$("subtitle_mode").value,auto_enhance:autoEnh,auto_mux:autoMux,auto_export:autoExp,export_folder:formDriveFolder(),delete_after_export:delAfter,start_at:startAt}));
    const res=await api("/api/queue",{jobs});
    if(active!==session)return;
    const added=Array.isArray(res.jobs)?res.jobs:[];
    let dups=Array.isArray(res.duplicates)?res.duplicates:[];
    const onDrive=new Set(dups.filter(d=>d.cloud).map(d=>d.url));
    if(onDrive.size){$("urls").value=dups.map(d=>d.url).join("\n");if(added.length)await refresh();if(active!==session)return;}
    if(onDrive.size&&confirm(onDrive.size + (onDrive.size===1?" video is":" videos are") + " already on Google Drive:\n\n" + dups.filter(d=>d.cloud).slice(0,5).map(d=>d.reason.replace("Already on Google Drive: ","")).join("\n") + (onDrive.size>5?"\n…":"") + "\n\nDownload again?")){
      const again=await api("/api/queue",{jobs:[...onDrive].map(url=>({...jobs[0],url})),allow_cloud:true});
      if(active!==session)return;
      added.push(...(again.jobs||[]));
      dups=dups.filter(d=>!d.cloud).concat(again.duplicates||[]);
    }
    if(added.length) await refresh();
    if(dups.length){
      const dupMsg=dups.map(d=>d.reason||d.url).join(" | ");
      if(added.length){
        notice("Added " + added.length + " video(s) · Skipped " + dups.length + ": " + dupMsg, false);
      }else{
        notice("Not added: " + dupMsg, false);
      }
      $("urls").value=dups.map(d=>d.url).join("\n");
    }else{
      $("urls").value="";
      notice("Added " + added.length + (added.length === 1 ? " video" : " videos") + " to queue" + (startAt ? " · starts " + fmtTime(startAt) : ""), true);
    }
  }catch(error){
    if(active===session)notice(error.message);
  }finally{
    if(active===session)busy=false;
  }
};
$("clear").onclick=()=>action("/api/clear",{});
if ($("clear-failed")) $("clear-failed").onclick=()=>action("/api/clear-failed",{},"Cleared failed jobs");
$("resume").onclick=()=>{if(confirm("Have you checked disk health and free space?"))action("/api/resume",{});};
