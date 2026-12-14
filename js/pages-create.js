// CLIPIT dashboard: Shared markup and the create pages: Overview, ClipStudio, Downloads, All Videos, ViralClone, VideoStudio, Agents, Trend Scout.
// Plain scripts loaded in order by index.html; top-level names are shared.

function pageHeader(eyebrow, title, description, action = "") {
  return `<div class="page-heading"><div><p class="eyebrow">${eyebrow}</p><h1>${title}</h1><p class="page-subtitle">${description}</p></div>${action}</div>`;
}

function templateOptions(selected = "classic") {
  const templates = clipTemplates.length ? clipTemplates : [
    { id: "classic", name: "Classic" }, { id: "neon", name: "Neon" },
    { id: "clean", name: "Clean" }, { id: "gaming", name: "Gameplay + facecam" }
  ];
  return templates.map((template) =>
    `<option value="${escapeHtml(template.id)}" ${template.id === selected ? "selected" : ""}>${escapeHtml(template.name)}</option>`
  ).join("");
}

function creatorOptions() {
  return `<option value="">No creator profile</option>${creators.map((creator) =>
    `<option value="${escapeHtml(creator.id)}">${escapeHtml(creator.name)} · ${escapeHtml(creator.niche || "general")}</option>`
  ).join("")}`;
}

function styleManagerMarkup() {
  const custom = clipTemplates.filter((template) => template.custom);
  return `<section class="activity-panel style-manager"><div class="section-heading"><h2>Reusable clip styles</h2><span class="field-help">Rendered clips keep a snapshot of their chosen style.</span></div>
    <div class="style-layout"><form class="form-card" data-form="template">
      <h3>Create a custom style</h3>
      <div class="form-row"><div class="field"><label for="template-id">Style ID</label><input class="input" id="template-id" name="id" required pattern="[a-z0-9][a-z0-9_-]{0,39}" placeholder="my-style"></div>
        <div class="field"><label for="template-name">Name</label><input class="input" id="template-name" name="name" required placeholder="My style"></div></div>
      <div class="form-row"><div class="field"><label for="template-font">Font</label><input class="input" id="template-font" name="font" value="Arial" required></div>
        <div class="field"><label for="template-font-size">Caption size</label><input class="input" id="template-font-size" name="font_size" type="number" min="28" max="110" value="78" required></div></div>
      <div class="form-row"><div class="field"><label for="template-caption-color">Caption color</label><input class="input" id="template-caption-color" name="caption_color" type="color" value="#ffffff"></div>
        <div class="field"><label for="template-highlight-color">Word highlight</label><input class="input" id="template-highlight-color" name="highlight_color" type="color" value="#00e5ff"></div></div>
      <div class="form-row"><div class="field"><label for="template-outline-color">Outline color</label><input class="input" id="template-outline-color" name="outline_color" type="color" value="#000000"></div>
        <div class="field"><label for="template-animation">Caption animation</label><select class="select" id="template-animation" name="animation"><option value="karaoke">Word highlight</option><option value="clean">Clean</option></select></div></div>
      <div class="form-row"><div class="field"><label for="template-caption-position">Caption position</label><select class="select" id="template-caption-position" name="caption_position"><option>bottom</option><option>middle</option><option>top</option></select></div>
        <div class="field"><label for="template-hook-position">Hook position</label><select class="select" id="template-hook-position" name="hook_position"><option>top</option><option>middle</option><option>bottom</option></select></div></div>
      <div class="field"><label for="template-layout">Video layout</label><select class="select" id="template-layout" name="layout"><option value="face-center">Face-centered vertical crop</option><option value="gameplay-facecam">Gameplay with detected facecam</option></select></div>
      <button class="button" type="submit">Save custom style</button>
    </form><div class="form-card"><h3>Available styles</h3><div class="style-list">${(clipTemplates || []).map((template) =>
      `<div class="style-row"><div><strong>${escapeHtml(template.name)}</strong><small>${escapeHtml(template.layout || "face-center")} · ${escapeHtml(template.animation || "karaoke")}</small></div>${template.custom ? `<button class="button danger" type="button" data-action="delete-template" data-id="${escapeHtml(template.id)}">Delete</button>` : `<span class="field-help">Built-in</span>`}</div>`
    ).join("") || `<p class="empty-inline">Loading style presets…</p>`}</div></div></div>
  </section>`;
}

function statusBadge(status) {
  const labels = {
    review: "Needs review",
    approved: "Approved",
    scheduled: "Scheduled",
    rejected: "Rejected",
    processing: "Processing",
    published: "Published",
    partial: "Partially published",
    failed: "Failed",
    publishing: "Publishing"
  };
  return `<span class="badge ${status === "review" ? "pending" : status}">${labels[status] || "Draft"}</span>`;
}

function formatMomentScores(scores) {
  if (!scores || typeof scores !== "object") return "";
  const entries = Object.entries(scores).filter(([, value]) =>
    typeof value === "number" && Number.isFinite(value) && value >= 0 && value <= 10
  );
  if (!entries.length) return "";
  return `AI signals: ${entries.map(([name, value]) => `${name} ${value}/10`).join(" · ")}`;
}

function jobRows(jobs, showActions = false) {
  if (!jobs.length) return `<div class="empty-inline">Nothing here yet. Create a workflow to get started.</div>`;
  const surfacedBackendJobs = new Set();
  return `<div class="job-list">${jobs.map((job) => {
    const scores = formatMomentScores(job.scores);
    const showBackendRecovery = Boolean(job.backendId) && !surfacedBackendJobs.has(job.backendId);
    if (showBackendRecovery) surfacedBackendJobs.add(job.backendId);
    return `
    <div class="job-row">
      <button class="preview-thumb" data-action="preview" data-id="${escapeHtml(job.id)}" aria-label="Preview ${escapeHtml(job.title)}" title="Open video preview"><span class="job-thumb" aria-hidden="true">▶</span></button>
      <div class="job-info"><p class="job-title"><button class="job-title-button" data-action="preview" data-id="${escapeHtml(job.id)}">${escapeHtml(job.title)}</button></p><p class="job-meta">${escapeHtml(job.type)} · ${escapeHtml(job.backendStage || job.createdAt)}${scores ? `<br><span class="job-score" title="Model-provided editorial signals, not a guarantee of performance.">${escapeHtml(scores)}</span>` : ""}</p>${job.error ? `<p class="job-error">${escapeHtml(job.error)}</p>` : ""}</div>
      ${statusBadge(job.status)}
      ${showBackendRecovery && job.backendStalled ? `<p class="field-help">No progress for about ${Math.max(1, Math.floor(job.backendStalledForSeconds / 60))} minute(s). ${job.backendWorkerAlive ? "The worker is still active; retry is disabled to prevent duplicate work." : "The worker may have stopped; check the job before retrying."}</p>` : ""}
      ${job.backendKind === "clone" && job.backendVariant ? `<button class="button secondary" data-action="render-variant" data-id="${escapeHtml(job.id)}">Render video</button>` : ""}
      ${job.backendKind === "live" && ["queued", "running", "stopping"].includes(job.backendState) ? `<button class="button secondary" data-action="clip-live-now" data-id="${escapeHtml(job.id)}">Stop & clip now</button>` : ""}
      ${job.backendKind === "live" && job.backendState === "interrupted" ? `<button class="button secondary" data-action="recover-live" data-id="${escapeHtml(job.backendId)}">Recover recording</button>` : ""}
      ${showBackendRecovery && job.backendRetryable ? `<button class="button secondary" data-action="retry-job" data-id="${escapeHtml(job.id)}">Retry as new job</button>` : ""}
      ${showActions && job.status === "review" ? `<div class="review-actions"><button class="button secondary" data-action="reject" data-id="${escapeHtml(job.id)}">Reject</button><button class="button" data-action="approve" data-id="${escapeHtml(job.id)}">Approve</button></div>` : ""}
      ${job.status === "approved" ? `<button class="button secondary" data-action="schedule-job" data-id="${escapeHtml(job.id)}">Schedule</button>` : ""}
    </div>`;
  }).join("")}</div>`;
}

