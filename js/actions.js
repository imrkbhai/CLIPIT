// CLIPIT dashboard: Page registry, form submission, backend jobs, previews and the split-layout editor.
// Plain scripts loaded in order by index.html; top-level names are shared.

const pages = {
  overview: overviewPage,
  clipstudio: clipStudioPage,
  allvideos: allVideosPage,
  downloads: downloadsPage,
  viralclone: viralClonePage,
  trendscout: trendScoutPage,
  videostudio: videoStudioPage,
  creatoragents: () => creatorWorkflowPage() + agentBhaiSection(),
  social: socialPage,
  campaigns: campaignsPage,
  review: reviewPage,
  integrations: () => integrationsPage() + paperclipSection()
};

async function addJob(type, title, source, file = null) {
  const now = new Date();
  const job = {
    id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
    type,
    title,
    source,
    status: "review",
    createdAt: now.toLocaleString([], { dateStyle: "medium", timeStyle: "short" })
  };

  if (file) {
    await saveVideoFile(job.id, file);
    job.mediaId = job.id;
  }
  state.jobs.unshift(job);
  if (!saveState()) {
    state.jobs = state.jobs.filter((item) => item.id !== job.id);
    if (job.mediaId) {
      try {
        await removeVideoFile(job.mediaId);
      } catch (error) {
        console.error("Could not remove the unsaved video from browser storage:", error);
      }
    }
    return;
  }
  showToast("Demo project saved to your review queue.");
  navigate("review");
}

function getSource(data) {
  const file = data.get("file");
  const url = String(data.get("url") || "").trim();
  if (file && file.size > 0) return file.name;
  return url;
}

function parseVideoUrls(value) {
  const urls = new Map();
  for (const line of String(value || "").split(/\r?\n/)) {
    const raw = line.trim();
    if (!raw) continue;
    let parsed;
    try {
      parsed = new URL(raw);
    } catch {
      throw new Error(`Enter a valid http or https video URL: ${raw}`);
    }
    if (!["http:", "https:"].includes(parsed.protocol)) {
      throw new Error(`Only http or https video links are supported: ${raw}`);
    }
    urls.set(parsed.href, parsed.href);
  }
  return [...urls.values()];
}

