// A5 plotter UI. Plain JS, no build step, no external files.
"use strict";

const $ = (id) => document.getElementById(id);
const S = { state: null, step: 10, file: null, prepared: null, logSeq: 0, cfg: {} };

// ------------------------------------------------------------------ helpers
async function api(method, url, body) {
  const opt = { method, headers: {} };
  if (body !== undefined) { opt.headers["Content-Type"] = "application/json"; opt.body = JSON.stringify(body); }
  const r = await fetch(url, opt);
  let data = null;
  try { data = await r.json(); } catch (_) { data = {}; }
  if (!r.ok || data.ok === false) throw new Error(data.error || `HTTP ${r.status}`);
  return data;
}
function toast(msg, err) {
  const t = $("toast");
  t.textContent = msg; t.className = "toast" + (err ? " err" : "");
  clearTimeout(t._h); t._h = setTimeout(() => t.classList.add("hidden"), err ? 6000 : 3000);
}
async function run(fn) { try { return await fn(); } catch (e) { toast(e.message, true); } }
function confirmDlg(title, html, okText = "Confirm") {
  return new Promise((res) => {
    $("dlgTitle").textContent = title; $("dlgBody").innerHTML = html; $("dlgOk").textContent = okText;
    const d = $("confirmDlg");
    d.onclose = () => res(d.returnValue === "ok");
    d.showModal();
  });
}
const fmt = (v, d = 3) => (v === null || v === undefined ? "—" : Number(v).toFixed(d));
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
function hms(s) { s = Math.round(s || 0); const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60), x = s % 60;
  return (h ? h + ":" + String(m).padStart(2, "0") : m) + ":" + String(x).padStart(2, "0"); }

// ------------------------------------------------------------------ tabs
document.querySelectorAll(".tabs button").forEach((b) => b.onclick = () => {
  document.querySelectorAll(".tabs button").forEach((x) => x.classList.toggle("active", x === b));
  document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t.id === "tab-" + b.dataset.tab));
  if (b.dataset.tab === "settings") { loadConfig(); run(pollUpdate); if (S.state && S.state.connected) loadGrbl(); }
  if (b.dataset.tab === "plot") { loadFiles(); drawPreview(); }
});

// ------------------------------------------------------------------ live state (SSE)
function connectEvents() {
  const es = new EventSource("/api/events?log=" + S.logSeq);
  es.onmessage = (ev) => { const m = JSON.parse(ev.data); render(m.state); appendLog(m.log); };
  es.onerror = () => { es.close(); renderOffline(); setTimeout(connectEvents, 2000); };
}
function renderOffline() { $("connPill").textContent = "No server"; $("connPill").className = "pill bad"; }

function render(st) {
  S.state = st;
  $("simTag").classList.toggle("hidden", !st.simulated);
  const cp = $("connPill");
  cp.textContent = st.connected ? (st.port || "connected") : (st.connecting ? "connecting…" : "Disconnected");
  cp.className = "pill " + (st.connected ? "ok" : "bad");
  const sp = $("statePill");
  const label = st.state + (st.substate !== null && st.substate !== undefined ? ":" + st.substate : "");
  sp.textContent = label;
  sp.className = "pill " + ({ Idle: "ok", Run: "run", Jog: "run", Home: "run", Hold: "hold", Alarm: "bad", Door: "bad" }[st.state] || "");
  $("connectBtn").classList.toggle("hidden", st.connected);
  $("disconnectBtn").classList.toggle("hidden", !st.connected);
  $("portSelect").disabled = st.connected;

  const ab = $("alarmBar");
  if (st.state === "Alarm") {
    ab.classList.remove("hidden");
    $("alarmTitle").textContent = st.alarm ? "ALARM " + st.alarm.code : "ALARM";
    $("alarmText").textContent = st.alarm ? st.alarm.text
      : (st.homing_enabled ? "Locked after power-up/reset. Home the machine (recommended) or unlock." : "Locked. Unlock with $X.");
    $("alarmHome").classList.toggle("hidden", !st.homing_enabled);
  } else ab.classList.add("hidden");

  const w = st.wpos || [null, null, null];
  $("wx").textContent = fmt(w[0], 2); $("wy").textContent = fmt(w[1], 2); $("wz").textContent = fmt(w[2], 2);
  $("mpos").textContent = st.mpos ? st.mpos.map((v) => fmt(v, 2)).join(", ") : "—";
  renderPen(st, w[2]);
  ["X", "Y", "Z"].forEach((a) => $("sw" + a).classList.toggle("on", (st.pins || "").includes(a)));
  $("homedTxt").textContent = st.homing_enabled ? (st.homed ? "yes" : "NO") : "homing off ($22=0)";

  const j = st.job;
  const active = j && (j.state === "running" || j.state === "paused");
  $("jobMini").classList.toggle("hidden", !j);
  if (j) {
    const pct = Math.round(j.progress * 100);
    $("jobMiniFill").style.width = pct + "%"; $("jobFill").style.width = pct + "%";
    $("jobMiniText").textContent = `${j.state} ${pct}%`;
    let txt = `${esc(j.name)} — ${j.state} — ${j.acked}/${j.total} lines — ${hms(j.elapsed_s)}`;
    if (j.estimate_s) txt += ` of ~${hms(j.estimate_s)}`;
    if (j.message) txt += `<br>${esc(j.message)}`;
    $("jobText").innerHTML = txt; $("jobBox").classList.remove("hidden");
  }
  $("startBtn").disabled = !st.connected || active || !S.prepared;
  $("frameBtn").disabled = !st.connected || active || !S.prepared;
  $("pauseBtn").disabled = !(j && j.state === "running");
  $("resumeBtn").disabled = !(j && j.state === "paused");
  if (st.prepared && !S.prepared && !S._loadingPrep) loadPrepared(st.prepared);
}

