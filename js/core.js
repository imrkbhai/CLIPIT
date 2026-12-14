// CLIPIT dashboard: State, storage, helpers, navigation and backend job sync.
// Plain scripts loaded in order by index.html; top-level names are shared.

const STORAGE_KEY = "clipit-dashboard-v1";
const MEDIA_DB_NAME = "clipit-media";
const MEDIA_STORE_NAME = "videos";
const appContent = document.querySelector("#app-content");
const currentCrumb = document.querySelector("#current-crumb");
const reviewCount = document.querySelector("#review-count");
const toast = document.querySelector("#toast");
const backendStatusIndicator = document.querySelector("#backend-status");
let toastTimer;
let activePreviewUrl = null;
let previewTrigger = null;
let splitLayoutEditor = null;
let backendJobs = [];
let selectedClipJobId = null;
let scheduledPosts = [];
let scheduleCalendarMonth = new Date();
let clipTemplates = [];
let creators = [];
let campaigns = [];
let discoveredCampaigns = [];
let creatorWorkflowData = { workflows: [], jobs: [] };
let automationAgentData = { jobs: [] };
let downloadItems = [];
let selectedCreatorWorkflow = "scriptwriter";
let campaignCategoryFilter = "all";
let campaignShowAll = false;
let campaignSearchTerm = "";
let campaignDiscoveryCheckedAt = null;
let campaignDiscoveryMessage = "";
let campaignDiscoveryStale = false;
let campaignDiscoveryLoaded = false;
let campaignDiscoveryLoading = false;
let publishingStatus = {};
let aiProviderStatus = null;
let whisperStatus = null;
let whisperStatusError = "";
let paperclipStatus = null;
let paperclipStatusUrl = "";
let paperclipStatusError = "";
let paperclipStatusLoading = false;
let paperclipStatusCheckId = 0;
let storageInfo = null;
let authStatus = { enabled: false };
let authUsers = [];

const serviceList = [
  { id: "whisper", name: "Open Whisper", category: "Transcription & captions", initials: "Wh" },
  { id: "genai", name: "Open Generative AI", category: "Script & topic generation", initials: "AI" },
  { id: "voice", name: "Voice Studio", category: "Narration & voice", initials: "Vo" },
  { id: "openseo", name: "OpenSEO", category: "Titles, descriptions & tags", initials: "Se" },
  { id: "comfyui", name: "ComfyUI", category: "Visual generation", initials: "Co" },
  { id: "coolify", name: "Coolify", category: "Self-hosted deployment", initials: "Cy" },
  { id: "chatwoot", name: "Chatwoot", category: "Audience conversations", initials: "Ch" }
];

const pageTitles = {
  overview: "Overview",
  clipstudio: "ClipStudio",
  allvideos: "All Videos",
  downloads: "Downloads",
  viralclone: "ViralClone",
  trendscout: "Trend Scout",
  videostudio: "VideoStudio",
  creatoragents: "Agents",
  social: "Social Publishing",
  campaigns: "Campaigns",
  review: "Review queue",
  integrations: "Integrations"
};

function loadState() {
  try {
    const saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || "{}");
    return {
      jobs: Array.isArray(saved.jobs) ? saved.jobs : [],
      integrations: saved.integrations && typeof saved.integrations === "object" ? saved.integrations : {}
    };
  } catch (error) {
    console.error("Could not read the saved CLIPIT workspace:", error);
    return { jobs: [], integrations: {} };
  }
}

let state = loadState();

function saveState() {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
    return true;
  } catch (error) {
    console.error("Could not save the CLIPIT workspace:", error);
    showToast("Changes could not be saved in this browser.");
    return false;
  }
}

function openMediaDatabase() {
  return new Promise((resolve, reject) => {
    if (!window.indexedDB) {
      reject(new Error("Browser video storage is unavailable."));
      return;
    }

    const request = indexedDB.open(MEDIA_DB_NAME, 1);
    request.onupgradeneeded = () => {
      const database = request.result;
      if (!database.objectStoreNames.contains(MEDIA_STORE_NAME)) {
        database.createObjectStore(MEDIA_STORE_NAME);
      }
    };
    request.onsuccess = () => {
      request.result.onversionchange = () => request.result.close();
      resolve(request.result);
    };
    request.onerror = () => reject(request.error || new Error("Could not open browser video storage."));
  });
}