async function onFormSubmit(form) {
  const data = new FormData(form);
  const type = form.dataset.form;
  if (type === "agent-reach-youtube") {
    agentReachYoutubeRunning = true;
    const status = form.querySelector("[data-submit-status]");
    if (status) {
      status.textContent = "Searching YouTube. This may take a few seconds…";
      status.hidden = false;
    }
    try {
      agentReachYoutubeReport = await clipperApi("/api/clipper/trends/agent-reach-youtube", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          topic: String(data.get("topic") || "").trim(),
          limit: Number(data.get("limit") || 5)
        })
      });
    } finally {
      agentReachYoutubeRunning = false;
    }
    if (currentCrumb.textContent === pageTitles.trendscout) navigate("trendscout");
    showToast(`Found ${agentReachYoutubeReport.results.length} YouTube search results.`);
    return;
  }
  if (type === "last30days") {
    const sources = data.getAll("sources").map((value) => String(value));
    if (!sources.length) throw new Error("Select at least one source to search.");
    last30daysRunning = true;
    const status = form.querySelector("[data-submit-status]");
    if (status) {
      status.textContent = "Searching the last 30 days. This can take a minute or two…";
      status.hidden = false;
    }
    try {
      last30daysReport = await clipperApi("/api/clipper/trends/last30days", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ topic: String(data.get("topic") || "").trim(), sources, deep: data.get("deep") === "on" })
      });
    } finally {
      last30daysRunning = false;
    }
    if (currentCrumb.textContent === pageTitles.trendscout) navigate("trendscout");
    showToast(`Found ${last30daysReport.results.length} ranked results.`);
    return;
  }
  if (type === "trend-scout") {
    const platforms = data.getAll("platforms").map((value) => String(value));
    if (!platforms.length) throw new Error("Select at least one platform represented by your research.");
    const sourceLinks = parseVideoUrls(data.get("source_links")).join("\n");
    const observations = String(data.get("observations") || "").trim();
    const trendNotes = [
      `Platforms represented (not independently searched): ${platforms.join(", ")}`,
      sourceLinks ? `User-provided reference links (not opened or verified):\n${sourceLinks}` : "",
      `Unverified user-provided trend observations:\n${observations}`
    ].filter(Boolean).join("\n\n");
    if (trendNotes.length > 2000) {
      throw new Error("Shorten the reference links or observations so the combined research notes stay under 2,000 characters.");
    }
    const result = await clipperApi("/api/clipper/automation-agent", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        workflow: "trend_scout",
        topic: String(data.get("topic") || "").trim(),
        audience: String(data.get("audience") || "").trim(),
        platform: "general",
        tone: "Original, high-retention short-form storytelling",
        format: String(data.get("format") || "short"),
        trend_notes: trendNotes,
        llm_provider: String(data.get("llm_provider") || ""),
        llm_model: String(data.get("llm_model") || "")
      })
    });
    if (!result.id) throw new Error("The backend did not return a Trend Scout job ID.");
    showToast("Trend brief queued. CLIPIT will draft original content from your notes.");
    await refreshBackendJobs();
    navigate("trendscout");
    return;
  }
  if (type === "automation-agent") {
    const result = await clipperApi("/api/clipper/automation-agent", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(Object.fromEntries(data.entries()))
    });
    if (!result.id) throw new Error("The backend did not return an Automation Agent job ID.");
    showToast("Topic-to-video content pack started. Draft stages will appear below as they finish.");
    await refreshBackendJobs();
    navigate("videostudio");
    return;
  }
  if (type === "creator-workflow") {
    selectedCreatorWorkflow = String(data.get("workflow_id") || selectedCreatorWorkflow);
    const result = await clipperApi("/api/clipper/creator-workflows", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(Object.fromEntries(data.entries()))
    });
    if (!result.id) throw new Error("The backend did not return a workflow job ID.");
    showToast("Creator workflow queued. Its draft will appear below when ready.");
    await refreshBackendJobs();
    navigate("creatoragents");
    return;
  }
  if (type === "media-download") {
    const result = await clipperApi("/api/clipper/downloads", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(Object.fromEntries(data.entries()))
    });
    if (!result.id) throw new Error("The backend did not return a download ID.");
    showToast("Media added to the local download queue.");
    await refreshBackendJobs();
    navigate("downloads");
    return;
  }
  if (type === "whisper-settings") {
    whisperStatus = await clipperApi("/api/clipper/whisper/settings", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(Object.fromEntries(data.entries()))
    });
    whisperStatusError = "";
    showToast("Local Whisper settings saved.");
    navigate("integrations");
    return;
  }
  if (type === "agent-hub") {
    const rawUrl = String(data.get("paperclip_url") || "").trim();
    const paperclip = rawUrl ? validatePaperclipUrl(rawUrl) : "";
    state.integrations = { ...state.integrations, paperclip };
    if (!saveState()) throw new Error("Paperclip settings could not be saved in this browser.");
    paperclipStatus = null;
    paperclipStatusUrl = "";
    paperclipStatusError = "";
    paperclipStatusCheckId += 1;
    paperclipStatusLoading = false;
    showToast(paperclip ? "Paperclip URL saved; checking connection." : "Paperclip URL cleared.");
    navigate("integrations");
    return;
  }
  if (type === "integrations") {
    const values = {};
    for (const service of serviceList) values[service.id] = String(data.get(service.id) || "").trim();
    state.integrations = { ...state.integrations, ...values };
    saveState();
    showToast("Service URLs saved in this browser. Connections have not been verified.");
    navigate("integrations");
    return;
  }
  if (type === "template") {
    const template = Object.fromEntries(data.entries());
    template.font_size = Number(template.font_size);
    await clipperApi("/api/clipper/templates", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(template)
    });
    showToast("Custom clip style saved.");
    await refreshBackendJobs();
    navigate("clipstudio");
    return;
  }
  if (type === "creator") {
    const creator = Object.fromEntries(data.entries());
    creator.platforms = data.getAll("platforms");
    creator.daily_cap = Number(creator.daily_cap || 0);
    creator.spacing_minutes = Number(creator.spacing_minutes || 0);
    await clipperApi("/api/clipper/creators", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(creator)
    });
    showToast("Creator workspace settings saved.");
    await refreshBackendJobs();
    navigate("campaigns");
    return;
  }
  if (type === "account") {
    const account = Object.fromEntries(data.entries());
    await clipperApi("/api/auth/users", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(account)
    });
    showToast("Workspace account created.");
    await refreshBackendJobs();
    navigate("campaigns");
    return;
  }
  if (type === "campaign") {
    const campaign = Object.fromEntries(data.entries());
    campaign.creator_ids = data.getAll("creator_ids");
    campaign.platforms = data.getAll("platforms");
    campaign.auto_post = data.has("auto_post");
    campaign.spacing_minutes = Number(campaign.spacing_minutes || 0);
    campaign.daily_cap = Number(campaign.daily_cap || 0);
    await clipperApi("/api/clipper/campaigns", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(campaign)
    });
    showToast("Campaign workspace saved.");
    await refreshBackendJobs();
    navigate("campaigns");
    return;
  }
  if (type === "campaign-schedule") {
    const campaignId = String(data.get("campaign_id") || "");
    const selections = data.getAll("clips").map(String);
    if (!campaignId || !selections.length) throw new Error("Choose a campaign and at least one approved clip.");
    const start = new Date(`${data.get("date")}T${data.get("time")}`);
    if (!Number.isFinite(start.getTime()) || start <= new Date()) throw new Error("Choose a future campaign start time.");
    const clips = selections.map((value) => {
      const [jobId, file] = value.split("|");
      const job = workspaceJobs().find((item) => item.backendId === jobId && item.backendFile === file);
      if (!job || job.status !== "approved") throw new Error("Campaign schedules can only include approved clips.");
      return { job_id: jobId, file, title: job.title, caption: job.description };
    });
    const result = await clipperApi("/api/clipper/campaigns/schedule", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ campaign_id: campaignId, clips, scheduled_at: start.toISOString() })
    });
    await refreshBackendJobs();
    navigate("campaigns");
    if (result.errors?.length) {
      showToast(`Scheduled ${result.scheduled.length}; ${result.errors.length} clip(s) could not be queued.`);
    } else {
      showToast(`Scheduled ${result.scheduled.length} approved campaign clip(s).`);
    }
    return;
  }
  if (type === "storage-cleanup") {
    const jobIds = data.getAll("job_ids");
    if (!jobIds.length) throw new Error("Select at least one stopped or failed job to remove.");
    if (!confirm(`Remove ${jobIds.length} selected failed/stopped job folder(s)? Finished clips are not included.`)) return;
    const result = await clipperApi("/api/clipper/storage/cleanup", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ job_ids: jobIds })
    });
    await refreshBackendJobs();
    navigate("campaigns");
    showToast(`Removed ${result.removed.length} job folder(s); ${result.errors.length} could not be removed.`);
    return;
  }
  if (type === "social") {
    const job = workspaceJobs().find((item) => item.id === data.get("job") && item.status === "approved");
    const platforms = data.getAll("platforms");
    if (!job || !platforms.length) {
      showToast("Choose an approved video and at least one platform.");
      return;
    }
    if (!job.backendId || !job.backendFile) {
      showToast("This item is not a rendered backend clip and cannot be scheduled.");
      return;
    }
    const scheduledAt = new Date(`${data.get("date")}T${data.get("time")}`);
    if (!Number.isFinite(scheduledAt.getTime()) || scheduledAt <= new Date()) {
      showToast("Choose a future date and time.");
      return;
    }
    const policy = {};
    if (Number(data.get("spacing_minutes") || 0) > 0) policy.spacing_minutes = Number(data.get("spacing_minutes"));
    if (Number(data.get("daily_cap") || 0) > 0) policy.daily_cap = Number(data.get("daily_cap"));
    const platformContent = {};
    for (const platform of platforms) {
      const title = String(data.get(`platform_title_${platform}`) || "").trim();
      const caption = String(data.get(`platform_caption_${platform}`) || "").trim();
      if (title || caption) {
        platformContent[platform] = {};
        if (title) platformContent[platform].title = title;
        if (caption) platformContent[platform].caption = caption;
      }
    }
    await clipperApi(`/api/clipper/jobs/${encodeURIComponent(job.backendId)}/schedule`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        file: job.backendFile,
        platforms: platforms.map((platform) => platform.toLowerCase()),
        title: String(data.get("title") || "").trim() || job.title,
        caption: String(data.get("caption") || "").trim() || job.description,
        platform_content: platformContent,
        privacy: String(data.get("privacy") || "private"),
        scheduled_at: scheduledAt.toISOString(),
        ...policy
      })
    });
    showToast("Approved clip scheduled. It will publish at the selected time.");
    await refreshBackendJobs();
    navigate("social");
    return;
  }
  const source = getSource(data);
  const uploadedFile = data.get("file");
  const file = uploadedFile && uploadedFile.size > 0 ? uploadedFile : null;
  if (type === "clipstudio") {
    const urls = parseVideoUrls(data.get("url"));
    const liveMode = data.get("source_mode") === "live";
    if (liveMode && file) {
      showToast("Live clipping accepts a stream URL, not an uploaded file.");
      return;
    }
    if (liveMode && urls.length !== 1) {
      showToast("Add exactly one live stream URL.");
      return;
    }
    if (file && urls.length) {
      showToast("Choose either video links or a local file, not both.");
      return;
    }
    if (!file && !urls.length) {
      showToast("Add at least one video URL or choose a local file first.");
      return;
    }
  }
  if (type === "viralclone") {
    if (!source) {
      showToast("Add a video URL or choose a local file first.");
      return;
    }
    if (data.get("url")) parseVideoUrls(data.get("url"));
  }
  if (type === "videostudio" && !String(data.get("topic") || "").trim()) {
    showToast("Add a topic or working title first.");
    return;
  }
  if (["clipstudio", "viralclone", "videostudio"].includes(type)) {
    await startBackendJob(type, data, file);
    return;
  }
  const title = `Project · ${source}`;
  try {
    await addJob(pageTitles[type], title, source || String(data.get("topic") || "").trim(), file);
  } catch (error) {
    console.error("Could not save the project video for review:", error);
    showToast("The video couldn't be saved for review. Try a smaller file or free browser storage.");
  }
}