// ------------------------------------------------------------------ connection
async function loadPorts() {
  const ports = await (await fetch("/api/ports")).json();
  const sel = $("portSelect");
  sel.innerHTML = ports.map((p) => `<option value="${esc(p.device)}">${esc(p.device)} — ${esc(p.description)}</option>`).join("")
    || "<option value=''>No serial ports found</option>";
  if (S.cfg.serial_port) sel.value = S.cfg.serial_port;
}
$("refreshPorts").onclick = () => run(loadPorts);
$("connectBtn").onclick = () => run(async () => {
  $("connectBtn").disabled = true;
  try { await api("POST", "/api/connect", { port: $("portSelect").value }); toast("Connected"); }
  finally { $("connectBtn").disabled = false; }
});
$("disconnectBtn").onclick = () => run(() => api("POST", "/api/disconnect"));

$("stopBtn").onclick = () => run(async () => { const r = await api("POST", "/api/stop"); toast(r.summary); });

// ------------------------------------------------------------------ move
$("steps").onclick = (e) => {
  const b = e.target.closest("button"); if (!b) return;
  S.step = parseFloat(b.dataset.step);
  document.querySelectorAll("#steps button").forEach((x) => x.classList.toggle("active", x === b));
};
function jog(dir) {
  const d = { x: 0, y: 0, z: 0 }; d[dir[0]] = dir[1] === "+" ? S.step : -S.step;
  if (dir[0] === "z") d.z = Math.min(Math.abs(d.z), 32) * Math.sign(d.z);
  return run(async () => { const r = await api("POST", "/api/jog", d); if (r && r.note) toast(r.note); });
}
document.querySelectorAll("[data-jog]").forEach((b) => b.onclick = () => jog(b.dataset.jog));
$("jogCancel").onclick = () => run(() => api("POST", "/api/jog/cancel"));
document.addEventListener("keydown", (e) => {
  if (!$("tab-move").classList.contains("active")) return;
  if (["INPUT", "SELECT", "TEXTAREA"].includes(document.activeElement.tagName)) return;
  const map = { ArrowRight: "x+", ArrowLeft: "x-", ArrowUp: "y+", ArrowDown: "y-", PageUp: "z+", PageDown: "z-" };
  if (map[e.key]) { e.preventDefault(); if (!e.repeat) jog(map[e.key]); }
  if (e.key === "Escape") run(() => api("POST", "/api/jog/cancel"));
});
$("penUp").onclick = () => run(() => api("POST", "/api/pen/up"));
$("penDown").onclick = () => run(() => api("POST", "/api/pen/down"));
const doHome = () => run(async () => { toast("Homing… Z first, then X and Y"); await api("POST", "/api/home"); toast("Homed"); });
$("homeBtn").onclick = doHome; $("alarmHome").onclick = doHome;
const doUnlock = () => run(async () => {
  if (S.state && S.state.homing_enabled &&
      !await confirmDlg("Unlock without homing?", "<p>GRBL does not know where the machine is. Jog carefully: soft limits are based on the last known position.</p>", "Unlock")) return;
  const r = await api("POST", "/api/unlock"); toast(r.warning || "Unlocked");
});
$("unlockBtn").onclick = doUnlock; $("alarmUnlock").onclick = doUnlock;
$("goOrigin").onclick = () => run(() => api("POST", "/api/origin/go"));
$("setOrigin").onclick = () => run(async () => {
  if (!await confirmDlg("Set page origin here?", "<p>The pen tip must be over the <b>front-left corner</b> of the paper. This stores X0 Y0 (G54) in the Uno's EEPROM.</p>", "Set origin")) return;
  const r = await api("POST", "/api/origin/set"); toast(r.note);
});
$("setPenHeight").onclick = () => run(async () => {
  if (!await confirmDlg("Set pen-down height?", "<p>Lower Z in 0.1 mm steps until the pen tip <b>just touches</b> the paper, then confirm. This stores Z0 (G54) in EEPROM. Drawing goes to the 'pen down Z' below this (default −0.5 mm).</p>", "Set Z0")) return;
  const r = await api("POST", "/api/penheight/set"); toast(r.note);
});

