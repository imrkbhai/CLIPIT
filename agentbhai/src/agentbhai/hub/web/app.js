const $ = (sel, el = document) => el.querySelector(sel);
const view = $("#view");
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const pill = (s) => `<span class="pill ${esc(String(s).split(":")[0].replace(/\s+/g, "_"))}">${esc(s)}</span>`;
const PLATFORMS = ["youtube", "instagram", "facebook", "x", "tiktok"];
const STUDIO_PLATFORMS = ["youtube", "instagram", "facebook"];
let timer = null;

async function api(path, options = {}) {
  const headers = { "Content-Type": "application/json" };
  const key = localStorage.getItem("agentbhai-hub-key");
  if (key) headers["x-api-key"] = key;
  const res = await fetch(path, { ...options, headers, body: options.body ? JSON.stringify(options.body) : undefined });
  const text = await res.text();
  let data; try { data = JSON.parse(text); } catch { data = text; }
  if (res.status === 401) { const k = prompt("API key for this hub"); if (k) { localStorage.setItem("agentbhai-hub-key", k); return api(path, options); } }
  if (!res.ok) throw new Error((data && data.detail) || text || res.statusText);
  return data;
}

function toast(msg, bad = false) {
  const t = $("#toast"); t.textContent = msg; t.style.borderColor = bad ? "var(--bad)" : "var(--line)";
  t.style.display = "block"; clearTimeout(t._h); t._h = setTimeout(() => (t.style.display = "none"), 4500);
}

async function act(fn, ok) {
  try { const r = await fn(); if (ok) toast(ok); route(); return r; } catch (e) { toast(e.message, true); }
}

const checks = (name, list, selected) => `<div class="checks">${list.map((p) =>
  `<label><input type="checkbox" name="${name}" value="${p}" ${selected.includes(p) ? "checked" : ""}> ${p}</label>`).join("")}</div>`;
const checked = (name, root = document) => [...root.querySelectorAll(`input[name=${name}]:checked`)].map((i) => i.value);