function overviewScheduleMarkup(posts) {
  const upcoming = posts
    .filter((post) => post.status === "scheduled")
    .map((post) => ({ post, timestamp: new Date(post.scheduled_at) }))
    .sort((left, right) => {
      const leftTime = left.timestamp.getTime();
      const rightTime = right.timestamp.getTime();
      if (!Number.isFinite(leftTime)) return Number.isFinite(rightTime) ? 1 : 0;
      if (!Number.isFinite(rightTime)) return -1;
      return leftTime - rightTime;
    })
    .slice(0, 4);
  if (!upcoming.length) {
    return `<div class="empty-inline">No posts are scheduled yet. Approve a clip, then schedule it when you are ready.</div>`;
  }
  return `<div class="overview-schedule-list">${upcoming.map(({ post, timestamp }) => {
    const timeLabel = Number.isFinite(timestamp.getTime())
      ? timestamp.toLocaleString([], { dateStyle: "medium", timeStyle: "short" })
      : "Time unavailable";
    const platforms = Array.isArray(post.platforms) ? post.platforms.join(", ") : "";
    return `<article class="overview-schedule-row">
      <div class="overview-schedule-time">${escapeHtml(timeLabel)}</div>
      <div class="overview-schedule-copy"><strong>${escapeHtml(post.title || post.job_title || "Scheduled post")}</strong><span>${escapeHtml(platforms || "Platform not specified")}</span></div>
      ${statusBadge("scheduled")}
    </article>`;
  }).join("")}</div>`;
}

function overviewAgentRunsMarkup() {
  const runs = [
    ...(creatorWorkflowData.jobs || []).map((job) => ({ ...job, destination: "creatoragents" })),
    ...(automationAgentData.jobs || []).map((job) => ({ ...job, destination: "videostudio" }))
  ].sort((left, right) => {
    const leftTime = new Date(left.created_at || 0).getTime();
    const rightTime = new Date(right.created_at || 0).getTime();
    return (Number.isFinite(rightTime) ? rightTime : 0) - (Number.isFinite(leftTime) ? leftTime : 0);
  }).slice(0, 4);

  if (!runs.length) return `<div class="empty-inline">No agent runs yet. Start a creator workflow or build a video content pack.</div>`;
  const stateLabels = {
    queued: "Queued",
    running: "Working",
    finished: "Ready for review",
    failed: "Failed",
    interrupted: "Interrupted"
  };
  return `<div class="overview-agent-list">${runs.map((job) => {
    const state = ["queued", "running", "finished", "failed", "interrupted"].includes(job.state)
      ? job.state : "queued";
    const title = job.result?.title || job.source_url || job.workflow_name || "Agent run";
    const stage = job.state === "finished" ? "Draft ready" : job.error || job.stage || stateLabels[state];
    return `<button class="overview-agent-row" type="button" data-page="${job.destination}">
      <span class="overview-agent-mark" aria-hidden="true">${job.destination === "creatoragents" ? "✧" : "▶"}</span>
      <span class="overview-agent-copy"><strong>${escapeHtml(title)}</strong><small>${escapeHtml(job.workflow_name || job.workflow_id || "Video content pack")} · ${escapeHtml(stage)}</small></span>
      <span class="badge ${state === "finished" ? "approved" : state === "failed" || state === "interrupted" ? "failed" : "pending"}">${stateLabels[state]}</span>
    </button>`;
  }).join("")}</div>`;
}