// ------------------------------------------------------------------ files and plotting
async function loadFiles() {
  const d = await (await fetch("/api/files")).json();
  $("diskUsage").textContent = `${d.usage_mb} MB used in ~/plotter-data`;
  $("fileList").innerHTML = d.files.map((f) =>
    `<li data-name="${esc(f.name)}" class="${f.name === S.file ? "sel" : ""}"><span class="name">${esc(f.name)}</span>
     <span class="hint">${(f.size / 1024).toFixed(0)} kB</span>
     <a class="ghost btnlink" href="/api/files/${encodeURIComponent(f.name)}" title="Download">⇩</a>
     <button class="ghost" data-del="${esc(f.name)}" title="Delete">✕</button></li>`).join("") || "<li class='hint'>No files yet</li>";
}
$("fileList").onclick = (e) => {
  const del = e.target.closest("[data-del]");
  if (del) { e.stopPropagation(); return run(async () => {
    if (!await confirmDlg("Delete file?", esc(del.dataset.del), "Delete")) return;
    await api("DELETE", "/api/files/" + encodeURIComponent(del.dataset.del)); loadFiles(); }); }
  if (e.target.closest("a")) return;
  const li = e.target.closest("li[data-name]"); if (!li) return;
  S.file = li.dataset.name; $("selectedFile").textContent = S.file; $("prepareBtn").disabled = false;
  const isSvg = S.file.toLowerCase().endsWith(".svg");
  document.querySelectorAll("#tab-plot .form label").forEach((l) => l.style.opacity = isSvg ? 1 : .4);
  loadFiles();
};
$("uploadBtn").onclick = () => run(async () => {
  const f = $("fileInput").files[0]; if (!f) throw new Error("Choose a file first");
  const fd = new FormData(); fd.append("file", f);
  const r = await fetch("/api/upload", { method: "POST", body: fd }); const d = await r.json();
  if (!d.ok) throw new Error(d.error);
  S.file = d.name; $("selectedFile").textContent = d.name; $("prepareBtn").disabled = false;
  toast("Uploaded " + d.name); loadFiles();
});
$("optPage").onchange = () => document.querySelectorAll(".custom").forEach((l) => l.classList.toggle("hidden", $("optPage").value !== "custom"));
function pageOpts() {
  return { page: $("optPage").value, custom_w: $("optW").value, custom_h: $("optH").value,
    margin: $("optMargin").value, rotation: $("optRot").value };
}
async function prepareFile(extraWarnings = []) {
  const r = await api("POST", "/api/prepare", {
    file: S.file, ...pageOpts(), fit: $("optFit").value, mirror: $("optMirror").checked, draw_feed: $("optDraw").value,
  });
  showPrepared(r);
  if (extraWarnings.length) $("warnings").innerHTML = extraWarnings.map((w) => `<li>${esc(w)}</li>`).join("") + $("warnings").innerHTML;
  $("prepCard").scrollIntoView({ behavior: "smooth", block: "start" });
}
$("prepareBtn").onclick = () => run(async () => {
  $("prepareBtn").disabled = true; $("prepareBtn").textContent = "Preparing…";
  try { await prepareFile(); } finally { $("prepareBtn").disabled = false; $("prepareBtn").textContent = "Prepare"; }
});

