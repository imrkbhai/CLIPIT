# CLIPIT

## About

🎬 CLIPIT is a local-first, self-hosted creator workspace for YouTube. Research topics, draft scripts and SEO metadata, create narrated videos with local or cloud AI, and review each video before publishing. Its automation agent schedules approved content and learns from channel analytics. Supports Gemini, OpenAI, OpenRouter, DeepSeek, Ollama, and more.

The workspace includes:

- **ClipStudio** — create reviewable clips from supported video URLs or local video; choose fast audio-first processing or full-source processing.
- **ViralClone** — generate original script variants from a reference video using Gemini or a local Ollama model.
- **Trend Scout** — research what got real engagement in the last 30 days (Reddit, Hacker News, Polymarket and GitHub without keys; more with keys), optionally search YouTube through the locally installed Agent-Reach CLI, then turn selected research and your own observations into original script and metadata drafts. Research results are leads, not verified facts, and selected scripts are rendered into the Review queue.
- **VideoStudio** — go from a topic to research notes, a script, SEO metadata, campaign and publishing drafts, then create a narrated video; direct script-to-video creation is also available.
- **Social Publishing** — schedule approved clips to configured platforms.

CLIPIT keeps its existing UI. Its server starts the bundled Python processing API on loopback and proxies backend requests, so the browser does not talk to a second application. Jobs and generated media are stored under `data/clips/`. CLIPIT is the single project: the former Agenttube app's Automation Agent now lives in `automation/` (see below), and the separate `agenttube` folder is no longer used.

## Run locally

Requires Node.js 18 or newer, Python 3.10 or newer, and FFmpeg with libass available on `PATH`.

Create the Python environment and install the backend dependencies once:

```powershell
python -m venv .venv-clipper
.venv-clipper\Scripts\python.exe -m pip install -r clipper\requirements.txt
npm start
```