async function startBackendJob(type, data, file) {
  let result;
  let queuedCount = 0;
  if (type === "clipstudio") {
    const permission = String(data.get("permission") || "").trim();
    if (!permission) throw new Error("Describe your permission or usage rights before clipping.");
    const liveMode = data.get("source_mode") === "live";
    const options = {
      mode: liveMode ? "live" : "video",
      permission,
      shorts: 10,
      long: 1,
      niche: String(data.get("style") || ""),
      processing_mode: data.get("processing_mode") || "fast",
      max_height: Number(data.get("max_height") || 1080),
      captions: data.get("captions") !== "false",
      caption_style: data.get("caption_style") || "karaoke",
      creator_id: String(data.get("creator_id") || ""),
      template_id: String(data.get("template_id") || "classic"),
      ai_provider: String(data.get("ai_provider") || "auto")
    };
    if (file) {
      const query = new URLSearchParams({ ...options, filename: file.name });
      result = await clipperApi(`/api/clipper/upload?${query}`, {
        method: "POST",
        headers: { "Content-Type": file.type || "application/octet-stream" },
        body: file
      });
    } else {
      const urls = parseVideoUrls(data.get("url"));
      for (const url of urls) {
        try {
          result = await clipperApi("/api/clipper/jobs", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ ...options, url })
          });
          if (!result || !result.id) throw new Error("The backend did not return a job ID.");
          queuedCount += 1;
        } catch (error) {
          if (queuedCount) {
            await refreshBackendJobs();
            throw new Error(`Queued ${queuedCount} of ${urls.length} video jobs before the next request failed: ${error.message}`);
          }
          throw error;
        }
      }
    }
  } else if (type === "viralclone") {
    const brief = String(data.get("brief") || "").trim();
    if (brief.length < 20) throw new Error("Write an adaptation brief of at least 20 characters.");
    const variantMode = String(data.get("variant_mode") || "full");
    const variants = Number(data.get("variants") || 3);
    const minimumVariants = variantMode === "hook_test" ? 2 : 1;
    const maximumVariants = variantMode === "hook_test" ? 100 : 10;
    if (!Number.isInteger(variants) || variants < minimumVariants || variants > maximumVariants) {
      throw new Error(variantMode === "hook_test"
        ? "Hook tests need 2–100 variants."
        : "Full script mode supports 1–10 variants.");
    }
    const options = {
      mode: "clone",
      topic: brief.slice(0, 300),
      direction: `${data.get("format")} style. ${brief}`,
      variant_mode: variantMode,
      variants,
      llm_provider: data.get("llm_provider") || "ollama",
      llm_model: data.get("llm_provider") === "freellmapi" ? "auto" : "qwen3:1.7b"
    };
    if (file) {
      const query = new URLSearchParams({ ...options, filename: file.name });
      result = await clipperApi(`/api/clipper/upload?${query}`, {
        method: "POST",
        headers: { "Content-Type": file.type || "application/octet-stream" },
        body: file
      });
    } else {
      result = await clipperApi("/api/clipper/jobs", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...options, url: String(data.get("url") || "").trim() })
      });
    }
  } else {
    const topic = String(data.get("topic") || "").trim();
    const script = String(data.get("script") || "").trim();
    result = await clipperApi("/api/clipper/jobs", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        mode: "create",
        source: script ? "script" : "idea",
        text: script || topic,
        format: data.get("format") === "Short-form vertical" ? "short" : "long",
        look: "documentary",
        niche: String(data.get("audience") || "").trim()
      })
    });
  }
  if (!result || !result.id) throw new Error("The backend did not return a job ID.");
  showToast(queuedCount > 1
    ? `${queuedCount} video jobs queued in the local Clip Studio engine.`
    : "Job queued in the local Clip Studio engine.");
  await refreshBackendJobs();
  if (type === "clipstudio") selectedClipJobId = result.id;
  navigate(type === "clipstudio" ? "allvideos" : "review");
}