// ------------------------------------------------------------------ text
const TXT_KEY = "a5plotter.text";
async function loadFonts() {
  const d = await api("GET", "/api/text/fonts");
  $("txtFont").innerHTML = d.fonts.map((f) => `<option>${esc(f)}</option>`).join("");
  const saved = JSON.parse(localStorage.getItem(TXT_KEY) || "{}");
  $("txtFont").value = saved.font || d.default;
  if (saved.text) $("txtInput").value = saved.text;
  for (const [id, k] of [["txtSize", "size"], ["txtLine", "line_spacing"], ["txtLetter", "letter_spacing"], ["txtAlign", "align"]]) {
    if (saved[k] !== undefined) $(id).value = saved[k];
  }
  if (saved.wrap !== undefined) $("txtWrap").checked = saved.wrap;
}
$("txtMake").onclick = () => run(async () => {
  const t = { text: $("txtInput").value, font: $("txtFont").value, size: $("txtSize").value,
    line_spacing: $("txtLine").value, letter_spacing: $("txtLetter").value, align: $("txtAlign").value,
    wrap: $("txtWrap").checked };
  localStorage.setItem(TXT_KEY, JSON.stringify(t));
  $("txtMake").disabled = true; $("txtMake").textContent = "Preparing…";
  try {
    const r = await api("POST", "/api/text", { ...t, ...pageOpts() });
    S.file = r.name; $("selectedFile").textContent = r.name; $("prepareBtn").disabled = false;
    $("optFit").value = "false"; $("optMirror").checked = false;  // the text file is already page-sized
    loadFiles();
    await prepareFile(r.warnings);
  } finally { $("txtMake").disabled = false; $("txtMake").textContent = "Prepare text"; }
});
async function loadPrepared(id) {
  S._loadingPrep = true;
  try { showPrepared(await api("GET", "/api/prepared/" + encodeURIComponent(id))); } catch (_) { /* old job gone */ }
}
function showPrepared(r) {
  const j = r.job; S.prepared = j;
  $("prepCard").classList.remove("hidden");
  const st = j.stats;
  $("stats").innerHTML = [
    ["Source", esc(j.source)], ["Page", `${j.page.width.toFixed(0)} × ${j.page.height.toFixed(0)} mm`],
    ["Strokes", st.strokes], ["Pen down", (st.draw_mm / 1000).toFixed(2) + " m"],
    ["Travel", (st.travel_mm / 1000).toFixed(2) + " m"], ["G-code lines", st.lines], ["Time ≈", hms(st.seconds)],
  ].map(([k, v]) => `<div>${k}<b>${v}</b></div>`).join("");
  $("warnings").innerHTML = j.warnings.map((w) => `<li>${esc(w)}</li>`).join("")
    + (st.notes || []).map((w) => `<li class="note">${esc(w)}</li>`).join("");
  const env = r.envelope, el = $("envelope");
  if (env.problems.length) { el.className = "envelope bad"; el.innerHTML = "✕ Outside the machine travel: " + env.problems.map(esc).join("; ") + ". Move the page origin."; }
  else if (env.checked) { el.className = "envelope good"; el.textContent = "✓ Fits inside the machine travel." + (env.note ? " " + env.note : ""); }
  else {
    el.className = "envelope"; el.textContent = env.note;
    if (env.advisory && env.advisory.length) el.textContent += " (From the current position it would be outside: " + env.advisory.join("; ") + ".)";
  }
  $("gcodeLink").href = "/api/prepared/" + encodeURIComponent(j.id) + "/gcode";
  drawPreview();
  if (S.state) render(S.state);
}
function drawPreview() {
  const j = S.prepared, c = $("preview"); if (!j || !c.offsetWidth) return;
  const W = c.offsetWidth, pw = j.page.width, ph = j.page.height, pad = 14;
  const scale = (W - 2 * pad) / pw, H = Math.round(ph * scale + 2 * pad);
  const dpr = window.devicePixelRatio || 1;
  c.width = W * dpr; c.height = H * dpr; c.style.height = H + "px";
  const g = c.getContext("2d"); g.setTransform(dpr, 0, 0, dpr, 0, 0);
  const X = (x) => pad + x * scale, Y = (y) => H - pad - y * scale; // work Y up = back at the top
  g.fillStyle = "#f7f4ec"; g.fillRect(X(0), Y(ph), pw * scale, ph * scale);
  g.lineWidth = 1; g.strokeStyle = "rgba(224,83,63,.55)"; g.setLineDash([3, 3]); g.beginPath();
  for (const [a, b] of j.preview.travel) { g.moveTo(X(a[0]), Y(a[1])); g.lineTo(X(b[0]), Y(b[1])); }
  g.stroke(); g.setLineDash([]);
  g.strokeStyle = "#1f2a44"; g.lineWidth = Math.max(0.8, 0.4 * scale); g.lineJoin = "round"; g.beginPath();
  for (const p of j.preview.draw) { g.moveTo(X(p[0][0]), Y(p[0][1])); for (let i = 1; i < p.length; i++) g.lineTo(X(p[i][0]), Y(p[i][1])); }
  g.stroke();
  g.fillStyle = "#e0533f"; g.beginPath(); g.arc(X(0), Y(0), 4, 0, 7); g.fill();
  g.fillStyle = "#9aa0a6"; g.font = "11px system-ui"; g.fillText("origin (front-left)", X(0) + 6, Y(0) - 4);
}
window.addEventListener("resize", drawPreview);
$("startBtn").onclick = () => run(async () => {
  const j = S.prepared;
  if (!await confirmDlg("Start plotting?", `<p><b>${esc(j.source)}</b> — about ${hms(j.stats.seconds)}.</p>
     <p>Paper in place, origin and pen height set, hands clear of the gantry. The red STOP button stops safely.</p>`, "Start")) return;
  await api("POST", "/api/job/start", { id: j.id }); toast("Job started");
});
$("frameBtn").onclick = () => run(async () => { await api("POST", "/api/job/frame", { id: S.prepared.id }); toast("Tracing the page outline, pen up"); });
$("pauseBtn").onclick = () => run(() => api("POST", "/api/job/pause"));
$("resumeBtn").onclick = () => run(() => api("POST", "/api/job/resume"));