function useMediaStore(mode, operation) {
  return openMediaDatabase().then((database) => new Promise((resolve, reject) => {
    let transaction;
    let request;
    try {
      transaction = database.transaction(MEDIA_STORE_NAME, mode);
      request = operation(transaction.objectStore(MEDIA_STORE_NAME));
    } catch (error) {
      database.close();
      reject(error);
      return;
    }

    transaction.oncomplete = () => {
      database.close();
      resolve(request ? request.result : undefined);
    };
    transaction.onerror = () => {
      database.close();
      reject(transaction.error || new Error("Browser video storage failed."));
    };
    transaction.onabort = () => {
      database.close();
      reject(transaction.error || new Error("Browser video storage was interrupted."));
    };
  }));
}

function saveVideoFile(id, file) {
  return useMediaStore("readwrite", (store) => store.put(file, id));
}

function getVideoFile(id) {
  return useMediaStore("readonly", (store) => store.get(id));
}

function removeVideoFile(id) {
  return useMediaStore("readwrite", (store) => store.delete(id));
}

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, (character) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    "\"": "&quot;",
    "'": "&#39;"
  })[character]);
}

function showToast(message) {
  toast.textContent = message;
  toast.classList.add("visible");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toast.classList.remove("visible"), 3200);
}

async function fetchCampaignDiscovery(forceRefresh = false) {
  const refreshQuery = forceRefresh ? "?refresh=1" : "";
  const result = await clipperApi(`/api/clipper/campaigns/discovery${refreshQuery}`);
  discoveredCampaigns = result.campaigns || [];
  campaignDiscoveryCheckedAt = result.checked_at || null;
  campaignDiscoveryMessage = result.message || "";
  campaignDiscoveryStale = result.stale === true;
  return result;
}

function setNavGroupCollapsed(collapsed) {
  const group = document.querySelector("#clipstudio-group");
  if (!group) return;
  group.classList.toggle("collapsed", collapsed);
  group.querySelector(".nav-toggle").setAttribute("aria-expanded", String(!collapsed));
  try { localStorage.setItem("clipit-clipstudio-collapsed", collapsed ? "1" : "0"); } catch {}
}

function setSidebarCollapsed(collapsed) {
  const shell = document.querySelector(".app-shell");
  const toggle = document.querySelector(".sidebar-toggle");
  if (!shell || !toggle) return;
  shell.classList.toggle("sidebar-collapsed", collapsed);
  toggle.setAttribute("aria-expanded", String(!collapsed));
  const label = collapsed ? "Expand workspace sidebar" : "Minimize workspace sidebar";
  toggle.setAttribute("aria-label", label);
  toggle.title = label;
  try { localStorage.setItem("clipit-sidebar-collapsed", collapsed ? "1" : "0"); } catch {}
}

function navigate(page) {
  if (!pageTitles[page]) return;
  if (page === "allvideos" || page === "downloads") setNavGroupCollapsed(false);
  const shouldAutoDiscover = page === "campaigns" && !campaignDiscoveryLoaded && !campaignDiscoveryLoading;
  if (shouldAutoDiscover) {
    campaignDiscoveryLoaded = true;
    campaignDiscoveryLoading = true;
  }
  document.querySelectorAll(".nav-item").forEach((item) => {
    item.classList.toggle("active", item.dataset.page === page);
    item.classList.toggle("parent-active", page === "allvideos" && item.dataset.page === "clipstudio");
  });
  currentCrumb.textContent = pageTitles[page];
  appContent.innerHTML = pages[page]();
  appContent.focus({ preventScroll: true });
  appContent.scrollIntoView({ block: "start" });
  updateReviewCount();
  if (page === "integrations") {
    refreshWhisperStatus();
    refreshPaperclipStatus();
  }
  if (shouldAutoDiscover) {
    fetchCampaignDiscovery().catch((error) => {
      campaignDiscoveryMessage = error.message;
      showToast(error.message);
    }).finally(() => {
      campaignDiscoveryLoading = false;
      if (currentCrumb.textContent === pageTitles.campaigns) navigate("campaigns");
    });
  }
}

function updateReviewCount() {
  const count = workspaceJobs().filter((job) => job.status === "review").length;
  reviewCount.textContent = count;
  reviewCount.hidden = count === 0;
}

