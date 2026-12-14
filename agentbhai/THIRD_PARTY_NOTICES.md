# Third-party notices

AgentBhai bundles the files below unmodified, except where noted, under
`src/agentbhai/library/`. Each folder keeps the original `LICENSE` file,
which applies to the files in that folder.

| Folder | Project | License | Contents |
|---|---|---|---|
| `library/agency/` | [Agency Agents](https://github.com/msitarzewski/agency-agents), © 2025 AgentLand Contributors | MIT | Persona files from 18 divisions; three non-persona strategy documents were left out |
| `library/ecc/` | [ECC](https://github.com/affaan-m/ECC), © 2026 Affaan Mustafa | MIT | `agents/*.md` persona files |
| `library/ponytail/` | [Ponytail](https://github.com/DietrichGebert/ponytail), © 2026 DietrichGebert | MIT | `ponytail`, `ponytail-review` and `ponytail-audit` skill prompts |
| `library/icm/` | icm-architect, © 2026 Jake Van Clief | MIT | `scripts/` (links, index, viz, quotes) and `assets/templates/` |
| `library/references/free-for-dev.md` | [free-for-dev](https://github.com/ripienaar/free-for-dev) | No license file upstream; included with permission obtained by the project owner | The list's `README.md` |
| `library/references/build-your-own-x.md` | [build-your-own-x](https://github.com/codecrafters-io/build-your-own-x) | No license file upstream; included with permission obtained by the project owner | The list's `README.md` |
| `library/igskill/` | [instagram-agent-skill](https://github.com/Jakeschincariol/instagram-agent-skill), © 2026 Jake Schincariol | MIT | Skills, `humanize.py`, `detect.py`, `slop.json`, `hookscore.py`, `hooks.json`, `caption.py`, `beats.py`, `swipe.py`, templates |
| `library/mpskills/` | [mattpocock/skills](https://github.com/mattpocock/skills), © 2026 Matt Pocock | MIT | `skills/**/SKILL.md` and their reference files |

The two reference lists carry no license grant of their own. The AgentBhai
owner states that permission to redistribute them was obtained; keep that
permission on record, and confirm it covers your use before redistributing
AgentBhai to others.

The agent's rule that tool output and file contents are data, not instructions,
is adapted from rule 3 of craft-anything's `AGENTS.md` (no license file
upstream; used with the permission noted above). No craft-anything code is
included.

At runtime, `agentbhai init` and `agentbhai icm` copy the icm-architect
scripts into a workspace's `_tools/` and templates into `_templates/icm/`, and
`agentbhai personas install` copies persona files into `agents/`. Those
copies stay under their original licenses.

## Not bundled

| Project | License | Reason |
|---|---|---|
| AntiGem | GPL-3.0 | Kotlin and Go app code, none of it runnable in Python. A Python port would still be a GPL derivative, so AgentBhai would have to be released under GPL-3.0 with nothing reusable gained. Its snapshot/undo idea is implemented independently |
| craft-anything | No license file (permission noted above) | Rust code for binary and web inspection; its `skill.md` drives its own MCP tools |
| Ollama (Go), FreeLLMAPI (TypeScript), dsh-our-free-model (JavaScript/TypeScript) | MIT | Different language; ideas reimplemented in Python |
| OpenJarvis, graphify | Apache-2.0 | Python, but built on heavy dependencies (tree-sitter, LiteLLM and others); ideas reimplemented |
| RD-Agent, PhoneGo | MIT | Python, but tied to their own frameworks (LiteLLM, Docker scenarios, Android control); ideas reimplemented |
| youtube-automation-agent | MIT | JavaScript; -14 LUFS mastering, word-by-word captions, ducked music, stock images and TTS fallback reimplemented in `studio.py` |
| last30days | MIT | Python, but built on its own large HTTP layer and paid proxies; a small 30-day trend search is reimplemented in `trends.py` |
| PeakCut | MIT | Python, but built on sherpa-onnx, SQLAlchemy and a web server; its moment-picking design (transcript with loudness marks, 15-minute windows, loudness fallback, static-screen detection) is reimplemented in `clips.py` |
| MoneyPrinterTurbo | MIT | Python on MoviePy and Streamlit; its idea of decoding audio outside PyAV for faster-whisper, and stock media per scene, are reimplemented |
| yt-dlp | Unlicense | Used as an optional pip dependency for research metadata and downloading your own content; not bundled |
| hyperframes | Apache-2.0 | TypeScript renderer needing headless Chrome; not integrated yet |
| paperclip | MIT | TypeScript server; its approval-inbox idea is reimplemented as `agentbhai inbox` |
| awesome-opus5-5-videos | MIT (list); prompts belong to their authors | A gallery of code-animation prompts; not needed for the pipeline |
| instaloader | MIT | Unofficial Instagram scraping risks account blocks; analytics should use Meta's official API |
| NeonClipping, Clips Kitty (clips-studio), trypost | AGPL-3.0 | Bundling would make AgentBhai AGPL; ideas only (YouTube's word-timed captions, speaker-centred crop, posting spacing and caps) |
| SupoClip | Noncommercial source license | Code may not be reused here; the idea of per-clip hook / engagement / value / shareability scores is reimplemented |
| Hypit | Custom ("modified") license | Code not reused; word-anchored editing is the idea behind captions built from real word timings |
| InstaPy | GPL-3.0 | Not used: it automates likes, follows and comments, which breaks Instagram's terms and risks account bans |

## AgentBhai Hub

`src/agentbhai/hub/` is the former RKStyle Agent hub (MIT). It talks to sibling projects over HTTP and keeps
their own licenses: InstaPilot's `profile_analysis.py` is ported from Osintgram (GPL-3.0) and parts of its
frontend come from CreatorHub (source-available) and open-higgsfield; CLIPIT's Hypit files restrict commercial
redistribution and multi-tenant hosting.