async function renderCloneVariant(job) {
  const result = await clipperApi("/api/clipper/jobs", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      mode: "create",
      source: "clone",
      clone_job: job.backendId,
      variant: job.backendVariant,
      format: "short",
      look: "documentary",
      voice: "offline"
    })
  });
  if (!result.id) throw new Error("The backend did not return a video job ID.");
  showToast("Video render queued.");
  await refreshBackendJobs();
  navigate("review");
}

function youtubeEmbedUrl(source) {
  try {
    const url = new URL(source);
    const host = url.hostname.toLowerCase().replace(/^www\./, "");
    let videoId = "";
    if (host === "youtu.be") {
      videoId = url.pathname.split("/").filter(Boolean)[0] || "";
    } else if (["youtube.com", "m.youtube.com", "youtube-nocookie.com"].includes(host)) {
      videoId = url.searchParams.get("v") || url.pathname.match(/^\/(?:embed|shorts|live)\/([^/?]+)/)?.[1] || "";
    }
    return /^[A-Za-z0-9_-]{11}$/.test(videoId)
      ? `https://www.youtube-nocookie.com/embed/${videoId}`
      : "";
  } catch {
    return "";
  }
}

function directVideoUrl(source) {
  try {
    const url = new URL(source);
    return ["http:", "https:"].includes(url.protocol) && /\.(mp4|webm|mov|m4v)$/i.test(url.pathname)
      ? url.href
      : "";
  } catch {
    return "";
  }
}