function workspaceJobs() {
  return [...backendJobs, ...state.jobs];
}

async function clipperApi(path, options = {}) {
  const response = await fetch(path, options);
  let result;
  try {
    result = await response.json();
  } catch {
    throw new Error(`Clip Studio returned an invalid response (${response.status}).`);
  }
  if (!response.ok) {
    throw new Error(result.error || `Clip Studio request failed (${response.status}).`);
  }
  return result;
}

async function refreshWhisperStatus() {
  try {
    whisperStatus = await clipperApi("/api/clipper/whisper/status");
    whisperStatusError = "";
  } catch (error) {
    whisperStatusError = error.message;
  }
  if (currentCrumb.textContent === pageTitles.integrations) {
    appContent.innerHTML = pages.integrations();
  }
}

function validatePaperclipUrl(value) {
  let url;
  try {
    url = new URL(String(value).trim());
  } catch {
    throw new Error("Enter a valid local Paperclip URL.");
  }
  const authority = url.href.slice(url.protocol.length + 2).split("/")[0];
  if (
    !["http:", "https:"].includes(url.protocol)
    || !["127.0.0.1", "localhost", "[::1]"].includes(url.hostname)
    || url.username
    || url.password
    || authority.includes("@")
    || url.pathname !== "/"
    || url.search
    || url.hash
  ) {
    throw new Error("Use a local Paperclip URL without credentials or a path.");
  }
  return url.origin;
}

function savedPaperclipUrl() {
  try {
    return state.integrations.paperclip ? validatePaperclipUrl(state.integrations.paperclip) : "";
  } catch {
    return "";
  }
}

async function refreshPaperclipStatus(url = savedPaperclipUrl()) {
  if (!url) return;
  const checkId = ++paperclipStatusCheckId;
  paperclipStatusUrl = url;
  paperclipStatusLoading = true;
  paperclipStatusError = "";
  if (currentCrumb.textContent === pageTitles.integrations) appContent.innerHTML = pages.integrations();
  try {
    const status = await clipperApi(`/api/clipper/agent-hub/paperclip-status?url=${encodeURIComponent(url)}`);
    if (checkId !== paperclipStatusCheckId) return;
    paperclipStatus = status;
  } catch (error) {
    if (checkId !== paperclipStatusCheckId) return;
    paperclipStatus = null;
    paperclipStatusError = error.message;
  } finally {
    if (checkId === paperclipStatusCheckId) paperclipStatusLoading = false;
  }
  if (currentCrumb.textContent === pageTitles.integrations && savedPaperclipUrl() === url) {
    appContent.innerHTML = pages.integrations();
  }
}

