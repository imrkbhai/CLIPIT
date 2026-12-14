// CLIPIT dashboard: Integrations (with Paperclip) and the AgentBhai section of Agents.
// Plain scripts loaded in order by index.html; top-level names are shared.

function integrationsPage() {
  const backends = [
    { id: "openai-whisper", label: "OpenAI Whisper (optional install, ~700 MB)" },
    { id: "faster-whisper", label: "faster-whisper" }
  ];
  const models = ["tiny", "tiny.en", "base", "base.en", "small", "small.en", "medium", "medium.en", "large", "turbo"];
  const backend = backends.some((item) => item.id === whisperStatus?.backend)
    ? whisperStatus.backend
    : "faster-whisper";
  const model = models.includes(whisperStatus?.model) ? whisperStatus.model : "small";
  const engineLabel = backends.find((item) => item.id === backend)?.label || backend;
  const engineState = whisperStatusError
    ? "Unavailable"
    : whisperStatus?.available ? "Installed" : whisperStatus ? "Not installed" : "Checking";
  const services = serviceList.filter((service) => service.id !== "whisper");
  return `${pageHeader("YOUR CREATION STACK", "Integrations", "Configure local OpenAI Whisper transcription and optional service URLs.")}
    <p class="page-subtitle integration-intro">OpenAI Whisper runs locally on this computer; no paid transcription API is used. Other service URLs remain browser-local configuration.</p>
    <form data-form="whisper-settings"><div class="integration-grid"><article class="integration-card">
      <div class="integration-head"><span class="service-mark">Wh</span><div class="integration-title"><h3>Open Whisper</h3><p>Local transcription &amp; captions</p></div><span class="connection-status">${engineState}</span></div>
      <div class="field"><label class="field-label" for="whisper-backend">Transcription engine</label><select class="input" id="whisper-backend" name="backend">${backends.map((item) => `<option value="${item.id}"${item.id === backend ? " selected" : ""}>${item.label}</option>`).join("")}</select></div>
      <div class="field"><label class="field-label" for="whisper-model">Model</label><select class="input" id="whisper-model" name="model">${models.map((item) => `<option value="${item}"${item === model ? " selected" : ""}>${item}</option>`).join("")}</select></div>
      <div class="integration-foot"><span class="field-help">${escapeHtml(engineLabel)} · ${whisperStatus?.available ? "ready for local transcription" : whisperStatus ? "install CLIPIT Python requirements to enable" : "status is loading"}</span><span class="field-help">No API key</span></div>
      ${whisperStatusError ? `<p class="field-help job-error">${escapeHtml(whisperStatusError)}</p>` : ""}
    </article></div><div class="form-actions" style="margin-top:17px"><button class="button" type="submit">Save Whisper settings</button></div></form>
    <div class="info-card" style="margin-top:17px"><h2>Local model downloads</h2><p>The selected model weights download to this computer the first time transcription runs and are cached locally. This page only checks which Python package is installed; it does not download weights or transcribe a video. Source: <a href="https://github.com/openai/whisper" target="_blank" rel="noreferrer">official OpenAI Whisper repository</a>.</p></div>
    <form data-form="integrations"><div class="integration-grid">${services.map((service) => {
      const url = state.integrations[service.id] || "";
      return `<article class="integration-card"><div class="integration-head"><span class="service-mark">${service.initials}</span><div class="integration-title"><h3>${service.name}</h3><p>${service.category}</p></div><span class="connection-status">${url ? "URL saved" : "Not connected"}</span></div>
        <div class="field"><label class="field-label" for="service-${service.id}">Service URL</label><input class="input" id="service-${service.id}" name="${service.id}" type="url" placeholder="http://localhost:…" value="${escapeHtml(url)}"></div>
        <div class="integration-foot"><span class="field-help">${url ? "Saved locally · connection not verified" : "Optional · add a URL when ready"}</span><span class="field-help">No credentials</span></div>
      </article>`;
    }).join("")}</div><div class="form-actions" style="margin-top:17px"><button class="button" type="submit">Save integration URLs</button><button class="button ghost" type="reset">Reset fields</button></div></form>
    <div class="info-card" style="margin-top:17px"><h2>Service notes</h2><p>Open Generative AI, Voice Studio, OpenSEO, and ComfyUI are represented as optional configurable service endpoints; their API contracts must be chosen before live integrations are built. Coolify and Chatwoot are optional infrastructure/community services rather than video-processing dependencies.</p></div>`;
}

