"""Run one persisted CLIPIT creator workflow as a background job."""
import argparse
import traceback
from pathlib import Path

from dotenv import load_dotenv

from clipper.creator_workflows import generate_workflow
from clipper.download import ROOT
from clipper.jobs import read_json, update_job, write_json


def run(job_dir: Path) -> None:
    job = read_json(job_dir / "job.json", {}) or {}
    update_job(job_dir, state="running", stage="Generating creator workflow")
    inputs = job.get("inputs") or {}
    try:
        result = generate_workflow(
            str(job.get("workflow_id") or ""),
            str(inputs.get("brief") or ""),
            str(inputs.get("audience") or ""),
            str(inputs.get("platform") or ""),
            str(inputs.get("tone") or ""),
        )
        write_json(job_dir / "workflow_result.json", result)
        update_job(job_dir, state="finished", stage="Workflow ready for review")
    except Exception as error:
        traceback.print_exc()
        update_job(job_dir, state="failed", stage="Workflow generation failed", error=str(error)[:500])
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate a CLIPIT creator workflow.")
    parser.add_argument("job_dir", type=Path)
    args = parser.parse_args()
    load_dotenv(ROOT / ".env")
    run(args.job_dir.resolve())


if __name__ == "__main__":
    main()