function mapBackendJob(summary, detail, scheduledKeys) {
  const job = detail.job || summary;
  const type = job.kind === "clone" || (job.kind === "create" && String(job.source_url || "").startsWith("Clone "))
    ? "ViralClone"
    : job.kind === "create" ? "VideoStudio"
      : job.kind === "live" ? "LiveClip"
        : "ClipStudio";
  const createdAt = job.created_at ? new Date(job.created_at).toLocaleString([], {
    dateStyle: "medium",
    timeStyle: "short"
  }) : "Recently";
  const clips = detail.clips || [];
  const variants = detail.blueprint?.variants || [];
  if (!clips.length && job.kind === "clone" && variants.length) {
    return variants.map((variant, index) => ({
      id: `clipper:${job.id}:variant:${index + 1}`,
      backendId: job.id,
      backendKind: "clone",
      backendVariant: index + 1,
      backendState: job.state,
      backendStage: job.stage,
      backendRetryable: Boolean(job.retryable),
      backendStalled: Boolean(job.stalled),
      backendStalledForSeconds: Number(job.stalled_for_seconds) || 0,
      backendWorkerAlive: Boolean(job.worker_alive),
      type,
      creator: job.creator || "",
      title: variant.title || `Variant ${index + 1}: ${variant.hook || "Original script"}`,
      description: Array.isArray(variant.script)
        ? variant.script.map((beat) => beat.narration || "").filter(Boolean).join("\n")
        : String(variant.hook || ""),
      source: job.source_url || "",
      status: "draft",
      createdAt
    }));
  }
  if (!clips.length) {
    return [{
      id: `clipper:${job.id}`,
      backendId: job.id,
      backendKind: job.kind,
      backendState: job.state,
      backendStage: job.stage,
      backendRetryable: Boolean(job.retryable),
      backendStalled: Boolean(job.stalled),
      backendStalledForSeconds: Number(job.stalled_for_seconds) || 0,
      backendWorkerAlive: Boolean(job.worker_alive),
      backendTitle: job.title || `${type} job`,
      backendSource: job.source_url || "",
      backendCreatedAt: createdAt,
      error: job.error || "",
      type,
      creator: job.creator || "",
      title: job.title || `${type} job`,
      source: job.source_url || "",
      status: job.state === "failed" ? "failed"
        : ["queued", "running", "stopping"].includes(job.state) ? "processing" : "draft",
      createdAt
    }];
  }
  return clips.map((clip) => {
    const scheduled = scheduledKeys.has(`${job.id}:${clip.file}`);
    return {
      id: `clipper:${job.id}:${clip.file}`,
      backendId: job.id,
      backendFile: clip.file,
      backendKind: job.kind,
      backendState: job.state,
      backendStage: job.stage,
      backendRetryable: Boolean(job.retryable),
      backendStalled: Boolean(job.stalled),
      backendStalledForSeconds: Number(job.stalled_for_seconds) || 0,
      backendWorkerAlive: Boolean(job.worker_alive),
      backendTitle: job.title || `${type} job`,
      backendSource: job.source_url || "",
      backendCreatedAt: createdAt,
      type,
      creator: job.creator || "",
      title: clip.title || `${type} · ${clip.file}`,
      description: clip.description || "",
      scores: clip.scores && typeof clip.scores === "object" ? clip.scores : null,
      error: job.error || "",
      source: job.source_url || "",
      status: scheduled ? "scheduled" : clip.status === "approved" ? "approved"
        : clip.status === "rejected" ? "rejected" : "review",
      createdAt
    };
  });
}

function clipStudioProjects() {
  const projects = new Map();
  for (const clip of backendJobs) {
    if (!["ClipStudio", "LiveClip"].includes(clip.type) || !clip.backendId || !clip.backendFile
      || !["approved", "scheduled"].includes(clip.status)) continue;
    let project = projects.get(clip.backendId);
    if (!project) {
      project = {
        id: clip.backendId,
        title: clip.backendTitle || clip.title,
        source: clip.backendSource || clip.source,
        createdAt: clip.backendCreatedAt || clip.createdAt,
        type: clip.type,
        backendState: clip.backendState,
        backendStage: clip.backendStage || "",
        backendStalled: Boolean(clip.backendStalled),
        backendStalledForSeconds: Number(clip.backendStalledForSeconds) || 0,
        backendWorkerAlive: Boolean(clip.backendWorkerAlive),
        error: clip.error || "",
        clips: []
      };
      projects.set(clip.backendId, project);
    }
    project.clips.push(clip);
    project.backendState = clip.backendState || project.backendState;
    project.backendStage = clip.backendStage || project.backendStage;
    project.backendStalled = Boolean(clip.backendStalled);
    project.backendStalledForSeconds = Number(clip.backendStalledForSeconds) || 0;
    project.backendWorkerAlive = Boolean(clip.backendWorkerAlive);
    project.error = clip.error || project.error;
  }
  return Array.from(projects.values());
}

function clipProjectStatus(project) {
  if (project.backendStalled) {
    const minutes = Math.max(1, Math.floor(project.backendStalledForSeconds / 60));
    return `<span class="badge pending" title="No progress for at least ${minutes} minutes">Stalled</span>`;
  }
  const statuses = {
    finished: ["Completed", "approved"],
    failed: ["Failed", "failed"],
    interrupted: ["Interrupted", "failed"],
    stopped: ["Stopped", "failed"],
    stopping: ["Stopping", "pending"],
    running: ["Processing", "pending"],
    queued: ["Queued", "pending"]
  };
  const [label, className] = statuses[project.backendState] || ["Unknown", ""];
  return `<span class="badge ${className}">${label}</span>`;
}

