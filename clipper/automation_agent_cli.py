"""Run a persisted CLIPIT Automation Agent job."""

import argparse
import traceback
from pathlib import Path

from dotenv import load_dotenv

from clipper.automation_agent import run_pipeline
from clipper.download import ROOT
from clipper.jobs import read_json, update_job, write_json


def run(job_dir: Path) -> None:
    job = read_json(job_dir / "job.json", {}) or {}
    inputs = job.get("inputs") or {}
    result_path = job_dir / "automation_result.json"
    partial_result = {}

    def set_stage(stage: str) -> None:
        update_job(job_dir, state="running", stage=stage)

    def save_stage(key: str, result: dict) -> None:
        partial_result[key] = result
        write_json(result_path, partial_result)

    update_job(job_dir, state="running", stage="Starting Automation Agent")
    try:
        result = run_pipeline(inputs, set_stage, save_stage)
        write_json(result_path, result)
        update_job(job_dir, state="finished", stage="Content pack ready for review")
    except Exception as error:
        traceback.print_exc()
        update_job(job_dir, state="failed", stage="Automation Agent failed", error=str(error)[:500])
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the CLIPIT Automation Agent.")
    parser.add_argument("job_dir", type=Path)
    args = parser.parse_args()
    load_dotenv(ROOT / ".env")
    run(args.job_dir.resolve())


if __name__ == "__main__":
    main()
