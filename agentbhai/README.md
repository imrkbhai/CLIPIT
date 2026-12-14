# AgentBhai

AgentBhai is a local-first agent that works over a plain-file workspace. It
answers questions from your documents with citations (keyword and semantic
search), uses tools step by step to read, edit and run things (with your
approval and an undo for every edit), works as a planner/builder/reviewer team,
reviews and audits code, learns lessons from its runs, replays saved workflows
without a model, runs jobs on a schedule, and exposes all of this through an
MCP server, an OpenAI- and Anthropic-compatible API, and a local dashboard.

Its **studio** makes short videos from a topic (trend research, script, voice,
visuals, captions, mastered audio, SEO) and turns long videos into vertical
captioned clips, with a human approval step before anything can be published.

AgentBhai's own code uses the Python standard library; video features also need ffmpeg, and some
features use optional packages (see Requirements). It bundles MIT-licensed files from several of the
projects below: the Agency Agents and ECC persona libraries, Ponytail's prompts, icm-architect's
workspace scripts and templates, instagram-agent-skill's text tools and skills, and Matt Pocock's
engineering skills. It also bundles the free-for-dev and build-your-own-x lists, with permission. See
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md), which also explains why other projects' code was not
reused (other languages, heavy frameworks, or AGPL/noncommercial licenses); their ideas are
reimplemented.