function closePreview() {
  const backdrop = document.querySelector("[data-preview-modal]");
  if (backdrop) backdrop.remove();
  if (activePreviewUrl) {
    URL.revokeObjectURL(activePreviewUrl);
    activePreviewUrl = null;
  }
  if (previewTrigger && previewTrigger.isConnected) previewTrigger.focus();
  previewTrigger = null;
}

async function openPreview(job, trigger) {
  closePreview();
  previewTrigger = trigger;
  const backdrop = document.createElement("div");
  backdrop.className = "modal-backdrop preview-backdrop";
  backdrop.dataset.previewModal = "true";
  backdrop.innerHTML = `
    <section class="video-modal" role="dialog" aria-modal="true" aria-labelledby="preview-title">
      <div class="video-modal-header">
        <div><p class="eyebrow">PROJECT PREVIEW</p><h2 id="preview-title">${escapeHtml(job.title)}</h2></div>
        <button class="icon-button preview-close" data-action="close-preview" aria-label="Close preview">×</button>
      </div>
      <div class="video-preview-stage" role="status">Loading preview…</div>
      <p class="preview-caption"></p>
    </section>`;
  document.body.append(backdrop);
  backdrop.querySelector("[data-action='close-preview']").focus();

  const stage = backdrop.querySelector(".video-preview-stage");
  const caption = backdrop.querySelector(".preview-caption");
  try {
    if (job.backendId && job.backendFile) {
      const mediaUrl = `/clipper-media/${encodeURIComponent(job.backendId)}/${encodeURIComponent(job.backendFile)}`;
      stage.innerHTML = `<video controls playsinline preload="metadata" src="${escapeHtml(mediaUrl)}">Your browser can't play this video.</video>`;
      caption.textContent = "Rendered video · Saved in the CLIPIT project.";
      return;
    }
    if (job.backendId) {
      stage.textContent = `This job is ${job.backendState || "processing"}. Its preview will appear here when rendering finishes.`;
      caption.textContent = job.source || "Local Clip Studio job";
      return;
    }
    if (job.mediaId) {
      const file = await getVideoFile(job.mediaId);
      if (!backdrop.isConnected) return;
      if (file) {
        activePreviewUrl = URL.createObjectURL(file);
        stage.innerHTML = `<video controls playsinline preload="metadata" src="${escapeHtml(activePreviewUrl)}">Your browser can't play this video.</video>`;
        caption.textContent = `Local video · ${file.name || "Uploaded video"}`;
        return;
      }
      stage.textContent = "The saved video file is missing from this browser. Re-add the upload to preview it.";
    } else {
      const embedUrl = youtubeEmbedUrl(job.source || "");
      if (embedUrl) {
        stage.innerHTML = `<iframe src="${escapeHtml(embedUrl)}" title="Video preview" allow="encrypted-media; picture-in-picture" referrerpolicy="strict-origin-when-cross-origin" allowfullscreen></iframe>`;
        caption.innerHTML = `YouTube preview · Playback is provided by YouTube. <a href="${escapeHtml(job.source)}" target="_blank" rel="noopener noreferrer">Open on YouTube</a>`;
        return;
      }
      const videoUrl = directVideoUrl(job.source || "");
      if (videoUrl) {
        stage.innerHTML = `<video controls playsinline preload="metadata" src="${escapeHtml(videoUrl)}">Your browser can't play this video.</video>`;
        caption.innerHTML = `External video preview · If playback fails, <a href="${escapeHtml(job.source)}" target="_blank" rel="noopener noreferrer">open the source in a new tab</a>.`;
        return;
      }
      if (job.source && /\.(mp4|webm|mov|m4v)$/i.test(job.source)) {
        stage.textContent = "This upload was added before local preview was available, so its video file isn't saved. Re-add it to preview.";
      } else {
        stage.textContent = "This project is a production brief. A video preview will be available after a video is rendered.";
      }
    }
  } catch (error) {
    console.error("Could not load the project preview:", error);
    if (!backdrop.isConnected) return;
    stage.textContent = "Could not load the video preview from browser storage.";
  }
  caption.textContent = job.source && /^https?:\/\//i.test(job.source)
    ? "Source video:"
    : "No playable video is saved for this project.";
  if (job.source && /^https?:\/\//i.test(job.source)) {
    caption.innerHTML += ` <a href="${escapeHtml(job.source)}" target="_blank" rel="noopener noreferrer">Open source in a new tab</a>`;
  }
}