function overviewPage() {
  const jobs = workspaceJobs();
  const projectCount = new Set(jobs.map((job) => job.backendId ? `backend:${job.backendId}` : job.id)).size;
  const review = jobs.filter((job) => job.status === "review").length;
  const approved = jobs.filter((job) => job.status === "approved").length;
  const scheduled = scheduledPosts.filter((post) => post.status === "scheduled").length;
  const processingProjects = new Set(backendJobs
    .filter((job) => ["queued", "running", "stopping"].includes(job.backendState))
    .map((job) => job.backendId)
    .filter(Boolean)).size;
  return `${pageHeader("YOUR CONTENT WORKSPACE", "Make more of every idea.", "Create short-form clips, develop original videos, and keep every post in one place.", `<button class="button" data-page="clipstudio">＋ New project</button>`)}
    <div class="stats-grid">
      <div class="stat-card"><span class="stat-label">Projects</span><div class="stat-value">${projectCount}<span class="stat-hint">in this workspace</span></div></div>
      <div class="stat-card"><span class="stat-label">Needs review</span><div class="stat-value">${review}<span class="stat-hint">ready for your approval</span></div></div>
      <div class="stat-card"><span class="stat-label">Approved</span><div class="stat-value">${approved}<span class="stat-hint">awaiting next step</span></div></div>
      <div class="stat-card"><span class="stat-label">Scheduled posts</span><div class="stat-value">${scheduled}<span class="stat-hint">in the publishing queue</span></div></div>
    </div>
    <section class="activity-panel overview-pipeline">
      <div class="section-heading"><div><h2>Production pipeline</h2><span class="field-help">Live counts from local jobs and the publishing queue.</span></div><span class="overview-live-label"><span></span>Local workspace</span></div>
      <div class="overview-pipeline-grid">
        <button class="overview-pipeline-stage" type="button" data-page="allvideos"><span class="overview-stage-count">${processingProjects}</span><span class="overview-stage-label">In production</span><span class="overview-stage-hint">Clip and live jobs</span></button>
        <button class="overview-pipeline-stage" type="button" data-page="review"><span class="overview-stage-count">${review}</span><span class="overview-stage-label">Needs review</span><span class="overview-stage-hint">Waiting for your decision</span></button>
        <button class="overview-pipeline-stage" type="button" data-page="review"><span class="overview-stage-count">${approved}</span><span class="overview-stage-label">Approved</span><span class="overview-stage-hint">Ready for the next step</span></button>
        <button class="overview-pipeline-stage" type="button" data-page="social"><span class="overview-stage-count">${scheduled}</span><span class="overview-stage-label">Scheduled</span><span class="overview-stage-hint">Queued to publish</span></button>
      </div>
    </section>
    <div class="overview-dashboard-grid">
      <section class="activity-panel overview-panel"><div class="section-heading"><div><h2>Upcoming publishing</h2><span class="field-help">Your next approved posts.</span></div><button class="text-button" type="button" data-page="social">Open calendar →</button></div>
        ${overviewScheduleMarkup(scheduledPosts)}
      </section>
      <section class="activity-panel overview-panel"><div class="section-heading"><div><h2>Agent activity</h2><span class="field-help">Creator and video content-pack runs.</span></div><button class="text-button" type="button" data-page="creatoragents">Open agents →</button></div>
        ${overviewAgentRunsMarkup()}
      </section>
    </div>
    <div class="section-heading"><h2>Choose a workflow</h2><span class="muted" style="font-size:10px">Start with a link, file, or idea</span></div>
    <div class="workflow-grid">
      <article class="workflow-card" data-page="clipstudio" tabindex="0" role="button"><div class="workflow-top"><span class="workflow-icon">▣</span><span class="arrow">↗</span></div><h3>ClipStudio</h3><p>Turn long-form video into vertical short-form clip drafts.</p></article>
      <article class="workflow-card" data-page="viralclone" tabindex="0" role="button"><div class="workflow-top"><span class="workflow-icon purple">◈</span><span class="arrow">↗</span></div><h3>ViralClone</h3><p>Adapt your own reference into a new 2D, 3D, or UGC concept.</p></article>
      <article class="workflow-card" data-page="trendscout" tabindex="0" role="button"><div class="workflow-top"><span class="workflow-icon orange">⌕</span><span class="arrow">↗</span></div><h3>Trend Scout</h3><p>Turn trend references and observations into original video drafts for review.</p></article>
      <article class="workflow-card" data-page="videostudio" tabindex="0" role="button"><div class="workflow-top"><span class="workflow-icon blue">▶</span><span class="arrow">↗</span></div><h3>VideoStudio</h3><p>Plan a topic, draft its script and publishing pack, then create a narrated video.</p></article>
      <article class="workflow-card" data-page="creatoragents" tabindex="0" role="button"><div class="workflow-top"><span class="workflow-icon purple">✧</span><span class="arrow">↗</span></div><h3>Agents</h3><p>Draft research briefs, scripts, SEO packs, campaign plans, and post copy.</p></article>
      <article class="workflow-card" data-page="downloads" tabindex="0" role="button"><div class="workflow-top"><span class="workflow-icon orange">⇩</span><span class="arrow">↗</span></div><h3>Downloads</h3><p>Queue permitted video or audio links and track local download progress.</p></article>
      <article class="workflow-card" data-page="social" tabindex="0" role="button"><div class="workflow-top"><span class="workflow-icon orange">↗</span><span class="arrow">↗</span></div><h3>Social Publishing</h3><p>Prepare approved videos for platform-specific scheduling.</p></article>
      <article class="workflow-card" data-page="campaigns" tabindex="0" role="button"><div class="workflow-top"><span class="workflow-icon">✦</span><span class="arrow">↗</span></div><h3>Campaigns</h3><p>Manage creator rules, provider campaign links, and approved post schedules.</p></article>
    </div>
    <section class="activity-panel"><div class="section-heading"><h2>Recent projects</h2><button class="text-button" data-page="review">Open review queue →</button></div>
      ${jobs.length ? jobRows(jobs.slice(0, 5)) : `<div class="empty-state"><div class="empty-icon">✦</div><h3>Your workspace is ready</h3><p>Start a project and your drafts will appear here for review.</p><button class="button secondary" data-page="clipstudio">Create your first project</button></div>`}
    </section>
    <p class="field-help" style="margin-top:13px">Media jobs run locally. Review every result before scheduling or publishing.</p>`;
}