// ---------------- pages
const pages = {
  async overview() {
    const [o, s] = await Promise.all([api("api/overview"), api("api/services")]);
    const counts = (obj) => Object.entries(obj).map(([k, v]) => `${pill(k)} ${v}`).join(" ") || '<span class="muted">none</span>';
    view.innerHTML = `<h2>Overview</h2>
      ${o.model_configured ? "" : `<div class="card"><h4>No text model configured</h4><p class="muted">Set <code>AGENTBHAI_HUB_MODEL</code> (an Ollama model, e.g. qwen2.5:7b) in <code>.env</code>, or create <code>workspace/agentbhai.json</code> with providers (Ollama, Gemini/OpenAI-compatible, OpenRouter, FreeLLMAPI). Research, script and SEO stages need it.</p></div>`}
      <div class="grid">
        <div class="card"><h4>Episodes</h4>${counts(o.episodes)}</div>
        <div class="card"><h4>Publications</h4>${counts(o.publications)}</div>
        <div class="card"><h4>Lessons awaiting you</h4><a href="#/learning">${o.pending_lessons}</a></div>
        <div class="card"><h4>Scheduler</h4>${o.scheduler.map((j) => `<div>${esc(j.id)} <span class="muted">${esc(j.next_run || "")}</span></div>`).join("") || '<span class="muted">off</span>'}</div>
      </div>
      <h3>Modules</h3><div class="grid">${s.map((m) => `<div class="card"><h4>${esc(m.label)} ${pill(m.up ? "up" : "down")}</h4><div class="muted">${esc(m.description)}</div></div>`).join("")}</div>
      <h3>Activity</h3><div class="card"><table>${o.activity.map((a) => `<tr><td class="muted">${esc(a.at)}</td><td>${pill(a.kind)}</td><td>${esc(a.message)}</td></tr>`).join("") || "<tr><td>No activity yet.</td></tr>"}</table></div>`;
  },

  async create() {
    const settings = await api("api/settings");
    view.innerHTML = `<h2>Create a video</h2>
      <div class="card">
        <label>Topic</label><input id="topic" placeholder="e.g. 3 free AI tools that save freelancers time">
        <div class="row">
          <div><label>Format</label><select id="format"><option value="shorts">Shorts / Reels 9:16</option><option value="landscape">YouTube 16:9</option><option value="square">Square 1:1</option></select></div>
          <div><label>Duration (seconds)</label><input id="duration" type="number" value="${settings.autopilot.duration}" min="10" max="600"></div>
          <div><label>Voice (optional)</label><input id="voice" placeholder="gemini:Puck, edge:en-US-AndrewNeural, sapi"></div>
        </div>
        <label>SEO platforms</label>${checks("cplat", STUDIO_PLATFORMS, settings.autopilot.platforms)}
        <label>Notes for the writer (angle, facts, must-include)</label><textarea id="notes" style="min-height:70px"></textarea>
        <div class="actions"><button id="go">Research &amp; produce</button><button class="ghost" id="trend">Preview trends</button></div>
      </div><div id="trends"></div>`;
    $("#go").onclick = () => act(async () => {
      const ep = await api("api/episodes", { method: "POST", body: { topic: $("#topic").value, format: $("#format").value,
        duration: +$("#duration").value, voice: $("#voice").value, notes: $("#notes").value, platforms: checked("cplat") } });
      location.hash = `#/episode/${ep.slug}`;
    }, "Episode started");
    $("#trend").onclick = async () => {
      $("#trends").innerHTML = '<div class="card muted">Researching the last 30 days…</div>';
      try {
        const t = await api(`api/trends?topic=${encodeURIComponent($("#topic").value)}`);
        $("#trends").innerHTML = `<div class="card"><h4>Trends for ${esc(t.topic)}</h4><table>${t.items.map((i) =>
          `<tr><td>${pill(i.source)}</td><td><a href="${esc(i.url)}" target="_blank" rel="noopener">${esc(i.title)}</a></td><td class="muted">${esc(i.engagement)}</td></tr>`).join("")}</table>
          ${Object.entries(t.unavailable).map(([k, v]) => `<div class="muted">${esc(k)}: ${esc(v)}</div>`).join("")}</div>`;
      } catch (e) { toast(e.message, true); }
    };
  },

  async episodes() {
    const eps = await api("api/episodes");
    view.innerHTML = `<h2>Episodes</h2><div class="card"><table><tr><th>Topic</th><th>State</th><th>Stages</th><th>Created</th></tr>
      ${eps.map((e) => `<tr><td><a href="#/episode/${esc(e.slug)}">${esc(e.topic)}</a></td><td>${pill(e.state)}</td>
        <td class="stages">${Object.entries(e.stages).map(([k, v]) => `<span title="${esc(k)}: ${esc(v)}">${pill(k.slice(3) + (v === "pass" ? " ✓" : v === "not run" ? "" : " !"))}</span>`).join("")}</td>
        <td class="muted">${esc(e.created)}</td></tr>`).join("") || '<tr><td colspan="4">No episodes yet. <a href="#/create">Create one</a>.</td></tr>'}</table></div>`;
    if (eps.some((e) => e.state === "running")) timer = setTimeout(route, 4000);
  },

  async episode(slug) {
    const [e, settings] = await Promise.all([api(`api/episodes/${slug}`), api("api/settings")]);
    const stages = Object.entries(e.stages).map(([k, v]) => `<tr><td>${esc(k)}</td><td>${pill(v)}</td>
      <td><button class="ghost" data-from="${esc(k)}">Redo from here</button></td></tr>`).join("");
    view.innerHTML = `<h2>${esc(e.topic)} ${pill(e.state)}</h2>
      <div class="row" style="align-items:flex-start">
        <div style="flex:1.2">
          ${e.has_video ? `<video controls src="api/episodes/${esc(slug)}/video?t=${Date.now()}"></video>` : '<div class="card muted">No video yet.</div>'}
          <div class="card"><h4>Script</h4><pre>${esc(e.script_md || "Not written yet.")}</pre>
            <a href="api/episodes/${esc(slug)}/files/01_research/research.md" target="_blank">Research &amp; facts to verify</a> ·
            <a href="api/episodes/${esc(slug)}/files/05_video/captions.srt" target="_blank">Captions</a> ·
            <a href="api/episodes/${esc(slug)}/files/07_approval/APPROVAL.md" target="_blank">APPROVAL.md</a></div>
        </div>
        <div style="flex:1">
          <div class="card"><h4>Pipeline</h4><table>${stages}</table>
            ${e.events.length ? `<pre>${esc(e.events.join("\n"))}</pre>` : ""}
            <div class="actions"><button class="ghost" id="resume">Run / resume</button></div></div>
          <div class="card"><h4>Approval</h4>
            <p class="muted">Check facts, media rights and disclose AI narration/visuals where platforms ask. Rejection reasons become lessons.</p>
            <div class="actions"><button id="approve" ${e.state === "awaiting_approval" ? "" : "disabled"}>Approve</button></div>
            <label>Reject with reason</label><input id="reason" placeholder="e.g. hook too slow, wrong facts about pricing">
            <div class="actions"><button class="danger" id="reject" ${["awaiting_approval", "approved"].includes(e.state) ? "" : "disabled"}>Reject</button></div></div>
          <div class="card"><h4>Publish</h4>
            ${checks("pplat", PLATFORMS, settings.publishing.default_platforms)}
            <div class="row"><div><label>When</label><input type="datetime-local" id="at"></div></div>
            <div class="actions"><button id="pubnow" ${e.state === "approved" ? "" : "disabled"}>Publish now / at time</button>
              <button class="ghost" id="pubslot" ${e.state === "approved" ? "" : "disabled"}>Next slot (${esc(settings.publishing.slots.join(", "))})</button></div>
            <table>${e.publications.map((p) => `<tr><td>${esc(p.platform)}</td><td>${pill(p.status)}</td><td>${p.url ? `<a href="${esc(p.url)}" target="_blank" rel="noopener">open</a>` : esc(p.error || p.scheduled_at)}</td></tr>`).join("")}</table></div>
          <div class="card"><h4>SEO metadata</h4><p class="muted">Editing after approval voids the approval.</p>
            <textarea id="seo" style="min-height:220px">${esc(JSON.stringify(e.seo || {}, null, 2))}</textarea>
            <div class="actions"><button class="ghost" id="saveseo" ${e.seo ? "" : "disabled"}>Save metadata</button></div></div>
        </div>
      </div>`;
    view.querySelectorAll("[data-from]").forEach((b) => (b.onclick = () => act(() => api(`api/episodes/${slug}/run`, { method: "POST", body: { from: b.dataset.from } }), "Re-running")));
    $("#resume").onclick = () => act(() => api(`api/episodes/${slug}/run`, { method: "POST", body: {} }), "Running");
    $("#approve").onclick = () => act(() => api(`api/episodes/${slug}/approve`, { method: "POST" }), "Approved");
    $("#reject").onclick = () => act(() => api(`api/episodes/${slug}/reject`, { method: "POST", body: { reason: $("#reason").value } }), "Rejected; lesson saved");
    const publish = (nextSlot) => act(() => api("api/publications", { method: "POST", body: { episode: slug, platforms: checked("pplat"),
      at: $("#at").value ? new Date($("#at").value).toISOString() : null, next_slot: nextSlot } }), "Scheduled; the queue runs every minute");
    $("#pubnow").onclick = () => publish(false);
    $("#pubslot").onclick = () => publish(true);
    $("#saveseo").onclick = () => act(() => api(`api/episodes/${slug}/seo`, { method: "PUT", body: JSON.parse($("#seo").value) }), "Metadata saved");
    if (e.state === "running") timer = setTimeout(route, 4000);
  },

  async inbox() {
    const data = await api("api/inbox");
    $("#inbox-count").textContent = data.items.length || "";
    view.innerHTML = `<h2>Inbox</h2><p class="muted">Everything waiting on you across the studio, CLIPIT and the Automation Agent. Nothing publishes without approval.</p>
      ${Object.entries(data.offline).map(([k, v]) => `<div class="card muted">${pill("offline")} ${esc(k)}: ${esc(v)}</div>`).join("")}
      ${data.items.map((i, n) => `<div class="card"><h4>${pill(i.source)} ${pill(i.kind)} ${esc(i.title)}</h4>
        <div class="muted">${esc(i.detail)}</div>
        ${i.media ? `<video controls preload="none" src="${esc(i.media)}" style="max-height:320px"></video>` : ""}
        <div class="actions">
          ${i.source === "studio" ? `<a href="${esc(i.open)}"><button class="ghost">Review</button></a>` : `<a href="${esc(i.open)}" target="_blank" rel="noopener"><button class="ghost">Open in ${esc(i.source)}</button></a>`}
          <button data-n="${n}" data-a="1">Approve</button>
          <input data-reason="${n}" placeholder="Reason to reject" style="max-width:280px"><button class="danger" data-n="${n}" data-a="0">Reject</button>
        </div></div>`).join("") || '<div class="card">Inbox zero.</div>'}`;
    view.querySelectorAll("button[data-n]").forEach((b) => (b.onclick = () => {
      const i = data.items[+b.dataset.n];
      act(() => api("api/inbox/decide", { method: "POST", body: { source: i.source, id: i.id, approve: b.dataset.a === "1",
        reason: (view.querySelector(`[data-reason="${b.dataset.n}"]`) || {}).value || "" } }), "Saved");
    }));
  },

  async publishing() {
    const pubs = await api("api/publications");
    view.innerHTML = `<h2>Publishing queue</h2><div class="actions" style="margin-bottom:12px"><button class="ghost" id="due">Run due now</button></div>
      <div class="card"><table><tr><th>Episode</th><th>Platform</th><th>Status</th><th>Scheduled</th><th>Result</th><th></th></tr>
      ${pubs.map((p) => `<tr><td><a href="#/episode/${esc(p.episode)}">${esc(p.title || p.episode)}</a></td><td>${esc(p.platform)}</td><td>${pill(p.status)}</td>
        <td class="muted">${esc(p.scheduled_at)}</td><td>${p.url ? `<a href="${esc(p.url)}" target="_blank" rel="noopener">${esc(p.url)}</a>` : esc(p.error || "")}</td>
        <td>${["scheduled", "failed"].includes(p.status) ? `<button class="ghost" data-cancel="${p.id}">Cancel</button>` : ""}</td></tr>`).join("") || '<tr><td colspan="6">Nothing scheduled.</td></tr>'}</table></div>`;
    $("#due").onclick = () => act(() => api("api/publications/run-due", { method: "POST" }), "Queue processed");
    view.querySelectorAll("[data-cancel]").forEach((b) => (b.onclick = () => act(() => api(`api/publications/${b.dataset.cancel}/cancel`, { method: "POST" }), "Cancelled")));
  },

  async learning() {
    const [a, l] = await Promise.all([api("api/analytics"), api("api/lessons")]);
    const num = (v) => (v === null || v === undefined ? '<span class="muted">unavailable</span>' : esc(v));
    view.innerHTML = `<h2>Analytics &amp; learning</h2>
      <p class="muted">24-hour and 7-day snapshots are compared with your channel's own median. Lessons you approve go into LESSONS.md, which every research, script and SEO stage reads.</p>
      <div class="actions" style="margin-bottom:12px"><button class="ghost" id="collect">Collect due metrics now</button></div>
      <h3>Lessons waiting for you</h3>
      ${l.proposals.filter((p) => p.status === "pending").map((p) => `<div class="card">${esc(p.text)}
        <div class="actions"><button data-l="${p.id}" data-a="1">Approve lesson</button><button class="ghost" data-l="${p.id}" data-a="0">Dismiss</button></div></div>`).join("") || '<div class="card muted">No proposals.</div>'}
      <h3>Performance vs channel median</h3><div class="card"><table><tr><th>Video</th><th>Platform</th><th>Window</th><th>KPI</th><th>Value</th><th>× median</th><th>Verdict</th></tr>
      ${a.evaluation.map((r) => `<tr><td>${esc(r.title || r.episode)}</td><td>${esc(r.platform)}</td><td>${esc(r.span)}</td><td>${esc(r.kpi)}</td><td>${num(r.value)}</td><td>${num(r.ratio)}</td><td>${pill(r.verdict)}</td></tr>`).join("") || '<tr><td colspan="7">No metrics yet; they arrive 24 h and 7 days after publishing.</td></tr>'}</table></div>
      <h3>Active lessons</h3><div class="card"><pre>${esc(l.active.join("\n") || "None yet.")}</pre></div>`;
    $("#collect").onclick = () => act(() => api("api/analytics/collect", { method: "POST" }), "Collected");
    view.querySelectorAll("[data-l]").forEach((b) => (b.onclick = () => act(() => api(`api/lessons/${b.dataset.l}/decide`, { method: "POST", body: { approve: b.dataset.a === "1" } }), "Saved")));
  },

  async autopilot() {
    const [s, channel] = await Promise.all([api("api/settings"), api("api/channel")]);
    const ap = s.autopilot, pub = s.publishing, learn = s.learning;
    view.innerHTML = `<h2>Autopilot &amp; channel</h2>
      <div class="card"><h4>Channel profile</h4><p class="muted">Niche, audience, voice, always/never rules. Every stage reads it.</p>
        <textarea id="channel" style="min-height:260px">${esc(channel)}</textarea><div class="actions"><button id="savechannel">Save profile</button></div></div>
      <div class="card"><h4>Autopilot operator</h4><p class="muted">Researches trends for your content pillars and produces episodes on a cadence. It never approves or publishes.</p>
        <div class="checks"><label><input type="checkbox" id="apon" ${ap.enabled ? "checked" : ""}> Enabled</label></div>
        <label>Content pillars (one per line)</label><textarea id="pillars" style="min-height:80px">${esc(ap.pillars.join("\n"))}</textarea>
        <div class="row"><div><label>Videos per day</label><input id="vpd" type="number" min="0" max="20" value="${ap.videos_per_day}"></div>
          <div><label>Run at (HH:MM)</label><input id="runat" value="${esc(ap.run_at)}"></div>
          <div><label>Format</label><select id="apfmt">${["shorts", "landscape", "square"].map((f) => `<option ${f === ap.format ? "selected" : ""}>${f}</option>`).join("")}</select></div>
          <div><label>Duration</label><input id="apdur" type="number" value="${ap.duration}"></div></div>
        <label>SEO platforms</label>${checks("applat", STUDIO_PLATFORMS, ap.platforms)}
        <div class="actions"><button id="saveap">Save autopilot</button><button class="ghost" id="runap">Run once now</button></div></div>
      <div class="card"><h4>Publishing</h4>
        <label>Default platforms</label>${checks("defplat", PLATFORMS, pub.default_platforms)}
        <div class="row"><div><label>Daily slots (comma separated)</label><input id="slots" value="${esc(pub.slots.join(", "))}"></div>
          <div><label>YouTube privacy</label><select id="privacy">${["private", "unlisted", "public"].map((p) => `<option ${p === pub.youtube_privacy ? "selected" : ""}>${p}</option>`).join("")}</select></div></div>
        <h4 style="margin-top:14px">Learning</h4>
        <div class="row"><div><label>KPI</label><select id="kpi">${["views", "likes", "comments", "engagement"].map((k) => `<option ${k === learn.kpi ? "selected" : ""}>${k}</option>`).join("")}</select></div>
          <div><label>Winner ≥ × median</label><input id="win" type="number" step="0.1" value="${learn.winner_ratio}"></div>
          <div><label>Underperformer ≤ × median</label><input id="lose" type="number" step="0.1" value="${learn.loser_ratio}"></div>
          <div><label>Min. history</label><input id="hist" type="number" value="${learn.min_history}"></div></div>
        <div class="actions"><button id="savepub">Save</button></div></div>`;
    $("#savechannel").onclick = () => act(() => api("api/channel", { method: "PUT", body: { text: $("#channel").value } }), "Profile saved");
    $("#saveap").onclick = () => act(() => api("api/settings", { method: "PUT", body: { autopilot: { enabled: $("#apon").checked,
      pillars: $("#pillars").value.split("\n").map((p) => p.trim()).filter(Boolean), videos_per_day: +$("#vpd").value, run_at: $("#runat").value,
      format: $("#apfmt").value, duration: +$("#apdur").value, platforms: checked("applat") } } }), "Autopilot saved");
    $("#runap").onclick = () => act(() => api("api/autopilot/run", { method: "POST" }), "Autopilot ran");
    $("#savepub").onclick = () => act(() => api("api/settings", { method: "PUT", body: {
      publishing: { default_platforms: checked("defplat"), slots: $("#slots").value.split(",").map((s) => s.trim()).filter(Boolean), youtube_privacy: $("#privacy").value },
      learning: { kpi: $("#kpi").value, winner_ratio: +$("#win").value, loser_ratio: +$("#lose").value, min_history: +$("#hist").value } } }), "Saved");
  },

  async agent(run) {
    if (run) {
      const r = await api(`api/agent/runs/${encodeURIComponent(run)}`);
      view.innerHTML = `<p><a href="#/agent">← Agent workspace</a></p><h2>${esc(r.name)} ${pill(r.status)}</h2>
        ${r.files.map((f) => `<h3>${esc(f.path)}</h3><pre>${esc(f.text)}</pre>`).join("") || '<p class="muted">No readable files.</p>'}`;
      return;
    }
    const a = await api("api/agent");
    const table = (head, rows, empty) => rows.length
      ? `<table><tr>${head.map((h) => `<th>${esc(h)}</th>`).join("")}</tr>${rows.map((r) => `<tr>${r.map((c) => `<td>${c}</td>`).join("")}</tr>`).join("")}</table>`
      : `<p class="muted">${esc(empty)}</p>`;
    const peak = Math.max(1, ...a.usage.map((u) => u.requests));
    view.innerHTML = `<h2>Agent workspace</h2>
      <p class="muted">The local agent over <code>${esc(a.workspace)}</code>: ask your documents, tool-using tasks, teams and review run from the
        command line (<code>agentbhai ask | agent | team | loop | review</code>) or through MCP; their results land here.</p>
      <div class="grid">
        <div class="card"><h4>Agent runs</h4>${a.runs.length}</div>
        <div class="card"><h4>Lessons</h4>${a.lessons.length}</div>
        <div class="card"><h4>Recipes</h4>${a.recipes.length}</div>
        <div class="card"><h4>Schedules</h4>${a.schedules.length}</div>
        <div class="card"><h4>Personas installed</h4>${a.personas.installed.length}</div>
      </div>
      <h3>Agent runs</h3><div class="card">${table(["Run", "Result"], a.runs.map((r) => [`<a href="#/agent/${encodeURIComponent(r.name)}">${esc(r.name)}</a>`, pill(r.status)]), "No agent runs yet.")}</div>
      <h3>Model providers</h3><div class="card">${table(["Name", "Kind", "Model", "Key", "Daily limit"], a.providers.map((p) => [esc(p.name), esc(p.kind), esc(p.model),
        p.key === "missing" ? pill(`bad: ${p.key_env} missing`) : `${pill(p.key_env ? "ok" : "up")} ${esc(p.key)}`, esc(p.daily_limit ?? "-")]),
        "No providers configured (agentbhai.json).")}
        <h4 style="margin-top:12px">Requests, last 7 days</h4>${table(["Provider", "Requests", "Failures", "Today", ""], a.usage.map((u) => [esc(u.provider), u.requests,
          u.failures ? pill(`bad: ${u.failures}`) : 0, u.today, `<span style="display:inline-block;height:8px;border-radius:3px;background:var(--accent);width:${Math.round(180 * u.requests / peak)}px"></span>`]), "No usage recorded.")}</div>
      <h3>Lessons (${a.lessons.length})</h3><div class="card">${table(["Lesson"], a.lessons.slice(0, 40).map((l) => [esc(l)]), "No lessons yet.")}</div>
      <div class="grid">
        <div class="card"><h4>Recipes</h4>${table(["Recipe", "Task", "Steps"], a.recipes.map((r) => [esc(r.name), esc(r.task), r.steps]), "No recipes.")}</div>
        <div class="card"><h4>Schedules</h4>${table(["Job", "Every", "Last"], a.schedules.map((j) => [esc(j.name), esc(j.every), j.last_status ? pill(j.last_status) : '<span class="muted">-</span>']), "No scheduled jobs.")}</div>
        <div class="card"><h4>Snapshots (undo)</h4>${table(["Snapshot", "Files"], a.snapshots.map((s) => [esc(s.label || s.id), s.files]), "No snapshots.")}</div>
        <div class="card"><h4>Persona library</h4>${table(["Source", "Personas"], Object.entries(a.personas.bundled).map(([k, v]) => [esc(k), v]), "Catalog unavailable.")}</div>
      </div>`;
  },

  async jobdoctor() {
    const d = await api("api/jobdoctor");
    if (!d.linked) {
      view.innerHTML = `<h2>CLIPIT job doctor</h2><div class="card">No CLIPIT folder is linked. Set <code>AGENTBHAI_CLIPIT_DIR</code> or add <code>"clipit_dir"</code> to agentbhai.json.</div>`;
      return;
    }
    const c = d.counts;
    view.innerHTML = `<h2>CLIPIT job doctor</h2>
      <p class="muted">Reads CLIPIT's jobs, explains failures in plain language and saves lessons from them. It never changes CLIPIT's files.</p>
      <div class="grid">
        <div class="card"><h4>CLIPIT</h4>${pill(d.running ? "up" : "down")}</div>
        <div class="card"><h4>Jobs</h4>${c.jobs}</div><div class="card"><h4>Finished</h4>${c.finished}</div>
        <div class="card"><h4>Failed</h4>${c.failed}</div><div class="card"><h4>Active</h4>${c.active}</div>
        <div class="card"><h4>Clips made</h4>${c.clips}</div><div class="card"><h4>Scheduled posts</h4>${c.scheduled}</div>
      </div>
      <div class="card"><h4>Best working settings so far</h4>${d.best ? `<b>${esc(d.best.settings)}</b> <span class="muted">(${esc(d.best.id)})</span>` : '<span class="muted">No successful job yet.</span>'}
        <div class="actions"><button id="learn">Learn from CLIPIT jobs</button><span class="muted">Saves new lessons to LESSONS.md.</span></div></div>
      <h3>Jobs and what to do next</h3><div class="card"><table><tr><th>Job</th><th>State</th><th>Settings tried</th><th>Result</th><th>Next step</th></tr>
        ${d.jobs.map((j) => `<tr><td>${esc(j.title)}<div class="muted">${esc(j.id)}${j.retry_of ? ` · retry of ${esc(j.retry_of)}` : ""}</div></td><td>${pill(j.state)}</td>
          <td class="muted">${esc(j.settings)}</td><td>${pill(j.ok ? "ok" : "bad")} ${esc(j.feedback)}</td><td>${esc(j.next) || '<span class="muted">-</span>'}</td></tr>`).join("") || '<tr><td colspan="5">No CLIPIT jobs yet.</td></tr>'}</table></div>
      <h3>AI wiring</h3><div class="card"><table>
        ${Object.entries(d.wiring.settings).map(([k, v]) => `<tr><td>${esc(k)}</td><td>${esc(v)}</td></tr>`).join("")}
        ${Object.entries(d.wiring.secrets).map(([k, v]) => `<tr><td>${esc(k)}</td><td>${pill(v ? "ok" : "down")} ${v ? "set" : "not set"}</td></tr>`).join("")}</table>
        ${d.wiring.through_agentbhai.length ? `<p>CLIPIT sends ${esc(d.wiring.through_agentbhai.join(" and "))} through the agent.</p>`
          : `<p class="muted">CLIPIT is not routing its AI through the agent. To use its provider failover and lessons, add this to CLIPIT's .env:</p><pre>${esc(d.wiring.snippet)}</pre>`}</div>
      <h3>CLIPIT lessons (${d.lessons.length})</h3><div class="card">${d.lessons.map((l) => `<div>${esc(l)}</div>`).join("") || '<span class="muted">None yet. Press Learn above.</span>'}</div>`;
    $("#learn").onclick = () => act(async () => toast((await api("api/jobdoctor/learn", { method: "POST" })).message));
  },

  async modules() {
    const s = await api("api/services");
    view.innerHTML = `<h2>Modules</h2><p class="muted">Every feature of the four source projects runs as a module. Start them here or with <code>start.ps1</code>.</p>
      <div class="grid">${s.map((m) => `<div class="card"><h4>${esc(m.label)} ${pill(m.up ? "up" : "down")}</h4>
        <div class="muted">${esc(m.description)}</div><div class="muted">${esc(m.url)}</div>
        <div class="actions">${m.up ? `<a href="${esc(m.url)}" target="_blank" rel="noopener"><button>Open</button></a>` : ""}
          ${m.name === "clipit-engine" ? "" : `<button class="ghost" data-svc="${esc(m.name)}" data-act="start">Start</button><button class="ghost" data-svc="${esc(m.name)}" data-act="stop">Stop</button>`}</div></div>`).join("")}</div>`;
    view.querySelectorAll("[data-svc]").forEach((b) => (b.onclick = () => act(async () => {
      const r = await api(`api/services/${b.dataset.svc}/${b.dataset.act}`, { method: "POST" });
      if (r.missing) throw new Error(`Not installed: run setup.ps1 (${r.missing.join(", ")})`);
      return r;
    }, `${b.dataset.svc}: ${b.dataset.act}`)));
  },
};

async function route() {
  clearTimeout(timer);
  const [, tab = "overview", arg] = (location.hash || "#/overview").split("/");
  document.querySelectorAll("nav a").forEach((a) => a.classList.toggle("active", a.dataset.tab === (tab === "episode" ? "episodes" : tab)));
  document.title = `AgentHub · ${(document.querySelector(`nav a[data-tab="${tab === "episode" ? "episodes" : tab}"]`) || {}).textContent || "Overview"}`.replace(/\s+\d*$/, "");
  try { await (pages[tab] || pages.overview)(arg && decodeURIComponent(arg)); }
  catch (e) { view.innerHTML = `<div class="card">${pill("error")} ${esc(e.message)}</div>`; }
}

window.addEventListener("hashchange", route);
route();
api("api/inbox").then((d) => ($("#inbox-count").textContent = d.items.length || "")).catch(() => {});