function closeSplitLayoutEditor() {
  const editor = splitLayoutEditor;
  if (!editor) return;
  editor.modal.remove();
  splitLayoutEditor = null;
  if (editor.trigger?.isConnected) editor.trigger.focus();
}

function splitLayoutPoint(event) {
  const rect = event.currentTarget.getBoundingClientRect();
  return {
    x: Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width)),
    y: Math.max(0, Math.min(1, (event.clientY - rect.top) / rect.height))
  };
}

function drawSplitLayoutRegions(editor) {
  const canvas = editor.modal.querySelector("#split-region-canvas");
  if (!canvas.width || !canvas.height) return;
  const scale = window.devicePixelRatio || 1;
  const width = canvas.width / scale;
  const height = canvas.height / scale;
  const context = canvas.getContext("2d");
  if (!context) return;
  context.clearRect(0, 0, width, height);
  const regions = [
    ["creator", "#38bdf8", "CREATOR / STREAMER"],
    ["footage", "#4ade80", "GAME / VIDEO"]
  ];
  for (const [name, color, label] of regions) {
    const region = editor.boxes[name];
    if (!region) continue;
    const x = region.x * width;
    const y = region.y * height;
    const regionWidth = region.width * width;
    const regionHeight = region.height * height;
    context.fillStyle = `${color}22`;
    context.strokeStyle = color;
    context.lineWidth = 2;
    context.fillRect(x, y, regionWidth, regionHeight);
    context.strokeRect(x, y, regionWidth, regionHeight);
    context.font = "12px system-ui";
    context.fillStyle = color;
    context.fillText(label, x + 5, Math.max(14, y + 15));
  }
  if (editor.drawing) {
    const x = Math.min(editor.drawing.startX, editor.drawing.currentX) * width;
    const y = Math.min(editor.drawing.startY, editor.drawing.currentY) * height;
    const regionWidth = Math.abs(editor.drawing.currentX - editor.drawing.startX) * width;
    const regionHeight = Math.abs(editor.drawing.currentY - editor.drawing.startY) * height;
    context.strokeStyle = editor.activeRegion === "creator" ? "#38bdf8" : "#4ade80";
    context.lineWidth = 2;
    context.setLineDash([6, 4]);
    context.strokeRect(x, y, regionWidth, regionHeight);
    context.setLineDash([]);
  }
}

function drawSplitPreviewRegion(context, image, region, x, y, width, height, label, color) {
  if (!region) {
    context.fillStyle = "#171a21";
    context.fillRect(x, y, width, height);
    context.fillStyle = color;
    context.font = "16px system-ui";
    context.textAlign = "center";
    context.fillText(`Draw ${label.toLowerCase()} region`, x + width / 2, y + height / 2);
    context.textAlign = "start";
    return;
  }
  let sourceX = region.x * image.naturalWidth;
  let sourceY = region.y * image.naturalHeight;
  let sourceWidth = region.width * image.naturalWidth;
  let sourceHeight = region.height * image.naturalHeight;
  const targetAspect = width / height;
  if (sourceWidth / sourceHeight > targetAspect) {
    const croppedWidth = sourceHeight * targetAspect;
    sourceX += (sourceWidth - croppedWidth) / 2;
    sourceWidth = croppedWidth;
  } else {
    const croppedHeight = sourceWidth / targetAspect;
    sourceY += (sourceHeight - croppedHeight) / 2;
    sourceHeight = croppedHeight;
  }
  context.drawImage(image, sourceX, sourceY, sourceWidth, sourceHeight, x, y, width, height);
}

function drawSplitLayoutPreview(editor) {
  const canvas = editor.modal.querySelector("#split-layout-preview");
  const context = canvas.getContext("2d");
  if (!context) return;
  const width = 540;
  const height = 960;
  if (canvas.width !== width || canvas.height !== height) {
    canvas.width = width;
    canvas.height = height;
  }
  const creatorHeight = height / 2;
  const image = editor.modal.querySelector("#split-source-frame");
  context.fillStyle = "#090a0d";
  context.fillRect(0, 0, width, height);
  if (image.complete && image.naturalWidth > 0) {
    drawSplitPreviewRegion(context, image, editor.boxes.creator, 0, 0, width, creatorHeight,
      "creator", "#38bdf8");
    drawSplitPreviewRegion(context, image, editor.boxes.footage, 0, creatorHeight, width, creatorHeight,
      "game / video", "#4ade80");
  }
  context.fillStyle = "#ffffff";
  context.fillRect(0, creatorHeight - 1, width, 2);
}

function resizeSplitLayoutEditor(editor) {
  if (!editor.modal.isConnected) return;
  const canvas = editor.modal.querySelector("#split-region-canvas");
  const rect = canvas.getBoundingClientRect();
  if (rect.width && rect.height) {
    const scale = window.devicePixelRatio || 1;
    canvas.width = Math.round(rect.width * scale);
    canvas.height = Math.round(rect.height * scale);
    const context = canvas.getContext("2d");
    if (context) context.setTransform(scale, 0, 0, scale, 0, 0);
    drawSplitLayoutRegions(editor);
  }
  drawSplitLayoutPreview(editor);
}