function clipStudioPage() {
  return `${pageHeader("SHORT-FORM WORKFLOW", "ClipStudio", "Paste video links or upload a video to generate local clips for review.", `<button class="button secondary" data-page="allvideos">All Videos</button>`)}
    <div class="form-layout">
      <form class="form-card" data-form="clipstudio">
        <h2>Start a clipping project</h2><p class="card-description">Add source footage you own or have permission to use. Processing runs through the local Clip Studio engine.</p>
        <div class="field"><label for="clip-source-mode">Source type</label><select class="select" id="clip-source-mode" name="source_mode"><option value="video">Video on demand</option><option value="live">Live stream · record and clip while live</option></select><span class="field-help">Twitch live chat activity is used as an extra ranking signal when available. YouTube and Kick live sources use transcript and audio signals.</span></div>
        <div class="field"><label for="clip-url">Video URL(s)</label><textarea class="input" id="clip-url" name="url" rows="2" placeholder="Paste one public video link per line" autocomplete="url"></textarea><span class="field-help">yt-dlp supports YouTube, Twitch, Kick, and many other sites; availability varies by source. Repeated links are queued once.</span></div>
        <div class="form-divider">OR UPLOAD A FILE</div>
        <div class="field"><label class="upload-zone" for="clip-file"><span><strong id="clip-file-label">Choose a video from your device</strong><span>MP4, MOV, MKV, WebM, M4V, or AVI · up to 4 GB</span></span></label><input class="file-input" type="file" id="clip-file" name="file" accept="video/*"></div>
        <div class="field"><label for="clip-permission">Permission or usage rights</label><input class="input" id="clip-permission" name="permission" required value="Permission from the creator"><span class="field-help">Use this only when permission has been granted; add a record or source if available.</span></div>
        <div class="field"><label for="clip-processing-mode">Processing mode</label><select class="select" id="clip-processing-mode" name="processing_mode"><option value="fast" selected>Fast · audio-first · no AI keys</option><option value="full">Full source · AI selector if configured</option></select><span class="field-help">Fast mode uses available YouTube captions or local Whisper, analyzes audio on this computer, and downloads only chosen video sections. It does not call Gemini or another hosted AI service.</span></div>
        <div class="form-row"><div class="field"><label for="clip-style">Content niche</label><select class="select" id="clip-style" name="style"><option value="">Auto-detect</option><option value="Podcast">Podcast / interview</option><option value="Education">Educational</option><option value="Gaming">Gaming</option></select></div>
          <div class="field"><span class="field-label">Outputs</span><span class="field-help">5–10 vertical Shorts plus one 5–8 minute landscape clip, when the source has enough usable footage.</span></div></div>
        <div class="form-row"><div class="field"><label for="clip-creator">Creator workspace</label><select class="select" id="clip-creator" name="creator_id">${creatorOptions()}</select><span class="field-help">Profiles can store niche, rights, default style, posting platforms, and limits.</span></div>
          <div class="field"><label for="clip-template">Reusable style</label><select class="select" id="clip-template" name="template_id">${templateOptions()}</select></div></div>
        <div class="field"><label for="clip-ai-provider">Moment selection</label><select class="select" id="clip-ai-provider" name="ai_provider"><option value="auto" selected>Auto · configured AI, otherwise local scoring</option><option value="local">Local loudness + chat signals only</option><option value="ollama">Ollama · local</option><option value="gemini">Gemini · configured key</option><option value="openai-compatible">OpenAI-compatible endpoint</option></select><span class="field-help">${escapeHtml(aiProviderStatus?.message || "Provider keys stay in the local .env file; no configured AI uses local loudness and chat scoring.")}</span></div>
        <div class="field"><label for="clip-quality">Maximum source resolution</label><select class="select" id="clip-quality" name="max_height"><option value="480">480p</option><option value="720">720p</option><option value="1080" selected>1080p</option><option value="1440">1440p</option><option value="2160">2160p</option></select><span class="field-help">Applies to video links. Uploaded files keep their original resolution.</span></div>
        <div class="form-row"><div class="field"><label for="clip-captions">Captions</label><select class="select" id="clip-captions" name="captions"><option value="true" selected>Burn in captions</option><option value="false">No captions</option></select><span class="field-help">The title hook and creator credit remain visible when captions are off.</span></div>
          <div class="field"><label for="clip-caption-style">Caption style</label><select class="select" id="clip-caption-style" name="caption_style"><option value="karaoke" selected>Word highlight</option><option value="clean">Clean, unhighlighted</option></select></div></div>
        <div class="form-actions"><button class="button" type="submit">Create clip project <span aria-hidden="true">→</span></button><button class="button ghost" type="reset">Clear</button></div>
        <p class="submit-status" data-submit-status role="status" aria-live="polite" hidden></p>
      </form>
      <aside><div class="info-card"><h2>What happens next?</h2><ul><li>Local transcription and highlight selection prepare the clips.</li><li>You review and approve every result before publishing.</li><li>Generated MP4s and job data are saved in this project.</li></ul></div><div class="info-card"><div class="callout"><strong>Local processing.</strong> Jobs run on this computer and outputs are saved in this project.</div><button class="button secondary" style="margin-top:12px" type="button" data-page="campaigns">Manage creators & styles</button></div></aside>
    </div>${styleManagerMarkup()}`;
}

function downloadStatus(item) {
  const labels = {
    queued: "Queued",
    running: "Downloading",
    finished: "Ready",
    failed: "Failed",
    cancelled: "Cancelled",
    interrupted: "Interrupted"
  };
  const status = item.state === "finished" ? "approved"
    : item.state === "failed" || item.state === "interrupted" ? "failed" : "pending";
  return `<span class="badge ${status}">${labels[item.state] || "Unknown"}</span>`;
}

function downloadsPage() {
  const rows = downloadItems.length
    ? downloadItems.map((item) => {
      const progress = Math.max(0, Math.min(100, Number(item.progress) || 0));
      const size = item.bytes_total ? `${formatBytes(item.bytes_downloaded || 0)} / ${formatBytes(item.bytes_total)}`
        : item.bytes_downloaded ? `${formatBytes(item.bytes_downloaded)} downloaded` : "Waiting for source size";
      const throughput = item.speed_bytes_per_second
        ? `${formatBytes(item.speed_bytes_per_second)}/s${item.eta_seconds ? ` · ${item.eta_seconds}s left` : ""}`
        : "";
      return `<article class="download-row">
        <div class="download-row-heading"><div><h3>${escapeHtml(item.title || item.url)}</h3><p>${escapeHtml(item.media_type)} · ${escapeHtml(item.stage || item.state)} · ${escapeHtml(size)}${throughput ? ` · ${escapeHtml(throughput)}` : ""}</p></div>${downloadStatus(item)}</div>
        <div class="download-progress" role="progressbar" aria-label="Download progress" aria-valuenow="${progress}" aria-valuemin="0" aria-valuemax="100"><span style="width:${progress}%"></span></div>
        ${item.error ? `<p class="job-error">${escapeHtml(item.error)}</p>` : ""}
        <div class="download-row-actions">${item.state === "finished" ? `<a class="button secondary" href="/api/clipper/downloads/${encodeURIComponent(item.id)}/file">Save ${escapeHtml(item.filename || "media file")}</a>` : ""}
          ${["queued", "running"].includes(item.state) ? `<button class="button danger" type="button" data-action="cancel-download" data-id="${escapeHtml(item.id)}">Cancel download</button>` : ""}
        </div>
      </article>`;
    }).join("")
    : `<div class="empty-state"><div class="empty-icon">⇩</div><h3>Your download queue is empty</h3><p>Queue a video or audio link you have rights to download.</p></div>`;
  return `${pageHeader("LOCAL MEDIA INTAKE", "Downloads", "Queue a permitted video or audio source, monitor progress, then save the local file.")} 
    <div class="form-layout">
      <form class="form-card" data-form="media-download">
        <h2>Add to download queue</h2><p class="card-description">Downloads run on this computer using CLIPIT's yt-dlp integration. Up to two downloads run at a time.</p>
        <div class="field"><label for="download-url">Video or audio URL</label><input class="input" id="download-url" name="url" type="url" required placeholder="https://…" autocomplete="url"></div>
        <div class="form-row"><div class="field"><label for="download-media-type">Media type</label><select class="select" id="download-media-type" name="media_type"><option value="video">Video</option><option value="audio">Audio only</option></select></div>
          <div class="field"><label for="download-max-height">Maximum video resolution</label><select class="select" id="download-max-height" name="max_height"><option value="480">480p</option><option value="720">720p</option><option value="1080" selected>1080p</option><option value="1440">1440p</option><option value="2160">2160p</option></select></div></div>
        <div class="field"><label for="download-permission">Rights or permission record</label><input class="input" id="download-permission" name="permission" required maxlength="300" placeholder="I own this media / permission from the creator"></div>
        <div class="form-actions"><button class="button" type="submit">Add download</button></div>
        <p class="submit-status" data-submit-status role="status" aria-live="polite" hidden></p>
      </form>
      <aside><div class="info-card"><h2>Local and reviewable</h2><ul><li>Links are downloaded to this computer, not uploaded to CLIPIT.</li><li>You can cancel queued or active downloads.</li><li>Completed files stay in the local CLIPIT data folder.</li></ul></div><div class="info-card"><div class="callout"><strong>Usage rights:</strong> download only media you own or are authorized to save. Respect the source site's terms and applicable copyright rules.</div></div></aside>
    </div>
    <section class="activity-panel download-queue"><div class="section-heading"><div><h2>Download queue <span class="muted">(${downloadItems.length})</span></h2><span class="field-help">Progress and status refresh automatically while CLIPIT is running.</span></div></div>
      <div class="download-list">${rows}</div>
    </section>`;
}