function clipStudioLibraryMarkup() {
  const projects = clipStudioProjects();
  const selected = projects.find((project) => project.id === selectedClipJobId) || projects[0];
  if (selected) selectedClipJobId = selected.id;
  else selectedClipJobId = null;

  const table = projects.length
    ? `<div class="clipstudio-table-wrap"><table class="clipstudio-table">
        <thead><tr><th>Project</th><th>Started</th><th>Type</th><th>Clips</th><th>Status</th></tr></thead>
        <tbody>${projects.map((project) => `<tr class="${project.id === selected?.id ? "selected" : ""}">
          <td><button class="clipstudio-project-select" data-action="select-clip-job" data-id="${escapeHtml(project.id)}" aria-pressed="${project.id === selected?.id}">${escapeHtml(project.title)}</button><small>${escapeHtml(project.source || "Local upload")}</small></td>
          <td>${escapeHtml(project.createdAt)}</td>
          <td>${project.type === "LiveClip" ? "Live stream" : "Video"}</td>
          <td>${project.clips.length}</td>
          <td>${clipProjectStatus(project)}</td>
        </tr>`).join("")}</tbody>
      </table></div>`
    : `<div class="empty-state"><div class="empty-icon">▶</div><h3>No approved videos yet</h3><p>Clips waiting for your decision are in the Review queue. Approved clips will appear here.</p><button class="button secondary" data-page="review">Open Review queue</button></div>`;

  const clips = selected?.clips || [];
  const previews = clips.length
    ? `<div class="clipstudio-video-grid">${clips.map((clip, index) => {
      const mediaUrl = `/clipper-media/${encodeURIComponent(clip.backendId)}/${encodeURIComponent(clip.backendFile)}`;
      const posterUrl = `/api/clipper/jobs/${encodeURIComponent(clip.backendId)}/frame?file=${encodeURIComponent(clip.backendFile)}&time=1`;
      const actions = clip.status === "review"
        ? `<button class="button secondary" data-action="reject" data-id="${escapeHtml(clip.id)}">Reject</button><button class="button" data-action="approve" data-id="${escapeHtml(clip.id)}">Approve</button>`
        : clip.status === "approved" || clip.status === "rejected"
          ? `<button class="button secondary" data-action="undo-review" data-id="${escapeHtml(clip.id)}">Undo decision</button>${clip.status === "approved" ? `<button class="button secondary" data-action="schedule-job" data-id="${escapeHtml(clip.id)}">Schedule</button>` : ""}`
          : "";
      const splitLayoutAction = /^short_\d{2,3}\.mp4$/.test(clip.backendFile || "")
        ? `<button class="button secondary" data-action="create-split-layout" data-id="${escapeHtml(clip.id)}">Create 9:16 split</button>`
        : "";
      return `<article class="clipstudio-video-card">
        <div class="clipstudio-video-frame"><video controls playsinline preload="none" poster="${escapeHtml(posterUrl)}" src="${escapeHtml(mediaUrl)}">Your browser can't play this video.</video></div>
        <div class="clipstudio-video-copy">
          <div class="clipstudio-video-status"><span>CLIP ${String(index + 1).padStart(2, "0")}</span>${statusBadge(clip.status)}</div>
          <h3>${escapeHtml(clip.title)}</h3>
          ${clip.description ? `<p>${escapeHtml(clip.description)}</p>` : ""}
          <div class="clipstudio-video-actions"><button class="button ghost" data-action="copy-clip-title" data-id="${escapeHtml(clip.id)}">Copy title</button>${splitLayoutAction}${actions}</div>
        </div>
      </article>`;
    }).join("")}</div>`
    : `<div class="empty-state clipstudio-no-clips"><div class="empty-icon">${selected?.backendState === "failed" ? "!" : "◷"}</div><h3>${selected?.backendState === "failed" ? "This project failed" : "No clips are ready yet"}</h3><p>${escapeHtml(selected?.error || selected?.backendStage || "Clips will appear here when processing finishes.")}</p></div>`;

  return `<section class="activity-panel clipstudio-library">
    <div class="section-heading"><div><h2>Video projects <span class="muted">(${projects.length})</span></h2><span class="field-help">ClipStudio and live-clipping projects with approved clips.</span></div></div>
    ${table}
    ${selected ? `<div class="clipstudio-selected-project"><div><p class="eyebrow">${selected.type === "LiveClip" ? "LIVE CLIP PROJECT" : "CLIPSTUDIO PROJECT"}</p><h2>${escapeHtml(selected.title)}</h2><p>${escapeHtml(selected.source || "Local upload")} · ${escapeHtml(selected.createdAt)}</p></div>${clipProjectStatus(selected)}</div>
      <div class="clipstudio-clips-heading"><h3>Generated clips <span class="muted">(${clips.length})</span></h3>${selected.error ? `<p class="job-error">${escapeHtml(selected.error)}</p>` : ""}</div>${previews}` : ""}
  </section>`;
}

