"use strict";
function closeVideoPlayer() {
  const box = $("lib-player"), vid = $("lib-video");
  if (vid) {
    if (typeof vid.pause === "function") vid.pause();
    if (typeof vid.removeAttribute === "function") vid.removeAttribute("src");
    vid.replaceChildren();
    if (typeof vid.load === "function") vid.load();
  }
  if (box) box.hidden = true;
}
let playingPath = "", playingStreamUrl = "", lastPosSaveAt = 0;
function getPlayPosMap() {
  try { return JSON.parse(localStorage.getItem("uav_play_pos") || "{}") || {}; } catch (_) { return {}; }
}
function savePlayPos(path, sec) {
  if (!path || !Number.isFinite(sec)) return;
  try {
    const map = getPlayPosMap();
    if (sec < 5) delete map[path];
    else map[path] = Math.floor(sec);
    const keys = Object.keys(map);
    if (keys.length > 80) delete map[keys[0]];
    localStorage.setItem("uav_play_pos", JSON.stringify(map));
  } catch (_) {}
}
async function openVideoPlayer(relPath, startAt) {
  try {
    notice("");
    const res = await api("/api/library/stream-ticket", {path: relPath});
    const box = $("lib-player"), vid = $("lib-video");
    if (!box || !vid) return;
    playingPath = relPath;
    playingStreamUrl = (typeof location !== "undefined" && location.origin ? location.origin : "") + res.video_url;
    $("lib-player-title").textContent = "Playing: " + res.name;
    vid.pause();
    vid.replaceChildren();
    vid.src = res.video_url;
    if ($("lib-player-speed")) vid.playbackRate = Number($("lib-player-speed").value || 1) || 1;
    vid.onloadedmetadata = () => {
      if (Number.isFinite(startAt) && startAt >= 0) { try { vid.currentTime = Math.max(0, startAt - 1); vid.play().catch(() => {}); } catch (_) {} return; }
      const saved = Number(getPlayPosMap()[relPath] || 0);
      if (saved > 5 && (!vid.duration || saved < vid.duration - 10)) {
        try { vid.currentTime = saved; } catch (_) {}
      }
    };
    vid.ontimeupdate = () => {
      const now = Date.now();
      if (now - lastPosSaveAt > 3000) {
        lastPosSaveAt = now;
        savePlayPos(playingPath, vid.currentTime || 0);
      }
    };
    for (const s of res.subtitles || []) {
      const tr = document.createElement("track");
      tr.kind = "subtitles";
      tr.label = s.label;
      tr.srclang = s.lang;
      tr.src = s.url;
      if (s.lang.toLowerCase() === "th") tr.default = true;
      vid.append(tr);
    }
    box.hidden = false;
    box.scrollIntoView({behavior:"smooth", block:"nearest"});
    vid.play().catch(()=>{});
  } catch (e) { notice(e.message); }
}
if ($("lib-player-speed")) $("lib-player-speed").onchange = () => {
  const vid = $("lib-video");
  if (vid) vid.playbackRate = Number($("lib-player-speed").value || 1) || 1;
};
if ($("lib-player-copy")) $("lib-player-copy").onclick = async () => {
  if (!playingStreamUrl) return;
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(playingStreamUrl);
      notice("Copied 6-hour stream URL for VLC / Infuse", true);
    } else {
      notice(playingStreamUrl, true);
    }
  } catch (_) { notice(playingStreamUrl, true); }
};
if ($("lib-player-close")) $("lib-player-close").onclick = closeVideoPlayer;