function allVideosPage() {
  return `${pageHeader("CLIPSTUDIO LIBRARY", "All Videos", "Browse approved ClipStudio and live-clipping videos. Clips appear here after approval in the Review queue.", `<button class="button" data-page="clipstudio">＋ New project</button>`)}
    ${clipStudioLibraryMarkup()}`;
}

function viralClonePage() {
  return `${pageHeader("REFERENCE-LED CREATION", "ViralClone", "Study a reference’s broad structure, then create original full scripts or test alternate hooks.")}
    <div class="form-layout">
      <form class="form-card" data-form="viralclone">
        <h2>Create an adaptation brief</h2><p class="card-description">Describe what to learn from the reference, then make the new concept your own. The reference video is analyzed, not reused.</p>
        <div class="field"><label for="clone-url">Reference video URL</label><input class="input" type="url" id="clone-url" name="url" placeholder="https://…"></div>
        <div class="form-divider">OR SELECT A LOCAL FILE</div>
        <div class="field"><label class="upload-zone" for="clone-file"><span><strong id="clone-file-label">Choose a reference video</strong><span id="clone-file-help">MP4, MOV, MKV, WebM, M4V, or AVI · up to 4 GB. Select a file, then submit the brief to upload it locally.</span></span></label><input class="file-input" type="file" id="clone-file" name="file" accept="video/mp4,video/quicktime,video/x-matroska,video/webm,video/x-msvideo,.m4v"></div>
        <div class="field"><label for="clone-model-provider">Script generation</label><select class="select" id="clone-model-provider" name="llm_provider"><option value="ollama" selected>Ollama · local only</option><option value="freellmapi">FreeLLMAPI · local router</option></select><span class="field-help">FreeLLMAPI uses models enabled in its local dashboard. Requests go to those configured providers; choose a local Ollama provider there to keep the transcript on-device.</span></div>
        <div class="field"><span class="field-label">New video format</span><div class="format-options">
          <label class="choice"><input type="radio" name="format" value="2D" checked><span>2D</span></label>
          <label class="choice"><input type="radio" name="format" value="3D"><span>3D</span></label>
          <label class="choice"><input type="radio" name="format" value="UGC"><span>UGC</span></label>
        </div></div>
        <div class="form-row">
          <div class="field"><label for="clone-variant-mode">Variant strategy</label><select class="select" id="clone-variant-mode" name="variant_mode"><option value="full">Full script variants</option><option value="hook_test">Hook test · shared story</option></select><span class="field-help">Hook tests keep one body and compare distinct opening hooks.</span></div>
          <div class="field"><label for="clone-variants">Number of variants</label><input class="input" type="number" id="clone-variants" name="variants" min="1" max="10" step="1" value="3" required><span class="field-help" id="clone-variants-help">Full scripts: 1–10 variants.</span></div>
        </div>
        <div class="field"><label for="clone-brief">Adaptation brief</label><textarea class="textarea" id="clone-brief" name="brief" required placeholder="What should the new video communicate? Which broad elements should inspire it?"></textarea><span class="field-help">Use original wording and assets. Avoid copying a creator's identity, voice, or work without permission.</span></div>
        <div class="form-actions"><button class="button" type="submit">Create adaptation brief →</button></div>
        <p class="submit-status" data-submit-status role="status" aria-live="polite" hidden></p>
      </form>
      <aside><div class="info-card"><h2>Original by design</h2><p>ViralClone creates script blueprints and variants; it does not replace a person in the source video. Local Ollama or the configured FreeLLMAPI router writes new scripts. FFmpeg and offline Windows speech render them.</p><div class="callout"><strong>Consent & rights:</strong> use footage and likenesses only with permission, and disclose synthetic media when applicable.</div><p class="field-help" style="margin-top:12px">The imported Genjustsu source at <code>integrations\\genjustsu</code> remains standalone and is not connected to ViralClone.</p></div></aside>
    </div>`;
}

function videoStudioPage() {
  return `${pageHeader("TOPIC TO VIDEO", "VideoStudio", "Plan a topic, create a content pack, and turn its script into a video—or start directly from your own script.")}
    ${automationContentPanel()}
    <section class="activity-panel"><div class="section-heading"><div><h2>Or start directly from a script</h2><span class="field-help">Skip the content-pack planning step when you already have an idea or script.</span></div></div>
    <div class="form-layout">
      <form class="form-card" data-form="videostudio">
        <h2>Create a video</h2><p class="card-description">Create an original narrated video from an idea or script using the local generation pipeline.</p>
        <div class="field"><label for="video-topic">Topic or working title</label><input class="input" id="video-topic" name="topic" required placeholder="e.g. Why do we dream?"></div>
        <div class="field"><label for="video-script">Script notes <span class="muted">(optional)</span></label><textarea class="textarea" id="video-script" name="script" placeholder="Add an outline, hook, or complete script…"></textarea></div>
        <div class="form-row"><div class="field"><label for="video-format">Video format</label><select class="select" id="video-format" name="format"><option>Explainer</option><option>Short-form vertical</option><option>Storytelling</option><option>Product showcase</option></select></div>
          <div class="field"><label for="video-length">Target length</label><select class="select" id="video-length" name="length"><option>Under 60 seconds</option><option>3–5 minutes</option><option>8–12 minutes</option><option>Custom</option></select></div></div>
        <div class="field"><label for="video-audience">Audience & tone <span class="muted">(optional)</span></label><input class="input" id="video-audience" name="audience" placeholder="Curious beginners · warm and clear"></div>
        <div class="form-actions"><button class="button" type="submit">Create production brief →</button></div>
      </form>
      <aside><div class="info-card"><h2>Production pipeline</h2><ul><li>Turn your idea or script into a production job.</li><li>Create narration and visuals with the configured local providers.</li><li>Render an MP4 for review in the queue.</li><li>Approve it before scheduling or publishing.</li></ul></div><div class="info-card"><div class="callout"><strong>Provider setup:</strong> configure optional AI and voice credentials in the local backend environment.</div></div></aside>
    </div></section>`;
}

