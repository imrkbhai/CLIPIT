// CLIPIT dashboard: Publishing pages: Social Publishing, Campaigns, Review queue.
// Plain scripts loaded in order by index.html; top-level names are shared.

function automationContentPanel() {
  const jobs = automationAgentData.jobs || [];
  const statusLabels = { queued: "Queued", running: "Working", finished: "Ready for review", failed: "Failed" };
  const resultMarkup = (job) => {
    const result = job.result;
    if (!result) {
      return `<p class="${job.error ? "job-error" : "field-help"}">${escapeHtml(job.error || job.stage || "Waiting for the first draft…")}</p>`;
    }
    const sections = [
      ["Research & fact checks", result.research],
      ["Original script", result.script],
      ["SEO metadata", result.seo],
      ["Campaign plan", result.campaign],
      ["Publishing copy", result.publishing]
    ].filter(([, value]) => value);
    return `<p class="agent-result-summary">${escapeHtml(result.summary || "")}</p>
      <div class="agent-result-sections">${sections.map(([heading, value]) => `<section><h4>${heading}</h4>
        <p>${escapeHtml(value.summary || "")}</p>${value.sections.map((part) => `<h5>${escapeHtml(part.heading)}</h5><pre>${escapeHtml(part.content)}</pre>`).join("")}</section>`).join("")}</div>
      <h4 class="agent-checklist-title">Review before production</h4>
      <ul class="agent-checklist">${(result.checklist || []).map((item) => `<li>${escapeHtml(item)}</li>`).join("")}</ul>
      ${result.narration ? `<button class="button secondary" data-action="automation-render" data-id="${escapeHtml(job.id)}">Create video from this script →</button>` : ""}`;
  };
  return `<section class="activity-panel">
    <div class="section-heading"><div><h2>1. Plan a topic and build its content pack</h2><span class="field-help">Generate research angles, a script, SEO metadata, a campaign plan, and publishing copy.</span></div></div>
    <div class="form-layout">
      <form class="form-card" data-form="automation-agent">
        <h3>Start with a topic</h3>
        <p class="card-description">This workflow drafts each stage through your configured model/provider. Review the pack, then choose when to render it; it never scrapes social accounts or publishes automatically.</p>
        <div class="field"><label for="automation-topic">Topic</label><input class="input" id="automation-topic" name="topic" minlength="3" maxlength="1000" required placeholder="e.g. How home gardens support urban pollinators"></div>
        <div class="field"><label for="automation-notes">Trend observations or source links <span class="muted">(optional)</span></label><textarea class="textarea" id="automation-notes" name="trend_notes" maxlength="2000" placeholder="Paste observations or links you collected. This workflow will not open links or verify live platform trends."></textarea></div>
        <div class="form-row"><div class="field"><label for="automation-audience">Audience</label><input class="input" id="automation-audience" name="audience" maxlength="200" placeholder="Curious beginners"></div>
          <div class="field"><label for="automation-platform">Target platform</label><select class="select" id="automation-platform" name="platform"><option value="youtube">YouTube</option><option value="tiktok">TikTok</option><option value="instagram">Instagram</option><option value="facebook">Facebook</option><option value="x">X</option><option value="general">General</option></select></div></div>
        <div class="form-row"><div class="field"><label for="automation-tone">Tone</label><input class="input" id="automation-tone" name="tone" maxlength="100" placeholder="Clear and engaging"></div>
          <div class="field"><label for="automation-format">Video format</label><select class="select" id="automation-format" name="format"><option value="short">Vertical short</option><option value="long">Landscape video</option></select></div></div>
        <div class="form-row"><div class="field"><label for="automation-provider">Language model</label><select class="select" id="automation-provider" name="llm_provider"><option value="ollama">Ollama · local</option><option value="freellmapi">FreeLLMAPI · local router</option><option value="gemini">Gemini</option></select></div>
          <div class="field"><label for="automation-model">Model name</label><input class="input" id="automation-model" name="llm_model" value="qwen3:1.7b" maxlength="100"></div></div>
        <div class="form-actions"><button class="button" type="submit">Generate content pack →</button></div>
        <p class="submit-status" data-submit-status role="status" aria-live="polite" hidden></p>
      </form>
      <aside><div class="info-card"><h2>Content-pack stages</h2><ol><li>Topic research angles and fact-check list</li><li>Original spoken script</li><li>Titles, description, keywords, hashtags</li><li>Campaign and publishing drafts</li><li>Create a video from the reviewed script</li></ol></div>
        <div class="info-card"><div class="callout"><strong>Research limitation:</strong> live trend data is not fetched. Add your own observations or source links; claims remain unverified until you check them.</div></div>
        <div class="info-card"><div class="callout"><strong>Approval:</strong> this workflow only creates drafts. Rendering, approval, scheduling, and publishing require your separate action.</div></div></aside>
    </div>
    <section class="agent-runs"><div class="section-heading"><div><h3>Recent topic-to-video runs <span class="muted">(${jobs.length})</span></h3><span class="field-help">Runs and output are stored locally.</span></div></div>
      ${jobs.length ? `<div class="agent-run-list">${jobs.map((job) => `<article class="agent-run"><div class="agent-run-heading"><div><p class="eyebrow">VIDEO CONTENT PACK</p><h4>${escapeHtml(job.result?.title || job.source_url || "Content workflow")}</h4></div><span class="badge ${job.state === "finished" ? "approved" : job.state === "failed" ? "failed" : "pending"}">${statusLabels[job.state] || "Unknown"}</span></div>${resultMarkup(job)}</article>`).join("")}</div>` : `<div class="empty-inline">No topic-to-video runs yet.</div>`}
    </section></section>`;
}