On macOS or Linux, use `.venv-clipper/bin/python -m pip install -r clipper/requirements.txt` after creating the environment. Open [http://127.0.0.1:4173](http://127.0.0.1:4173). The Python service listens only on `127.0.0.1:4174`; CLIPIT proxies its API and video files.

If Node.js is not on `PATH` on Windows, start CLIPIT with `.\.tools\node-v24.19.0-win-x64\node.exe server.js`.

Copy `.env.example` to `.env` to configure CLIPIT and the Python backend. Node reads the same file for shared-workspace settings; variables already set in the process environment take precedence.

Run the smoke tests with:

```powershell
npm test
```

Run the Clip Studio Python tests with:

```powershell
.venv-clipper\Scripts\python.exe -m unittest discover -s clipper -p "test_*.py"
```

## Local workflows

- The Overview dashboard summarizes the current production pipeline, upcoming scheduled posts, and recent Creator Agent and VideoStudio runs using local workspace data.
- **Agents** (sidebar) combines the creator workflows with AgentBhai. The creator workflows provide configured-model-assisted draft workflows for topic research briefs, scripts, SEO metadata, campaign plans, and social post copy. Research is not live web browsing, and outputs remain drafts; it does not join campaigns, schedule, or publish.
- **VideoStudio's topic workflow** chains configured-model draft stages into a content pack, then creates a video from its reviewed narration. It does not fetch current YouTube, Instagram, or TikTok trend data, open submitted links, or publish automatically; add your own trend observations and verify claims. Cloud providers process prompts according to their own terms; use Ollama for local inference.
- **Trend Scout** provides a dedicated review-first workspace for the requested cross-platform workflow. Its **Research the last 30 days** panel uses the bundled MIT [last30days](https://github.com/mvanhorn/last30days-skill) engine (`integrations/last30days`) to search real posts from the last 30 days and rank them by engagement; Reddit, Hacker News, Polymarket and GitHub need no keys, and other sources need the keys described in `integrations/last30days/CONFIGURATION.md`. Browser cookies are never read. **Use in trend brief** copies the ranked results into the brief, which still treats them as unverified notes; it does not download reference videos or publish. The requested cap of 10 generated videos per day is a target, not an active scheduler or batch limit yet.
- Trend Scout also offers a separate **Search YouTube with Agent-Reach** action. It invokes the installed `agent-reach youtube search` CLI, requires no AI key for search, and can add titles, channels, view counts and links to the trend brief as unverified notes. This search is not engagement-ranked or a 30-day trend report; it may be rate-limited. Agent-Reach must be installed separately, and CLIPIT does not run its transcription action.
- VideoStudio uses FFmpeg by default. To render its scene track with the Apache-2.0 [HyperFrames](https://github.com/heygen-com/hyperframes) CLI, run `npm install`, set `CLIPPER_VIDEO_RENDERER=hyperframes` in `.env`, and restart CLIPIT. HyperFrames requires Node.js 22+ and FFmpeg. It adds an animated orange-and-white opening title from the first narration sentence; CLIPIT still uses FFmpeg for captions, narration mixing, and final MP4 encoding.
- **Downloads** provides a local yt-dlp queue for permitted video or audio URLs, with progress and cancellation. Files are stored under `data/clips/downloads`; use only sources you own or are authorized to download.
- ClipStudio, ViralClone, and VideoStudio jobs are sent to CLIPIT's local Clip Studio engine and appear in **Review queue**. ClipStudio and live-clipping jobs also appear in the separate **All Videos** tab beneath ClipStudio in the navigation, grouped by project with playable previews and per-clip review controls.
- ClipStudio accepts one public URL per line. Its yt-dlp engine supports many source sites (including YouTube, Twitch, and Kick, subject to each site's availability); duplicate links are queued once. The resolution selector applies to downloaded sources, not local uploads.
- Fast ClipStudio mode keeps analysis local: URL sources download audio first, use available YouTube captions or local Whisper (faster-whisper by default), rank moments locally, and fetch only the selected video sections. Uploaded files are analyzed locally without another download. The full-source mode preserves the existing whole-video download and uses Gemini only when configured.
- The **Integrations** tab lets you select faster-whisper (the default, installed with the requirements) or the official OpenAI Whisper library for local transcription. OpenAI Whisper is not in `clipper\requirements.txt` because it pulls in PyTorch (about 700 MB); install it with `.venv-clipper\Scripts\python.exe -m pip install openai-whisper` only if you want that backend. Transcription runs on this computer without a paid API; model weights are downloaded and cached the first time that model is used. Select the backend and model in Integrations, then install CLIPIT's Python requirements if the selected backend is reported missing.
- ClipStudio can burn in word-highlight captions, use clean unhighlighted captions, or omit spoken captions while retaining the title hook and creator credit.
- In **All Videos**, use **Create 9:16 split** on an original generated Short to draw the creator/streamer and original game/video regions, preview the vertical composition, and render a separate copy with the creator in the top half and the game/video in the bottom half. The original remains unchanged and the new copy is added for review. This layout-only render does not re-burn captions; review the output and add captions before publishing if needed.
- ViralClone accepts a reference URL or local MP4, MOV, MKV, WebM, M4V, or AVI file up to 4 GB. Select a file, write an adaptation brief, then submit to upload the reference to the local engine.
- ViralClone supports full-script variants (1–10) and hook tests (2–100 openings sharing one story body). It creates script blueprints.
- For no-paid-call ViralClone scripts, install Ollama, pull a local model (for example `ollama pull qwen3:1.7b`), and set `CLIPPER_LLM_PROVIDER=ollama` plus `CLIPPER_OLLAMA_MODEL=qwen3:1.7b` in `.env`. Video rendering uses FFmpeg, locally generated captions and offline Windows speech when the local voice is selected; free Wikimedia Commons images are used when available.
- ViralClone asks for distinct original variants and rejects missing, placeholder, overlong, or duplicate titles, hooks, and narration before the blueprint reaches review. Revise the adaptation brief and retry if the local model cannot produce distinct outputs.
- ViralClone can also use the MIT-licensed [FreeLLMAPI](https://github.com/tashfeenahmed/freellmapi) local router. It is not a hosted free inference service: install/run FreeLLMAPI, then add your own free-tier provider key in its local dashboard or configure a custom Ollama provider; copy its unified API key from the dashboard. Set `CLIPPER_FREELLMAPI_BASE_URL` (default `http://127.0.0.1:3001/v1`), `CLIPPER_FREELLMAPI_MODEL=auto`, and `CLIPPER_FREELLMAPI_API_KEY` in CLIPIT's `.env`, then restart the backend and select FreeLLMAPI in ViralClone. CLIPIT only accepts loopback HTTP URLs for this integration; the transcript is sent to whichever provider FreeLLMAPI routes to, so use its local Ollama provider for on-device text processing. Free-tier quotas and availability depend on the upstream provider.
- Each ClipStudio project requests 5–10 vertical Shorts and one landscape highlight clip between 5 and 8 minutes. The selector fills the five-Short minimum with local highlights when possible and reports a clear failure if there is not enough usable footage; a long clip is only available when the source has at least 5 minutes of usable footage.
- Clip selection retries locally when the AI returns no usable clips, supports source footage shorter than the usual 45-second selection window, and marks zero-output jobs as failed with an explanation.
- Jobs with no progress for 15 minutes (5 minutes while downloading only selected sections) are marked stalled. A live worker is never stopped or retried automatically; eligible failed, interrupted, or stopped jobs can be retried as a new job while the original files remain intact. Uploaded sources are copied into the retry, and live recordings continue to use **Recover recording**.
- Completed MP4s play in the existing CLIPIT review view. Approvals and rejections are persisted by the backend.
- When the clip selector provides scores, the review queue shows its hook, engagement, value, and shareability signals as editorial guidance, not a promise of performance.
- Scheduling an approved clip uses the local publishing scheduler. Configure platform credentials in a local `.env` file before scheduling; YouTube privacy defaults to private.
- Live clipping currently writes a full `recording.ts` file and processes transcript/audio/chat windows while recording; it is not a bounded rolling buffer. Twitch chat is anonymous IRC only. Interrupted recordings can be recovered manually, but CLIPIT does not automatically restart a recorder after a host restart.
- Gaming layouts and static/ad-break filtering are heuristic. Review facecam crops and gameplay clips before approving or publishing.
- TikTok posting requires a configured, approved Content Posting API app and an access token in `.env`; CLIPIT does not yet include TikTok OAuth authorization or token refresh. Campaign discovery loads public Content Rewards clipping and UGC listings, caches them for up to 10 minutes, and lets you add selected listings to a CLIPIT workspace. Vyro and Whop require you to browse their sites and paste a campaign URL into the workspace form; CLIPIT does not access private listings or join campaigns. An optional HTTPS JSON feed can still be added with `CLIPPER_CAMPAIGN_FEED_URL` (and `CLIPPER_CAMPAIGN_FEED_TOKEN`, if required).
- A YouTube source must be content you own or have permission to use. ClipStudio records the permission statement with the job.
- Some AI providers require their own credentials or models. Missing tools or configuration are reported by the backend rather than treated as successful jobs.

## Reference projects

MoneyPrinterTurbo (MIT, https://github.com/harry0703/MoneyPrinterTurbo) was a reference; its source is no longer bundled. Its feature set includes AI-assisted scripts, stock or generated visuals, voiceover, subtitles, background music, video composition, batch/task controls, multiple model providers, APIs, CLI, and social publishing. CLIPIT's Automation Agent adopts the topic-to-content-pack workflow and hands narration to CLIPIT's own VideoStudio renderer; the rest of MoneyPrinterTurbo is not imported.

The supplied Hypit archive in `repo\hypit-main.zip` is version 0.3.3; CLIPIT already has the newer project-local 0.3.5 package, so that older source snapshot was not copied over it. Hypit's modified Apache license restricts commercial redistribution and multi-tenant hosting.

Selected local review tools from the MIT-licensed [instagram-agent-skill](https://github.com/Jakeschincariol/instagram-agent-skill) are adapted in `clipper\instagram_content_tools`: Reel hook scoring, script beat timing, and caption checks. Social Publishing can run these checks against the same caption used for scheduling. Draft text stays local; the results are editorial heuristics, not reach predictions or a guarantee of Instagram compliance. The upstream AI-detection/humanization and browser automation tools are not included.

The [meta-automation](https://github.com/sunmughan/meta-automation) project was reviewed for its social workflow patterns. CLIPIT keeps its approval-required scheduling and official Meta/Instagram Graph API publishing path; its stealth/CDP browser automation and unattended engagement features are not imported.

CLIPIT uses the Apache-2.0 [HyperFrames](https://github.com/heygen-com/hyperframes) CLI as an optional VideoStudio scene-track renderer; the existing FFmpeg pipeline remains the default and handles final captions and audio. [FFmpeg](https://github.com/FFmpeg/FFmpeg) is used as an installed executable, not built or vendored from upstream source.

The CC0 [awesome-claude-video-skills](https://github.com/zhuyansen/awesome-claude-video-skills) repository is a discovery index, not a runtime dependency; each listed project retains its own license. [CC Switch](https://github.com/farion1231/cc-switch) is an MIT-licensed Tauri desktop manager for coding-agent providers. CLIPIT keeps its own Gemini, Ollama, and FreeLLMAPI selectors and local credentials instead of embedding that separate app or editing external coding-tool configs.

Six Ponytail skills and 31 stable Matt Pocock engineering/productivity skills (MIT) are installed in `.agents\skills` for coding assistants; they are not CLIPIT's video-generation agents. The upstream source snapshots and the Paperclip source were removed to keep the project small. Paperclip is an optional separate self-hosted app (https://github.com/paperclipai/paperclip): if you run one, the Integrations page can check it at `http://127.0.0.1:3100` using loopback-only `/api/health` requests; it stores no credentials and never starts agent runs.

## Automation Agent

The former Agenttube YouTube Automation Agent (Node.js, MIT) is built in under `automation/`. Open it from the **Agents** page (or go to `/automation/`): CLIPIT starts it on first use (port `AUTOMATION_PORT`, default 3456) and shows its operator console at `/automation/`, behind CLIPIT's sign-in.

- It plans topics (Autonomous Channel Operator), writes scripts, produces narrated videos (local slideshow by default; Seedance, MiniMax, Gemini Omni, Kling or Wan with a paid-seconds cap), runs quality and evidence checks, and publishes approved videos on a schedule.
- It also covers Outcome & ROI tracking, Scene Repair, Shorts repurposing, growth experiments (title/thumbnail tests), scene-aware retention, comment engagement with approval-gated replies, and a learning loop from 24-hour and 7-day results.
- Settings come from CLIPIT's single `.env`; the agent-specific ones are explained in `automation/settings.example`. Its database is `automation/data/youtube_automation.db`, and its YouTube OAuth client is `automation/config/credentials.json`.
- First-time setup (YouTube sign-in, AI provider): `npm run automation:setup` (or `.\.tools\node-v24.19.0-win-x64\node.exe automation\walkthrough.js`). Until then it runs in setup mode: the console works, generation and publishing are off.
- Its scheduler (daily generation, a publishing queue every 15 minutes, analytics, comment sync) only runs while the agent is up. Set `AUTOMATION_AUTOSTART=1` to start it with CLIPIT.
- Tests: `npm run test:automation`. Two tests (Edge TTS stdin, engagement provider wiring) already failed in the original Agenttube and still do.
- Agenttube's older Clip Studio, Video Studio, PeakCut and MoneyPrinterTurbo were not carried over: CLIPIT's ClipStudio, VideoStudio and AgentBhai studio replace them.

## AgentBhai

AgentBhai (formerly ContextForge) is bundled in [`agentbhai/`](agentbhai/README.md). It is a local-first agent over a plain-file workspace: cited answers from your documents, a tool-using agent with approval and undo, planner/builder/reviewer teams, an R&D loop that learns lessons, code review and audit, about 430 personas, a topic-to-video and long-video-to-clips studio, Instagram text tools, an MCP server, an OpenAI/Anthropic-compatible API, schedules, an encrypted key store and an approval inbox. It calls the model you configure (local Ollama or an OpenAI-compatible provider).

- Install once into CLIPIT's Python environment: `.venv-clipper\Scripts\python.exe -m pip install -e "agentbhai[hub]"`.
- CLIPIT starts the AgentBhai dashboard (port `AGENTBHAI_DASHBOARD_PORT`, default 4175) the first time you open `/dashboard`, and serves it there behind CLIPIT's sign-in, so CLIPIT itself starts with only its Python engine. The **Agents** sidebar page links to it, and `/dashboard/clipit` diagnoses CLIPIT job failures and saves lessons without writing into CLIPIT's folders.
- Its workspace is `data/agentbhai` (override with `AGENTBHAI_WORKSPACE`); it is created on first start.
- **AgentHub** (`agentbhai.hub`; the AgentBhai Hub, formerly the RKStyle Agent hub) is the one place for the agent: the **Agents** page's *Open AgentHub* button opens it. Besides the pipeline below, its **Agent workspace** tab shows agent runs, model providers and usage, lessons, recipes, schedules, undo snapshots and the persona library, and its **CLIPIT job doctor** tab explains failed CLIPIT jobs, shows the best working settings and saves lessons (the same data as the older `/dashboard` and `/dashboard/clipit` pages, which still work). It starts the first time you open `/hub/` (port `AGENTBHAI_HUB_PORT`, default 4176). Set `AGENTBHAI_AUTOSTART=1` to start the dashboard and Hub with CLIPIT instead, which the Hub's scheduled publishing and autopilot need to run without opening it first. It runs the topic → research → script → narration → visuals → video → SEO → approval pipeline, one approval inbox across studio episodes, CLIPIT clips and Automation Agent productions, an approval-gated publishing queue with daily slots (uploads use CLIPIT's own publishers), analytics-based lesson proposals that reach `LESSONS.md` only after you approve them, an autopilot that never approves or publishes, and start/stop for its modules (the Automation Agent in `automation/`; override with `AGENTBHAI_HUB_AGENTTUBE_DIR`). Install its packages with `.venv-clipper\Scripts\python.exe -m pip install -e "agentbhai[hub]"`. CLI: `.venv-clipper\Scripts\python.exe -m agentbhai.hub make|approve|reject|publish|collect|autopilot|up|down|status`.
- Run any command from the CLIPIT folder: `.venv-clipper\Scripts\python.exe -m agentbhai <command> --workspace data\agentbhai`. Environment variables use the `AGENTBHAI_` prefix and the config file is `agentbhai.json`.
- Tests: `cd agentbhai; ..\.venv-clipper\Scripts\python.exe -m pytest -q`.

## Shared workspace and Docker

The default setup is local and does not require sign-in. For shared access, configure `CLIPIT_AUTH_ENABLED=true`, `CLIPIT_ADMIN_USERNAME`, and a `CLIPIT_ADMIN_PASSWORD` of at least 12 characters in `.env`, then restart CLIPIT. The first run creates an account store under `CLIPPER_DATA_DIR`; subsequent restarts use that store, so keep its data directory backed up. Passwords are stored as salted scrypt hashes. Sessions expire after 12 hours and are cleared when the server restarts. Authenticated users share the same CLIPIT jobs, media, and settings; roles currently limit account administration to admins.

Do not expose a shared installation over plain HTTP. For a remote host, put CLIPIT behind a TLS reverse proxy, set `CLIPIT_HOST=0.0.0.0`, `CLIPIT_TRUST_PROXY=true`, `CLIPIT_COOKIE_SECURE=true`, and `CLIPIT_ALLOWED_HOSTS` to the public hostname (including a non-standard port, if used). The proxy must terminate TLS, overwrite `X-Forwarded-Proto` and `X-Forwarded-For`, and route traffic only to CLIPIT; do not make the container's raw port publicly reachable.

Docker Compose includes FFmpeg/libass, Node.js, Python dependencies, persistent media/model storage, and shared-workspace auth:

```powershell
Copy-Item .env.example .env
# Set CLIPIT_ADMIN_PASSWORD to a strong unique value and CLIPIT_ALLOWED_HOSTS to your public hostname in .env.
docker compose up --build -d
```

Compose binds the app to `127.0.0.1:4173` on the host for a host-based TLS reverse proxy. The `clipit-data` named volume persists clips, accounts, and downloaded speech models. Configure your proxy to forward HTTPS traffic to that local port and preserve the public Host header. For Coolify or another container-based proxy, use the Dockerfile and attach CLIPIT to the proxy's private network; keep port 4173 inaccessible except through that proxy.

## Workspace backup

The existing CLIPIT browser snapshot remains at `data/workspace-backup.json`. Agenttube's earlier Clip Studio jobs and media were copied into `data/clips/`. Generated files and local credentials are excluded from Git.

## Backend configuration

The backend runs from CLIPIT's `clipper/` package. Set `CLIPPER_PYTHON` if Python is installed in a custom location, or `CLIPPER_DATA_DIR` to store generated jobs and media outside `data/clips/`. Copy `.env.example` to `.env` and add credentials only for the providers you use. ViralClone supports local Ollama, the self-hosted FreeLLMAPI router, or Gemini; Gemini is still used for idea-to-script generation. Publishing credentials are optional until you schedule a post. `.env` and OAuth files are ignored by Git; never put secrets in browser storage.

### Native social account connections

- The Social Publishing page includes a local-time monthly calendar and optional per-platform titles/captions. Blank platform overrides use the shared post copy; posts still require an approved clip and explicit scheduling.
- **YouTube:** Enable YouTube Data API v3 in Google Cloud, create a Desktop OAuth client, and save its JSON as `studio/client_secret.local.json` (or set `CLIPPER_YOUTUBE_CLIENT_SECRET`). In Social Publishing, choose **Connect** and authorize the channel in Google. CLIPIT stores the refresh token locally under `data/clips/.publishing/`.
- **Instagram:** Create a Meta app with the Instagram Graph API/Facebook Login permissions `instagram_basic`, `instagram_content_publish`, `pages_show_list`, and `pages_read_engagement`. The Instagram Business or Creator account must be linked to a Facebook Page. Set `CLIPPER_META_APP_ID` and `CLIPPER_META_APP_SECRET` in `.env`, register the redirect URI shown in Social Publishing (default: `http://127.0.0.1:4173/api/clipper/publishing/instagram/callback`), then restart CLIPIT and choose **Connect**. CLIPIT stores the Page token locally, refreshes it before expiry when possible, and reports when reconnection is needed. The current connection flow expects one linked Instagram Professional account at a time.

Useful checks:

- Run `.venv-clipper\Scripts\python.exe -m clipper doctor` to check Python packages, FFmpeg/FFprobe, caption support, and optional AI/voice configuration.
- Run `npm test` for the Node server/proxy tests.
- Run `.venv-clipper\Scripts\python.exe -m unittest discover -s clipper -p "test_*.py"` for the Clip Studio Python tests.