function creatorWorkflowStatus(job) {
  const labels = { queued: "Queued", running: "Generating", finished: "Ready for review", failed: "Failed", interrupted: "Interrupted" };
  const status = job.state === "finished" ? "approved"
    : ["failed", "interrupted"].includes(job.state) ? "failed" : "pending";
  return `<span class="badge ${status}">${labels[job.state] || "Unknown"}</span>`;
}

function creatorWorkflowPage() {
  const workflows = creatorWorkflowData.workflows || [];
  const selected = workflows.find((workflow) => workflow.id === selectedCreatorWorkflow) || workflows[0];
  if (selected) selectedCreatorWorkflow = selected.id;
  const jobs = creatorWorkflowData.jobs || [];
  const outputMarkup = (job) => {
    const result = job.result;
    if (!result) {
      return `<p class="${job.error ? "job-error" : "field-help"}">${escapeHtml(job.error || job.stage || "Waiting for generation…")}</p>`;
    }
    return `<p class="agent-result-summary">${escapeHtml(result.summary)}</p>
      <div class="agent-result-sections">${result.sections.map((section) => `<section><h4>${escapeHtml(section.heading)}</h4><pre>${escapeHtml(section.content)}</pre></section>`).join("")}</div>
      <h4 class="agent-checklist-title">Review before using</h4><ul class="agent-checklist">${result.checklist.map((item) => `<li>${escapeHtml(item)}</li>`).join("")}</ul>`;
  };
  return `${pageHeader("CREATOR AGENTS + AGENTBHAI", "Agents", "Use focused creator roles for topic planning, scripts, SEO, campaign briefs, and publishing copy. AgentBhai, the general-purpose local agent, is below.")}
    <div class="form-layout">
      <form class="form-card" data-form="creator-workflow">
        <h2>Run a creator workflow</h2><p class="card-description">Each role returns a draft for you to review. These workflows do not browse, join campaigns, schedule, or publish.</p>
        <div class="field"><label for="creator-workflow-id">Creator role</label><select class="select" id="creator-workflow-id" name="workflow_id" required ${workflows.length ? "" : "disabled"}>
          ${workflows.map((workflow) => `<option value="${escapeHtml(workflow.id)}" ${workflow.id === selected?.id ? "selected" : ""}>${escapeHtml(workflow.name)}</option>`).join("")}
        </select><span class="field-help">${escapeHtml(selected?.description || "Loading creator roles…")}</span></div>
        <div class="field"><label for="creator-workflow-brief">Topic, campaign brief, or rough notes</label><textarea class="textarea" id="creator-workflow-brief" name="brief" minlength="20" maxlength="8000" required placeholder="Describe the content goal, key points, constraints, or campaign brief…"></textarea></div>
        <div class="form-row"><div class="field"><label for="creator-workflow-audience">Audience</label><input class="input" id="creator-workflow-audience" name="audience" maxlength="200" placeholder="Curious beginners"></div>
          <div class="field"><label for="creator-workflow-platform">Platform</label><select class="select" id="creator-workflow-platform" name="platform"><option value="general">General</option><option value="youtube">YouTube</option><option value="tiktok">TikTok</option><option value="instagram">Instagram</option><option value="facebook">Facebook</option><option value="x">X</option></select></div></div>
        <div class="form-row"><div class="field"><label for="creator-workflow-tone">Tone</label><input class="input" id="creator-workflow-tone" name="tone" maxlength="100" placeholder="Clear and engaging"></div>
          <div class="field"><label for="creator-workflow-provider">Language model</label><select class="select" id="creator-workflow-provider" name="llm_provider"><option value="ollama">Ollama · local</option><option value="freellmapi">FreeLLMAPI · local router</option><option value="gemini">Gemini</option></select></div></div>
        <div class="field"><label for="creator-workflow-model">Model name</label><input class="input" id="creator-workflow-model" name="llm_model" value="qwen3:1.7b" maxlength="100"><span class="field-help">For FreeLLMAPI, use <code>auto</code> or a model enabled in its dashboard. Provider credentials remain in the local backend environment.</span></div>
        <div class="form-actions"><button class="button" type="submit" ${selected ? "" : "disabled"}>Generate draft →</button></div>
        <p class="submit-status" data-submit-status role="status" aria-live="polite" hidden></p>
      </form>
      <aside><div class="info-card"><h2>Available creator roles</h2><ul>${workflows.map((workflow) => `<li><strong>${escapeHtml(workflow.name)}:</strong> ${escapeHtml(workflow.description)}</li>`).join("") || "<li>Loading workflow roles…</li>"}</ul></div><div class="info-card"><div class="callout"><strong>Research note:</strong> the Topic Researcher creates research angles and fact-check items; it does not fetch sources or verify current facts.</div></div></aside>
    </div>
    <section class="activity-panel agent-runs"><div class="section-heading"><div><h2>Recent creator runs <span class="muted">(${jobs.length})</span></h2><span class="field-help">Completed drafts are stored locally for future reference.</span></div></div>
      ${jobs.length ? `<div class="agent-run-list">${jobs.map((job) => `<article class="agent-run"><div class="agent-run-heading"><div><p class="eyebrow">${escapeHtml(job.workflow_name || "CREATOR WORKFLOW")}</p><h3>${escapeHtml(job.result?.title || job.source_url || "Workflow run")}</h3></div>${creatorWorkflowStatus(job)}</div>${outputMarkup(job)}</article>`).join("")}</div>` : `<div class="empty-inline">No creator workflows have been run yet.</div>`}
    </section>`;
}

const last30daysSources = [
  ["reddit", "Reddit", true], ["hackernews", "Hacker News", true], ["polymarket", "Polymarket", true],
  ["github", "GitHub", true], ["youtube", "YouTube", false], ["x", "X", false], ["tiktok", "TikTok", false],
  ["instagram", "Instagram", false], ["bluesky", "Bluesky", false], ["devto", "dev.to", false],
  ["arxiv", "arXiv", false], ["techmeme", "Techmeme", false], ["news_rss", "News RSS", false]
];
let last30daysReport = null;
let last30daysRunning = false;
let agentReachYoutubeReport = null;
let agentReachYoutubeRunning = false;

