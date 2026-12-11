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
function undoBar(msg, onUndo) {
  const b = $("undoBar");
  b.querySelector("span").textContent = msg; b.classList.remove("hidden");
  clearTimeout(b._h); b._h = setTimeout(() => b.classList.add("hidden"), 8000);
  b.querySelector("button").onclick = () => { b.classList.add("hidden"); clearTimeout(b._h); run(onUndo); };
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
  if (b.dataset.tab === "setup") run(wzEnter);
  if (b.dataset.tab === "paper") run(ppEnter);
  if (b.dataset.tab === "plot" && S.cfg.paper_name) $("plotPaper").textContent = paperLabel();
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
  const m = st.mpos || [null, null, null];
  $("wzMx").textContent = fmt(m[0], 2); $("wzMy").textContent = fmt(m[1], 2); $("wzMz").textContent = fmt(m[2], 2);
  if ($("tab-setup").classList.contains("active")) wzRender();
  const wp = st.wpos || [null, null, null];
  $("ppWx").textContent = fmt(wp[0], 1); $("ppWy").textContent = fmt(wp[1], 1);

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
document.querySelectorAll("#steps, .wzsteps-mm").forEach((box) => box.onclick = (e) => {
  const b = e.target.closest("button"); if (!b) return;
  S.step = parseFloat(b.dataset.step);
  document.querySelectorAll("#steps button, .wzsteps-mm button").forEach((x) =>
    x.classList.toggle("active", parseFloat(x.dataset.step) === S.step));
});
function jog(dir) {
  const d = { x: 0, y: 0, z: 0 }; d[dir[0]] = dir[1] === "+" ? S.step : -S.step;
  if (dir[0] === "z") d.z = Math.min(Math.abs(d.z), 32) * Math.sign(d.z);
  return run(async () => { const r = await api("POST", "/api/jog", d); if (r && r.note) toast(r.note); });
}
document.querySelectorAll("[data-jog]").forEach((b) => b.onclick = () => jog(b.dataset.jog));
$("jogCancel").onclick = () => run(() => api("POST", "/api/jog/cancel"));
document.addEventListener("keydown", (e) => {
  if (!["tab-move", "tab-setup", "tab-paper"].some((id) => $(id).classList.contains("active"))) return;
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
    const name = del.dataset.del;
    await api("DELETE", "/api/files/" + encodeURIComponent(name));
    if (S.file === name) { S.file = null; $("selectedFile").textContent = ""; $("prepareBtn").disabled = true; }
    loadFiles(); undoBar(`Deleted ${name}`, async () => {
      await api("POST", "/api/files/" + encodeURIComponent(name) + "/restore"); loadFiles(); toast(`Restored ${name}`);
    }); }); }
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
function pageOpts() {  // the paper comes from Paper setup
  return { page: "custom", custom_w: S.cfg.paper_w, custom_h: S.cfg.paper_h, margin: S.cfg.margin, rotation: $("optRot").value };
}
function paperLabel() { return `${S.cfg.paper_name} · ${+S.cfg.paper_w} × ${+S.cfg.paper_h} mm · margin ${+S.cfg.margin} mm`; }
const isTextFile = (name) => /^text_/.test(name || "");
async function prepareFile(extraWarnings = []) {
  // Typed-text files are already laid out on a page-sized sheet: always actual size, never mirrored.
  const text = isTextFile(S.file);
  const r = await api("POST", "/api/prepare", {
    file: S.file, ...pageOpts(), fit: text ? "false" : $("optFit").value, mirror: text ? false : $("optMirror").checked,
    draw_feed: $("optDraw").value,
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
function jobBounds(j) {
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const p of j.preview.draw) for (const [x, y] of p) { x0 = Math.min(x0, x); y0 = Math.min(y0, y); x1 = Math.max(x1, x); y1 = Math.max(y1, y); }
  return x0 === Infinity ? null : [x0, y0, x1, y1];
}
function outsidePaper(j) {  // mm the drawing sticks out past each paper edge
  const b = jobBounds(j); if (!b) return [];
  const pw = j.page.width, ph = j.page.height, out = [], e = 0.05;
  if (b[0] < -e) out.push(`left ${(-b[0]).toFixed(1)} mm`);
  if (b[2] > pw + e) out.push(`right ${(b[2] - pw).toFixed(1)} mm`);
  if (b[1] < -e) out.push(`front ${(-b[1]).toFixed(1)} mm`);
  if (b[3] > ph + e) out.push(`back ${(b[3] - ph).toFixed(1)} mm`);
  return out;
}
// Draw the paper (true proportions), its margin, the pen lines and pen-up moves on a canvas.
function drawJob(c, j, maxH, showTravel = true) {
  if (!j || !c.offsetWidth) return;
  const pw = j.page.width, ph = j.page.height, pad = 16, m = +(j.margin ?? S.cfg.margin ?? 0);
  const b = jobBounds(j) || [0, 0, pw, ph];  // view = paper + anything sticking out of it
  const vx0 = Math.min(0, b[0]), vy0 = Math.min(0, b[1]), vx1 = Math.max(pw, b[2]), vy1 = Math.max(ph, b[3]);
  const vw = vx1 - vx0, vh = vy1 - vy0;
  const scale = Math.min((c.offsetWidth - 2 * pad) / vw, (maxH - 2 * pad) / vh);
  const W = c.offsetWidth, H = Math.round(vh * scale + 2 * pad), dpr = window.devicePixelRatio || 1;
  c.width = W * dpr; c.height = H * dpr; c.style.height = H + "px";
  const g = c.getContext("2d"); g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, W, H);
  const ox = (W - vw * scale) / 2;
  const X = (x) => ox + (x - vx0) * scale, Y = (y) => H - pad - (y - vy0) * scale;  // back of the paper at the top
  g.fillStyle = "#f7f4ec"; g.fillRect(X(0), Y(ph), pw * scale, ph * scale);
  g.strokeStyle = "#b9b2a0"; g.lineWidth = 1; g.strokeRect(X(0), Y(ph), pw * scale, ph * scale);
  if (m > 0 && 2 * m < Math.min(pw, ph)) {
    g.setLineDash([4, 4]); g.strokeStyle = "rgba(120,140,200,.6)";
    g.strokeRect(X(m), Y(ph - m), (pw - 2 * m) * scale, (ph - 2 * m) * scale); g.setLineDash([]);
  }
  if (showTravel) {
    g.lineWidth = 1; g.strokeStyle = "rgba(224,83,63,.55)"; g.setLineDash([3, 3]); g.beginPath();
    for (const [a, q] of j.preview.travel) { g.moveTo(X(a[0]), Y(a[1])); g.lineTo(X(q[0]), Y(q[1])); }
    g.stroke(); g.setLineDash([]);
  }
  g.lineWidth = Math.max(0.8, 0.4 * scale); g.lineJoin = "round"; g.lineCap = "round";
  const pass = (style, clipPaper) => {
    g.save(); g.beginPath();
    if (clipPaper) g.rect(X(0), Y(ph), pw * scale, ph * scale);
    else { g.rect(0, 0, W, H); g.rect(X(0), Y(ph), pw * scale, ph * scale); }
    g.clip("evenodd"); g.strokeStyle = style; g.beginPath();
    for (const p of j.preview.draw) { g.moveTo(X(p[0][0]), Y(p[0][1])); for (let i = 1; i < p.length; i++) g.lineTo(X(p[i][0]), Y(p[i][1])); }
    g.stroke(); g.restore();
  };
  pass("#1f2a44", true);   // on the paper
  pass("#e0533f", false);  // off the paper: red
  g.fillStyle = "#e0533f"; g.beginPath(); g.arc(X(0), Y(0), 4, 0, 7); g.fill();
  g.fillStyle = "#9aa0a6"; g.font = "11px system-ui";
  g.fillText("origin (front-left)", X(0) + 6, Y(0) + 14 < H ? Y(0) + 14 : Y(0) - 4);
  g.fillText(`${+pw.toFixed(1)} × ${+ph.toFixed(1)} mm`, X(0) + 4, Y(ph) - 4 > 10 ? Y(ph) - 4 : Y(ph) + 12);
}
function drawPreview() {
  const j = S.prepared; if (!j) return;
  drawJob($("preview"), j, 640);
  const out = outsidePaper(j);
  $("prevOut").textContent = out.length ? `✕ The drawing goes past the paper (${out.join(", ")}). Shown in red. Use "Fit to page" or a smaller size.` : "";
  $("prevOut").classList.toggle("hidden", !out.length);
}
window.addEventListener("resize", drawPreview);
$("startBtn").onclick = () => run(async () => {
  const j = S.prepared;
  const pw = +S.cfg.paper_w, ph = +S.cfg.paper_h;
  if (Math.abs(j.page.width - pw) > 0.5 || Math.abs(j.page.height - ph) > 0.5) {
    const turned = Math.abs(j.page.width - ph) <= 0.5 && Math.abs(j.page.height - pw) <= 0.5;
    if (!turned) throw new Error(`This job was prepared for ${+j.page.width.toFixed(1)} × ${+j.page.height.toFixed(1)} mm paper, `
      + `but Paper setup now says ${pw} × ${ph} mm. Click Prepare again.`);
  }
  const out = outsidePaper(j);
  const dlg = confirmDlg("Check the plot on the paper", `<canvas id="dlgPrev" class="dlgprev"></canvas>
     <p><b>${esc(j.source)}</b> on <b>${esc(S.cfg.paper_name)}</b> (${+j.page.width.toFixed(1)} × ${+j.page.height.toFixed(1)} mm) — about <b>${hms(j.stats.seconds)}</b>.</p>
     ${out.length ? `<p class="wzwarn">The drawing goes past the paper: ${esc(out.join(", "))} (red). The pen would draw off the paper.</p>` : ""}
     <p>Paper in place, origin marked at its front-left corner, pen height set, hands clear. The red STOP button stops safely.</p>`,
    out.length ? "Plot anyway" : "OK, start plotting");
  drawJob($("dlgPrev"), j, 360, false);
  if (!await dlg) return;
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
  $("optDraw").placeholder = S.cfg.draw_feed; $("plotPaper").textContent = paperLabel();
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
      `<table>${rows}</table><p class="hint">Not touched: ${d.kept.map((k) => "$" + k).join(", ")} (direction mask, soft limits and homing are set during bring-up; steps/mm and travel are kept once measured in Printer setup).</p>`, "Write settings")) return;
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

// ------------------------------------------------------------------ setup wizard
const WZ = { s: 0, d: null, touched: false, room: null };
const WZ_LAST = 7;
const WZ_AXIS = {
  2: { a: "X", title: "3 · X end (gantry)", btn: "Record X end",
    text: "Jog the gantry <b>RIGHT</b> (▶) until it is about <b>2 mm</b> from the right end. Use 10 mm steps, then 1 mm near the end. Don't let it touch the frame." },
  3: { a: "Y", title: "4 · Y end (head)", btn: "Record Y end",
    text: "Jog the head <b>towards you</b> (▼ front) until it is about <b>2 mm</b> from the front end of the gantry." },
  4: { a: "Z", title: "5 · Z end (pen slide)", btn: "Record Z end",
    text: "Jog the pen slide <b>DOWN</b> (Z▼) until it is about <b>2 mm</b> above its lowest point. Use 1 mm steps near the bottom." },
};
async function wzEnter() {
  S.cfg = await (await fetch("/api/config")).json();
  $("wzPenUp").value = S.cfg.pen_up_z; $("wzPenDown").value = Math.abs(S.cfg.pen_down_z);
  await wzLoad();
}
async function wzLoad() { WZ.d = (await api("GET", "/api/wizard")).wizard; wzRender(); }
function wzDone(s) {
  const d = WZ.d, st = S.state || {};
  if (!d) return false;
  if (s === 0) return !!(st.connected && st.homing_enabled);
  if (s === 1) return !!d.home || d.saved;
  if (s >= 2 && s <= 4) return !!d.ends[WZ_AXIS[s].a] || d.saved;
  if (s === 5) return d.saved && !!st.homed;
  if (s === 6) return WZ.touched;
  return false;
}
function wzHintFor(s) {
  const st = S.state || {};
  if (!st.connected) return "Connect first.";
  if (s === 0 && !st.homing_enabled) return "Turn homing on first.";
  if (s === 1) return "Click Home.";
  if (s >= 2 && s <= 4) return `Jog to the end, then click "${WZ_AXIS[s].btn}".`;
  if (s === 5) return WZ.d && WZ.d.saved ? "Click Home again." : "Save the limits first.";
  return "";
}
function wzRender() {
  const d = WZ.d; if (!d) return;
  const st = S.state || {}, s = WZ.s;
  document.querySelectorAll("#wzList li").forEach((li) => {
    const n = +li.dataset.s; li.classList.toggle("cur", n === s); li.classList.toggle("done", n !== s && wzDone(n));
  });
  document.querySelectorAll(".wzpanel").forEach((p) => p.classList.toggle("cur", p.dataset.s.split(",").map(Number).includes(s)));
  $("wzHomingOff").classList.toggle("hidden", !(st.connected && !st.homing_enabled));
  $("wzSoftNote").classList.toggle("hidden", Number(d.current[20]) !== 1);
  const m23 = d.current[23];
  if (m23 !== undefined && m23 !== null) {
    const neg = (bit) => (Number(m23) >> bit) & 1;  // bit set = homes towards minus
    $("wzHomeDirs").innerHTML = `Z goes <b>${neg(2) ? "down" : "up"}</b> first, then the gantry goes <b>${neg(0) ? "left" : "right"}</b>
      and the head goes to the <b>${neg(1) ? "front" : "back"}</b>, each to its switch ($23=${Number(m23)}).
      If an axis moves <b>away</b> from its switch, press STOP and flip that axis's bit in $23.`;
  }
  $("wzHomeRec").textContent = d.home ? `Homed. Machine position: X ${fmt(d.home[0], 2)}  Y ${fmt(d.home[1], 2)}  Z ${fmt(d.home[2], 2)}` : "";
  const ax = WZ_AXIS[s];
  if (ax) {
    $("wzAxisTitle").textContent = ax.title; $("wzAxisText").innerHTML = ax.text; $("wzMark").textContent = ax.btn;
    const e = d.ends[ax.a];
    $("wzAxisRec").textContent = e ? `Recorded: moved ${fmt(d.travel[ax.a], 1)} mm from home` : "";
    $("wzMark").disabled = !d.home;
  }
  if (s === 5) {
    const rows = ["X", "Y", "Z"].map((a, i) => {
      const k = 130 + i, nv = d.settings[k] ?? d.settings[String(k)];
      return `<tr><td>${a}</td><td>${d.travel[a] !== undefined ? fmt(d.travel[a], 1) : "—"}</td>
        <td><b>${nv !== undefined ? nv : "—"}</b></td><td>${d.current[k] ?? "—"}</td></tr>`;
    }).join("");
    $("wzTable").innerHTML = `<tr><th>Axis</th><th>Measured mm</th><th>New $13x</th><th>Now on the Uno</th></tr>${rows}`;
    const probs = d.saved ? [] : d.problems;
    $("wzProblems").textContent = probs.join(" "); $("wzProblems").classList.toggle("hidden", !probs.length);
    $("wzSave").disabled = d.saved || probs.length > 0;
    $("wzRehome").classList.toggle("hidden", !(d.saved && !st.homed));
  }
  $("wzPenTestDown").disabled = !WZ.touched; $("wzPenTestUp").disabled = !WZ.touched;
  if (ax && d.home && st.mpos) {
    const i = "XYZ".indexOf(ax.a);
    $("wzMoved").textContent = fmt(Math.abs(st.mpos[i] - d.home[i]), 1) + " mm";
  } else $("wzMoved").textContent = "—";
  const soft = Number(d.current[20]) === 1;
  $("wzSoft").textContent = soft ? "ON (old limits can stop the axis early: go back to Home)" : "off";
  if (s === WZ_LAST) {
    const c = d.current;
    $("wzSummary").innerHTML = `Travel on the Uno: X <b>${c[130] ?? "—"}</b> · Y <b>${c[131] ?? "—"}</b> · Z <b>${c[132] ?? "—"}</b> mm,
      soft limits <b>${Number(c[20]) === 1 ? "on" : "off"}</b>.<br>Pen-up <b>${S.cfg.pen_up_z}</b> mm, pen-down <b>${S.cfg.pen_down_z}</b> mm.`;
  }
  const c0 = d.current;
  $("wzStX").textContent = c0[100] ?? "—"; $("wzStY").textContent = c0[101] ?? "—"; $("wzStZ").textContent = c0[102] ?? "—";
  const sw = d.steps_warnings || [];
  $("wzStWarn").textContent = sw.join(" "); $("wzStWarn").classList.toggle("hidden", !sw.length);
  const required = s <= 5;
  $("wzNext").disabled = s >= WZ_LAST || (required && !wzDone(s));
  $("wzNext").textContent = !required && !wzDone(s) && s < WZ_LAST ? "Skip" : "Next";
  $("wzBack").disabled = s === 0;
  $("wzHint").textContent = required && !wzDone(s) ? wzHintFor(s) : "";
}
function wzGo(s) { WZ.s = Math.max(0, Math.min(WZ_LAST, s)); wzRender(); }
$("wzNext").onclick = () => wzGo(WZ.s + 1);
$("wzBack").onclick = () => wzGo(WZ.s - 1);
$("wzList").onclick = (e) => { const li = e.target.closest("li"); if (li) wzGo(+li.dataset.s); };
document.querySelectorAll(".wzCancel").forEach((b) => b.onclick = () => run(() => api("POST", "/api/jog/cancel")));
$("wzHomingOn").onclick = () => run(async () => {
  if (!await confirmDlg("Turn homing on?", "<p>Writes <b>$22=1</b> to the Uno's EEPROM. From now on GRBL starts locked until it has homed.</p>", "Turn on")) return;
  await api("POST", "/api/grbl/setting", { key: 22, value: 1, confirm: true }); toast("Homing on"); await wzLoad();
});
async function wzStepsPreset(m) {
  const v = m === 16 ? "80 / 80 / 50.93" : "40 / 40 / 25.465";
  if (!await confirmDlg(`Set steps/mm for 1/${m} step?`, `<p>Writes <b>$100 / $101 / $102 = ${v}</b> to the Uno's EEPROM.
    If the travel ($130-$132) is smaller than 220 / 330 / 32 mm it is set to that too, so homing can reach the switches.</p>
    <p>Home again afterwards, then measure the limits.</p>`, "Write")) return;
  const r = await api("POST", "/api/wizard/steps_preset", { microsteps: m, confirm: true });
  WZ.d = r.wizard; wzRender(); toast("Steps/mm written. Home again.");
}
$("wzSt16").onclick = () => run(() => wzStepsPreset(16));
$("wzSt8").onclick = () => run(() => wzStepsPreset(8));
$("wzRuMove").onclick = () => run(async () => {
  const body = { axis: $("wzRuAxis").value, distance: +$("wzRuDist").value };
  try { await api("POST", "/api/wizard/testmove", body); }
  catch (e) {
    if (!/Soft limits are on/.test(String(e.message || e))) throw e;
    if (!await wzSoftOff()) return;
    await api("POST", "/api/wizard/testmove", body);
  }
  $("wzRuRec").textContent = `Asked for ${body.distance} mm on ${body.axis}. Measure the real distance and type it in.`;
  await wzLoad();
});
$("wzRuFix").onclick = () => run(async () => {
  const axis = $("wzRuAxis").value, commanded = +$("wzRuDist").value, measured = +$("wzRuMeas").value;
  if (!(measured > 0)) { toast("Type the distance you measured first."); return; }
  const key = 100 + "XYZ".indexOf(axis);
  if (!await confirmDlg(`Correct ${axis} steps/mm?`, `<p>Asked for <b>${commanded} mm</b>, measured <b>${measured} mm</b>.</p>
    <p>Writes a new <b>$${key}</b> to the Uno's EEPROM. Home again afterwards.</p>`, "Write")) return;
  const r = await api("POST", "/api/wizard/calibrate", { axis, commanded, measured, confirm: true });
  WZ.d = r.wizard; wzRender(); $("wzRuRec").textContent = r.note; $("wzRuMeas").value = "";
});
async function wzSoftOff() {
  if (!await confirmDlg("Turn soft limits off while measuring?", "<p>Writes <b>$20=0</b>. The old limits would stop the axes before the real ends. They are turned back on when you save.</p>", "Turn off")) return false;
  await api("POST", "/api/wizard/softlimits_off", { confirm: true });
  return true;
}
$("wzHome").onclick = () => run(async () => {
  if (Number(WZ.d.current[20]) === 1 && !await wzSoftOff()) return;
  toast("Homing… Z first, then X and Y");
  let r = await fetch("/api/wizard/home", { method: "POST" }).then((x) => x.json());
  if (!r.ok && r.soft_limits_on) {  // the app's copy of $20 was out of date
    if (!await wzSoftOff()) return;
    toast("Homing… Z first, then X and Y");
    r = await fetch("/api/wizard/home", { method: "POST" }).then((x) => x.json());
  }
  if (!r.ok) throw new Error(r.error || "Homing failed");
  WZ.d = r.wizard; toast("Homed"); wzRender();
});
$("wzMark").onclick = () => run(async () => {
  const a = WZ_AXIS[WZ.s].a;
  WZ.d = (await api("POST", "/api/wizard/mark", { axis: a })).wizard; toast(`${a} end recorded`); wzRender();
});
$("wzSave").onclick = () => run(async () => {
  const v = WZ.d.settings, g = (k) => v[k] ?? v[String(k)];
  if (!await confirmDlg("Save the limits to the Uno?", `<p>Writes to EEPROM:<br><b>$130=${g(130)}</b> (X) · <b>$131=${g(131)}</b> (Y) · <b>$132=${g(132)}</b> (Z)<br>and <b>$20=1</b> (soft limits on).</p><p>Then home again.</p>`, "Save")) return;
  const r = await api("POST", "/api/wizard/save", { confirm: true });
  WZ.d = r.wizard; toast(r.note); wzRender();
});
$("wzManSave").onclick = () => run(async () => {
  const m = { 130: $("wzManX").value, 131: $("wzManY").value, 132: $("wzManZ").value };
  if (!m[130] || !m[131] || !m[132]) throw new Error("Enter all three numbers");
  if (!await confirmDlg("Save the typed limits to the Uno?", `<p>Writes to EEPROM:<br><b>$130=${esc(m[130])}</b> (X) · <b>$131=${esc(m[131])}</b> (Y) · <b>$132=${esc(m[132])}</b> (Z)<br>and <b>$20=1</b> (soft limits on).</p><p>Then home again.</p>`, "Save")) return;
  const r = await api("POST", "/api/wizard/save", { confirm: true, manual: m });
  WZ.d = r.wizard; toast(r.note); wzRender();
});
$("wzRehome").onclick = () => run(async () => { toast("Homing… Z first, then X and Y"); await api("POST", "/api/home"); toast("Homed with the new limits"); await wzLoad(); });
$("wzTouch").onclick = () => run(async () => {
  if (!await confirmDlg("Store the pen-down height?", "<p>The pen tip must <b>just touch</b> the paper. This stores Z0 (G54) in the Uno's EEPROM.</p>", "Store")) return;
  const r = await api("POST", "/api/wizard/penheight", { confirm: true });
  WZ.touched = true; WZ.room = r.room;
  const el = $("wzPenRec");
  el.innerHTML = `Stored. Room above the paper ${fmt(r.room.above, 1)} mm, below ${fmt(r.room.below, 1)} mm.` +
    r.room.warnings.map((w) => `<div class="wzwarn">${esc(w)}</div>`).join("");
  toast(r.note); wzRender();
});
$("wzPenSave").onclick = () => run(async () => {
  const up = parseFloat($("wzPenUp").value), depth = parseFloat($("wzPenDown").value);
  if (!(up > 0) || !(depth > 0)) throw new Error("Enter both values");
  if (WZ.room && up > WZ.room.above - 0.5) throw new Error(`Pen-up ${up} mm doesn't fit: only ${fmt(WZ.room.above, 1)} mm of room above the paper.`);
  const r = await api("POST", "/api/config", { pen_up_z: up, pen_down_z: -depth });
  S.cfg = r.config; $("wzPenUp").value = S.cfg.pen_up_z; $("wzPenDown").value = Math.abs(S.cfg.pen_down_z);
  toast(r.notes && r.notes.length ? "Saved (adjusted: " + r.notes.join("; ") + ")" : "Pen settings saved");
});
$("wzPenTestDown").onclick = () => run(() => api("POST", "/api/pen/down"));
$("wzPenTestUp").onclick = () => run(() => api("POST", "/api/pen/up"));

// ------------------------------------------------------------------ paper setup
const PP = { fit: null };
async function ppEnter() {
  const r = await api("GET", "/api/paper");
  ppShow(r.paper, r.fit);
}
function ppShow(paper, fit) {
  S.cfg.paper_name = paper.name; S.cfg.paper_w = paper.w; S.cfg.paper_h = paper.h; S.cfg.margin = paper.margin;
  $("ppW").value = paper.w; $("ppH").value = paper.h; $("ppMargin").value = paper.margin;
  const opt = [...$("ppPreset").options].find((o) => o.value.split("|")[0] === paper.name);
  $("ppPreset").value = opt ? opt.value : "Custom";
  ppFit(fit); ppDraw();
}
function ppFit(fit) {
  PP.fit = fit; const el = $("ppFit");
  if (!fit) { el.textContent = ""; return; }
  const all = fit.problems.concat(fit.z_problems || []);
  if (all.length) { el.innerHTML = all.map((p) => `<div class="wzwarn">✕ ${esc(p)}</div>`).join(""); return; }
  el.textContent = fit.checked ? "✓ The paper fits inside the machine travel from this corner." : (fit.note || "");
}
function ppDraw() {
  const c = $("ppCanvas"), W = c.width = c.offsetWidth || 600, H = c.height = 220, g = c.getContext("2d");
  const pw = +$("ppW").value || 1, ph = +$("ppH").value || 1, m = +$("ppMargin").value || 0;
  const s = Math.min((W - 40) / pw, (H - 30) / ph), x0 = (W - pw * s) / 2, y0 = 12;
  g.clearRect(0, 0, W, H);
  g.fillStyle = "#f7f4ec"; g.fillRect(x0, y0, pw * s, ph * s);
  g.setLineDash([5, 4]); g.strokeStyle = "#e0533f"; g.strokeRect(x0 + m * s, y0 + m * s, (pw - 2 * m) * s, (ph - 2 * m) * s); g.setLineDash([]);
  g.fillStyle = "#1f2a44"; g.beginPath(); g.arc(x0, y0 + ph * s, 5, 0, 7); g.fill();
  g.fillStyle = "#9aa0a6"; g.font = "12px system-ui";
  g.fillText("back", x0 + pw * s / 2 - 14, y0 + 14);
  g.fillText("origin (front-left)", x0 + 8, y0 + ph * s - 6);
  g.fillText(`${pw} × ${ph} mm, drawing area ${Math.max(pw - 2 * m, 0)} × ${Math.max(ph - 2 * m, 0)} mm`, 8, H - 4);
}
$("ppPreset").onchange = () => {
  const [name, w, h] = $("ppPreset").value.split("|");
  if (w) { $("ppW").value = w; $("ppH").value = h; }
  ppDraw();
};
["ppW", "ppH", "ppMargin"].forEach((id) => $(id).oninput = () => {
  if (id !== "ppMargin") $("ppPreset").value = "Custom";
  ppDraw();
});
async function ppSave() {
  const v = $("ppPreset").value, name = v === "Custom" ? "Custom" : v.split("|")[0];
  const r = await api("POST", "/api/paper", { paper_name: name, paper_w: $("ppW").value, paper_h: $("ppH").value, margin: $("ppMargin").value });
  ppShow(r.paper, r.fit);
  $("plotPaper").textContent = paperLabel();
  toast(r.notes && r.notes.length ? "Saved (adjusted: " + r.notes.join("; ") + ")" : "Paper saved");
}
$("ppSave").onclick = () => run(ppSave);
$("ppPenUp").onclick = () => run(() => api("POST", "/api/pen/up"));
$("ppOrigin").onclick = () => run(async () => {
  if (!await confirmDlg("Mark the front-left corner here?", "<p>The pen tip must be over the paper's <b>front-left corner</b>. This stores X0 Y0 (G54) in the Uno's EEPROM. Every plot is placed from this corner.</p>", "Mark corner")) return;
  const r = await api("POST", "/api/origin/set"); toast(r.note);
  setTimeout(() => run(ppEnter), 600);
});
$("ppCorner").onclick = () => run(async () => {
  const st = S.state || {};
  if (st.state !== "Idle" || !st.wpos) throw new Error("Wait until the machine has stopped.");
  const w = Math.round(st.wpos[0] * 2) / 2, h = Math.round(st.wpos[1] * 2) / 2;
  if (w < 20 || h < 20) throw new Error(`The pen is ${fmt(st.wpos[0], 1)} × ${fmt(st.wpos[1], 1)} mm from the front-left corner. Mark the front-left corner first, then jog to the back-right corner.`);
  if (!await confirmDlg("Use this corner for the paper size?", `<p>Paper size: <b>${w} × ${h} mm</b> (width × height).</p>`, "Use it")) return;
  $("ppPreset").value = "Custom"; $("ppW").value = w; $("ppH").value = h;
  await ppSave();
});
$("ppFrame").onclick = () => run(async () => {
  if (!await confirmDlg("Trace the paper outline?", `<p>The pen goes up, then round the edge of the paper (${+S.cfg.paper_w} × ${+S.cfg.paper_h} mm) from the front-left corner. Hands clear of the gantry.</p>`, "Trace")) return;
  await api("POST", "/api/paper/frame"); toast("Tracing the paper outline, pen up");
});
$("plotPaperBtn").onclick = () => document.querySelector('.tabs button[data-tab="paper"]').click();