async function connectPublishing(platform, button) {
  button.disabled = true;
  try {
    const result = await clipperApi(`/api/clipper/publishing/connect/${encodeURIComponent(platform)}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({})
    });
    if (platform === "instagram") {
      if (!result.authorization_url) throw new Error("Instagram did not return an authorization URL.");
      window.location.assign(result.authorization_url);
      return;
    }

    showToast(result.message || "Complete Google sign-in in the browser window.");
    const deadline = Date.now() + 5 * 60 * 1000;
    while (Date.now() < deadline) {
      await new Promise((resolve) => setTimeout(resolve, 2000));
      publishingStatus = await clipperApi("/api/clipper/publishing/status");
      const state = publishingStatus.youtube;
      if (!state?.connecting) {
        navigate("social");
        showToast(state?.connected ? "YouTube account connected." : state?.message || "YouTube connection failed.");
        return;
      }
    }
    publishingStatus = await clipperApi("/api/clipper/publishing/status");
    navigate("social");
    showToast(publishingStatus.youtube?.message || "YouTube sign-in is still pending.");
  } catch (error) {
    console.error(`Could not connect ${platform}:`, error);
    showToast(error.message);
  } finally {
    button.disabled = false;
  }
}

function instagramContentReportMarkup(report) {
  const sections = [];
  if (report.hook) {
    const hook = report.hook;
    sections.push(`<section class="instagram-report-section">
      <div class="instagram-report-heading"><h3>Hook check</h3><span class="badge ${hook.verdict === "STRONG" ? "approved" : "pending"}">${escapeHtml(hook.score)} / 100 · ${escapeHtml(hook.verdict)}</span></div>
      <ul class="instagram-check-list">${Object.entries(hook.checks).map(([name, check]) =>
        `<li><strong>${escapeHtml(name)} · ${escapeHtml(check.score)}</strong><span>${escapeHtml(check.detail)}</span></li>`).join("")}</ul>
      ${hook.flags.length ? `<ul class="instagram-notes">${hook.flags.map((flag) => `<li>${escapeHtml(flag)}</li>`).join("")}</ul>` : ""}
    </section>`);
  }
  if (report.script) {
    const script = report.script;
    const timecode = (seconds) => `${Math.floor(seconds / 60)}:${(seconds % 60).toFixed(1).padStart(4, "0")}`;
    sections.push(`<section class="instagram-report-section">
      <div class="instagram-report-heading"><h3>Estimated beat sheet</h3><span class="badge">${escapeHtml(script.total_seconds)}s · ${escapeHtml(script.total_words)} words</span></div>
      <ol class="instagram-beat-list">${script.beats.map((beat) =>
        `<li><span>${escapeHtml(timecode(beat.start))} · ${escapeHtml(beat.dur)}s${beat.label ? ` · ${escapeHtml(beat.label)}` : ""}</span><p>${escapeHtml(beat.text)}</p>${beat.flags.map((flag) => `<small>${escapeHtml(flag)}</small>`).join("")}</li>`).join("")}</ol>
      ${script.notes.length ? `<ul class="instagram-notes">${script.notes.map((note) => `<li>${escapeHtml(note)}</li>`).join("")}</ul>` : ""}
    </section>`);
  }
  if (report.caption) {
    const caption = report.caption;
    sections.push(`<section class="instagram-report-section">
      <div class="instagram-report-heading"><h3>Caption check</h3><span class="badge ${caption.verdict === "READY" ? "approved" : caption.verdict === "FIX" ? "failed" : "pending"}">${escapeHtml(caption.verdict)} · ${escapeHtml(caption.characters)} characters</span></div>
      <div class="instagram-feed-preview"><strong>APPROXIMATE FEED PREVIEW</strong><p>${escapeHtml(caption.visible)}</p>${caption.truncated ? "<small>… more</small>" : "<small>Whole caption fits in the preview.</small>"}</div>
      <ul class="instagram-check-list">${caption.checks.map((check) => {
        const status = ["PASS", "WARN", "FAIL"].includes(check.status) ? check.status.toLowerCase() : "warn";
        return `<li><strong class="instagram-check-${status}">${escapeHtml(check.status)} · ${escapeHtml(check.check)}</strong><span>${escapeHtml(check.detail)}</span></li>`;
      }).join("")}</ul>
    </section>`);
  }
  return `<div class="instagram-report-grid">${sections.join("")}</div>`;
}

function scheduledCalendarMarkup(posts) {
  const firstDay = new Date(scheduleCalendarMonth.getFullYear(), scheduleCalendarMonth.getMonth(), 1);
  const year = firstDay.getFullYear();
  const month = firstDay.getMonth();
  const dayCount = new Date(year, month + 1, 0).getDate();
  const cellCount = Math.ceil((firstDay.getDay() + dayCount) / 7) * 7;
  const byDay = new Map();
  posts.forEach((post) => {
    const date = new Date(post.scheduled_at);
    if (!Number.isFinite(date.getTime())) return;
    const key = `${date.getFullYear()}-${date.getMonth()}-${date.getDate()}`;
    if (!byDay.has(key)) byDay.set(key, []);
    byDay.get(key).push({ post, date });
  });
  const weekdays = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  const cells = Array.from({ length: cellCount }, (_, index) => {
    const date = new Date(year, month, index - firstDay.getDay() + 1);
    const key = `${date.getFullYear()}-${date.getMonth()}-${date.getDate()}`;
    const dayPosts = (byDay.get(key) || []).sort((left, right) => left.date - right.date);
    const events = dayPosts.map(({ post, date: postDate }) => {
      const platforms = Array.isArray(post.platforms) ? post.platforms.join(", ") : "";
      const time = postDate.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
      return `<article class="schedule-calendar-event">
        <span>${escapeHtml(time)} · ${escapeHtml(platforms)}</span>
        <strong>${escapeHtml(post.title || post.job_title || "Scheduled post")}</strong>
        ${statusBadge(post.status === "scheduled" ? "scheduled" : post.status)}
      </article>`;
    }).join("");
    return `<div class="schedule-calendar-day ${date.getMonth() === month ? "" : "outside-month"}">
      <span class="schedule-calendar-date">${date.getDate()}</span>${events || ""}
    </div>`;
  }).join("");
  return `<section class="activity-panel schedule-calendar">
    <div class="section-heading schedule-calendar-heading">
      <div><h2>Publishing calendar</h2><span class="field-help">Times are shown in your browser’s local timezone.</span></div>
      <div class="schedule-calendar-controls">
        <button class="button secondary" type="button" data-action="calendar-prev" aria-label="Previous month">‹</button>
        <strong>${escapeHtml(firstDay.toLocaleDateString([], { month: "long", year: "numeric" }))}</strong>
        <button class="button secondary" type="button" data-action="calendar-next" aria-label="Next month">›</button>
      </div>
    </div>
    <div class="schedule-calendar-grid-wrap"><div class="schedule-calendar-grid">${weekdays.map((day) => `<div class="schedule-calendar-weekday">${day}</div>`).join("")}${cells}</div></div>
    ${posts.some((post) => {
      const date = new Date(post.scheduled_at);
      return Number.isFinite(date.getTime()) && date.getFullYear() === year && date.getMonth() === month;
    }) ? "" : `<p class="empty-inline">No posts scheduled this month.</p>`}
  </section>`;
}

async function runInstagramContentCheck(button) {
  const form = button.closest("form");
  const status = form.querySelector("[data-instagram-check-status]");
  const output = form.querySelector("[data-instagram-report]");
  const data = new FormData(form);
  button.disabled = true;
  status.textContent = "Checking text locally…";
  status.hidden = false;
  output.hidden = true;
  try {
    const report = await clipperApi("/api/clipper/instagram/content-check", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        hook: data.get("instagram_hook"),
        script: data.get("instagram_script"),
        caption: data.get("caption"),
        keywords: data.get("instagram_keywords"),
        target_seconds: data.get("instagram_target_seconds")
      })
    });
    output.innerHTML = instagramContentReportMarkup(report);
    output.hidden = false;
    status.hidden = true;
  } catch (error) {
    status.textContent = error.message || "Instagram content checks could not be completed.";
    status.hidden = false;
    showToast(status.textContent);
  } finally {
    if (button.isConnected) button.disabled = false;
  }
}

function socialPage() {
  const approved = workspaceJobs().filter((job) => job.status === "approved" && job.backendId && job.backendFile);
  const platformNames = [
    ["youtube", "YouTube"], ["instagram", "Instagram"], ["tiktok", "TikTok"],
    ["facebook", "Facebook"], ["x", "X"]
  ];
  const optionMarkup = approved.length
    ? approved.map((job) => `<option value="${escapeHtml(job.id)}" data-title="${escapeHtml(job.title)}" data-caption="${escapeHtml(job.description || "")}">${escapeHtml(job.title)}</option>`).join("")
    : `<option value="">No approved videos yet</option>`;
  const selectedClip = approved[0];
  const platformContentFields = platformNames.map(([id, name]) =>
    `<div class="platform-copy-fields"><strong>${name}</strong>
      <div class="field"><label for="platform-title-${id}">${name} title</label><input class="input" id="platform-title-${id}" name="platform_title_${id}" maxlength="100" placeholder="Uses the shared title"></div>
      <div class="field"><label for="platform-caption-${id}">${name} caption</label><textarea class="textarea" id="platform-caption-${id}" name="platform_caption_${id}" maxlength="5000" placeholder="Uses the shared caption"></textarea></div>
    </div>`
  ).join("");
  const instagramRedirectUri = publishingStatus.instagram?.redirect_uri || "http://127.0.0.1:4173/api/clipper/publishing/instagram/callback";
  return `${pageHeader("PUBLISH WITH CONTROL", "Social Publishing", "Schedule approved videos to configured YouTube, Instagram, TikTok, Facebook, and X accounts.")}
    <div class="form-layout">
      <section class="form-card">
        <h2>Publishing channels</h2><p class="card-description">Connect accounts here. OAuth tokens stay in CLIPIT's local data folder.</p>
        ${platformNames.map(([id, name], index) => {
          const status = publishingStatus[id] || {};
          const connectable = ["youtube", "instagram"].includes(id);
          const button = connectable
            ? `<button class="button secondary platform-connect" data-action="connect-publishing" data-platform="${id}" ${!status.setup_ready || status.connecting ? "disabled" : ""}>${status.connecting ? "Connecting…" : status.connected ? "Reconnect" : "Connect"}</button>`
            : "";
          return `<div class="platform-row"><div class="platform-name"><span class="platform-badge">${["Yt", "Ig", "Tk", "Fb", "X"][index]}</span>${name}</div><div class="platform-setup"><span>${escapeHtml(status.message || "Not configured")}</span>${button}</div></div>`;
        }).join("")}
        <div class="field-help publishing-setup-help">
          <p>YouTube: add a Google Desktop OAuth client JSON at <code>studio\\client_secret.local.json</code>.</p>
          <p>Instagram: set <code>CLIPPER_META_APP_ID</code> and <code>CLIPPER_META_APP_SECRET</code> in CLIPIT's local <code>.env</code>, then register this redirect URI in Meta: <code>${escapeHtml(instagramRedirectUri)}</code>.</p>
          <p>Instagram connection uses the Facebook Login API; the professional account must be linked to a Facebook Page. Restart CLIPIT after changing <code>.env</code>.</p>
        </div>
        <div class="callout" style="margin-top:14px"><strong>Approval required.</strong> CLIPIT won't publish anything without your explicit approval.</div>
      </section>
      <form class="form-card" data-form="social">
        <h2>Schedule approved work</h2><p class="card-description">The local scheduler publishes at the selected time after checking per-platform spacing and daily limits.</p>
        <div class="field"><label for="social-video">Approved video</label><select class="select" id="social-video" name="job" ${approved.length ? "" : "disabled"}>${optionMarkup}</select></div>
        <div class="field"><label for="schedule-title">Post title</label><input class="input" id="schedule-title" name="title" maxlength="100" value="${escapeHtml(selectedClip?.title || "")}" placeholder="Uses the approved video's title"></div>
        <div class="field"><label for="schedule-caption">Caption</label><textarea class="textarea" id="schedule-caption" name="caption" maxlength="5000" placeholder="Uses the approved video's description">${escapeHtml(selectedClip?.description || "")}</textarea></div>
        <details class="platform-copy-options"><summary>Customize title and caption per platform</summary>
          <p class="field-help">Leave a field blank to use the shared post title or caption.</p>
          ${platformContentFields}
        </details>
        <details class="instagram-review-tools"><summary>Instagram content checks</summary>
          <p class="field-help">Local editorial checks for the opening hook, script timing, and this exact caption. Results are advisory, not a reach or compliance guarantee.</p>
          <div class="field"><label for="instagram-hook">Spoken opening hook <span class="muted">(optional)</span></label><input class="input" id="instagram-hook" name="instagram_hook" maxlength="500" placeholder="The first line spoken in the Reel"></div>
          <div class="field"><label for="instagram-script">Reel script <span class="muted">(optional)</span></label><textarea class="textarea" id="instagram-script" name="instagram_script" maxlength="8000" placeholder="Paste the script to estimate its beat timing"></textarea></div>
          <div class="form-row"><div class="field"><label for="instagram-keywords">Search terms <span class="muted">(optional)</span></label><input class="input" id="instagram-keywords" name="instagram_keywords" maxlength="500" placeholder="topic phrase, audience phrase"></div>
            <div class="field"><label for="instagram-target-seconds">Target length in seconds</label><input class="input" type="number" id="instagram-target-seconds" name="instagram_target_seconds" min="5" max="180" value="30"></div></div>
          <button class="button secondary" type="button" data-action="instagram-content-check">Run local checks</button>
          <p class="submit-status" data-instagram-check-status role="status" aria-live="polite" hidden></p>
          <div class="instagram-report" data-instagram-report hidden></div>
        </details>
        <div class="field"><span class="field-label">Platforms</span><div class="platform-options">
          ${platformNames.map(([id, name]) => `<label class="choice"><input type="checkbox" name="platforms" value="${id}"><span>${name}</span></label>`).join("")}
        </div><span class="field-help">Connect YouTube and Instagram above. Other platform tokens are configured in the backend .env file; TikTok access requires an approved Content Posting API app.</span></div>
        <div class="field"><label for="schedule-privacy">Publication visibility</label><select class="select" id="schedule-privacy" name="privacy"><option value="private" selected>Private</option><option value="public">Public</option><option value="unlisted">Unlisted (YouTube only)</option></select></div>
        <div class="form-row"><div class="field"><label for="schedule-date">Date</label><input class="input" type="date" id="schedule-date" name="date" required></div><div class="field"><label for="schedule-time">Time</label><input class="input" type="time" id="schedule-time" name="time" required></div></div>
        <div class="form-row"><div class="field"><label for="schedule-spacing">Minimum spacing (minutes)</label><input class="input" id="schedule-spacing" name="spacing_minutes" type="number" min="0" max="10080" value="0"></div><div class="field"><label for="schedule-cap">Daily cap per platform</label><input class="input" id="schedule-cap" name="daily_cap" type="number" min="0" max="100" value="0"></div></div>
        <div class="form-actions"><button class="button" type="submit" ${approved.length ? "" : "disabled"}>Schedule approved clip →</button></div>
      </form>
    </div>
    ${scheduledCalendarMarkup(scheduledPosts)}
    <section class="activity-panel scheduled-post-history"><div class="section-heading"><h2>Scheduled post history</h2></div>${scheduledPosts.length ? `<div class="job-list">${scheduledPosts.map((post) => `<div class="job-row"><div class="job-info"><p class="job-title">${escapeHtml(post.title || post.job_title || "Scheduled post")}</p><p class="job-meta">${escapeHtml(Array.isArray(post.platforms) ? post.platforms.join(", ") : "")} · ${escapeHtml(post.scheduled_at)}</p></div>${statusBadge(post.status === "scheduled" ? "scheduled" : post.status)}</div>`).join("")}</div>` : `<div class="empty-inline">No posts are scheduled yet.</div>`}</section>`;
}

function campaignsPage() {
  const approved = workspaceJobs().filter((job) => job.status === "approved" && job.backendId && job.backendFile);
  const recoveryJobs = [...new Map(backendJobs
    .filter((job) => ["failed", "interrupted", "stopped"].includes(job.backendState) && job.backendId)
    .map((job) => [job.backendId, job])).values()];
  const creatorChoices = creators.map((creator) =>
    `<option value="${escapeHtml(creator.id)}">${escapeHtml(creator.name)}</option>`
  ).join("");
  const campaignChoices = campaigns.map((campaign) =>
    `<option value="${escapeHtml(campaign.id)}">${escapeHtml(campaign.name)}</option>`
  ).join("");
  const platformChoices = [["youtube", "YouTube"], ["instagram", "Instagram"], ["tiktok", "TikTok"],
    ["facebook", "Facebook"], ["x", "X"]];
  const visibleCampaigns = discoveredCampaigns.filter((campaign) =>
    campaignCategoryFilter === "all" || campaign.category === campaignCategoryFilter
      || (Array.isArray(campaign.categories) && campaign.categories.includes(campaignCategoryFilter))
  );
  const searchTerm = campaignSearchTerm.trim().toLocaleLowerCase();
  const matchingCampaigns = searchTerm ? visibleCampaigns.filter((campaign) =>
    [campaign.name, campaign.brand, campaign.description, campaign.provider,
      ...(Array.isArray(campaign.provider_platforms) ? campaign.provider_platforms : [])]
      .filter(Boolean).join(" ").toLocaleLowerCase().includes(searchTerm)
  ) : visibleCampaigns;
  const existingSourceIds = new Set(campaigns.map((campaign) => campaign.source_id).filter(Boolean));
  const campaignMoney = (value) => new Intl.NumberFormat("en-US", {
    style: "currency", currency: "USD", maximumFractionDigits: 2
  }).format(Number(value) || 0);
  const compactMoney = (value) => new Intl.NumberFormat("en-US", {
    style: "currency", currency: "USD", notation: "compact", maximumFractionDigits: 1
  }).format(Number(value) || 0);
  const availableTotal = visibleCampaigns.reduce((total, campaign) =>
    total + Math.max(0, Number(campaign.budget_available) || 0), 0);
  const shownCampaigns = campaignShowAll || searchTerm ? matchingCampaigns : matchingCampaigns.slice(0, 9);
  const categoryLabel = (category) => ({ clipping: "Clipping", ugc: "UGC" }[category] || "Campaign");
  const discovered = shownCampaigns.map((campaign) => {
    const index = discoveredCampaigns.indexOf(campaign);
    const payout = campaign.payout_type === "cpm" && campaign.payout_rate != null
      ? `${campaignMoney(campaign.payout_rate)} / 1K views`
      : campaign.budget_total == null ? "View payout details" : `${compactMoney(campaign.budget_total)} pool`;
    const total = Math.max(0, Number(campaign.budget_total) || 0);
    const spent = Math.max(0, Number(campaign.budget_spent) || 0);
    const progress = total ? Math.min(100, (spent / total) * 100) : 0;
    const budgetLine = total ? `${campaignMoney(spent)} of ${campaignMoney(total)} used` : "Campaign budget";
    const available = campaign.budget_available == null
      ? "" : `${compactMoney(campaign.budget_available)} available`;
    const categories = Array.isArray(campaign.categories) && campaign.categories.length
      ? campaign.categories : [campaign.category];
    const categoryNames = categories.map(categoryLabel).join(" · ");
    const platforms = Array.isArray(campaign.provider_platforms)
      ? campaign.provider_platforms.slice(0, 4).map((platform) =>
        ({ instagram: "IG", tiktok: "TikTok", youtube: "YouTube", facebook: "Facebook", x: "X", snapchat: "Snap", twitch: "Twitch", kick: "Kick" }[platform] || platform))
      : [];
    const thumbnail = campaign.thumbnail
      ? `<img src="${escapeHtml(campaign.thumbnail)}" alt="" loading="lazy" decoding="async">`
      : `<span class="campaign-cover-placeholder">${escapeHtml(categoryNames || "Live campaign")}</span>`;
    const brand = campaign.brand || campaign.provider || "Content Rewards";
    const alreadyAdded = campaign.source_id && existingSourceIds.has(campaign.source_id);
    return `<article class="campaign-card">
      <a class="campaign-cover" href="${escapeHtml(campaign.campaign_url)}" target="_blank" rel="noopener noreferrer" aria-label="View ${escapeHtml(campaign.name || "campaign")}">
        ${thumbnail}<span class="campaign-cover-shade"></span><span class="campaign-live-pill"><i></i> Live</span>
        <span class="campaign-cover-category">${escapeHtml(categoryNames)}</span>
      </a>
      <div class="campaign-card-body">
        <div class="campaign-brand-row"><span class="campaign-brand-mark">${escapeHtml(String(brand).slice(0, 1).toUpperCase())}</span>
          <span class="campaign-brand-name">${escapeHtml(brand)}</span>${campaign.verified ? `<span class="campaign-verified" title="Verified campaign">✓</span>` : ""}
          <span class="campaign-platform-list">${platforms.map((platform) => `<span>${escapeHtml(platform)}</span>`).join("")}</span></div>
        <h3 class="campaign-card-title">${escapeHtml(campaign.name || "Campaign")}</h3>
        <div class="campaign-card-payout"><span>${escapeHtml(payout)}</span>${campaign.requires_application ? `<small>Application</small>` : ""}</div>
        <div class="campaign-budget-heading"><span>Budget used</span><strong>${escapeHtml(budgetLine)}</strong></div>
        <div class="campaign-budget-track" role="progressbar" aria-label="Campaign budget used" aria-valuenow="${Math.round(progress)}" aria-valuemin="0" aria-valuemax="100"><span style="width:${progress.toFixed(1)}%"></span></div>
        <div class="campaign-budget-footer"><span>${escapeHtml(available)}</span><span>${Number(campaign.creator_count) > 0 ? `${escapeHtml(campaign.creator_count)} creators` : ""}</span></div>
        <div class="campaign-card-actions"><a href="${escapeHtml(campaign.campaign_url)}" target="_blank" rel="noopener noreferrer">View campaign <span aria-hidden="true">↗</span></a>
          <button type="button" data-action="import-campaign" data-index="${index}" ${alreadyAdded ? "disabled" : ""}>${alreadyAdded ? "Added" : "Add to CLIPIT"}</button></div>
      </div>
    </article>`;
  }).join("");
  const checkedAt = campaignDiscoveryCheckedAt
    ? new Date(campaignDiscoveryCheckedAt).toLocaleString() : "";
  return `<section class="campaign-discovery">
      <div class="campaign-hero">
        <div class="campaign-hero-copy"><span class="campaign-eyebrow"><i></i> Creator opportunities · Updated live</span>
          <h1>Campaigns worth<br>creating for.</h1>
          <p>Find a campaign, make something great, and track the opportunity in CLIPIT.</p>
        </div>
        <div class="campaign-hero-stats"><div><strong>${visibleCampaigns.length.toLocaleString()}</strong><span>live campaigns</span></div>
          <div><strong>${escapeHtml(compactMoney(availableTotal))}</strong><span>available to creators</span></div></div>
        <span class="campaign-hero-orb campaign-hero-orb-one"></span><span class="campaign-hero-orb campaign-hero-orb-two"></span>
      </div>
      <div class="campaign-toolbar">
        <div class="campaign-filter-group" role="group" aria-label="Filter campaigns">
          ${[["all", "All campaigns"], ["clipping", "Clipping"], ["ugc", "UGC"]].map(([category, label]) =>
            `<button class="campaign-filter-button ${campaignCategoryFilter === category ? "active" : ""}" type="button" data-action="campaign-filter" data-category="${category}" aria-pressed="${campaignCategoryFilter === category}">${label}</button>`).join("")}
        </div>
        <button class="campaign-refresh" type="button" data-action="discover-campaigns" ${campaignDiscoveryLoading ? "disabled" : ""}>
          <span aria-hidden="true">${campaignDiscoveryLoading ? "…" : "↻"}</span>${campaignDiscoveryLoading ? "Updating" : "Refresh"}
        </button>
      </div>
      <form class="campaign-search" data-form="campaign-search" role="search">
        <span aria-hidden="true">⌕</span><input type="search" name="query" maxlength="100" placeholder="Search campaigns, brands, or platforms" value="${escapeHtml(campaignSearchTerm)}" aria-label="Search campaigns, brands, or platforms">
        ${campaignSearchTerm ? `<button class="campaign-clear-search" type="button" data-action="campaign-clear-search">Clear</button>` : ""}
        <button class="campaign-search-submit" type="submit">Search</button>
      </form>
      <div class="campaign-results-heading"><div><h2>${campaignSearchTerm ? `Results for “${escapeHtml(campaignSearchTerm)}”` : campaignCategoryFilter === "all" ? "Explore campaigns" : `${categoryLabel(campaignCategoryFilter)} campaigns`}</h2>
        <p>${escapeHtml(campaignDiscoveryMessage || "Public campaigns from Content Rewards. Check the provider brief and eligibility before joining.")}${checkedAt ? ` · ${escapeHtml(checkedAt)}${campaignDiscoveryStale ? " · showing cached results" : ""}` : ""}</p></div>
        <span>${matchingCampaigns.length.toLocaleString()} results</span></div>
      ${matchingCampaigns.length ? `<div class="campaign-grid">${discovered}</div>` : `<div class="campaign-empty">${searchTerm ? "No campaigns match that search. Try another name, brand, or platform." : discoveredCampaigns.length ? "No campaigns in this category right now." : "Campaign listings will appear here after refresh. You can also add a campaign link in your CLIPIT workspace below."}</div>`}
      ${!searchTerm && matchingCampaigns.length > 9 ? `<div class="campaign-see-all-wrap"><button class="campaign-see-all" type="button" data-action="campaign-see-all">${campaignShowAll ? "Show fewer" : `See all ${matchingCampaigns.length} campaigns`} <span aria-hidden="true">${campaignShowAll ? "↑" : "→"}</span></button></div>` : ""}
      <div class="campaign-provider-links"><span>Browse on</span><a href="https://contentrewards.com/c/discover" target="_blank" rel="noopener noreferrer">Content Rewards ↗</a>
        <a href="https://app.vyro.com/campaigns" target="_blank" rel="noopener noreferrer">Vyro ↗</a><a href="https://whop.com/home/" target="_blank" rel="noopener noreferrer">Whop ↗</a>
        <small>Private listings require signing in with the provider. CLIPIT never joins or posts automatically.</small></div>
    </section>
    <div class="campaign-workspace-heading"><div><p class="eyebrow">YOUR CLIPIT WORKSPACE</p><h2>Manage campaigns and creators</h2><p>Save provider briefs, assign creators, and schedule approved clips.</p></div></div>
    <div class="form-layout campaign-layout">
      <form class="form-card" data-form="campaign"><h2>Create a campaign workspace</h2><p class="card-description">Add the provider URL and CLIPIT posting rules. The join button always opens the external provider.</p>
        <div class="form-row"><div class="field"><label for="campaign-name">Campaign name</label><input class="input" id="campaign-name" name="name" required></div><div class="field"><label for="campaign-provider">Provider</label><input class="input" id="campaign-provider" name="provider" placeholder="Campaign platform"></div></div>
        <div class="field"><label for="campaign-url">Provider campaign URL</label><input class="input" type="url" id="campaign-url" name="campaign_url" placeholder="https://…"></div>
        <div class="field"><label for="campaign-description">Brief / caption defaults</label><textarea class="textarea" id="campaign-description" name="description"></textarea></div>
        <div class="field"><label for="campaign-creators">Creators</label><select class="select" id="campaign-creators" name="creator_ids" multiple size="3">${creatorChoices}</select></div>
        <div class="field"><span class="field-label">Platforms</span><div class="platform-options">${platformChoices.map(([id, name]) =>
          `<label class="choice"><input type="checkbox" name="platforms" value="${id}"><span>${name}</span></label>`).join("")}</div></div>
        <div class="form-row"><div class="field"><label for="campaign-template">Default style</label><select class="select" id="campaign-template" name="template_id">${templateOptions()}</select></div>
          <div class="field"><label for="campaign-status">Status</label><select class="select" id="campaign-status" name="status"><option value="active">Active</option><option value="paused">Paused</option></select></div></div>
        <label class="choice"><input type="checkbox" name="auto_post"><span>Enable campaign auto-scheduling for approved clips</span></label>
        <div class="form-row"><div class="field"><label for="campaign-spacing">Spacing (minutes)</label><input class="input" id="campaign-spacing" name="spacing_minutes" type="number" min="0" max="10080" value="60"></div>
          <div class="field"><label for="campaign-cap">Daily cap per platform</label><input class="input" id="campaign-cap" name="daily_cap" type="number" min="1" max="100" value="3"></div></div>
        <button class="button" type="submit">Save campaign →</button></form>
      <section class="form-card"><h2>Saved campaigns</h2>${campaigns.length ? `<div class="style-list">${campaigns.map((campaign) => {
        const payout = campaign.payout_type === "cpm" && Number(campaign.payout_rate) > 0
          ? `${campaignMoney(campaign.payout_rate)} / 1K views`
          : campaign.payout_type === "pool" && Number(campaign.budget_total) > 0
            ? `${campaignMoney(campaign.budget_total)} pool` : "";
        return `<div class="style-row"><div><strong>${escapeHtml(campaign.name)}</strong><small>${escapeHtml(campaign.provider || "Manual")} · ${escapeHtml(campaign.status)} · ${campaign.auto_post ? "auto-schedule on" : "approval only"}${payout ? ` · ${escapeHtml(payout)}` : ""}</small>${campaign.campaign_url ? `<a href="${escapeHtml(campaign.campaign_url)}" target="_blank" rel="noopener noreferrer">Open provider ↗</a>` : ""}</div><button class="button danger" type="button" data-action="delete-campaign" data-id="${escapeHtml(campaign.id)}">Delete</button></div>`;
      }).join("")}</div>` : `<p class="empty-inline">No campaigns saved.</p>`}</section>
    </div>
    <div class="form-layout campaign-layout" style="margin-top:18px">
      <form class="form-card" data-form="creator"><h2>Creator workspace settings</h2><p class="card-description">Save a creator's permissions, niche, render style, platforms, and posting limits.</p><input type="hidden" name="id">
        <div class="form-row"><div class="field"><label for="creator-name">Creator name</label><input class="input" id="creator-name" name="name" required></div><div class="field"><label for="creator-channel">Channel URL</label><input class="input" id="creator-channel" name="channel_url" type="url" required></div></div>
        <div class="form-row"><div class="field"><label for="creator-permission">Permission / rights record</label><input class="input" id="creator-permission" name="permission" required></div><div class="field"><label for="creator-niche">Niche or game</label><input class="input" id="creator-niche" name="niche"></div></div>
        <div class="form-row"><div class="field"><label for="creator-template">Default style</label><select class="select" id="creator-template" name="template_id">${templateOptions()}</select></div><div class="field"><label for="creator-cap">Daily cap</label><input class="input" id="creator-cap" name="daily_cap" type="number" min="0" max="100" value="0"></div></div>
        <div class="field"><label for="creator-spacing">Minimum spacing (minutes)</label><input class="input" id="creator-spacing" name="spacing_minutes" type="number" min="0" max="10080" value="0"></div>
        <div class="field"><span class="field-label">Preferred platforms</span><div class="platform-options">${platformChoices.map(([id, name]) =>
          `<label class="choice"><input type="checkbox" name="platforms" value="${id}"><span>${name}</span></label>`).join("")}</div></div>
        <button class="button" type="submit">Save creator profile →</button></form>
      <section class="form-card"><h2>Creator activity</h2>${creators.length ? `<div class="style-list">${creators.map((creator) => {
        const activity = backendJobs.filter((job) => job.creator === creator.name);
        return `<div class="style-row"><div><strong>${escapeHtml(creator.name)}</strong><small>${escapeHtml(creator.niche || "General")} · ${activity.length} recent clip(s) · ${escapeHtml(creator.template_id || "classic")}</small></div><div class="form-actions"><button class="button secondary" type="button" data-action="edit-creator" data-id="${escapeHtml(creator.id)}">Edit</button><button class="button danger" type="button" data-action="delete-creator" data-id="${escapeHtml(creator.id)}">Delete</button></div></div>`;
      }).join("")}</div>` : `<p class="empty-inline">Create a profile to track activity per creator.</p>`}</section>
    </div>
    <section class="activity-panel"><div class="section-heading"><div><h2>Campaign schedule</h2><span class="field-help">Only approved clips are queued. Posting happens through the existing Social Publishing scheduler.</span></div></div>
      <form class="campaign-schedule" data-form="campaign-schedule"><div class="field"><label for="schedule-campaign">Campaign</label><select class="select" id="schedule-campaign" name="campaign_id" ${campaigns.length ? "" : "disabled"}>${campaignChoices || `<option value="">Create a campaign first</option>`}</select></div>
        <div class="field"><label for="campaign-approved-clips">Approved clips</label><select class="select" id="campaign-approved-clips" name="clips" multiple size="5" ${approved.length ? "" : "disabled"}>${approved.map((job) => `<option value="${escapeHtml(job.backendId)}|${escapeHtml(job.backendFile)}">${escapeHtml(job.title)}</option>`).join("") || `<option value="">No approved clips available</option>`}</select></div>
        <div class="form-row"><div class="field"><label for="campaign-date">Start date</label><input class="input" id="campaign-date" name="date" type="date" required></div><div class="field"><label for="campaign-time">Start time</label><input class="input" id="campaign-time" name="time" type="time" required></div></div>
        <button class="button" type="submit" ${campaigns.length && approved.length ? "" : "disabled"}>Schedule campaign clips →</button><p class="submit-status" data-submit-status role="status" aria-live="polite" hidden></p></form>
    </section>
    <section class="activity-panel"><div class="section-heading"><div><h2>Local media storage</h2><span class="field-help">${storageInfo ? `${escapeHtml(storageInfo.directory)} · ${formatBytes(storageInfo.used_bytes)} used · ${formatBytes(storageInfo.free_bytes)} free` : "Loading storage usage…"}</span></div></div>
      ${recoveryJobs.length ? `<form class="campaign-schedule" data-form="storage-cleanup"><p class="field-help">Remove selected failed, stopped, or interrupted job folders only. Finished jobs and approved outputs are preserved.</p>${recoveryJobs.map((job) => `<label class="storage-choice"><input type="checkbox" name="job_ids" value="${escapeHtml(job.backendId)}"><span>${escapeHtml(job.title)} · ${escapeHtml(job.backendState)}</span></label>`).join("")}<button class="button danger" type="submit">Remove selected job data</button></form>` : `<p class="empty-inline">No failed or stopped jobs need cleanup.</p>`}
    </section>
    ${authStatus.enabled && authStatus.user?.role === "admin" ? `<section class="activity-panel"><div class="section-heading"><div><h2>Workspace accounts</h2><span class="field-help">Administer shared CLIPIT access. Passwords are stored as salted hashes.</span></div></div>
      <div class="style-layout"><form class="form-card" data-form="account"><h3>Create account</h3>
        <div class="field"><label for="account-username">Username</label><input class="input" id="account-username" name="username" minlength="3" maxlength="40" pattern="[a-zA-Z0-9._-]+" required></div>
        <div class="field"><label for="account-password">Temporary password</label><input class="input" id="account-password" name="password" type="password" minlength="12" autocomplete="new-password" required><span class="field-help">At least 12 characters.</span></div>
        <div class="field"><label for="account-role">Role</label><select class="select" id="account-role" name="role"><option value="user">User</option><option value="admin">Administrator</option></select></div>
        <button class="button" type="submit">Create account</button></form>
        <div class="form-card"><h3>Existing accounts</h3><div class="style-list">${authUsers.map((user) => `<div class="style-row"><div><strong>${escapeHtml(user.username)}</strong><small>${escapeHtml(user.role)} · added ${escapeHtml(user.created_at || "")}</small></div><button class="button danger" type="button" data-action="delete-account" data-id="${escapeHtml(user.id)}" ${user.id === authStatus.user.id ? 'disabled title="You cannot remove your active account."' : ""}>Remove</button></div>`).join("") || `<p class="empty-inline">No accounts available.</p>`}</div></div></div>
    </section>` : ""}`;
}

function formatBytes(value) {
  const bytes = Number(value) || 0;
  if (bytes < 1024) return `${bytes} B`;
  const units = ["KB", "MB", "GB", "TB"];
  let amount = bytes;
  let index = -1;
  do { amount /= 1024; index += 1; } while (amount >= 1024 && index < units.length - 1);
  return `${amount.toFixed(1)} ${units[index]}`;
}

function reviewPage() {
  const jobs = workspaceJobs();
  const pending = jobs.filter((job) => job.status === "review");
  const variants = jobs.filter((job) => job.backendKind === "clone" && job.backendVariant);
  const history = jobs.filter((job) => job.status !== "review" && !variants.includes(job));
  return `${pageHeader("YOUR APPROVAL, ALWAYS", "Review queue", "Review each project before it moves forward. Approve drafts for scheduling or reject them.")}
    ${variants.length ? `<section class="activity-panel"><div class="section-heading"><h2>Clone variants ready to render</h2></div>${jobRows(variants)}</section>` : ""}
    <section class="activity-panel"><div class="section-heading"><h2>Needs your review <span class="muted">(${pending.length})</span></h2></div>
      ${pending.length ? jobRows(pending, true) : `<div class="empty-state"><div class="empty-icon">✓</div><h3>You're all caught up</h3><p>New project drafts will appear here.</p><button class="button secondary" data-page="clipstudio">Start a project</button></div>`}
    </section>
    <section class="activity-panel" style="margin-top:18px"><div class="section-heading"><h2>Decision history</h2></div>${jobRows(history)}</section>`;
}