function agentReachYoutubeMarkup() {
  const report = agentReachYoutubeReport;
  const results = report?.results || [];
  const list = results.length
    ? `<ol class="trend-results">${results.map((item) => {
        const details = [
          item.author,
          Number.isFinite(item.view_count) ? `${Number(item.view_count).toLocaleString()} views` : "",
          Number.isFinite(item.duration) ? `${Math.floor(item.duration / 60)}m ${item.duration % 60}s` : ""
        ].filter(Boolean).join(" · ");
        return `<li>
          <div class="trend-result-meta"><span class="badge">YouTube · Agent-Reach</span>${details ? `<span>${escapeHtml(details)}</span>` : ""}${item.published_at ? `<span>${escapeHtml(item.published_at)}</span>` : ""}</div>
          <a href="${escapeHtml(item.url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(item.title)}</a>
          ${item.summary ? `<p>${escapeHtml(item.summary)}</p>` : ""}
        </li>`;
      }).join("")}</ol>
      <div class="form-actions"><button class="button secondary" type="button" data-action="use-agent-reach-youtube">Use in trend brief ↓</button></div>`
    : report ? `<p class="empty-inline">No YouTube results were returned for this query.</p>` : "";
  return `<section class="activity-panel trend-research">
    <form class="form-card" data-form="agent-reach-youtube">
      <h2>Search YouTube with Agent-Reach</h2>
      <p class="card-description">Searches YouTube through the locally installed Agent-Reach CLI. Search does not require an AI key. This is a separate source lookup, not a 30-day engagement ranking; results can be rate-limited and should be verified.</p>
      <div class="form-row"><div class="field"><label for="agent-reach-youtube-topic">Search query</label><input class="input" id="agent-reach-youtube-topic" name="topic" minlength="3" maxlength="200" required placeholder="e.g. AI video editing"></div>
        <div class="field"><label for="agent-reach-youtube-limit">Results</label><select class="select" id="agent-reach-youtube-limit" name="limit"><option value="3">3</option><option value="5" selected>5</option><option value="10">10</option></select></div></div>
      <div class="form-actions"><button class="button" type="submit" ${agentReachYoutubeRunning ? "disabled" : ""}>${agentReachYoutubeRunning ? "Searching YouTube…" : "Search YouTube →"}</button></div>
      <p class="submit-status" data-submit-status role="status" aria-live="polite" hidden></p>
    </form>
    ${report ? `<div class="trend-results-wrap"><div class="section-heading"><div><h3>${escapeHtml(results.length)} YouTube search results for “${escapeHtml(report.query)}”</h3><span class="field-help">Source: Agent-Reach via ${escapeHtml(report.backend || "local CLI")}. Search results are not independently verified.</span></div></div>${list}</div>` : ""}
  </section>`;
}

function last30daysMarkup() {
  const report = last30daysReport;
  const results = report?.results || [];
  const answered = report ? Object.entries(report.sources).filter(([, state]) => state === "ok").map(([name]) => name) : [];
  const list = results.length
    ? `<ol class="trend-results">${results.map((item) => `<li>
        <div class="trend-result-meta"><span class="badge">${escapeHtml(item.source)}</span><span>${Number(item.engagement).toLocaleString()} engagement</span>${item.published_at ? `<span>${escapeHtml(item.published_at)}</span>` : ""}</div>
        ${item.url ? `<a href="${escapeHtml(item.url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(item.title)}</a>` : `<strong>${escapeHtml(item.title)}</strong>`}
        ${item.summary && item.summary !== item.title ? `<p>${escapeHtml(item.summary)}</p>` : ""}
      </li>`).join("")}</ol>
      <div class="form-actions"><button class="button secondary" type="button" data-action="use-last30days">Use in trend brief ↓</button></div>`
    : report ? `<p class="empty-inline">No results in the last ${escapeHtml(report.window_days)} days from the selected sources.</p>` : "";
  return `<section class="activity-panel trend-research">
    <form class="form-card" data-form="last30days">
      <h2>Research the last 30 days</h2>
      <p class="card-description">Searches what people actually engaged with in the last 30 days and ranks it by upvotes, points, stars and market odds, using the bundled <a href="https://github.com/mvanhorn/last30days-skill" target="_blank" rel="noopener noreferrer">last30days</a> engine. Browser cookies are never read. Results are leads to verify, not facts.</p>
      <div class="form-row"><div class="field"><label for="last30days-topic">Topic</label><input class="input" id="last30days-topic" name="topic" minlength="3" maxlength="200" required placeholder="e.g. AI video editing" value="${escapeHtml(report?.query || "")}"></div>
        <div class="field"><label class="platform-checkboxes" style="margin-top:22px"><input type="checkbox" name="deep"> Deeper search (slower)</label></div></div>
      <fieldset class="field" style="border:0;padding:0;margin:0"><legend class="field-label">Sources</legend>
        <div class="platform-checkboxes">${last30daysSources.map(([id, name, keyless]) => `<label><input type="checkbox" name="sources" value="${id}" ${keyless ? "checked" : ""}> ${name}        ${keyless ? "" : " <span class=\"muted\">(may need setup)</span>"}</label>`).join("")}</div>
                <span class="field-help">Reddit, Hacker News, Polymarket and GitHub work out of the box. The others need an API key, a helper tool or a login, as described in <code>integrations\\last30days\\CONFIGURATION.md</code>.</span>
      </fieldset>
      <div class="form-actions"><button class="button" type="submit" ${last30daysRunning ? "disabled" : ""}>${last30daysRunning ? "Researching…" : "Research →"}</button></div>
      <p class="submit-status" data-submit-status role="status" aria-live="polite" hidden></p>
    </form>
    ${report ? `<div class="trend-results-wrap"><div class="section-heading"><div><h3>${escapeHtml(results.length)} ranked results for “${escapeHtml(report.query)}”</h3><span class="field-help">Sources that answered: ${escapeHtml(answered.join(", ") || "none")}</span></div></div>${list}</div>` : ""}
  </section>`;
}

function useLast30daysReport() {
  const report = last30daysReport;
  if (!report?.results?.length) return;
  const topic = document.querySelector("#trend-topic");
  const observations = document.querySelector("#trend-observations");
  const links = document.querySelector("#trend-links");
  if (topic && !topic.value.trim()) topic.value = report.query;
  if (observations) {
    let text = `Last-30-days research for "${report.query}" (engagement-ranked, unverified):\n`;
    for (const item of report.results) {
      const line = `- [${item.source}, ${item.engagement} engagement${item.published_at ? `, ${item.published_at}` : ""}] ${item.title}\n`;
      if ((text + line).length > 1500) break;
      text += line;
    }
    observations.value = text.trim();
  }
  if (links) {
    let value = "";
    for (const item of report.results) {
      if (!item.url || (value + item.url + "\n").length > 1200) continue;
      value += `${item.url}\n`;
    }
    links.value = value.trim();
  }
  document.querySelector('[data-form="trend-scout"]')?.scrollIntoView({ block: "start", behavior: "smooth" });
  showToast("Research added to the trend brief. Review it before drafting.");
}