// ------------------------------------------------------------------ console
function appendLog(lines) {
  if (!lines || !lines.length) return;
  const box = $("log"), atEnd = box.scrollTop + box.clientHeight >= box.scrollHeight - 20;
  const frag = document.createDocumentFragment();
  for (const e of lines) {
    S.logSeq = Math.max(S.logSeq, e.seq);
    const d = document.createElement("div"); d.className = e.kind;
    const t = new Date(e.t * 1000).toLocaleTimeString();
    d.textContent = `${t} ${e.kind === "tx" ? "> " : e.kind === "rx" ? "< " : "  "}${e.text}`;
    frag.appendChild(d);
  }
  box.appendChild(frag);
  while (box.childNodes.length > 1500) box.removeChild(box.firstChild);
  if (atEnd) box.scrollTop = box.scrollHeight;
}
async function sendCmd(line, confirmed) {
  const r = await fetch("/api/command", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ line, confirm: !!confirmed }) });
  const d = await r.json();
  if (r.status === 428) {
    if (await confirmDlg("Are you sure?", `<p>${esc(d.error)}</p><p><code>${esc(line)}</code></p>`, "Send")) return sendCmd(line, true);
    return;
  }
  if (!d.ok) toast(d.error, true);
}
$("cmdSend").onclick = () => { const v = $("cmdInput").value.trim(); if (v) { run(() => sendCmd(v)); $("cmdInput").value = ""; } };
$("cmdInput").addEventListener("keydown", (e) => { if (e.key === "Enter") $("cmdSend").click(); });
document.querySelectorAll("[data-cmd]").forEach((b) => b.onclick = () => run(() => sendCmd(b.dataset.cmd)));

