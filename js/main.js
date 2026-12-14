// CLIPIT dashboard: Event wiring and start-up. Loaded last.
// Plain scripts loaded in order by index.html; top-level names are shared.

window.addEventListener("resize", () => {
  if (splitLayoutEditor) resizeSplitLayoutEditor(splitLayoutEditor);
});

document.addEventListener("click", (event) => {
  const splitLayoutModal = event.target.closest("[data-split-layout-modal]");
  if (splitLayoutModal && (event.target === splitLayoutModal || event.target.closest("[data-action='close-split-layout']"))) {
    closeSplitLayoutEditor();
    return;
  }
  const previewModal = event.target.closest("[data-preview-modal]");
  if (previewModal && (event.target === previewModal || event.target.closest("[data-action='close-preview']"))) {
    closePreview();
    return;
  }
  const pageButton = event.target.closest("[data-page]");
  if (pageButton) {
    event.preventDefault();
    navigate(pageButton.dataset.page);
    return;
  }
  const actionButton = event.target.closest("[data-action]");
  if (!actionButton) return;
  if (actionButton.dataset.action === "toggle-sidebar") {
    setSidebarCollapsed(!document.querySelector(".app-shell").classList.contains("sidebar-collapsed"));
    return;
  }
  if (actionButton.dataset.action === "toggle-nav-group") {
    setNavGroupCollapsed(!actionButton.closest(".nav-group").classList.contains("collapsed"));
    return;
  }
  if (actionButton.dataset.action === "connect-publishing") {
    connectPublishing(actionButton.dataset.platform, actionButton);
    return;
  }
  if (actionButton.dataset.action === "instagram-content-check") {
    runInstagramContentCheck(actionButton);
    return;
  }
  if (actionButton.dataset.action === "use-last30days") {
    useLast30daysReport();
    return;
  }
  if (actionButton.dataset.action === "use-agent-reach-youtube") {
    useAgentReachYoutubeReport();
    return;
  }
  if (actionButton.dataset.action === "calendar-prev" || actionButton.dataset.action === "calendar-next") {
    const offset = actionButton.dataset.action === "calendar-prev" ? -1 : 1;
    scheduleCalendarMonth = new Date(
      scheduleCalendarMonth.getFullYear(),
      scheduleCalendarMonth.getMonth() + offset,
      1
    );
    navigate("social");
    return;
  }
  if (actionButton.dataset.action === "select-clip-job") {
    selectedClipJobId = actionButton.dataset.id;
    navigate("allvideos");
    return;
  }
  if (actionButton.dataset.action === "automation-render") {
    const job = automationAgentData.jobs.find((item) => item.id === actionButton.dataset.id);
    if (!job?.result?.narration || job.state !== "finished") {
      showToast("Wait for the complete content pack before rendering.");
      return;
    }
    actionButton.disabled = true;
    clipperApi("/api/clipper/jobs", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        mode: "create",
        source: "script",
        text: job.result.narration,
        format: job.inputs?.format === "long" ? "long" : "short",
        look: "documentary",
        niche: job.inputs?.audience || ""
      })
    }).then(async (result) => {
      if (!result?.id) throw new Error("The backend did not return a VideoStudio job ID.");
      showToast("Script sent to VideoStudio. The rendered video will appear in the review queue.");
      await refreshBackendJobs();
      navigate("review");
    }).catch((error) => {
      console.error("Could not send Automation Agent script to VideoStudio:", error);
      showToast(error.message);
      if (actionButton.isConnected) actionButton.disabled = false;
    });
    return;
  }
  if (actionButton.dataset.action === "create-split-layout") {
    const clip = backendJobs.find((item) => item.id === actionButton.dataset.id);
    if (clip?.backendId && clip.backendFile) openSplitLayoutEditor(clip, actionButton);
    return;
  }
  if (actionButton.dataset.action === "logout") {
    if (!authStatus.enabled) return;
    clipperApi("/api/auth/logout", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" })
      .then(() => window.location.assign("/login.html"))
      .catch((error) => showToast(error.message));
    return;
  }
  if (actionButton.dataset.action === "delete-account") {
    clipperApi(`/api/auth/users/${encodeURIComponent(actionButton.dataset.id)}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({})
    }).then(async () => {
      showToast("Workspace account removed.");
      await refreshBackendJobs();
      navigate("campaigns");
    }).catch((error) => showToast(error.message));
    return;
  }
  if (actionButton.dataset.action === "campaign-filter") {
    campaignCategoryFilter = actionButton.dataset.category || "all";
    campaignShowAll = false;
    navigate("campaigns");
    return;
  }
  if (actionButton.dataset.action === "campaign-see-all") {
    campaignShowAll = !campaignShowAll;
    navigate("campaigns");
    return;
  }
  if (actionButton.dataset.action === "campaign-clear-search") {
    campaignSearchTerm = "";
    campaignShowAll = false;
    navigate("campaigns");
    return;
  }
  if (actionButton.dataset.action === "discover-campaigns") {
    if (campaignDiscoveryLoading) return;
    campaignDiscoveryLoaded = true;
    campaignDiscoveryLoading = true;
    navigate("campaigns");
    fetchCampaignDiscovery(true).then((result) => {
      showToast(result.message || "Campaign discovery refreshed.");
    }).catch((error) => {
      console.error("Could not discover campaigns:", error);
      campaignDiscoveryMessage = error.message;
      showToast(error.message);
    }).finally(() => {
      campaignDiscoveryLoading = false;
      if (currentCrumb.textContent === pageTitles.campaigns) navigate("campaigns");
    });
    return;
  }
  if (actionButton.dataset.action === "import-campaign") {
    const campaign = discoveredCampaigns[Number(actionButton.dataset.index)];
    if (!campaign) return;
    clipperApi("/api/clipper/campaigns", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        ...campaign, creator_ids: [], platforms: [], template_id: "classic",
        spacing_minutes: 60, daily_cap: 3, auto_post: false, status: "active"
      })
    }).then(async () => {
      showToast("Campaign added. Configure creator and publishing rules before scheduling.");
      await refreshBackendJobs();
      navigate("campaigns");
    }).catch((error) => {
      console.error("Could not import campaign:", error);
      showToast(error.message);
    });
    return;
  }
  if (actionButton.dataset.action === "cancel-download") {
    actionButton.disabled = true;
    clipperApi(`/api/clipper/downloads/${encodeURIComponent(actionButton.dataset.id)}/cancel`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({})
    }).then(async () => {
      showToast("Download cancellation requested.");
      await refreshBackendJobs();
    }).catch((error) => {
      console.error("Could not cancel the download:", error);
      showToast(error.message);
      if (actionButton.isConnected) actionButton.disabled = false;
    });
    return;
  }
  if (actionButton.dataset.action === "edit-creator") {
    const creator = creators.find((item) => item.id === actionButton.dataset.id);
    if (!creator) return;
    navigate("campaigns");
    const form = document.querySelector('[data-form="creator"]');
    for (const [key, value] of Object.entries(creator)) {
      const field = form?.elements.namedItem(key);
      if (field && !Array.isArray(value) && typeof value !== "object") field.value = value;
    }
    if (form) {
      form.querySelectorAll('input[name="platforms"]').forEach((input) => {
        input.checked = (creator.platforms || []).includes(input.value);
      });
      form.scrollIntoView({ behavior: "smooth", block: "center" });
    }
    return;
  }
  const apiActions = {
    "delete-template": ["/api/clipper/templates/delete", "id"],
    "delete-campaign": ["/api/clipper/campaigns/delete", "id"],
    "delete-creator": ["/api/clipper/creators/delete", "id"]
  };
  if (apiActions[actionButton.dataset.action]) {
    const [path, key] = apiActions[actionButton.dataset.action];
    clipperApi(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ [key]: actionButton.dataset.id })
    }).then(async () => {
      showToast("Workspace item removed.");
      await refreshBackendJobs();
      navigate(actionButton.dataset.action === "delete-template" ? "clipstudio" : "campaigns");
    }).catch((error) => {
      console.error("Could not remove workspace item:", error);
      showToast(error.message);
    });
    return;
  }
  const job = workspaceJobs().find((item) => item.id === actionButton.dataset.id);
  if (!job) return;
  if (actionButton.dataset.action === "copy-clip-title") {
    if (!navigator.clipboard || typeof navigator.clipboard.writeText !== "function") {
      showToast("Clipboard access is unavailable in this browser.");
      return;
    }
    navigator.clipboard.writeText(job.title).then(() => {
      showToast("Clip title copied.");
    }).catch((error) => {
      console.error("Could not copy the clip title:", error);
      showToast("Could not copy the clip title.");
    });
    return;
  }
  if (actionButton.dataset.action === "clip-live-now") {
    clipperApi(`/api/clipper/jobs/${encodeURIComponent(job.backendId)}/stop`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({})
    }).then(async () => {
      showToast("Recording will stop after the current step, then CLIPIT will clip the captured footage.");
      await refreshBackendJobs();
    }).catch((error) => showToast(error.message));
    return;
  }
  if (actionButton.dataset.action === "recover-live") {
    clipperApi(`/api/clipper/jobs/${encodeURIComponent(job.backendId)}/recover`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({})
    }).then(async () => {
      showToast("Recovering the recorded footage into a new ClipStudio job.");
      await refreshBackendJobs();
      navigate("review");
    }).catch((error) => {
      console.error("Could not recover live recording:", error);
      showToast(error.message);
    });
    return;
  }
  if (actionButton.dataset.action === "retry-job") {
    if (!job.backendId || !window.confirm("Retry this project as a new job? The original job and its files will be kept.")) return;
    actionButton.disabled = true;
    clipperApi(`/api/clipper/jobs/${encodeURIComponent(job.backendId)}/retry`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({})
    }).then(async () => {
      showToast("Retry started as a new job. The original job was preserved.");
      await refreshBackendJobs();
      navigate("review");
    }).catch((error) => {
      console.error("Could not retry the job:", error);
      showToast(error.message);
      if (actionButton.isConnected) actionButton.disabled = false;
    });
    return;
  }
  if (actionButton.dataset.action === "render-variant") {
    actionButton.disabled = true;
    renderCloneVariant(job).catch((error) => {
      console.error("Could not render the clone variant:", error);
      showToast(error.message);
    }).finally(() => {
      if (actionButton.isConnected) actionButton.disabled = false;
    });
    return;
  }
  if (actionButton.dataset.action === "preview") {
    openPreview(job, actionButton);
  } else if (actionButton.dataset.action === "close-preview") {
    closePreview();
  } else if (actionButton.dataset.action === "approve") {
    if (job.backendId && job.backendFile) {
      const returnPage = currentCrumb.textContent === pageTitles.allvideos ? "allvideos"
        : currentCrumb.textContent === pageTitles.clipstudio ? "clipstudio" : "review";
      clipperApi(`/api/clipper/jobs/${encodeURIComponent(job.backendId)}/review`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ file: job.backendFile, status: "approved" })
      }).then(async () => {
        showToast("Clip approved.");
        await refreshBackendJobs();
        navigate(returnPage);
      }).catch((error) => {
        console.error("Could not approve the clip:", error);
        showToast(error.message);
      });
      return;
    }
    job.status = "approved";
    saveState();
    showToast("Project approved. You can prepare it for scheduling.");
    navigate("review");
  } else if (actionButton.dataset.action === "reject") {
    if (job.backendId && job.backendFile) {
      const returnPage = currentCrumb.textContent === pageTitles.allvideos ? "allvideos"
        : currentCrumb.textContent === pageTitles.clipstudio ? "clipstudio" : "review";
      clipperApi(`/api/clipper/jobs/${encodeURIComponent(job.backendId)}/review`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ file: job.backendFile, status: "rejected" })
      }).then(async () => {
        showToast("Clip rejected.");
        await refreshBackendJobs();
        navigate(returnPage);
      }).catch((error) => {
        console.error("Could not reject the clip:", error);
        showToast(error.message);
      });
      return;
    }
    job.status = "rejected";
    saveState();
    showToast("Project rejected.");
    navigate("review");
  } else if (actionButton.dataset.action === "schedule-job") {
    navigate("social");
    showToast("Choose platforms and a time to create a schedule draft.");
  } else if (actionButton.dataset.action === "undo-review") {
    const returnPage = currentCrumb.textContent === pageTitles.allvideos ? "allvideos"
      : currentCrumb.textContent === pageTitles.clipstudio ? "clipstudio" : "review";
    if (job.backendId && job.backendFile) {
      clipperApi(`/api/clipper/jobs/${encodeURIComponent(job.backendId)}/review`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ file: job.backendFile, status: "pending_review" })
      }).then(async () => {
        showToast("Review decision cleared.");
        await refreshBackendJobs();
        navigate(returnPage);
      }).catch((error) => {
        console.error("Could not undo the clip review decision:", error);
        showToast(error.message);
      });
      return;
    }
    job.status = "review";
    saveState();
    showToast("Review decision cleared.");
    navigate(returnPage);
  }
});

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && document.querySelector("[data-split-layout-modal]")) {
    closeSplitLayoutEditor();
    return;
  }
  if (event.key === "Escape" && document.querySelector("[data-preview-modal]")) {
    closePreview();
    return;
  }
  const card = event.target.closest(".workflow-card");
  if (card && (event.key === "Enter" || event.key === " ")) {
    event.preventDefault();
    navigate(card.dataset.page);
  }
});

document.addEventListener("submit", (event) => {
  const form = event.target.closest("[data-form]");
  if (!form) return;
  event.preventDefault();
  if (form.dataset.form === "campaign-search") {
    campaignSearchTerm = String(new FormData(form).get("query") || "").trim();
    campaignShowAll = Boolean(campaignSearchTerm);
    navigate("campaigns");
    return;
  }
  const submitButton = form.querySelector('button[type="submit"]');
  const submitStatus = form.querySelector("[data-submit-status]");
  if (submitStatus) {
    const file = form.querySelector('input[type="file"]');
    const formName = form.dataset.form;
    if (["clipstudio", "viralclone", "videostudio"].includes(formName)) {
      const workflow = formName === "viralclone" ? "ViralClone" : formName === "videostudio" ? "VideoStudio" : "ClipStudio";
      const uploadLabel = formName === "viralclone" ? "reference video" : "video";
      submitStatus.textContent = file && file.files.length
        ? `Uploading your ${uploadLabel} to ${workflow}. Large files can take a while; keep this page open.`
        : formName === "videostudio" ? "Preparing your VideoStudio job..." : `Sending your request to ${workflow}...`;
      submitStatus.hidden = false;
    } else if (formName === "creator-workflow" || formName === "media-download" || formName === "automation-agent" || formName === "trend-scout") {
      submitStatus.textContent = formName === "creator-workflow"
        ? "Queueing your creator workflow…" : formName === "automation-agent"
          ? "Starting the content workflow…" : formName === "trend-scout"
            ? "Queueing your trend brief…" : "Adding this media to the download queue…";
      submitStatus.hidden = false;
    }
  }
  if (submitButton) submitButton.disabled = true;
  onFormSubmit(form)
    .catch((error) => {
      console.error("Could not complete the project request:", error);
      const message = error.message || "Could not complete this request. Please try again.";
      if (submitStatus) {
        submitStatus.textContent = message;
        submitStatus.hidden = false;
      }
      showToast(message);
    })
    .finally(() => {
      if (submitButton && submitButton.isConnected) submitButton.disabled = false;
    });
});

document.addEventListener("change", (event) => {
  if (event.target instanceof HTMLSelectElement && event.target.id === "clone-variant-mode") {
    const input = document.querySelector("#clone-variants");
    const help = document.querySelector("#clone-variants-help");
    const hookTest = event.target.value === "hook_test";
    if (input) {
      input.min = hookTest ? "2" : "1";
      input.max = hookTest ? "100" : "10";
      const count = Number(input.value);
      if (count < Number(input.min)) input.value = input.min;
      if (count > Number(input.max)) input.value = input.max;
    }
    if (help) help.textContent = hookTest
      ? "Hook tests: 2–100 openings sharing one story body."
      : "Full scripts: 1–10 complete variants.";
    return;
  }
  if (event.target instanceof HTMLSelectElement && event.target.id === "creator-workflow-id") {
    selectedCreatorWorkflow = event.target.value;
    const workflow = creatorWorkflowData.workflows.find((item) => item.id === selectedCreatorWorkflow);
    const help = event.target.closest(".field")?.querySelector(".field-help");
    if (help && workflow) help.textContent = workflow.description;
    return;
  }
  if (event.target instanceof HTMLSelectElement && event.target.id === "social-video") {
    const option = event.target.selectedOptions[0];
    const title = document.querySelector("#schedule-title");
    const caption = document.querySelector("#schedule-caption");
    if (title) title.value = option?.dataset.title || "";
    if (caption) caption.value = option?.dataset.caption || "";
    return;
  }
  if (event.target instanceof HTMLSelectElement && event.target.id === "creator-workflow-provider") {
    const model = document.querySelector("#creator-workflow-model");
    if (model && event.target.value === "freellmapi" && model.value === "qwen3:1.7b") model.value = "auto";
    if (model && event.target.value === "ollama" && model.value === "auto") model.value = "qwen3:1.7b";
    return;
  }
  if (event.target instanceof HTMLSelectElement && event.target.id === "download-media-type") {
    const resolution = document.querySelector("#download-max-height");
    if (resolution) resolution.disabled = event.target.value === "audio";
    return;
  }
  if (event.target instanceof HTMLSelectElement && event.target.id === "clip-source-mode") {
    const liveMode = event.target.value === "live";
    const file = document.querySelector("#clip-file");
    const processing = document.querySelector("#clip-processing-mode");
    if (file) file.disabled = liveMode;
    if (processing) processing.disabled = liveMode;
    return;
  }
  if (!(event.target instanceof HTMLInputElement) || event.target.type !== "file") return;
  const file = event.target.files[0];
  const label = document.querySelector(`#${event.target.id}-label`);
  if (label) {
    label.textContent = file?.name || (event.target.id === "clone-file"
      ? "Choose a reference video"
      : "Choose a video from your device");
  }
  if (event.target.id === "clone-file") {
    const help = document.querySelector("#clone-file-help");
    if (help) {
      help.textContent = file
        ? "Reference selected. Submit the brief to upload it to the local engine."
        : "MP4, MOV, MKV, WebM, M4V, or AVI · up to 4 GB. Select a file, then submit the brief to upload it locally.";
    }
  }
});

document.addEventListener("reset", (event) => {
  if (["clipstudio", "viralclone"].includes(event.target.dataset.form)) {
    const submitStatus = event.target.querySelector("[data-submit-status]");
    if (submitStatus) {
      submitStatus.textContent = "";
      submitStatus.hidden = true;
    }
  }
  if (event.target.dataset.form === "integrations") {
    setTimeout(() => {
      event.target.querySelectorAll('input[type="url"]').forEach((input) => { input.value = ""; });
    }, 0);
  }
});

const instagramJustConnected = new URLSearchParams(location.search).get("publishing") === "instagram-connected";
if (instagramJustConnected) history.replaceState(null, "", location.pathname);
try { if (localStorage.getItem("clipit-clipstudio-collapsed") === "1") setNavGroupCollapsed(true); } catch {}
try { if (localStorage.getItem("clipit-sidebar-collapsed") === "1") setSidebarCollapsed(true); } catch {}
updateReviewCount();
navigate(instagramJustConnected ? "social" : "overview");
if (instagramJustConnected) showToast("Instagram connected successfully.");
refreshBackendJobs();
setInterval(refreshBackendJobs, 5000);
