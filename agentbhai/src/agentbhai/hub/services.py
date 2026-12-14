"""Start, stop and health-check the module services listed in services.json."""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
from pathlib import Path

import httpx

from . import config

PY_SUFFIX = "Scripts/python.exe" if os.name == "nt" else "bin/python"
_procs: dict[str, subprocess.Popen] = {}


def _node() -> str:
    """CLIPIT's bundled Node (Windows setups without Node on PATH), otherwise `node`."""
    bundled = sorted((config.CLIPIT_DIR / ".tools").glob("node-*/node.exe" if os.name == "nt" else "node-*/bin/node"))
    return bundled[-1].as_posix() if bundled else "node"


def _fill(value: str) -> str:
    slash = lambda path: str(path).replace("\\", "/")  # noqa: E731
    return (value.replace("{clipit}", slash(config.CLIPIT_DIR)).replace("{agenttube}", slash(config.agenttube_dir()))
            .replace("{workspace}", slash(config.workspace_root())).replace("{node}", _node())
            .replace("{py}", PY_SUFFIX).replace("{python}", slash(sys.executable)))


def definitions() -> list[dict]:
    data = json.loads((Path(__file__).resolve().parent / "services.json").read_text(encoding="utf-8"))
    result = []
    for item in data["services"]:
        result.append({**item, "cwd": _fill(item["cwd"]), "command": [_fill(c) for c in item["command"]],
                       "env": {k: _fill(v) for k, v in item.get("env", {}).items()},
                       "requires": [_fill(r) for r in item.get("requires", [])]})
    return result


def _logs_dir() -> Path:
    path = config.workspace_root() / ".agentbhai-hub" / "logs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _pid_file(name: str) -> Path:
    return _logs_dir() / f"{name}.pid"


def missing_requirements(defn: dict) -> list[str]:
    return [r for r in defn["requires"] if not Path(r).exists()]


def start(name: str) -> dict:
    defn = next((d for d in definitions() if d["name"] == name), None)
    if not defn:
        raise KeyError(name)
    if name in _procs and _procs[name].poll() is None:
        return {"name": name, "state": "running", "pid": _procs[name].pid}
    missing = missing_requirements(defn)
    if missing:
        return {"name": name, "state": "not installed", "missing": missing}
    Path(defn["cwd"]).mkdir(parents=True, exist_ok=True)
    log = open(_logs_dir() / f"{name}.log", "ab")
    flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    command = defn["command"]
    if os.name == "nt" and command[0] in ("node", "npm"):
        command = [command[0] + (".cmd" if command[0] == "npm" else ".exe"), *command[1:]]
    proc = subprocess.Popen(command, cwd=defn["cwd"], env={**os.environ, **defn["env"]}, stdout=log,
                            stderr=subprocess.STDOUT, creationflags=flags)
    _procs[name] = proc
    _pid_file(name).write_text(str(proc.pid), encoding="utf-8")
    return {"name": name, "state": "starting", "pid": proc.pid}


def stop(name: str) -> dict:
    proc = _procs.pop(name, None)
    pid = proc.pid if proc else None
    pid_file = _pid_file(name)
    if pid is None and pid_file.is_file():
        pid = int(pid_file.read_text(encoding="utf-8") or 0) or None
    if pid:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
        else:
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
    pid_file.unlink(missing_ok=True)
    return {"name": name, "state": "stopped"}


def start_all() -> list[dict]:
    return [start(d["name"]) for d in definitions()]


def stop_all() -> list[dict]:
    return [stop(d["name"]) for d in definitions()]


def health() -> list[dict]:
    installed = {d["name"]: not missing_requirements(d) for d in definitions()}
    results = []
    with httpx.Client(timeout=httpx.Timeout(2.0)) as client:
        for svc in config.services():
            try:
                response = client.get(svc.url + svc.health)
                up = response.status_code < 500
            except httpx.HTTPError:
                up = False
            results.append({"name": svc.name, "label": svc.label, "url": svc.url, "up": up,
                            "installed": installed.get(svc.name, installed.get(svc.name.split("-")[0], True)),
                            "description": svc.description})
    return results
