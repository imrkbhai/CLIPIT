# Bundled integrations

- `last30days/` ? the last30days research engine (MIT, v4.9.0, skill folder only). Trend Scout's **Research the last 30 days** panel runs it through the Clip Studio engine (`clipper/trend_research.py`): headless, with `--no-browser-cookies`, and with its config and saved reports kept under `data/clips/.last30days`. Reddit, Hacker News, Polymarket and GitHub work without keys; other sources need the keys or tools in `last30days/CONFIGURATION.md`. Its upstream license is preserved in the folder.

Coding-assistant skills (six Ponytail and 31 Matt Pocock skills, MIT) are installed under `.agents/skills/`, each with its upstream license. The Ponytail review and audit prompts that AgentBhai uses are bundled in `agentbhai/src/agentbhai/library/ponytail`.

Removed to keep the project small (get them from upstream if needed): the Paperclip, Ponytail, Matt Pocock skills, Genjustsu and Craft Anything source snapshots. Craft Anything's study ? build ? check loop is available through AgentBhai (`agentbhai agent "?" --check "?"` and `agentbhai loop`).
