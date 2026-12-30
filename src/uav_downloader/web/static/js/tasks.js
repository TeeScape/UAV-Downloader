"use strict";
let tasksTimer = null;
function taskIcon(kind) {
  const names = {subtitle: "file", enhance: "sparkles", convert: "film", export: "cloud", pikpak: "cloud"};
  const tile = node("span", undefined, "task-icon"); tile.append(icon(names[kind] || "box")); return tile;
}
function taskBtn(label, title, fn, cls) {
  const b = node("button", label, cls); b.type = "button"; if (title) b.title = title;
  b.onclick = async () => { b.disabled = true; try { await fn(); } catch (e) { notice(e.message); } finally { b.disabled = false; } };
  return b;
}
async function taskAction(body) { renderTasks(await api("/api/tasks/action", body)); }
function renderTasks(d) {
  const list = $("tasks-list"); if (!list || !d) return;
  if ($("tasks-stats")) $("tasks-stats").textContent = d.total_running + " running · " + d.total_queued + " queued";
  const frag = document.createDocumentFragment();
  const idleLanes = [];
  for (const lane of d.lanes || []) {
    const waiting = lane.waiting || [];
    if (!lane.running && !lane.queued.length && !waiting.length && !lane.paused) { idleLanes.push(lane); continue; }
    const box = node("article", undefined, "task-lane");
    const head = node("div", undefined, "task-lane-head");
    head.append(taskIcon(lane.kind));
    const title = node("strong", lane.label + (lane.queued.length ? " · " + lane.queued.length + " queued" : "") + (waiting.length ? " · " + waiting.length + " to retry" : ""));
    if (lane.paused) title.append(node("span", "Paused", "task-paused"));
    head.append(title);
    const acts = node("div", undefined, "actions");
    if (lane.can_pause) acts.append(lane.paused
      ? taskBtn("Resume", "Start the next queued " + lane.label + " task", () => taskAction({kind: lane.kind, action: "resume"}), "primary")
      : taskBtn("Pause", "Let the running task finish, then hold the queue", () => taskAction({kind: lane.kind, action: "pause"})));
    const stay = waiting.length ? " Failed ones that wait for a retry stay." : "";
    if (waiting.length > 1) acts.append(taskBtn("Retry all", "Try every failed one again now", () => taskAction({kind: lane.kind, action: "retry"})));
    if (lane.queued.length) acts.append(taskBtn("Clear queue", "Remove every queued " + lane.label + " task (the running one continues)", () => { if (confirm("Remove all queued " + lane.label + " tasks?" + stay)) return taskAction({kind: lane.kind, action: "clear"}); }));
    if (lane.running) acts.append(taskBtn("Stop all", "Cancel the running task and clear this queue", () => { if (confirm("Stop the running " + lane.label + " task and clear its queue?" + stay)) return taskAction({kind: lane.kind, action: "stop"}); }, "danger"));
    head.append(acts); box.append(head);
    if (lane.running) {
      const r = lane.running, run = node("div", undefined, "task-run");
      run.append(node("span", r.name, "task-name"));
      run.append(node("span", [r.detail, r.stage, r.percent + "%", r.eta ? "ETA ~" + r.eta : ""].filter(Boolean).join(" · "), "meta"));
      const bar = node("div", undefined, "task-bar"), fill = node("span", undefined, "w" + Math.max(0, Math.min(100, Math.round((r.percent || 0) / 5) * 5)));
      bar.append(fill); run.append(bar); box.append(run);
    } else if (!lane.queued.length && (lane.paused || !waiting.length)) {
      const l = lane.last;
      box.append(node("p", (lane.paused ? "Paused · " : "") + (l ? "Idle · last " + l.status + ": " + l.name + (l.error ? " — " + l.error : "") : "Idle"), "task-idle"));
    } else if (lane.paused && !lane.running) {
      box.append(node("p", "Paused — queued tasks wait until you press Resume", "task-idle"));
    }
    if (lane.queued.length) {
      const ul = node("ul", undefined, "task-q");
      lane.queued.slice(0, 100).forEach((q, i) => { // a PikPak folder can queue 1,000 files
        const li = node("li");
        li.append(node("span", String(i + 1), "task-pos"));
        const nm = node("span", q.name + (q.detail ? " · " + q.detail : ""), "task-qname"); nm.title = q.name;
        li.append(nm);
        if (i > 0) li.append(taskBtn("Top", "Run next", () => taskAction({kind: lane.kind, action: "move", id: q.id, where: "top"})), taskBtn("Up", "Move up", () => taskAction({kind: lane.kind, action: "move", id: q.id, where: "up"})));
        if (i < lane.queued.length - 1) li.append(taskBtn("Down", "Move down", () => taskAction({kind: lane.kind, action: "move", id: q.id, where: "down"})));
        li.append(taskBtn("Remove", "Remove from queue", () => taskAction({kind: lane.kind, action: "remove", id: q.id}), "danger"));
        ul.append(li);
      });
      box.append(ul);
      if (lane.queued.length > 100) box.append(node("p", "and " + (lane.queued.length - 100) + " more", "task-idle"));
    }
    if (waiting.length) {
      const ul = node("ul", undefined, "task-q task-retry");
      for (const w of waiting.slice(0, 100)) {
        const li = node("li"), text = node("div", undefined, "task-retry-text"), name = node("span", w.name + (w.detail ? " · " + w.detail : ""), "task-qname");
        name.title = w.name;
        text.append(name, node("span", "Failed, next try " + fmtTime(w.retry_at) + (w.error ? " — " + w.error : ""), "task-idle"));
        li.append(text, taskBtn("Retry now", "Try this one again now", () => taskAction({kind: lane.kind, action: "retry", id: w.id})),
          taskBtn("Remove", "Do not try again", () => taskAction({kind: lane.kind, action: "remove", id: w.id}), "danger"));
        ul.append(li);
      }
      box.append(ul);
      if (waiting.length > 100) box.append(node("p", "and " + (waiting.length - 100) + " more to retry", "task-idle"));
    }
    frag.append(box);
  }
  if (idleLanes.length) {
    const box = node("article", undefined, "task-lane task-lane-idle");
    box.append(node("strong", idleLanes.length === (d.lanes || []).length ? "All idle" : "Idle"));
    const ul = node("ul", undefined, "task-idle-list");
    for (const lane of idleLanes) {
      const l = lane.last, li = node("li");
      li.append(node("span", lane.label, "task-idle-name"));
      li.append(node("span", l ? "last " + l.status + ": " + l.name + (l.error ? " — " + l.error : "") : "nothing yet", "meta"));
      ul.append(li);
    }
    box.append(ul); frag.append(box);
  }
  list.replaceChildren(frag);
}
async function refreshTasks() {
  clearTimeout(tasksTimer);
  if (!token || activeTab !== "tasks") return;
  try { renderTasks(await api("/api/tasks")); } catch (e) { notice(e.message); }
  if (!document.hidden) tasksTimer = setTimeout(refreshTasks, 3000);
}