function useAgentReachYoutubeReport() {
  const report = agentReachYoutubeReport;
  if (!report?.results?.length) return;
  const topic = document.querySelector("#trend-topic");
  const observations = document.querySelector("#trend-observations");
  const links = document.querySelector("#trend-links");
  if (topic && !topic.value.trim()) topic.value = report.query;
  if (observations) {
    let text = `Agent-Reach YouTube search for "${report.query}" (unverified search results; not a 30-day trend ranking):\n`;
    for (const item of report.results.slice(0, 3)) {
      const details = [
        item.author ? `channel: ${item.author}` : "",
        Number.isFinite(item.view_count) ? `${Number(item.view_count).toLocaleString()} views` : "",
        Number.isFinite(item.duration) ? `${item.duration}s` : ""
      ].filter(Boolean).join(", ");
      const line = `- ${item.title}${details ? ` (${details})` : ""}\n`;
      if ((text + line).length > 750) break;
      text += line;
    }
    observations.value = text.trim();
  }
  if (links) {
    links.value = report.results.slice(0, 5).map((item) => item.url).filter(Boolean).join("\n").slice(0, 600);
  }
  document.querySelector('[data-form="trend-scout"]')?.scrollIntoView({ block: "start", behavior: "smooth" });
  showToast("YouTube search results added as unverified notes. Review before drafting.");
}

function trendScoutPage() {
  const jobs = (automationAgentData.jobs || []).filter((job) => job.workflow_name === "Trend Scout");
  const runs = jobs.map((job) => {
    const result = job.result;
    const script = result?.script;
    const hasNarration = Boolean(result?.narration);
    return `<article class="agent-run"><div class="agent-run-heading"><div><p class="eyebrow">TREND-INSPIRED DRAFT</p><h3>${escapeHtml(result?.title || job.source_url || "Research run")}</h3></div>${creatorWorkflowStatus(job)}</div>
      <p class="${job.error ? "job-error" : "field-help"}">${escapeHtml(job.error || result?.summary || job.stage || "Waiting for research and script generation…")}</p>
      ${script?.sections?.length ? `<div class="agent-result-sections">${script.sections.map((section) => `<section><h4>${escapeHtml(section.heading)}</h4><pre>${escapeHtml(section.content)}</pre></section>`).join("")}</div>` : ""}
      ${hasNarration && job.state === "finished" ? `<button class="button secondary" data-action="automation-render" data-id="${escapeHtml(job.id)}">Render original video for review →</button>` : ""}
    </article>`;
  }).join("");

  return `${pageHeader("CROSS-PLATFORM IDEA RESEARCH", "Trend Scout", "Research what is trending, use it to develop original video ideas, then render drafts into your Review queue.")}
    ${agentReachYoutubeMarkup()}
    ${last30daysMarkup()}
    <div class="form-layout">
      <form class="form-card" data-form="trend-scout">
        <h2>Start a trend-inspired run</h2>
        <p class="card-description">Choose niches, add links and trend observations you are authorized to use, and CLIPIT will draft an original content pack. Reference footage and audio are not downloaded or reused.</p>
        <div class="field"><label for="trend-topic">Niche or topic</label><input class="input" id="trend-topic" name="topic" maxlength="300" required placeholder="e.g. home fitness for busy beginners"><span class="field-help">Run one topic at a time. Repeat with other niches to build a diverse research set.</span></div>
        <fieldset class="field" style="border:0;padding:0;margin:0"><legend class="field-label">Platforms represented by your research</legend>
          <div class="platform-checkboxes">
            <label><input type="checkbox" name="platforms" value="instagram" checked> Instagram</label>
            <label><input type="checkbox" name="platforms" value="tiktok" checked> TikTok</label>
            <label><input type="checkbox" name="platforms" value="youtube" checked> YouTube</label>
            <label><input type="checkbox" name="platforms" value="facebook" checked> Facebook</label>
          </div>
        </fieldset>
        <div class="field"><label for="trend-links">Reference video links <span class="muted">(optional)</span></label><textarea class="textarea" id="trend-links" name="source_links" maxlength="1200" placeholder="Paste public video links you have permission to reference, one per line"></textarea><span class="field-help">This version does not automatically search platform feeds or open these links. Describe any useful patterns below.</span></div>
        <div class="field"><label for="trend-observations">Trend observations and available metrics</label><textarea class="textarea" id="trend-observations" name="observations" maxlength="1500" required placeholder="What caught your attention? Add the niche, hook, format, views/likes and when you observed them. Treat metrics as estimates."></textarea></div>
        <div class="form-row"><div class="field"><label for="trend-audience">Target audience</label><input class="input" id="trend-audience" name="audience" maxlength="200" placeholder="Curious beginners"></div>
          <div class="field"><label for="trend-format">Video format</label><select class="select" id="trend-format" name="format"><option value="short" selected>Vertical short</option><option value="long">Landscape video</option></select></div></div>
        <div class="form-row"><div class="field"><label for="trend-provider">Language model</label><select class="select" id="trend-provider" name="llm_provider"><option value="ollama">Ollama · local</option><option value="freellmapi">FreeLLMAPI · local router</option><option value="gemini">Gemini</option></select></div>
          <div class="field"><label for="trend-model">Model name</label><input class="input" id="trend-model" name="llm_model" value="qwen3:1.7b" maxlength="100"></div></div>
        <div class="form-actions"><button class="button" type="submit">Analyze notes & draft content →</button></div>
        <p class="submit-status" data-submit-status role="status" aria-live="polite" hidden></p>
      </form>
      <aside>
        <div class="info-card"><h2>Research access status</h2><ul><li>YouTube public search needs a configured YouTube Data API key.</li><li>Instagram discovery is limited to eligible connected professional accounts and hashtag-query limits.</li><li>TikTok Research API access is restricted; otherwise add links and notes yourself.</li><li>Facebook discovery is generally scoped to authorized Pages; public-feed access is not assumed.</li></ul></div>
        <div class="info-card"><div class="callout"><strong>Live research:</strong> “Research the last 30 days” above fetches real, engagement-ranked posts from the sources you pick. The brief below still treats everything as unverified notes. Scheduled daily scans are not enabled yet.</div></div>
        <div class="info-card"><h2>From idea to approval</h2><ol><li>Submit a trend brief for original scripts and metadata.</li><li>Review the content pack below and choose which script to render.</li><li>Rendered MP4s appear in the Review queue. Nothing is published automatically.</li></ol><p class="field-help" style="margin-top:10px">Your requested target is up to 10 drafts per day. This version starts one content pack per submission; automated daily discovery and batch generation still need platform data access and scheduling.</p></div>
      </aside>
    </div>
    <section class="activity-panel agent-runs"><div class="section-heading"><div><h2>Recent trend-inspired runs <span class="muted">(${jobs.length})</span></h2><span class="field-help">Content packs are saved locally; rendered videos use CLIPIT’s existing review queue.</span></div></div>
      ${runs || `<div class="empty-inline">No trend-inspired runs yet. Add a niche and your research notes above to start.</div>`}
    </section>`;
}
