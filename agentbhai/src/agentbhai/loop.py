from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Protocol

from .agent import build_messages
from .lessons import add_lessons, extract_lessons, relevant_lessons
from .personas import Persona
from .router import Completion
from .workspace import SearchHit, WorkspaceError

LOOP_FORMAT = (
    "Work as one iteration of a research-and-development loop. Reply in markdown with exactly "
    "these sections: '## Hypothesis' (what you believe will achieve the goal and why), "
    "'## Attempt' (the concrete deliverable; put any code in one fenced code block), and "
    "'## Expected check result'. Use feedback from earlier iterations to change approach "
    "rather than repeating a failed attempt."
)
_EXTENSIONS = {"python": ".py", "py": ".py", "javascript": ".js", "js": ".js", "typescript": ".ts",
               "ts": ".ts", "powershell": ".ps1", "bash": ".sh", "sh": ".sh", "json": ".json",
               "sql": ".sql", "markdown": ".md", "md": ".md"}
_OUTPUT_LIMIT = 4000


class Completer(Protocol):
    def complete(self, messages: list[dict], tools: list[dict] | None = None) -> Completion: ...


@dataclass
class Iteration:
    number: int
    provider: str
    status: str
    feedback: str = ""


@dataclass
class LoopResult:
    run_dir: Path
    passed: bool | None
    iterations: list[Iteration] = field(default_factory=list)
    lessons_added: int = 0


def _extract_candidate(text: str, directory: Path) -> Path | None:
    match = re.search(r"```([\w+-]*)[^\n]*\n(.*?)```", text, re.DOTALL)
    if not match:
        return None
    candidate = directory / f"candidate{_EXTENSIONS.get(match.group(1).casefold(), '.txt')}"
    candidate.write_text(match.group(2), encoding="utf-8")
    return candidate


def run_check(command: str, root: Path, timeout: int, extra_env: dict[str, str] | None = None) -> tuple[bool, str]:
    env = {**os.environ, **(extra_env or {})}
    try:
        # The check command is supplied by the user on the command line, never by the model.
        result = subprocess.run(command, shell=True, cwd=root, env=env, capture_output=True,  # agentbhai: ignore
                                text=True, encoding="utf-8", errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        return False, f"check timed out after {timeout}s"
    output = (result.stdout + result.stderr).strip()
    if len(output) > _OUTPUT_LIMIT:
        output = "...(truncated)\n" + output[-_OUTPUT_LIMIT:]
    return result.returncode == 0, f"exit code {result.returncode}\n{output}".strip()


def new_run_dir(root: Path, kind: str, goal: str) -> Path:
    slug = re.sub(r"[^a-z0-9]+", "-", goal.casefold()).strip("-")[:40].strip("-") or "run"
    base = f"{datetime.now():%Y%m%d-%H%M%S}-{kind}-{slug}"
    (root / "runs").mkdir(parents=True, exist_ok=True)
    for attempt in range(1, 1000):
        run_dir = root / "runs" / (base if attempt == 1 else f"{base}-{attempt}")
        try:
            run_dir.mkdir()
            return run_dir
        except FileExistsError:
            continue
    raise WorkspaceError(f"Could not create a unique run folder for {base}")


def learn_from_run(root: Path, router: Completer, run_id: str, goal: str, transcript: str, outcome: str) -> int:
    return add_lessons(root, run_id, extract_lessons(router, goal, transcript, outcome))


def run_loop(root: Path, goal: str, router: Completer, persona: Persona, memory: str,
             hits: list[SearchHit], check_command: str = "", max_iterations: int = 3,
             check_timeout: int = 300, learn: bool = True) -> LoopResult:
    if max_iterations < 1:
        raise ValueError("max_iterations must be at least 1")
    run_dir = new_run_dir(root, "loop", goal)
    (run_dir / "goal.md").write_text(f"# Goal\n\n{goal}\n\nCheck: `{check_command or 'human review'}`\n",
                                     encoding="utf-8")
    lessons = relevant_lessons(root, goal)

    result = LoopResult(run_dir, None)
    history: list[str] = []
    for number in range(1, max_iterations + 1):
        request = f"Goal:\n{goal}\n\n{LOOP_FORMAT}"
        if history:
            request += "\n\nEarlier iterations and their check feedback:\n" + "\n\n".join(history)
        completion = router.complete(build_messages(persona, memory, request, hits, lessons))

        directory = run_dir / f"iteration-{number:02d}"
        directory.mkdir()
        attempt = directory / "attempt.md"
        attempt.write_text(completion.text + "\n", encoding="utf-8")
        candidate = _extract_candidate(completion.text, directory)

        if not check_command:
            (directory / "check.md").write_text("pending: human review\n", encoding="utf-8")
            result.iterations.append(Iteration(number, completion.provider, "pending"))
            break

        passed, feedback = run_check(check_command, root, check_timeout, {
            "AGENTBHAI_ATTEMPT": str(attempt), "AGENTBHAI_ITERATION": str(number),
            "AGENTBHAI_CANDIDATE": str(candidate) if candidate else ""})
        status = "pass" if passed else "fail"
        (directory / "check.md").write_text(
            f"{status if passed else 'fail: ' + feedback.splitlines()[0]}\n\n```text\n{feedback}\n```\n",
            encoding="utf-8",
        )
        result.iterations.append(Iteration(number, completion.provider, status, feedback))
        history.append(f"### Iteration {number} ({status})\n{completion.text[:2000]}\n\nCheck output:\n{feedback}")
        if passed:
            result.passed = True
            break
        result.passed = False

    rows = "\n".join(f"| {i.number} | {i.provider} | {i.status} |" for i in result.iterations)
    (run_dir / "trace.md").write_text(
        f"# Run trace\n\nGoal: {goal}\n\n| Iteration | Provider | Check |\n|---|---|---|\n{rows}\n",
        encoding="utf-8",
    )
    if learn and check_command:
        outcome = "passed" if result.passed else f"failed after {len(result.iterations)} iterations"
        result.lessons_added = learn_from_run(root, router, run_dir.name, goal, "\n\n".join(history), outcome)
    return result