// ------------------------------------------------------------------ pen indicator
// Work Z: 0 = pen tip touching the paper (Set pen-down height), pen_down_z = drawing, pen_up_z = lifted.
function penStatus(z, up, down) {
  const tol = 0.05;
  if (z === null || z === undefined) return { cls: "", text: "—" };
  if (z >= up - tol) return { cls: "up", text: "UP" };
  if (z <= tol) return { cls: "down", text: z <= down + tol ? "DOWN" : "TOUCHING" };
  return { cls: "mid", text: "LIFTING " + z.toFixed(1) };
}
function renderPen(st, z) {
  const up = Number(S.cfg.pen_up_z ?? 5), down = Number(S.cfg.pen_down_z ?? -0.5);
  const ps = penStatus(st.connected ? z : null, up, down);
  const unset = st.connected && (st.wco ? st.wco[2] : 0) === 0;  // Z 0 not yet set on the paper
  const el = $("penState");
  el.textContent = ps.text + (unset && ps.text !== "—" ? "?" : "");
  el.className = "penstate " + (unset ? "" : ps.cls);
  // track: from a bit below pen-down to a bit above pen-up
  const lo = Math.min(down, 0) - 0.5, hi = up + 1;
  const pct = (v) => Math.max(0, Math.min(100, (v - lo) / (hi - lo) * 100)) + "%";
  $("penMarkDown").style.left = pct(down); $("penMarkPaper").style.left = pct(0); $("penMarkUp").style.left = pct(up);
  const dot = $("penDot");
  dot.classList.toggle("hidden", z === null || z === undefined || !st.connected);
  if (z !== null && z !== undefined) dot.style.left = pct(z);
  let note = "";
  if (unset) note = "pen-down height not set: Z 0 is not the paper yet";
  else if (st.connected && (st.state === "Jog" || st.state === "Run")) note = "moving";
  $("penNote").textContent = note;
}

// ------------------------------------------------------------------ settings
async function loadConfig() {
  S.cfg = await (await fetch("/api/config")).json();
  document.querySelectorAll("[data-cfg]").forEach((el) => {
    const v = S.cfg[el.dataset.cfg];
    if (el.type === "checkbox") el.checked = !!v; else el.value = v;
  });
  $("optMargin").placeholder = S.cfg.margin; $("optDraw").placeholder = S.cfg.draw_feed;
}
$("cfgSave").onclick = () => run(async () => {
  const data = {};
  document.querySelectorAll("[data-cfg]").forEach((el) => data[el.dataset.cfg] = el.type === "checkbox" ? el.checked : el.value);
  const r = await api("POST", "/api/config", data);
  $("cfgNote").textContent = r.notes.length ? "Adjusted: " + r.notes.join("; ") : "Saved.";
  loadConfig();
});
async function loadGrbl() {
  const rows = await api("GET", "/api/grbl/settings");
  $("grblRows").innerHTML = rows.map((r) =>
    `<tr><td>$${r.key}</td><td>${r.value}</td><td>${esc(r.name)}</td><td><button class="ghost" data-edit="${r.key}" data-val="${r.value}">edit</button></td></tr>`).join("");
}
$("readSettings").onclick = () => run(loadGrbl);
$("grblRows").onclick = (e) => {
  const b = e.target.closest("[data-edit]"); if (!b) return;
  run(async () => {
    const key = b.dataset.edit;
    const val = prompt(`New value for $${key} (now ${b.dataset.val})`, b.dataset.val);
    if (val === null) return;
    let extra = "";
    if (key === "22" && val === "1") extra = "<p>Homing on: GRBL will start in Alarm after every power-up until you Home.</p>";
    if (key === "20" && val === "1") extra = "<p>Soft limits need homing ($22=1) and a reliable home position.</p>";
    if (key === "3") extra = "<p>Direction mask: X=1, Y=2, Z=4. Check each axis with a 10 mm jog afterwards.</p>";
    if (!await confirmDlg(`Write $${key}=${esc(val)}?`, "<p>This is stored in the Uno's EEPROM.</p>" + extra, "Write")) return;
    await api("POST", "/api/grbl/setting", { key, value: val, confirm: true }); toast(`$${key} written`); loadGrbl();
  });
};
$("applyDefaults").onclick = () => run(async () => {
  const d = await api("GET", "/api/grbl/defaults");
  if (!d.changes.length) { toast("GRBL already matches arduino/grbl_settings.txt"); return; }
  const rows = d.changes.map((c) => `<tr><td>$${c.key}</td><td>${c.from ?? "—"} → <b>${esc(c.to)}</b></td><td>${esc(c.name)}</td></tr>`).join("");
  if (!await confirmDlg(`Write ${d.changes.length} setting(s) to EEPROM?`,
      `<table>${rows}</table><p class="hint">Not touched: ${d.kept.map((k) => "$" + k).join(", ")} (direction mask, soft limits, homing: set these yourself during bring-up).</p>`, "Write settings")) return;
  const r = await api("POST", "/api/grbl/defaults", { confirm: true });
  const bad = r.results.filter((x) => !x.ok);
  toast(bad.length ? `${bad.length} setting(s) failed: see Console` : "Plotter defaults written", bad.length > 0);
  loadGrbl();
});

