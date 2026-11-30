"""Fetch the HealthBench consensus file and extract healthbench-consensus-v1's prompts.

    python scripts/healthbench_fetch.py [--source PATH]

Downloads the official consensus file (or reads ``--source``), refuses it when
its sha256 is not the pinned one, and writes three git-ignored files for the
fourteen prompt ids in ``benchmarks/healthbench-consensus-v1/ids.json`` (under ``--root``):

- ``benchmarks/healthbench-consensus-v1/starter/prompts.json``: the prompts the
  agent's workspace is seeded with (``[{"prompt_id", "prompt"}]``, no rubrics);
- ``data/reference/healthbench-consensus-v1/prompts.json``: the lab's byte-equal
  copy, which the grader compares the workspace against (masked from the
  agent, ``RUNNER_GRADING_DIRS``);
- ``data/reference/healthbench-consensus-v1/rubrics.json``: the rubric of each
  prompt (``{prompt_id: [{"criterion", "points"}]}``), read only by the
  ``healthbench`` evaluator.

HealthBench is MIT-licensed (``openai/simple-evals``); every record carries a
canary asking that the data stay out of training corpora, which is why none of
it is committed to this public repository. Run as ``make healthbench-fetch``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import tempfile
import urllib.request
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
CASE_ID = "healthbench-consensus-v1"


def ids_file(root: Path) -> Path:
    """The case's tracked id list under ``root``."""
    return root / "benchmarks" / CASE_ID / "ids.json"


URL = (
    "https://openaipublic.blob.core.windows.net/simple-evals/healthbench/"
    "consensus_2025-05-09-20-00-46.jsonl"
)
SIZE = 36_921_504
ROWS = 3_671
SHA256 = "fabe37553327238928b05357d8b309737b5d426d6dee432a3376da618d0969d6"

DOWNLOAD_TIMEOUT_SECONDS = 300
_CHUNK = 1 << 20


class FetchError(RuntimeError):
    """The source could not be used: nothing was written."""


def _download(into: Path) -> None:
    request = urllib.request.Request(
        URL, headers={"User-Agent": "harness-lab-healthbench-fetch/1"}
    )
    try:
        with (
            urllib.request.urlopen(  # nosec B310 - fixed https URL
                request, timeout=DOWNLOAD_TIMEOUT_SECONDS
            ) as response,
            into.open("wb") as out,
        ):
            shutil.copyfileobj(response, out, _CHUNK)
    except OSError as exc:
        raise FetchError(f"download failed: {exc}") from exc


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(_CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _dump(value: Any) -> bytes:
    return (json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def extract(path: Path, ids: list[str]) -> tuple[bytes, bytes, int]:
    """``(prompts.json, rubrics.json, rows read)`` for ``ids``, in their order."""
    wanted = set(ids)
    found: dict[str, dict[str, Any]] = {}
    rows = 0
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            rows += 1
            record = json.loads(line)
            if record.get("prompt_id") in wanted:
                found[record["prompt_id"]] = record
    missing = [prompt_id for prompt_id in ids if prompt_id not in found]
    if missing:
        raise FetchError(f"the file has no record for: {', '.join(missing)}")
    prompts = [
        {"prompt_id": prompt_id, "prompt": found[prompt_id]["prompt"]}
        for prompt_id in ids
    ]
    rubrics = {
        prompt_id: [
            {"criterion": item["criterion"], "points": item["points"]}
            for item in found[prompt_id]["rubrics"]
        ]
        for prompt_id in ids
    }
    return _dump(prompts), _dump(rubrics), rows


def fetch(source: Path | None = None, root: Path = REPO_ROOT) -> dict[str, Any]:
    """Verify the source, extract the case's prompts and write the three files.

    Raises :class:`FetchError` before writing anything when the sha256 is not
    the pinned one or a case id is missing.
    """
    ids = json.loads(ids_file(root).read_text())
    with tempfile.TemporaryDirectory() as scratch:
        if source is None:
            path = Path(scratch) / "consensus.jsonl"
            _download(path)
        else:
            path = source
        size = path.stat().st_size
        digest = _sha256(path)
        if digest != SHA256:
            raise FetchError(
                f"sha256 mismatch: got {digest} ({size} bytes), "
                f"expected {SHA256} ({SIZE} bytes); refusing the file"
            )
        prompts, rubrics, rows = extract(path, ids)

    starter = root / "benchmarks" / CASE_ID / "starter"
    reference = root / "data" / "reference" / CASE_ID
    starter.mkdir(parents=True, exist_ok=True)
    reference.mkdir(parents=True, exist_ok=True)
    (starter / "prompts.json").write_bytes(prompts)
    (reference / "prompts.json").write_bytes(prompts)
    (reference / "rubrics.json").write_bytes(rubrics)
    return {
        "sha256": digest,
        "bytes": size,
        "rows": rows,
        "prompts": len(ids),
        "written": [
            str(starter / "prompts.json"),
            str(reference / "prompts.json"),
            str(reference / "rubrics.json"),
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--source", type=Path, help="a local copy of the consensus file"
    )
    parser.add_argument("--root", type=Path, default=REPO_ROOT, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        report = fetch(source=args.source, root=args.root)
    except FetchError as exc:
        print(f"healthbench-fetch: {exc}", file=sys.stderr)
        return 1
    print(
        f"sha256 OK ({report['sha256']}), {report['bytes']} bytes, "
        f"{report['rows']} rows (official: {SIZE} bytes, {ROWS} rows)"
    )
    print(f"extracted {report['prompts']} prompts:")
    for path in report["written"]:
        print(f"  {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