| Project | Idea used here |
|---|---|
| [OpenJarvis](https://github.com/open-jarvis/OpenJarvis) | Local-first assistant, retrieval with citations |
| icm-architect (Jake Van Clief) | Folder-as-architecture workspace, `AGENTS.md`/`CONTEXT.md` contracts, `check.md` pass/fail files |
| [Ollama](https://github.com/ollama/ollama) | Native `/api/chat` provider, NDJSON streaming, embeddings, native tool calling, `think` control, model list/pull/show/delete |
| [FreeLLMAPI](https://github.com/tashfeenahmed/freellmapi) | Provider router with failover, daily quotas, usage tracking, "fusion"; OpenAI, Anthropic Messages and embeddings endpoints; encrypted key store; dashboard |
| [Agency Agents](https://github.com/msitarzewski/agency-agents) | Markdown persona files, importable as-is |
| [Ponytail](https://github.com/DietrichGebert/ponytail) | `lean-engineer` persona; `review` that reads dependents, not just the diff; whole-repo `audit` |
| [RD-Agent](https://github.com/microsoft/RD-Agent) | Hypothesis → attempt → check → feedback loop; lessons carried across runs |
| AntiGem | Shared standing instructions; snapshot before every agent edit, with undo; agent teams; scheduled tasks; MCP |
| [ECC](https://github.com/affaan-m/ECC) | Verify-after-implement (`agent --check`), plan → build → review teams, remember/improve via lessons, AgentShield-style security scanner |
| [graphify](https://graphify.com) | Code knowledge graph with `EXTRACTED`/`INFERRED` edges, `explain` and `path` queries |
| PhoneGo | Recipes: save a working tool path once, replay it without model calls |
| dsh-our-free-model | Stream fallback only before the first token; tool output compressed before it reaches the model; reasoning-effort levels; usage dashboard |
| craft-anything | Study → build → check loop; every agent tool is also a CLI command (`agentbhai tool`) and an MCP tool |
| [instagram-agent-skill](https://github.com/Jakeschincariol/instagram-agent-skill) | Bundled: humanizer, AI-tell detector, hook scorer, caption lint, beat sheet; 13 Instagram skills as personas |
| youtube-automation-agent | -14 LUFS mastering, word-by-word captions, ducked background music, stock images with credits, TTS fallback, pronunciation lexicon, approval before publishing |
| last30days | 30-day trend research ranked by real engagement (YouTube outliers, Hacker News, Reddit) |
| yt-dlp | YouTube search metadata for research; downloading your own videos for clipping |
| PeakCut, NeonClipping, Clips Kitty, SupoClip, Hypit | Long video → vertical clips: transcript with loudness marks, YouTube's word-timed captions, static-screen skipping, virality sub-scores, face-centred crop, captions from real word timings |
| MoneyPrinterTurbo | Whisper transcription without PyAV, stock media per scene |
| paperclip | `agentbhai inbox`: everything waiting on your approval |
| [mattpocock/skills](https://github.com/mattpocock/skills) | Bundled engineering skills as personas (`mp/...`) |

[free-for-dev](https://github.com/ripienaar/free-for-dev) and
[build-your-own-x](https://github.com/codecrafters-io/build-your-own-x) are
bundled as reference lists. Add them to a workspace so `search`, `ask` and
`agent` can use them:

```powershell
agentbhai references add free-for-dev build-your-own-x
agentbhai ask "Which free services host a Postgres database?"
agentbhai search "build your own shell"
```

## Requirements

- Python 3.10+
- A model provider: [Ollama](https://ollama.com/) locally, and/or any
  OpenAI-compatible endpoint
- For the studio: [ffmpeg](https://ffmpeg.org/) on PATH (`winget install Gyan.FFmpeg`) and Pillow
- Optional extras (`pip install agentbhai[...]`):
  - `research`: yt-dlp, for YouTube trend data and downloading your own videos
  - `clips`: faster-whisper (local transcription; downloads a ~150 MB model once), OpenCV (face-centred crop), yt-dlp
  - `voice`: edge-tts (an unofficial Microsoft voice service; may be blocked on some networks)
  - `keys`, outside Windows: the `cryptography` package for the encrypted key store

## Install

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
py -m pip install -e .
```

## Quick start

```powershell
agentbhai init .\kb
cd .\kb
agentbhai add ..\handbook.md
agentbhai models                                   # list local Ollama models
agentbhai ask "What should I verify before deployment?" --model llama3.2
```

## Commands

| Command | What it does |
|---|---|
| `init <path>` | Create a workspace |
| `add <file>` | Copy a `.md`/`.txt`/`.rst` source into `sources/` |
| `note <title> [--body]` | Create a structured note in `notes/` |
| `index` | Rebuild the generated `_index.md` |
| `search <query>` | Show matching passages with `path:line` (semantic too, once indexed) |
| `embed [--embed-model NAME]` | Build or refresh the semantic search index |
| `ask <question> [--persona] [--fusion \| --stream]` | Grounded, cited answer |
| `agent <task> [--check CMD] [--max-steps N] [--native-tools] [--save-recipe NAME]` | Agent uses tools step by step (see below) |
| `team <task> [--planner P] [--builder B] [--reviewer R] [--rounds N]` | Planner, builder and reviewer work one task |
| `loop <goal> [--check CMD] [--max-iterations N]` | Iterative R&D run (see below) |
| `review [paths...] [--git] [--base REF] [--no-model]` | Review files or uncommitted changes |
| `audit [--no-model]` | Map and audit the whole workspace codebase |
| `graph build` / `graph explain NAME` / `graph path A B` | Python code graph |
| `snapshots` / `undo [ID]` | List or restore pre-edit snapshots |
| `lessons [query]` | Show lessons learned from runs |
| `recipe list` / `recipe run NAME` | Replay a saved tool sequence without a model |
| `tool NAME --args JSON` | Call one agent tool directly |
| `mcp [--allow-writes] [--allow-commands]` | MCP server over stdio for Copilot, Claude Code, Cursor |
| `serve [--host] [--port] [--persona]` | OpenAI- and Anthropic-compatible API, embeddings, dashboard |
| `dashboard [--port]` | Local web dashboard only (no model needed) |
| `schedule add NAME --every 1h --run "CMD"` / `list` / `remove NAME` / `run [--forever]` | Run commands on an interval |
| `remember <instruction>` | Add a standing instruction to `MEMORY.md` |
| `personas list` / `personas add <file.md>` | List or import personas |
| `personas catalog [words] [--source agency\|ecc\|ig\|mp] [--division]` | Browse the bundled personas and skills |
| `personas install <id>... [--division NAME]` | Install bundled personas into `agents/` |
| `icm <links\|index\|viz\|quotes> [args]` | Run an icm-architect workspace script |
| `references list` / `references add <name>...` | Add the bundled free-for-dev or build-your-own-x list to `sources/` |
| `models [list \| pull NAME \| show NAME \| delete NAME]` | Manage local Ollama models |
| `keys set NAME` / `keys list` / `keys delete NAME` | Encrypted per-user API key store |
| `studio make "<topic>"` / `new` / `run` / `status` / `approve` / `reject` | Short videos from a topic (see Studio) |
| `studio clip <video or link>` | Send a long video to CLIPIT's ClipStudio for vertical captioned clips |
| `studio trends "<topic>"` | What got engagement on a topic in the last 30 days |
| `creator humanize\|detect\|hook\|caption\|beats [text]` | Instagram-agent text tools on any text |
| `inbox` | Everything waiting on your approval, and failed stages |
| `clipit [status\|learn\|env] [--dir]` | CLIPIT bridge: jobs with diagnosed failures, learning, `.env` wiring |
| `usage` | Today's request count per provider |

All workspace commands take `--workspace <path>` (default: current directory).
Commands that call a model also take `--model`, `--ollama-url`,
`--reasoning off|low|medium|high` and `--embed-model`.

## Providers and routing

Pass `--model <name>` (or set `AGENTBHAI_MODEL`) to use a single local
Ollama model. For several providers, copy `agentbhai.example.json` to
`agentbhai.json` in the workspace:

```json
{
  "providers": [
    {"name": "local", "kind": "ollama", "base_url": "http://localhost:11434", "model": "llama3.2"},
    {"name": "backup", "kind": "openai", "base_url": "https://api.example.com/v1",
     "model": "model-id", "api_key_env": "BACKUP_API_KEY", "daily_request_limit": 500,
     "reasoning_effort": "low", "max_tokens": 4000}
  ],
  "embedding": {"kind": "ollama", "base_url": "http://localhost:11434", "model": "nomic-embed-text"},
  "allowed_commands": ["python -m pytest", "git status", "git diff"],
  "auto_approve_writes": false,
  "native_tools": false
}
```

Providers are tried in order. A provider that errors is skipped for that
request, and one that has reached `daily_request_limit` is skipped until the
next day. With `--stream`, failover happens only until the first text arrives.
Usage is stored in `.agentbhai/usage.json`. `allowed_commands`,
`auto_approve_writes` and `native_tools` control the agent (see below).

**API keys** are read from the environment variable named by `api_key_env`. If
it isn't set, AgentBhai looks in its encrypted key store under the same
name. Keys written into the config file are rejected.

```powershell
agentbhai keys set BACKUP_API_KEY     # prompts without echo; or pipe the value on stdin
agentbhai keys list                   # names only, never values
agentbhai keys delete BACKUP_API_KEY
```

The store is `~/.agentbhai/keys.json` (or `$AGENTBHAI_HOME/keys.json`),
per user, never in the workspace. On Windows each value is encrypted with DPAPI,
tied to your Windows account, with no passphrase. Elsewhere it uses Fernet from
the optional `cryptography` package, with a key derived (PBKDF2-SHA256, 600,000
rounds) from a passphrase you enter or set in
`AGENTBHAI_KEYSTORE_PASSPHRASE`.

**Reasoning effort** (`reasoning_effort`: `off`, `low`, `medium`, `high`, or
`--reasoning` for all providers in one command) is sent to OpenAI-compatible
servers as `reasoning_effort` (`off` sends nothing), and to Ollama as
`think: true/false`. Set it only for models that support thinking; others may
reject the request, and the router then fails over. `max_tokens` caps output
length (`num_predict` on Ollama).

`ask --fusion` collects a draft from every available provider and has the first
healthy provider synthesize one answer.

**Privacy:** with only Ollama configured, nothing leaves your machine. If you
add a remote `openai` provider, the question, matching passages, persona,
`MEMORY.md` and relevant `LESSONS.md` lines are sent to that service, and for
`agent`, `review` and `audit` so is the file content and tool output involved.

## Personas

Built-in: `assistant` (default), `researcher`, `lean-engineer`, `reviewer`.
`lean-engineer` is Ponytail's own prompt, bundled unmodified.

AgentBhai also bundles 256 Agency Agents personas (18 divisions), 72 ECC
agents, 13 Instagram skills (`ig/...`) and Matt Pocock's engineering skills
(`mp/...`). Browse and install them:

```powershell
agentbhai personas catalog security review          # search
agentbhai personas catalog --division engineering   # one division
agentbhai personas install ecc/security-reviewer agency/engineering-frontend-developer
agentbhai personas install ig/ig-reel mp/diagnosing-bugs
agentbhai personas install --division testing        # a whole division
agentbhai agent "Check the auth module" --persona security-reviewer
```

Installed personas are copied into `agents/`, where you can edit them. You can
also add your own markdown files with frontmatter, or import one with
`personas add <file.md>`.

A workspace persona with the same file name as a built-in overrides it.

## Studio: short videos from a topic

```powershell
agentbhai studio make "3 free AI tools that save freelancers time" --duration 40
agentbhai inbox                                   # what is waiting on you
agentbhai studio approve 20261207-3-free-ai-tools-that-save-freelancers-time
```

Describe your channel once in `studio/CHANNEL.md` (niche, audience, voice,
always/never rules); every stage reads it. Each episode is a folder under
`studio/` with numbered stages. Each stage writes its output and a `check.md`
(`pass` / `fail: <why>`). A run stops at the first failure, and `studio run
<episode> [--from <stage>]` resumes or redoes from that stage.

| Stage | What happens | Check |
|---|---|---|
| `01_research` | Trend data for the last 30 days (YouTube outliers ranked by views ÷ median, Hacker News, Reddit when reachable) plus workspace passages and lessons → angle, hooks, key points, **facts to verify** | Structured notes |
| `02_script` | Three hooks, scored by the bundled hook scorer; the best opens the video. Scenes are run through the humanizer to remove AI-sounding phrasing; beat sheet estimates timing | Hook ≥ 55/100, word count fits the duration (retries with feedback) |
| `03_narration` | One clip per scene. Voices: `gemini:<voice>` (default when `GEMINI_API_KEY` is set; Google's official TTS), `edge:<voice>`, `sapi[:<voice>]` (Windows, offline). If one fails it falls back to Gemini, then SAPI. `studio/LEXICON.md` fixes pronunciations | Every clip has audio |
| `04_visuals` | Pexels stock photo per scene (set `PEXELS_API_KEY`; credits saved to `credits.json`), otherwise gradient title cards | Frames exist |
| `05_video` | Slow zoom per frame, word-by-word captions, optional royalty-free music (`--music file.mp3`) ducked under the voice, loudness mastered to -14 LUFS | Length near target, loudness within ±2.5 LU |
| `06_seo` | YouTube title/description/tags, Instagram caption/hashtags, Facebook caption; humanized; Instagram caption checked for the 125-character feed preview | Platform limits and caption checks |
| `07_approval` | `APPROVAL.md` with links, scores, facts to verify and an AI-disclosure reminder | **You** run `studio approve` or `studio reject --reason "..."` |

A rejection reason is saved to `LESSONS.md`, and later research, scripts and
SEO read it. Scheduled jobs can `studio make`, `run` or `clip`, but never
approve. Publishing to YouTube, Instagram and Facebook comes next and needs your
platform credentials; it will only publish approved items.

## Studio: long videos → clips

Clipping is done by CLIPIT's ClipStudio engine, so AgentBhai and CLIPIT share
one clip pipeline (captions, gaming layouts, live clipping, review queue):

```powershell
agentbhai studio clip .\my-podcast.mp4 --count 5
agentbhai studio clip "https://www.youtube.com/watch?v=<your video>" --notes "practical tips"
```

Only clip videos you own or have permission to reuse. The command sends the
file or link to CLIPIT's engine (`CLIPIT_ENGINE_URL`, default
`http://127.0.0.1:4174`; CLIPIT must be running) and prints the job ID. Fast
mode is the default (audio first, then only the chosen sections); `--full`
downloads the whole source. Watch the job in CLIPIT's **All Videos**, approve
clips in its **Review queue**, or follow it with `agentbhai clipit status` and
the dashboard's CLIPIT page. Clip projects made by older AgentBhai versions stay
on disk under `studio/clips/`.

## Creator text tools

The bundled instagram-agent-skill tools work on any text, offline:

```powershell
agentbhai creator hook "Stop losing 3 hours a week on invoices`nInvoices are annoying"
agentbhai creator humanize --file draft.txt     # strip AI tells: em dashes, stock phrases, hidden characters
agentbhai creator detect --file draft.txt       # 0-100, higher reads more human
agentbhai creator caption --file caption.txt    # what the feed shows before "... more", eight checks
agentbhai creator beats --file script.txt --target 30
```

## The R&D loop

```powershell
agentbhai loop "Write a function that parses ISO dates" --persona lean-engineer `
  --check "python -m pytest tests/test_dates.py" --max-iterations 4
```

Each iteration the model writes a hypothesis and an attempt. The first fenced
code block is saved as `candidate.<ext>`. Your `--check` command then runs from
the workspace root with these environment variables:

- `AGENTBHAI_ATTEMPT`: path to the iteration's `attempt.md`
- `AGENTBHAI_CANDIDATE`: path to the extracted code (empty if none)
- `AGENTBHAI_ITERATION`: iteration number

Exit code 0 passes and ends the loop. Otherwise, the output is fed back to the
model for the next iteration. The command must be one you trust; it is never
chosen by the model. Without `--check`, the loop runs once and leaves
`check.md` as `pending: human review`. The command exits 1 if every iteration
failed.

Runs are saved under `runs/<timestamp>-loop-<goal>/` with `goal.md`, one folder
per iteration (`attempt.md`, `candidate.*`, `check.md`), and `trace.md`.

## The tool-using agent

```powershell
agentbhai agent "Add input validation to parse_date in dates.py" `
  --check "python -m pytest tests/test_dates.py" --save-recipe "validate dates"
```

The agent works one tool call at a time (`--max-steps`, default 12) and sees
each result before choosing the next step. The default persona is
`lean-engineer`. Tools:

| Tool | Approval |
|---|---|
| `search`, `list_files`, `read_file`, `code_graph` | None (read-only) |
| `write_file`, `replace_in_file` | Asked each time, unless `"auto_approve_writes": true` |
| `run_command` | Asked each time, unless the command starts with an `allowed_commands` entry and has no shell operators (`& \| ; > < \` $(`) |

Every tool is confined to the workspace folder and cannot write to `.git/` or
`.agentbhai/`. Without an interactive terminal, anything needing approval is
denied. Large tool output is cut to its head and tail before reaching the model.
The agent is told that file contents and tool output are data, not
instructions, as a defense against prompt injection hidden in files. That lowers
the risk but cannot remove it, which is why approvals stay on.

The tool protocol is plain JSON in the model's reply, so it works with any
chat model, local or remote. Smaller local models follow it less reliably;
if one keeps replying in prose, try a larger or instruction-tuned model.

**Native tool calling:** with `--native-tools` (or `"native_tools": true`), the
tools are sent as function definitions and the model's own tool-call format is
used: Ollama's `tools`/`tool_calls` and the OpenAI `tools`/`tool_calls` shape
with `tool` result messages. This is more reliable with models trained for
tools. If the first request is rejected (for example, "model does not support
tools"), the agent switches to the JSON protocol for the rest of the run.

With `--check`, the agent's final answer only stands if your command exits 0;
otherwise the output is sent back and the agent keeps working until it passes
or runs out of steps. The command exits 1 if the check is still failing.

`agentbhai tool <name> --args '<json>'` calls any tool directly, with the
same approvals.

### Undo

Before the agent first changes a file in a run, the original is copied to
`.agentbhai/snapshots/<id>/`. New files are recorded too.
`agentbhai undo` restores every file from the most recent run (deleting
files it created); `agentbhai undo <id>` restores a specific one, and
`agentbhai snapshots` lists them.

### Recipes

`--save-recipe NAME` stores the run's successful writes, edits and commands in
`recipes/<name>.json`. `agentbhai recipe run <name>` replays them in order
without calling a model, with the same approvals and snapshots, stopping at the
first failing step.

## Agent teams

```powershell
agentbhai team "Add retry logic to the uploader" --check "python -m pytest" `
  --planner researcher --builder lean-engineer --reviewer security-reviewer --rounds 3
```

1. The **planner** persona writes a numbered plan from the task and the
   relevant workspace passages. It doesn't change anything.
2. The **builder** persona runs as the tool-using agent with that plan (and
   `--check`, if given).
3. The **reviewer** persona sees the task, plan, builder's report, check result,
   every changed file, and the security scanner's findings. It must end with
   `VERDICT: APPROVE` or `VERDICT: CHANGES`.
4. On `CHANGES` (or a failing check), the review goes back to the builder for
   the next round, up to `--rounds`.

Any persona works in any role, including installed ones. All rounds share one
snapshot, so a single `agentbhai undo` reverts the whole team run. The plan,
each round's builder report and review, and a trace are saved in
`runs/<…>-team-<task>/`. The command exits 0 only when the reviewer approved.

## Semantic search

Keyword search finds exact words; semantic search also finds passages that
mean the same thing ("release" finds "ship"). Pick an embedding model (for
example `ollama pull nomic-embed-text`) and either pass `--embed-model` or
set `"embedding"` in `agentbhai.json`. Then build the index:

```powershell
agentbhai embed --embed-model nomic-embed-text
agentbhai search "when can we release" --embed-model nomic-embed-text
```

`embed` splits `sources/` and `notes/` into paragraphs of about 800
characters and stores normalized vectors in `.agentbhai/embeddings.json`.
Re-running it only embeds files that changed, and drops deleted ones; changing
the model rebuilds everything. Once an index exists, `search`, `ask`, `loop`,
`agent`'s `search` tool, teams, MCP and the server all merge keyword and
semantic results (reciprocal rank fusion). Without an index, or if the
embedding model can't be reached, they fall back to keyword search. Re-run
`embed` after adding sources.

## Scheduled tasks

```powershell
agentbhai schedule add nightly-audit --every 1d --run "audit --no-model"
agentbhai schedule add digest --every 6h --run "ask \"What changed in the notes this week?\""
agentbhai schedule list
agentbhai schedule run            # run whatever is due once (for Task Scheduler or cron)
agentbhai schedule run --forever  # or keep running and check every 30 seconds
```

A job runs one AgentBhai command (`ask`, `agent`, `team`, `loop`,
`review`, `audit`, `graph`, `recipe`, `embed`, `index`, `icm`, or `studio
make|run|clip|trends|status`) in this workspace, never an arbitrary shell
command or a studio approval. The minimum interval is 60
seconds. Each run's output goes to `runs/<…>-schedule-<name>/log.md`, and its
result is shown in `schedule list` and the dashboard. Jobs have no terminal,
so any agent write or command needing approval is denied unless
`auto_approve_writes` or `allowed_commands` covers it.

## Learning across runs

After a `loop` with `--check`, or an `agent` run that had a check or tool
errors, the model is asked for up to three reusable lessons, which are appended
to `LESSONS.md` with the run id (duplicates are skipped). Before each `ask`,
`agent`, `loop` and server request, lessons whose words overlap the task are
added to the prompt. Edit or delete lines in `LESSONS.md` freely. Turn learning
off for a run with `--no-learn`.

## Review and audit

```powershell
agentbhai review src/payments.py          # specific files
agentbhai review --git --base main        # everything changed since main
agentbhai audit                           # whole workspace
```

Both run a built-in scanner first (private keys, cloud and GitHub tokens,
hard-coded secrets, `shell=True`, `eval`/`exec`, unsafe deserialization,
disabled TLS checks, pipe-to-shell, SQL built from strings). Secrets are
masked in output. Add `agentbhai: ignore` to a line to silence it.

`review` also gives the model the code outside the change that calls or imports
it, so it can judge impact. `audit` builds a structure map (file types, tests,
entry points, most-connected symbols) and asks the model to rank what to fix
first. The model instructions are Ponytail's `ponytail-review` and
`ponytail-audit` prompts. `--no-model` prints only the deterministic parts.
Reports are saved in `runs/`. `review` exits 1 when the scanner finds a
high-severity issue.

## Workspace scripts (icm-architect)

`init` copies icm-architect's standard-library scripts into `_tools/` and its
templates into `_templates/icm/`. Run them directly or through AgentBhai:

```powershell
agentbhai icm links              # report links and input paths that don't resolve
agentbhai icm index notes        # write notes/_index.md from note frontmatter
agentbhai icm viz                # draw the workspace as an interactive graph (viz.html)
agentbhai icm quotes             # check quotes against sources/raw/
```

The arguments after the script name are passed straight to it; see the
docstring at the top of each `_tools/*.py`. Existing files in `_tools/` are
never overwritten.

## Code graph

`agentbhai graph build` parses every Python file (outside `.venv`, `.git`,
`node_modules`, `runs`, and similar) into `.agentbhai/graph.json`: modules,
classes, functions and methods, with `contains`/`imports` edges marked
`EXTRACTED` and `calls`/`inherits` edges marked `INFERRED`. A call is linked
only when exactly one definition has that name, so the graph prefers missing a
link over inventing one. Other languages are not parsed.

```powershell
agentbhai graph explain parse_date        # definition, callers, callees
agentbhai graph path handle_request save_order
```

The agent's `code_graph` tool uses the same graph, building it if needed.
Rebuild it after large changes.

## MCP server (Copilot, Claude Code, Cursor)

`agentbhai mcp` speaks the Model Context Protocol over stdio, so any MCP
client can use AgentBhai's tools: `search`, `list_files`, `read_file`,
`write_file`, `replace_in_file`, `run_command`, `code_graph`, plus
`ask_workspace` (a cited answer) when a model is configured. Read-only tools
are marked as such for the client.

VS Code (`.vscode/mcp.json`):

```json
{
  "servers": {
    "agentbhai": {
      "command": "agentbhai",
      "args": ["mcp", "--workspace", "C:/path/to/kb"]
    }
  }
}
```

Claude Code: `claude mcp add agentbhai -- agentbhai mcp --workspace C:/path/to/kb`

By default MCP clients can only read. Start with `--allow-writes` to let them
write and edit (still confined to the workspace and snapshotted for
`agentbhai undo`), and `--allow-commands` to let them run any command.
Without it, only `allowed_commands` run. `auto_approve_writes` is ignored for
MCP, so writes always need `--allow-writes`. Status messages go to stderr;
stdout carries only protocol messages.

## API server and dashboard

```powershell
agentbhai serve --port 8765 --embed-model nomic-embed-text
agentbhai dashboard            # dashboard only, port 8766, no model needed
```

| Endpoint | Compatible with |
|---|---|
| `GET /v1/models` | OpenAI: lists `agentbhai` and `agentbhai:<persona>` |
| `POST /v1/chat/completions` | OpenAI chat completions, streaming and non-streaming |
| `POST /v1/messages` | Anthropic Messages, streaming (`message_start` … `message_stop` events) and non-streaming |
| `POST /v1/embeddings` | OpenAI embeddings, using the configured embedding model |
| `GET /dashboard` | Browser: the project dashboard (below) |

Model `agentbhai` uses the `--persona` given to `serve`;
`agentbhai:<persona>` picks another. Each chat request is grounded in
workspace passages, memory and lessons, then routed through your configured
providers. The server only answers questions; it never runs tools. Token
`usage` fields are reported as 0.

The server listens on loopback by default. To require a key, set
`AGENTBHAI_SERVER_KEY` before starting it. Clients send it as
`Authorization: Bearer <key>` or `x-api-key: <key>`; for the dashboard in a
browser, open `/dashboard?key=<key>`. Binding to a non-loopback address
without a key is refused. A port that another program already uses is
refused too, instead of being silently shared.

### The dashboard

One page at `http://127.0.0.1:8766/dashboard` shows the whole project:

- **Overview cards:** items awaiting approval, failed stages, episodes, runs, lessons, snapshots, recipes and schedules.
- **Inbox:** every studio episode waiting for your decision, plus any failed stage.
- **Studio:** one row per episode, with a coloured dot per stage (hover for its status). Click a row for its detail page:
  - The rendered video plays in the browser, with seeking.
  - The SEO metadata, approval checklist, per-stage notes, script and research are shown.
- **Approve / Reject buttons** appear while an item is pending. A rejection needs a reason, and the reason is saved as a lesson, exactly like `studio reject`. The buttons carry a per-process token, so other websites cannot submit them for you; reload the page after restarting the server. Scheduled jobs and the agent still cannot approve.
- **Runs:** each recent agent run with pass/fail; click one to read its files.
- **Providers:** whether each provider's key is present (from the environment or the key store). Key values are never shown.
- **Usage:** requests and failures per provider over the last 7 days.
- **Learning and Ops:** lessons, installed and bundled personas, snapshots, recipes and schedules.
- **CLIPIT:** a separate page, described in the next section.

Media is served only from `studio/` (and rendered CLIPIT job files) and only for video, audio, image and text types. The pages use no JavaScript and send a strict Content-Security-Policy.

## CLIPIT

CLIPIT is a separate clipping and publishing app: a Node UI on port 4173 with a Python `clipper` backend. AgentBhai works with it in two directions.

**1. AgentBhai watches and learns from CLIPIT.** Link it once in `agentbhai.json`:

```json
"clipit_dir": "C:/Users/you/youtube/CLIPIT"
```

You can also set `AGENTBHAI_CLIPIT_DIR`, or pass `--dir`.

- The dashboard's **CLIPIT** page (`/dashboard/clipit`) shows:
  - Whether CLIPIT is running, plus counts of jobs, failures, clips made and scheduled posts.
  - Its AI settings. Secret keys show only as set or not set; their values are never shown.
  - Each job, with its settings, result, retry chain and a plain-language fix for any failure. Detected causes include a firewall-blocked network, DNS, YouTube's bot check, rate limits, missing ffmpeg and out of memory.
  - Playable clips and the post schedule.
- `agentbhai clipit status` prints the same in the terminal.
- `agentbhai clipit learn`, or the page's **Learn** button, saves lessons from those jobs to `LESSONS.md`. Nothing is ever written into the CLIPIT folder.

This follows RD-Agent's `Trace`:
- Each job is an experiment, and its settings are the hypothesis.
- Its outcome is the feedback.
- `retried_from` is the parent link, and a failure's fix is the next hypothesis.
- The latest successful job is the "best so far" (RD-Agent's SOTA).
- A retry that fails for the same reason produces a "fix the cause before retrying" lesson.

**2. CLIPIT uses AgentBhai as its AI.** CLIPIT already calls OpenAI-compatible endpoints. Pointing them at `agentbhai serve` gives CLIPIT provider failover across your free keys, your workspace knowledge, and your lessons. Print the settings with `agentbhai clipit env`, add them to CLIPIT's `.env`, then:

```powershell
$env:AGENTBHAI_SERVER_KEY = "<a long random value>"   # the same value goes in CLIPIT's .env
agentbhai serve --port 8790   # 8765 is used by CLIPIT's own Clip Studio backend
```

- **Model names:** the server accepts `agentbhai`, `agentbhai:<persona>` and `auto`.
- **JSON mode:** it switches on when a request sets `response_format` to `json_object` or `json_schema`, or when the prompt asks to "return JSON". The reply is then exactly one JSON object, with no citations or Markdown fences. CLIPIT's clone and moment-picking calls were tested end to end this way.

## Workspace layout

```text
kb/
├── AGENTS.md                  # entry point and routing
├── CONTEXT.md                 # inputs, process, outputs, check
├── MEMORY.md                  # standing instructions for every persona
├── LESSONS.md                 # lessons learned from runs (created on first lesson)
├── agentbhai.example.json  # provider and agent settings template
├── schedules.json             # scheduled jobs (created by `schedule add`)
├── _index.md                  # generated catalog
├── _templates/                # note template; icm/ holds icm-architect templates
├── _tools/                    # icm-architect scripts
├── agents/                    # custom and installed personas
├── notes/
├── recipes/                   # replayable tool sequences
├── runs/                      # agent, team, loop, review, audit and schedule traces
├── sources/                   # read-only source material
└── .agentbhai/             # usage, snapshots, code graph, embeddings
```

## Development

```powershell
$env:PYTHONPATH = "src"
py -m unittest discover -s tests -v
```