function updateSplitLayoutEditor(editor) {
  if (!editor.modal.isConnected) return;
  const buttons = editor.modal.querySelectorAll("[data-split-region]");
  buttons.forEach((button) => {
    const active = button.dataset.splitRegion === editor.activeRegion;
    button.classList.toggle("active", active);
    button.setAttribute("aria-pressed", String(active));
  });
  const ready = Boolean(editor.frameReady && editor.boxes.creator && editor.boxes.footage && !editor.rendering);
  editor.modal.querySelector("#split-layout-render").disabled = !ready;
  drawSplitLayoutRegions(editor);
  drawSplitLayoutPreview(editor);
}

function loadSplitLayoutFrame(editor) {
  const input = editor.modal.querySelector("#split-frame-time");
  const time = Number(input.value);
  if (!Number.isFinite(time) || time < 0 || time > editor.duration) {
    editor.modal.querySelector("#split-layout-status").textContent = "Choose a preview time inside the clip.";
    return;
  }
  const image = editor.modal.querySelector("#split-source-frame");
  const url = `/api/clipper/jobs/${encodeURIComponent(editor.job.backendId)}/frame?file=${encodeURIComponent(editor.job.backendFile)}&time=${time.toFixed(2)}`;
  if (image.getAttribute("src") !== url) {
    editor.frameReady = false;
    updateSplitLayoutEditor(editor);
    editor.modal.querySelector("#split-layout-status").textContent = "Loading original source frame…";
    image.src = url;
  }
}

async function renderSplitLayout(editor) {
  const button = editor.modal.querySelector("#split-layout-render");
  const status = editor.modal.querySelector("#split-layout-status");
  editor.rendering = true;
  button.disabled = true;
  status.textContent = "Rendering the 9:16 split copy…";
  try {
    const edited = await clipperApi(`/api/clipper/jobs/${encodeURIComponent(editor.job.backendId)}/edit`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        file: editor.job.backendFile,
        start: 0,
        end: editor.duration,
        aspect: "portrait",
        crop: "center",
        volume: 1,
        speed: 1,
        layout: "gaming",
        top: "webcam",
        camera_share: 50,
        webcam_box: editor.boxes.creator,
        game_box: editor.boxes.footage
      })
    });
    await refreshBackendJobs();
    selectedClipJobId = editor.job.backendId;
    closeSplitLayoutEditor();
    navigate("allvideos");
    showToast(`${edited.file} created as a new reviewable split clip.`);
  } catch (error) {
    console.error("Could not render the 9:16 split layout:", error);
    status.textContent = `Could not render split layout: ${error.message}`;
  } finally {
    editor.rendering = false;
    if (editor.modal.isConnected) updateSplitLayoutEditor(editor);
  }
}