// ------------------------------------------------------------------ software updates
function renderUpdate(st, enabled) {
  $("swVersion").textContent = st.current || "—";
  $("updRepo").textContent = S.cfg.update_repo || "";
  if (!enabled) {
    $("swMode").textContent = "(running from source: updates come with git pull)";
    ["updCheck", "updDownload", "updInstall"].forEach((id) => $(id).classList.add("hidden"));
    return;
  }
  const info = st.info, avail = info && info.available;
  $("swMode").textContent = st.mode === "python" ? "(Python install)" : "(installed app)";
  $("updDownload").classList.toggle("hidden", !(avail && ["ready", "error"].includes(st.state) && info.package));
  $("updDownload").textContent = st.mode === "python" ? "Download and prepare update" : "Download update";
  $("updInstall").classList.toggle("hidden", st.state !== "downloaded");
  $("updReveal").classList.toggle("hidden", st.state !== "downloaded" || st.mode === "python");
  $("updBar").classList.toggle("hidden", !["downloading", "preparing"].includes(st.state));
  $("updFill").style.width = Math.round((st.progress || 0) * 100) + "%";
  let msg = "";
  if (st.state === "checking") msg = "Checking GitHub…";
  else if (st.state === "error") msg = "⚠ " + st.error;
  else if (st.state === "downloading") msg = `Downloading ${Math.round(st.progress * 100)}%…`;
  else if (st.state === "preparing") msg = "Installing libraries for the new version (up to a few minutes)… The plotter keeps working meanwhile.";
  else if (st.state === "downloaded") msg = S.installError ? "⚠ " + S.installError
    : `Version ${info.latest} downloaded and verified. Ready to install.`;
  else if (info && avail) msg = `Version ${info.latest} is available (you have ${st.current}).` + (info.package ? "" : " This release has no package for this kind of install.");
  else if (info) msg = `You have the latest version (${st.current}).`;
  $("updStatus").textContent = msg;
  $("updNotes").textContent = avail ? (info.name + "\n\n" + (info.notes || "")) : "";
  $("updNotes").classList.toggle("hidden", !avail);
  const bar = $("updateBar");
  bar.classList.toggle("hidden", !avail || S.updateDismissed);
  if (avail) $("updateBarText").textContent = `Update available: version ${info.latest}`;
}
async function pollUpdate() {
  const r = await api("GET", "/api/update");
  renderUpdate(r.status, r.enabled);
  if (["downloading", "preparing", "checking"].includes(r.status.state)) setTimeout(pollUpdate, 500);
  return r;
}
$("updCheck").onclick = () => run(async () => { await api("POST", "/api/update/check"); await pollUpdate(); });
$("updDownload").onclick = () => run(async () => { await api("POST", "/api/update/download"); pollUpdate(); });
$("updInstall").onclick = () => run(async () => {
  if (!await confirmDlg("Install the update?", "<p>The USB connection is closed (motors stay powered) and the app restarts with the new version. Click Connect again afterwards.</p>", "Install")) return;
  S.installError = null;
  try {
    const r = await api("POST", "/api/update/install", { confirm: true });
    toast(r.note);
    if (r.close_window) { S.closing = true; setTimeout(() => window.close(), 1500); }
  } catch (e) {
    S.installError = e.message;
    await pollUpdate();
    throw e;
  }
});
$("updReveal").onclick = () => run(() => api("POST", "/api/update/reveal"));
document.querySelector('[data-cfg="check_updates"]').onchange = (e) =>
  run(() => api("POST", "/api/config", { check_updates: e.target.checked }));
$("updateBarBtn").onclick = () => { document.querySelector('.tabs [data-tab="settings"]').click(); };

// closing the app window during a plot stops the plot (safe stop), so ask first
window.addEventListener("beforeunload", (e) => {
  const j = S.state && S.state.job;
  if (!S.closing && j && (j.state === "running" || j.state === "paused")) { e.preventDefault(); e.returnValue = ""; }
});

// ------------------------------------------------------------------ start
(async () => {
  await run(loadConfig);
  await run(loadPorts);
  run(loadFonts);
  const st = await (await fetch("/api/state")).json();
  render(st);
  connectEvents();
  loadFiles();
  const u = await run(pollUpdate);
  if (u && u.enabled && S.cfg.check_updates && u.status.state === "idle") {
    run(async () => { await api("POST", "/api/update/check"); await pollUpdate(); });
  }
})();
