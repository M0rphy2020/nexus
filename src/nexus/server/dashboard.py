"""Embedded single-file web dashboard for the local NEXUS server.

The dashboard is intentionally self-contained: no external assets, no CDN, no
network egress. It renders telemetry fetched from the same read-only JSON API
that external tooling would use.
"""

DASHBOARD_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>NEXUS — local read-only console</title>
<style>
  :root { color-scheme: dark; }
  body { margin: 0; background: #090c11; color: #e7ebf2; font-family: system-ui, sans-serif; }
  header { display: flex; align-items: center; gap: 12px; padding: 14px 22px; border-bottom: 1px solid #1c2430; }
  header h1 { font-size: 17px; letter-spacing: 2px; margin: 0; }
  header .sub { color: #768297; font-size: 12px; }
  header .state { margin-left: auto; font-size: 12px; font-weight: 700; color: #70d59a; }
  main { display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 14px; padding: 18px 22px; }
  .card { background: #101620; border: 1px solid #202a37; border-radius: 12px; padding: 14px 16px; }
  .card h2 { font-size: 11px; letter-spacing: 1px; color: #778398; margin: 0 0 10px; text-transform: uppercase; }
  .big { font-size: 22px; font-weight: 750; margin: 2px 0 10px; }
  .meter { background: #202733; border-radius: 4px; height: 7px; overflow: hidden; margin: 4px 0 12px; }
  .meter i { display: block; height: 100%; background: #718cff; }
  .row { display: flex; justify-content: space-between; gap: 10px; font-size: 12.5px; padding: 3px 0; color: #c8d0dc; }
  .ok { color: #70d59a; } .warn { color: #eeb96e; } .err { color: #e06c75; } .dim { color: #768297; }
  table { width: 100%; border-collapse: collapse; font-size: 12.5px; }
  td, th { text-align: left; padding: 4px 6px; border-bottom: 1px solid #1b2430; }
  th { color: #778398; font-size: 10.5px; text-transform: uppercase; letter-spacing: 1px; }
  ul { margin: 0; padding-left: 18px; font-size: 12.5px; } li { padding: 2px 0; }
  button { background: #171e29; color: #dbe1ea; border: 1px solid #2a3544; border-radius: 8px; padding: 6px 12px; cursor: pointer; font-size: 12px; }
  button:hover { background: #202a38; }
</style>
</head>
<body>
<header>
  <h1>NEXUS</h1>
  <span class="sub" id="hostline">local read-only console</span>
  <span class="state" id="connstate">LIVE</span>
  <button id="pause">Pause</button>
</header>
<main>
  <div class="card"><h2>System</h2><div class="big" id="hostname">—</div>
    <div class="row"><span>Kernel</span><span id="kernel">—</span></div>
    <div class="row"><span>Platform</span><span id="platform">—</span></div>
    <div class="row"><span>Python</span><span id="python">—</span></div>
    <div class="row"><span>NEXUS</span><span id="version">—</span></div></div>
  <div class="card"><h2>Resources</h2>
    <div class="row"><span>CPU load</span><span id="cpuval">—</span></div><div class="meter"><i id="cpubar"></i></div>
    <div class="row"><span>Memory</span><span id="memval">—</span></div><div class="meter"><i id="membar"></i></div>
    <div class="row"><span>Disk</span><span id="diskval">—</span></div><div class="meter"><i id="diskbar"></i></div>
    <div class="row dim"><span>Network interfaces</span><span id="netval">—</span></div>
    <canvas id="sparkline" width="280" height="60" style="width:100%;height:60px;margin-top:4px;"></canvas></div>
  <div class="card"><h2>Health</h2><div class="big" id="health">—</div><div id="checks"></div></div>
  <div class="card"><h2>Findings</h2><div class="big" id="findingcount">—</div><ul id="findings"></ul></div>
  <div class="card"><h2>Forecast</h2><ul id="forecast"><li>waiting for history…</li></ul></div>
  <div class="card"><h2>Top processes</h2><table id="procs"><tr><th>PID</th><th>Command</th><th>CPU%</th><th>MEM%</th></tr></table></div>
  <div class="card"><h2>Services</h2><div class="big" id="servcount">—</div><ul id="failedunits"></ul></div>
  <div class="card"><h2>Packages</h2><div class="big" id="pkgcount">—</div><ul id="pkgitems"></ul></div>
  <div class="card"><h2>Audit history</h2><table id="history"></table></div>
</main>
<script>
const params = new URLSearchParams(location.search);
const token = params.get("token") || "";
const suffix = token ? ("?token=" + encodeURIComponent(token)) : "";
let paused = false;
document.getElementById("pause").onclick = () => { paused = !paused; document.getElementById("pause").textContent = paused ? "Resume" : "Pause"; };
async function j(path) { const r = await fetch(path + suffix); const body = await r.json(); if (!r.ok) { throw new Error(body.error || r.status); } return body; }
function txt(id, value) { document.getElementById(id).textContent = value; }
function pctbar(barId, percent) { const el = document.getElementById(barId); el.style.width = Math.max(0, Math.min(100, percent)) + "%"; }
function cls(value) { return value === "ok" ? "ok" : (value === "warn" ? "warn" : "dim"); }
async function safe(path) {
  try { return { data: await j(path), error: null }; }
  catch (error) { return { data: null, error: error.message }; }
}
async function loop() {
  const views = {
    health: await safe("/api/health"), status: await safe("/api/status"), doctor: await safe("/api/doctor"),
    diagnose: await safe("/api/diagnose"), top: await safe("/api/top?limit=8"),
    services: await safe("/api/services"), packages: await safe("/api/packages"), history: await safe("/api/history?limit=10"),
    observations: await safe("/api/observations?limit=500"),
  };
  const errors = [];
  for (const [name, view] of Object.entries(views)) { if (view.error) { errors.push(name + ": " + view.error); } }
  const d = (name) => views[name].data;

  if (d("health")) { txt("version", d("health").version); }
  if (d("status")) {
    const s = d("status");
    txt("hostname", s.hostname || "unavailable");
    txt("kernel", s.kernel || "—"); txt("platform", s.platform || "—"); txt("python", s.python_version || "—");
    const cpu = s.cpu ? s.cpu.load_percent : 0, mem = s.memory ? s.memory.used_percent : 0, disk = s.disk ? s.disk.used_percent : 0;
    txt("cpuval", cpu.toFixed(1) + "%"); pctbar("cpubar", cpu);
    txt("memval", mem.toFixed(1) + "%"); pctbar("membar", mem);
    txt("diskval", disk.toFixed(1) + "%"); pctbar("diskbar", disk);
    txt("netval", s.network ? s.network.length : "—");
  } else {
    txt("hostname", "telemetry unavailable");
  }
  const healthEl = document.getElementById("health");
  if (d("doctor")) {
    const doc = d("doctor");
    healthEl.textContent = doc.status ? doc.status.toUpperCase() : "unavailable";
    healthEl.className = "big " + (doc.status === "healthy" ? "ok" : "warn");
    document.getElementById("checks").innerHTML = (doc.checks || []).map(c =>
      `<div class="row"><span>${c.name}</span><span class="${cls(c.status)}">${c.detail}</span></div>`).join("");
  } else {
    healthEl.textContent = "UNAVAILABLE";
    healthEl.className = "big err";
  }
  if (d("diagnose")) {
    const dg = d("diagnose");
    txt("findingcount", dg.finding_count + " finding(s) / " + dg.incident_count + " incident(s)");
    document.getElementById("findings").innerHTML = (dg.findings || []).slice(0, 6).map(f =>
      `<li>${f.severity === "warning" ? "&#9888;" : "&#8505;"} ${f.title}</li>`).join("") || "<li>none</li>";
  } else {
    txt("findingcount", "unavailable");
  }
  if (d("observations")) {
    const obs = d("observations").observations || [];
    const canvas = document.getElementById("sparkline");
    if (canvas && obs.length > 1) {
      const ctx = canvas.getContext("2d");
      const w = canvas.width, h = canvas.height;
      ctx.clearRect(0, 0, w, h);
      const series = [
        {key: "cpu", sub: "load_percent", color: "#718cff", label: "CPU"},
        {key: "memory", sub: "used_percent", color: "#70d59a", label: "MEM"},
        {key: "disk", sub: "used_percent", color: "#eeb96e", label: "DISK"},
      ];
      for (const s of series) {
        const values = obs.map(o => (o.snapshot && o.snapshot[s.key] && o.snapshot[s.key][s.sub]) || 0);
        if (values.length < 2) continue;
        ctx.strokeStyle = s.color;
        ctx.lineWidth = 1.5;
        ctx.beginPath();
        for (let i = 0; i < values.length; i++) {
          const x = (i / (values.length - 1)) * w;
          const y = h - (values[i] / 100) * h;
          if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
        }
        ctx.stroke();
      }
      ctx.fillStyle = "#778398";
      ctx.font = "10px system-ui";
      ctx.fillText("CPU/MEM/DISK trend", 4, 11);
    }
  }
  const forecastList = document.getElementById("forecast");
  if (d("observations")) {
    const fc = d("observations").forecasts || [];
    forecastList.innerHTML = fc.map(f => {
      const label = f.metric === "disk_used_percent" ? "Disk" : (f.metric === "memory_used_percent" ? "Memory" : f.metric);
      if (f.days_remaining != null) {
        return `<li class='warn'>&#9203; ${label}: reaches ${f.threshold}% in ~${f.days_remaining} day(s) (r&sup2;=${f.r_squared})</li>`;
      }
      return `<li class='dim'>${label}: no credible trend yet (${f.samples} obs)</li>`;
    }).join("") || "<li class='dim'>no history yet</li>";
  } else {
    forecastList.innerHTML = "<li class='err'>forecast unavailable</li>";
  }
  const procs = document.getElementById("procs");
  if (d("top")) {
    procs.innerHTML = "<tr><th>PID</th><th>Command</th><th>CPU%</th><th>MEM%</th></tr>" +
      (d("top").by_cpu || []).map(p => `<tr><td>${p.pid}</td><td>${p.command}</td><td>${p.cpu_percent ?? "n/a"}</td><td>${p.memory_percent}</td></tr>`).join("");
  } else {
    procs.innerHTML = "<tr><td class='err'>process inspection unavailable</td></tr>";
  }
  const servEl = document.getElementById("servcount");
  if (d("services")) {
    const sv = d("services");
    const failedCount = sv.summary ? sv.summary.failed : 0;
    servEl.textContent = sv.count + " total / " + (sv.summary ? sv.summary.running : 0) + " running";
    servEl.className = "big " + (failedCount ? "err" : "ok");
    document.getElementById("failedunits").innerHTML = (sv.failed_units || []).slice(0, 6).map(u => `<li class="err">${u}</li>`).join("") || "<li class='ok'>no failed units</li>";
  } else {
    servEl.textContent = "unavailable";
    servEl.className = "big err";
  }
  const pkgEl = document.getElementById("pkgcount");
  if (d("packages")) {
    const pk = d("packages");
    pkgEl.textContent = pk.count + " update(s) — " + pk.package_manager;
    pkgEl.className = "big " + (pk.count ? "warn" : "ok");
    document.getElementById("pkgitems").innerHTML = (pk.updates || []).slice(0, 6).map(u => `<li>${u.repository}/${u.name}: ${u.current_version || "?"} -> ${u.available_version}</li>`).join("") || "<li>system up to date</li>";
  } else {
    pkgEl.textContent = "unavailable";
    pkgEl.className = "big err";
  }
  if (d("history")) {
    document.getElementById("history").innerHTML = "<tr><th>When</th><th>Source</th><th>What</th></tr>" +
      (d("history").entries || []).map(e => `<tr><td>${e.timestamp}</td><td>${e.source}</td><td>${e.source === "service" ? e.action + " " + e.target : e.job + " — " + (e.success ? "ok" : "failed")}</td></tr>`).join("");
  }
  const state = document.getElementById("connstate");
  if (!errors.length) { state.textContent = "LIVE"; state.className = "state"; }
  else { state.textContent = "LIVE · " + errors.length + " section error" + (errors.length > 1 ? "s" : ""); state.className = "state err"; }
}
loop(); setInterval(() => { if (!paused) loop(); }, 2000);
</script>
</body>
</html>
"""