async function openSplitLayoutEditor(job, trigger) {
  closePreview();
  closeSplitLayoutEditor();
  const modal = document.createElement("div");
  modal.className = "modal-backdrop split-layout-backdrop";
  modal.dataset.splitLayoutModal = "true";
  modal.innerHTML = `
    <section class="video-modal split-layout-modal" role="dialog" aria-modal="true" aria-labelledby="split-layout-title">
      <div class="video-modal-header">
        <div><p class="eyebrow">CLIPSTUDIO LAYOUT</p><h2 id="split-layout-title">${escapeHtml(job.title)}</h2></div>
        <button class="icon-button preview-close" data-action="close-split-layout" aria-label="Close layout editor">×</button>
      </div>
      <p class="split-layout-intro">Draw the creator/streamer area first, then the original game or video area. The new 9:16 copy places them in equal top and bottom halves; your existing clip stays unchanged.</p>
      <div class="split-layout-grid">
        <div>
          <div class="split-source-stage">
            <img id="split-source-frame" alt="Original source frame for selecting layout regions">
            <canvas id="split-region-canvas" aria-label="Draw creator and game or video regions on the source frame"></canvas>
          </div>
          <div class="split-region-buttons" role="group" aria-label="Choose which source region to draw">
            <button type="button" data-split-region="creator" class="active" aria-pressed="true">Creator / streamer</button>
            <button type="button" data-split-region="footage" aria-pressed="false">Original game / video</button>
          </div>
          <label class="split-frame-label" for="split-frame-time">Preview time within clip (seconds)</label>
          <input id="split-frame-time" class="input" type="number" min="0" step="0.1" value="0">
        </div>
        <aside class="split-output-preview">
          <p class="eyebrow">9:16 OUTPUT PREVIEW</p>
          <canvas id="split-layout-preview" width="540" height="960" aria-label="Vertical preview with creator on top and original game or video on the bottom"></canvas>
          <p class="field-help">Creator top 50% · original game/video bottom 50%. Preview uses one source frame; this layout-only render does not re-burn captions.</p>
        </aside>
      </div>
      <div class="split-layout-footer">
        <p id="split-layout-status" role="status" aria-live="polite">Loading clip details…</p>
        <div class="modal-actions"><button class="button secondary" data-action="close-split-layout">Cancel</button><button class="button" id="split-layout-render" type="button" disabled>Render split Short</button></div>
      </div>
    </section>`;
  const editor = {
    job,
    modal,
    trigger,
    boxes: {},
    activeRegion: "creator",
    drawing: null,
    duration: 0,
    frameReady: false,
    rendering: false,
    frameTimer: null
  };
  splitLayoutEditor = editor;
  document.body.append(modal);
  modal.querySelector("[data-action='close-split-layout']").focus();

  const image = modal.querySelector("#split-source-frame");
  const overlay = modal.querySelector("#split-region-canvas");
  const status = modal.querySelector("#split-layout-status");
  const frameTime = modal.querySelector("#split-frame-time");
  image.addEventListener("load", () => {
    if (splitLayoutEditor !== editor) return;
    editor.frameReady = true;
    resizeSplitLayoutEditor(editor);
    status.textContent = editor.boxes.creator && editor.boxes.footage
      ? "Preview frame loaded. Review the selected regions and vertical output."
      : editor.boxes.creator
        ? "Preview frame loaded. Select the lower panel button to draw the game or video box."
        : "Draw the creator/streamer box. Select the lower panel button to draw the game or video box.";
    updateSplitLayoutEditor(editor);
  });
  image.addEventListener("error", () => {
    if (splitLayoutEditor === editor) {
      editor.frameReady = false;
      status.textContent = "Could not load the source frame. Check that the original clip is still available.";
      updateSplitLayoutEditor(editor);
    }
  });
  frameTime.addEventListener("input", () => {
    clearTimeout(editor.frameTimer);
    editor.frameTimer = setTimeout(() => loadSplitLayoutFrame(editor), 250);
  });
  modal.querySelectorAll("[data-split-region]").forEach((button) => {
    button.addEventListener("click", () => {
      editor.activeRegion = button.dataset.splitRegion;
      status.textContent = editor.activeRegion === "creator"
        ? "Draw or redraw the creator/streamer region on the source frame."
        : "Draw or redraw the original game/video region on the source frame.";
      updateSplitLayoutEditor(editor);
    });
  });
  overlay.addEventListener("pointerdown", (event) => {
    if (!editor.frameReady) return;
    const point = splitLayoutPoint(event);
    editor.drawing = { startX: point.x, startY: point.y, currentX: point.x, currentY: point.y };
    overlay.setPointerCapture(event.pointerId);
    drawSplitLayoutRegions(editor);
  });
  overlay.addEventListener("pointermove", (event) => {
    if (!editor.drawing) return;
    const point = splitLayoutPoint(event);
    editor.drawing.currentX = point.x;
    editor.drawing.currentY = point.y;
    drawSplitLayoutRegions(editor);
  });
  overlay.addEventListener("pointerup", (event) => {
    if (!editor.drawing) return;
    const point = splitLayoutPoint(event);
    const left = Math.min(editor.drawing.startX, point.x);
    const top = Math.min(editor.drawing.startY, point.y);
    const width = Math.abs(point.x - editor.drawing.startX);
    const height = Math.abs(point.y - editor.drawing.startY);
    editor.drawing = null;
    if (width < 0.02 || height < 0.02) {
      status.textContent = "Draw a larger region on the source frame.";
      updateSplitLayoutEditor(editor);
      return;
    }
    editor.boxes[editor.activeRegion] = { x: left, y: top, width, height };
    status.textContent = editor.activeRegion === "creator"
      ? "Creator region selected. Choose Original game / video and draw the lower panel source."
      : "Both regions selected. Review the 9:16 preview, then render the split copy.";
    updateSplitLayoutEditor(editor);
  });
  overlay.addEventListener("pointercancel", () => {
    editor.drawing = null;
    drawSplitLayoutRegions(editor);
  });
  modal.querySelector("#split-layout-render").addEventListener("click", () => renderSplitLayout(editor));

  try {
    const detail = await clipperApi(`/api/clipper/jobs/${encodeURIComponent(job.backendId)}`);
    if (!modal.isConnected) return;
    const clip = (detail.clips || []).find((item) => item.file === job.backendFile);
    const duration = Number(clip?.duration);
    if (!clip || !Number.isFinite(duration) || duration < 0.5) {
      throw new Error("This clip has no usable source duration for layout editing.");
    }
    editor.duration = duration;
    frameTime.max = duration.toFixed(2);
    frameTime.value = Math.min(1, duration).toFixed(2);
    loadSplitLayoutFrame(editor);
  } catch (error) {
    if (!modal.isConnected) return;
    status.textContent = `Could not load clip details: ${error.message}`;
    console.error("Could not prepare the 9:16 layout editor:", error);
  }
}