async function refreshBackendJobs() {
  try {
    const [summaries, posts, downloads, workflows, automation] = await Promise.all([
      clipperApi("/api/clipper/jobs"),
      clipperApi("/api/clipper/scheduled-posts"),
      clipperApi("/api/clipper/downloads"),
      clipperApi("/api/clipper/creator-workflows"),
      clipperApi("/api/clipper/automation-agent")
    ]);
    downloadItems = downloads;
    creatorWorkflowData = workflows;
    automationAgentData = automation;
    const details = await Promise.all(summaries.map((job) =>
      clipperApi(`/api/clipper/jobs/${encodeURIComponent(job.id)}`)));
    const scheduledKeys = new Set(posts.filter((post) => post.status === "scheduled")
      .map((post) => `${post.job_id}:${post.file}`));
    backendJobs = summaries.flatMap((job, index) => mapBackendJob(job, details[index], scheduledKeys));
    scheduledPosts = posts;
    const metadata = await Promise.allSettled([
      clipperApi("/api/clipper/templates"),
      clipperApi("/api/clipper/creators"),
      clipperApi("/api/clipper/campaigns"),
      clipperApi("/api/clipper/publishing/status"),
      clipperApi("/api/clipper/ai/status"),
      clipperApi("/api/clipper/storage"),
      clipperApi("/api/auth/status")
    ]);
    if (metadata[0].status === "fulfilled") clipTemplates = metadata[0].value;
    if (metadata[1].status === "fulfilled") creators = metadata[1].value;
    if (metadata[2].status === "fulfilled") campaigns = metadata[2].value;
    if (metadata[3].status === "fulfilled") publishingStatus = metadata[3].value;
    if (metadata[4].status === "fulfilled") aiProviderStatus = metadata[4].value;
    if (metadata[5].status === "fulfilled") storageInfo = metadata[5].value;
    if (metadata[6].status === "fulfilled") {
      authStatus = metadata[6].value;
      const accountButton = document.querySelector("#account-button");
      if (accountButton) {
        accountButton.hidden = authStatus.enabled && !authStatus.authenticated;
        if (authStatus.user) {
          const username = authStatus.user.username;
          const avatar = accountButton.querySelector(".profile-avatar");
          const name = accountButton.querySelector(".profile-name");
          if (avatar) avatar.textContent = username.slice(0, 1).toUpperCase();
          if (name) {
            name.firstChild.textContent = username;
            name.querySelector("small").textContent = "Sign out";
          }
          accountButton.title = `Signed in as ${authStatus.user.username} · Sign out`;
          accountButton.setAttribute("aria-label", `Sign out ${authStatus.user.username}`);
        }
      }
      if (authStatus.user?.role === "admin") {
        try { authUsers = await clipperApi("/api/auth/users"); } catch (error) {
          console.error("Could not load workspace accounts:", error);
          authUsers = [];
        }
      } else {
        authUsers = [];
      }
    }
    backendStatusIndicator.classList.add("ready");
    backendStatusIndicator.classList.remove("not-ready");
    backendStatusIndicator.setAttribute("aria-label", "Clip engine ready");
    backendStatusIndicator.title = "Connected to the local Agentube Clip Studio engine";
    updateReviewCount();
    const activePage = document.querySelector(".nav-item.active")?.dataset.page;
    const focusedField = appContent.contains(document.activeElement)
      && ["INPUT", "SELECT", "TEXTAREA"].includes(document.activeElement.tagName);
    if (activePage && pages[activePage] && !focusedField) appContent.innerHTML = pages[activePage]();
  } catch (error) {
    console.error("Could not load Clip Studio jobs:", error);
    backendStatusIndicator.classList.remove("ready");
    backendStatusIndicator.classList.add("not-ready");
    backendStatusIndicator.setAttribute("aria-label", "Clip engine not ready");
    backendStatusIndicator.title = error.message;
  }
}