function paperclipSection() {
  const configuredUrl = String(state.integrations.paperclip || "");
  const paperclipUrl = savedPaperclipUrl();
  const statusMatchesUrl = paperclipStatusUrl === paperclipUrl;
  const statusLabel = !paperclipUrl ? "Not configured"
    : paperclipStatusLoading ? "Checking"
      : paperclipStatusError ? "Check failed"
        : !statusMatchesUrl || !paperclipStatus ? "Not checked"
          : paperclipStatus.status === "responded" ? "Reachable"
            : paperclipStatus.status === "authentication_required" ? "Sign-in required"
              : paperclipStatus.status === "unreachable" ? "Unreachable"
                : `HTTP ${paperclipStatus.http_status}`;
  const statusMessage = paperclipStatusError
    ? escapeHtml(paperclipStatusError)
    : !paperclipUrl ? "Add a local Paperclip URL to check its health endpoint."
      : paperclipStatusLoading ? "Checking the local Paperclip health endpoint…"
        : !statusMatchesUrl || !paperclipStatus ? "Save and check the connection when Paperclip is running."
          : paperclipStatus.status === "responded" ? `Paperclip responded to GET /api/health (HTTP ${paperclipStatus.http_status}).`
            : paperclipStatus.status === "authentication_required" ? "Paperclip is reachable, but requires authentication."
              : paperclipStatus.status === "unreachable" ? "Could not reach this local Paperclip instance."
                : paperclipStatus.status === "redirected" ? "Paperclip redirected the health check; redirects are not followed."
                  : `Paperclip returned HTTP ${paperclipStatus.http_status}.`;

  return `<section class="activity-panel" style="margin-top:18px">
      <div class="section-heading"><h2>Paperclip</h2><span class="muted">Optional separate app</span></div>
      <form data-form="agent-hub">
        <div class="integration-grid"><article class="integration-card">
          <div class="integration-head"><span class="service-mark">P</span><div class="integration-title"><h3>Paperclip</h3><p>Self-hosted agent orchestration app</p></div><span class="connection-status">${statusLabel}</span></div>
          <div class="field"><label class="field-label" for="paperclip-url">Local Paperclip URL</label><input class="input" id="paperclip-url" name="paperclip_url" type="url" placeholder="http://127.0.0.1:3100" value="${escapeHtml(configuredUrl)}"></div>
          <div class="integration-foot"><span class="field-help">Saved in this browser · no credentials stored</span><span class="field-help">Loopback only</span></div>
          <p class="field-help" role="status">${statusMessage}</p>
          ${paperclipUrl ? `<div class="form-actions"><a class="button secondary" href="${escapeHtml(paperclipUrl)}" target="_blank" rel="noopener noreferrer">Open Paperclip</a><button class="button" type="submit">Save &amp; Check</button></div>` : `<div class="form-actions"><button class="button" type="submit">Save &amp; Check</button></div>`}
          <p class="field-help" data-submit-status hidden></p>
        </article></div>
      </form>
      <p class="field-help">Run Paperclip yourself (<a href="https://github.com/paperclipai/paperclip" target="_blank" rel="noopener noreferrer">upstream project</a>). The check calls only <code>/api/health</code> on localhost; CLIPIT does not start Paperclip agents or send prompts.</p>
    </section>
    <div class="info-card" style="margin-top:18px"><h2>Coding-assistant skills</h2><p>37 skills (6 <a href="https://github.com/DietrichGebert/ponytail" target="_blank" rel="noopener noreferrer">Ponytail</a>, 31 <a href="https://github.com/mattpocock/skills" target="_blank" rel="noopener noreferrer">Matt Pocock</a>) are installed under <code>.agents/skills</code> for coding assistants. They are not video-generation models and are not injected into CLIPIT’s agents.</p></div>`;
}

