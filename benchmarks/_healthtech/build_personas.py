"""Build each case's starters from its hidden personas.

Every `benchmarks/*/grader/persona.json` gets a sibling `starter/` directory,
and every translation `grader/persona.<lang>.json` a `starter-<lang>/` (the
run's interview language picks which one seeds the workspace), each
seeded with exactly what the agent's workspace needs: the encoded patient
(`patient.dat`, via `patient_sim.encode_patient`, which drops `truth`,
`par_asks` and `reference_asks`), byte copies of the lab's own `patient.py`
and `patient_sim.py`, and the `patient` shell launcher at mode 0755. This
script itself is never copied into a starter.

Run as `make healthtech-personas`. `make healthtech-personas-check` fails
when a starter file is stale (bytes differ, or the launcher's mode drifted),
so CI stays read-only. Generation is deterministic: `encode_patient` is a
zlib/base64 of a `json.dumps(..., sort_keys=True)` payload, so the same
persona always encodes to the same bytes.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from types import ModuleType

REPO_ROOT = Path(__file__).resolve().parents[2]
HEALTHTECH = Path(__file__).resolve().parent

LAUNCHER = '#!/bin/sh\nexec python3 "$(dirname "$0")/patient.py" "$@"\n'
LAUNCHER_MODE = 0o755


def _load_patient_sim() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "patient_sim", HEALTHTECH / "patient_sim.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def personas() -> list[Path]:
    """Every persona under `benchmarks/`: each case's `grader/persona.json`
    (its default language) and each translation, `grader/persona.<lang>.json`."""
    return sorted(REPO_ROOT.glob("benchmarks/*/grader/persona*.json"))


def starter_dir_for(persona_path: Path) -> Path:
    """The starter a persona seeds: `starter/` for the default language,
    `starter-<lang>/` for a translation (`persona.<lang>.json`)."""
    case_dir = persona_path.parent.parent
    if persona_path.name == "persona.json":
        return case_dir / "starter"
    language = persona_path.name.removeprefix("persona.").removesuffix(".json")
    return case_dir / f"starter-{language}"


def expected_files(persona_path: Path, patient_sim: ModuleType) -> dict[str, bytes]:
    """The starter's expected file contents, keyed by file name.

    The single definition of what a starter holds. The drift test and the
    generator both read from this function so they cannot disagree.
    """
    persona = json.loads(persona_path.read_text())
    encoded = patient_sim.encode_patient(persona)
    return {
        "patient.dat": encoded.encode("ascii"),
        "patient.py": (HEALTHTECH / "patient.py").read_bytes(),
        "patient_sim.py": (HEALTHTECH / "patient_sim.py").read_bytes(),
        "patient": LAUNCHER.encode("ascii"),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="exit non-zero when a starter file is stale instead of writing it",
    )
    args = parser.parse_args()

    found = personas()
    if not found:
        print("no grader/persona.json found under benchmarks/", file=sys.stderr)
        return 1

    patient_sim = _load_patient_sim()

    stale: list[Path] = []
    for persona_path in found:
        starter_dir = starter_dir_for(persona_path)
        want = expected_files(persona_path, patient_sim)
        for name, content in want.items():
            target = starter_dir / name
            mode_ok = True
            if name == "patient" and target.exists():
                mode_ok = (target.stat().st_mode & 0o777) == LAUNCHER_MODE
            have = target.read_bytes() if target.exists() else None
            if have == content and mode_ok:
                continue
            stale.append(target)
            if not args.check:
                starter_dir.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content)
                if name == "patient":
                    target.chmod(LAUNCHER_MODE)

    rel = REPO_ROOT
    if args.check and stale:
        for path in stale:
            print(f"stale: {path.relative_to(rel)}", file=sys.stderr)
        print("run `make healthtech-personas` to regenerate", file=sys.stderr)
        return 1
    for path in stale:
        print(f"wrote {path.relative_to(rel)}")
    print(f"{len(found)} starter(s) {'checked' if args.check else 'up to date'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