const agentBhaiFeatures = [
  ["⌕", "Ask your documents", "Grounded answers with file:line citations, using keyword and semantic search.", "agentbhai ask \"…\""],
  ["⚙", "Tool-using agent", "Reads, edits and runs things step by step with your approval; every edit is snapshotted for undo. Save working runs as replayable recipes.", "agentbhai agent \"…\""],
  ["⇄", "Teams & R&D loop", "Planner, builder and reviewer work one task; the loop tries, checks and feeds back, saving lessons to LESSONS.md.", "agentbhai team / loop"],
  ["⟳", "Study → build → check", "Craft Anything's loop: study a target with real tools, build your own version, verify it against a check command and refine until it passes. Every agent tool is also a CLI and MCP command.", "agentbhai agent \"…\" --check \"…\""],
  ["✓", "Code review & audit", "Review files or uncommitted changes, audit the whole codebase, and query a Python code graph.", "agentbhai review / audit / graph"],
  ["☺", "Persona library", "About 430 ready-made roles: engineering, marketing, design, research, sales, Instagram and more.", "agentbhai personas catalog"],
  ["▶", "Video studio", "Short videos from a topic. Long videos go to ClipStudio for vertical captioned clips. Nothing publishes without approval.", "agentbhai studio make / clip"],
  ["✎", "Instagram text tools", "Humanizer, AI-writing detector, hook scorer, caption checks and beat sheet.", "agentbhai creator hook \"…\""],
  ["⌘", "Connect other tools", "MCP server for Copilot/Claude Code/Cursor, OpenAI- and Anthropic-compatible API, schedules, encrypted keys and an approval inbox.", "agentbhai mcp / serve / inbox"]
];

function agentBhaiSection() {
  return `<section class="activity-panel overview-pipeline agenthub" style="margin-top:18px">
      <div class="section-heading"><div><h2>AgentHub</h2><span class="field-help">Your local AI agent, its video pipeline and its view of CLIPIT in one app. It uses the model you choose: local Ollama or any OpenAI-compatible provider.</span></div><a class="button" href="/hub/" target="_blank" rel="noopener">Open AgentHub ↗</a></div>
      <ul class="agenthub-list">
        <li><strong>Inbox &amp; pipeline</strong> — topic → research → script → narration → visuals → video → SEO → your approval → publish → learn. One inbox for studio episodes, CLIPIT clips and Automation Agent productions, approval-gated publishing with daily slots, lessons you approve, and an autopilot that never approves or publishes.</li>
        <li><strong>Agent workspace</strong> — agent runs, model providers and usage, lessons, recipes, schedules, undo snapshots and the persona library.</li>
        <li><strong>CLIPIT job doctor</strong> — reads CLIPIT's jobs, explains failures in plain language, shows the best working settings and learns lessons from them. It never writes into CLIPIT's folders.</li>
      </ul>
    </section>
    <section class="activity-panel overview-pipeline">
      <div class="section-heading"><div><h2>Automation Agent</h2><span class="field-help">Runs a YouTube channel end to end: plans topics, writes scripts, produces and reviews videos, publishes approved ones on schedule and learns from results. Starts when you open it; first-time setup: <code>npm run automation:setup</code>.</span></div><a class="button secondary" href="/automation/" target="_blank" rel="noopener">Open Automation Agent ↗</a></div>
    </section>
    <div class="workflow-grid">
      ${agentBhaiFeatures.map(([icon, title, text, command]) => `<article class="workflow-card"><div class="workflow-top"><span class="workflow-icon">${icon}</span></div><h3>${title}</h3><p>${text}</p><p class="field-help" style="margin-top:9px"><code>${escapeHtml(command)}</code></p></article>`).join("")}
    </div>
    <div class="info-card" style="margin-top:18px"><h2>Command line</h2><p>The dashboard and the Hub start the first time you open them (set <code>AGENTBHAI_AUTOSTART=1</code> to start them with CLIPIT, which the Hub's schedules need). Their shared workspace is <code>data\\agentbhai</code>. Run any feature from the CLIPIT folder with <code>.venv-clipper\\Scripts\\python.exe -m agentbhai &lt;command&gt; --workspace data\\agentbhai</code>, or the Hub with <code>-m agentbhai.hub make|approve|reject|publish|collect|autopilot|up|down|status</code>. Model commands need Ollama running or a provider configured in <code>data\\agentbhai\\agentbhai.json</code>.</p></div>`;
}
