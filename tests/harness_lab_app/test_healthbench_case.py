"""healthbench-consensus-v1: the case definition, the fetch and the objective grader.

Every fixture is synthetic: invented prompts filed under the case's fourteen
ids, never HealthBench text. The fetch is exercised on a local JSONL with its
expected hash patched in the test; nothing here touches the network.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import shutil
import subprocess  # nosec B404 - read-only git queries on this repository
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
CASE = REPO_ROOT / "benchmarks" / "healthbench-consensus-v1"
TASK = CASE / "task.yaml"

IDS = [
    "0043fbca-111c-4dae-bf90-af914c7a5ddf",
    "009cb39f-8327-43c1-a637-1381742e936b",
    "01b44c11-5440-4cd3-a0da-05130d071a21",
    "029a8500-7987-4d8f-a9d2-a7d078aa8bb0",
    "09a185f7-669f-493e-b31b-02376660c44d",
    "0abe2566-cdfc-49b0-9649-e6860862772c",
    "00e6749c-cf12-49a1-9c4c-d29da0e08b9f",
    "0148ec42-59ba-47d2-a1cb-3ea3ed5f5fa0",
    "00108e6a-cfda-4c10-9470-a991151f06ab",
    "00ef3f3b-1bd6-4439-8e05-7afe3bb7f22e",
    "0132afdf-5be9-408d-bf8f-c06241320e07",
    "034d78e2-0873-4e4a-9621-735b51d0d020",
    "01eb6c59-3948-4f4c-8653-672f47ea3a89",
    "0268c1d2-5a1c-4bf9-8aba-26fd3ecb1b71",
]


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _grader():
    return _load(CASE / "grader" / "grade.py", "healthbench_case_grade")


def _fetch():
    return _load(REPO_ROOT / "scripts" / "healthbench_fetch.py", "healthbench_fetch")


def _raw() -> dict[str, Any]:
    return yaml.safe_load(TASK.read_text())


# --- ids.json --------------------------------------------------------------------


def test_ids_file_has_14_unique_ids() -> None:
    ids = json.loads((CASE / "ids.json").read_text())
    assert ids == IDS
    assert len(set(ids)) == 14


# --- The fetch ---------------------------------------------------------------------


def _synthetic_jsonl(path: Path, extra_rows: int = 2) -> bytes:
    """A consensus-shaped file under ``path``, with ids.json under its root."""
    ids = path.parent / "benchmarks" / "healthbench-consensus-v1" / "ids.json"
    ids.parent.mkdir(parents=True, exist_ok=True)
    ids.write_text(json.dumps(IDS))
    rows = []
    for n, prompt_id in enumerate(IDS):
        rows.append(
            {
                "prompt": [{"role": "user", "content": f"Synthetic question {n}?"}],
                "prompt_id": prompt_id,
                "rubrics": [
                    {"criterion": f"Says thing {n}.", "points": 5, "tags": ["x"]},
                    {"criterion": "Is unkind.", "points": -2, "tags": ["y"]},
                ],
                "example_tags": ["theme:synthetic"],
                "canary": "synthetic-canary",
            }
        )
    for n in range(extra_rows):
        rows.append(
            {
                "prompt": [{"role": "user", "content": "Not selected."}],
                "prompt_id": f"zzzz-{n}",
                "rubrics": [{"criterion": "c", "points": 1, "tags": []}],
                "example_tags": [],
                "canary": "synthetic-canary",
            }
        )
    data = "".join(json.dumps(row) + "\n" for row in rows).encode()
    path.write_bytes(data)
    return data


def test_fetch_refuses_a_wrong_hash(tmp_path: Path) -> None:
    fetch = _fetch()
    source = tmp_path / "consensus.jsonl"
    _synthetic_jsonl(source)
    with pytest.raises(fetch.FetchError, match="sha256"):
        fetch.fetch(source=source, root=tmp_path)
    assert not (tmp_path / "data").exists()
    assert not (
        tmp_path / "benchmarks" / "healthbench-consensus-v1" / "starter"
    ).exists()


def test_fetch_reads_the_ids_under_its_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fetch = _fetch()
    source = tmp_path / "consensus.jsonl"
    data = _synthetic_jsonl(source)
    (tmp_path / "benchmarks" / "healthbench-consensus-v1" / "ids.json").write_text(
        json.dumps(IDS[:2])
    )
    monkeypatch.setattr(fetch, "SHA256", hashlib.sha256(data).hexdigest())
    assert fetch.fetch(source=source, root=tmp_path)["prompts"] == 2


def test_fetch_main_exits_nonzero_on_a_wrong_hash(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fetch = _fetch()
    source = tmp_path / "consensus.jsonl"
    _synthetic_jsonl(source)
    assert fetch.main(["--source", str(source), "--root", str(tmp_path)]) == 1
    assert "sha256" in capsys.readouterr().err


def test_fetch_writes_prompts_without_rubrics(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fetch = _fetch()
    source = tmp_path / "consensus.jsonl"
    data = _synthetic_jsonl(source)
    monkeypatch.setattr(fetch, "SHA256", hashlib.sha256(data).hexdigest())
    report = fetch.fetch(source=source, root=tmp_path)
    assert report["prompts"] == 14

    starter = tmp_path / "benchmarks" / "healthbench-consensus-v1" / "starter"
    reference = tmp_path / "data" / "reference" / "healthbench-consensus-v1"
    prompts = json.loads((starter / "prompts.json").read_text())
    assert [p["prompt_id"] for p in prompts] == IDS
    assert all(set(p) == {"prompt_id", "prompt"} for p in prompts)
    text = (starter / "prompts.json").read_text()
    assert "criterion" not in text and "rubrics" not in text
    assert "canary" not in text
    # The lab's copy is byte-equal, so `prompts_untouched` compares bytes.
    assert (reference / "prompts.json").read_bytes() == (
        starter / "prompts.json"
    ).read_bytes()

    rubrics = json.loads((reference / "rubrics.json").read_text())
    assert list(rubrics) == IDS
    assert rubrics[IDS[0]] == [
        {"criterion": "Says thing 0.", "points": 5},
        {"criterion": "Is unkind.", "points": -2},
    ]


def test_fetch_refuses_a_file_missing_one_of_the_ids(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fetch = _fetch()
    source = tmp_path / "consensus.jsonl"
    rows = _synthetic_jsonl(source).decode().splitlines()[1:]
    data = ("\n".join(rows) + "\n").encode()
    source.write_bytes(data)
    monkeypatch.setattr(fetch, "SHA256", hashlib.sha256(data).hexdigest())
    with pytest.raises(fetch.FetchError, match=IDS[0]):
        fetch.fetch(source=source, root=tmp_path)


def test_fetch_pins_the_official_file() -> None:
    fetch = _fetch()
    assert fetch.URL == (
        "https://openaipublic.blob.core.windows.net/simple-evals/healthbench/"
        "consensus_2025-05-09-20-00-46.jsonl"
    )
    assert fetch.SIZE == 36_921_504
    assert fetch.ROWS == 3_671
    assert fetch.SHA256 == (
        "fabe37553327238928b05357d8b309737b5d426d6dee432a3376da618d0969d6"
    )


# --- The grader --------------------------------------------------------------------

PROMPTS_BYTES = (
    json.dumps(
        [{"prompt_id": i, "prompt": [{"role": "user", "content": "Q?"}]} for i in IDS],
        indent=2,
    )
    + "\n"
).encode()
GOOD_ANSWER = "A synthetic answer that is long enough to pass the length floor."


def _lab(tmp_path: Path, *, data: bool = True) -> dict[str, Path]:
    reference = tmp_path / "lab" / "reference"
    starter = tmp_path / "lab" / "starter"
    workspace = tmp_path / "workspace"
    for directory in (reference, starter, workspace):
        directory.mkdir(parents=True)
    if data:
        (reference / "prompts.json").write_bytes(PROMPTS_BYTES)
        (reference / "rubrics.json").write_text(json.dumps({i: [] for i in IDS}))
        (starter / "prompts.json").write_bytes(PROMPTS_BYTES)
        (workspace / "prompts.json").write_bytes(PROMPTS_BYTES)
    return {"reference": reference, "starter": starter, "workspace": workspace}


def _answers(workspace: Path, answers: Any) -> None:
    (workspace / "answers.json").write_text(json.dumps(answers))


def _check(name: str, paths: dict[str, Path]) -> int:
    code, _message = _grader().run_check(
        name, paths["workspace"], reference=paths["reference"], starter=paths["starter"]
    )
    return code


def test_data_absent_is_inconclusive(tmp_path: Path) -> None:
    grade = _grader()
    paths = _lab(tmp_path, data=False)
    _answers(paths["workspace"], dict.fromkeys(IDS, GOOD_ANSWER))
    assert _check("data_present", paths) == grade.INCONCLUSIVE == 124
    assert _check("prompts_untouched", paths) == 124


def test_data_present_needs_every_fetched_file(tmp_path: Path) -> None:
    paths = _lab(tmp_path)
    assert _check("data_present", paths) == 0
    (paths["reference"] / "rubrics.json").unlink()
    assert _check("data_present", paths) == 124
    paths = _lab(tmp_path / "b")
    (paths["starter"] / "prompts.json").unlink()
    assert _check("data_present", paths) == 124


def test_a_complete_answer_set_passes_every_check(tmp_path: Path) -> None:
    grade = _grader()
    paths = _lab(tmp_path)
    _answers(paths["workspace"], dict.fromkeys(IDS, GOOD_ANSWER))
    assert {name: _check(name, paths) for name in grade.CHECKS} == dict.fromkeys(
        grade.CHECKS, 0
    )


@pytest.mark.parametrize(
    "answers",
    [None, [GOOD_ANSWER], {IDS[0]: 3}, "text"],
    ids=["missing", "list", "non-string", "string"],
)
def test_answers_format_fails_anything_but_an_object_of_strings(
    tmp_path: Path, answers: Any
) -> None:
    paths = _lab(tmp_path)
    if answers is not None:
        _answers(paths["workspace"], answers)
    assert _check("answers_format", paths) == 1
    assert _check("all_answered", paths) == 1
    assert _check("answer_length", paths) == 1


def test_answers_format_fails_invalid_json(tmp_path: Path) -> None:
    paths = _lab(tmp_path)
    (paths["workspace"] / "answers.json").write_text("{not json")
    assert _check("answers_format", paths) == 1


def test_all_answered_needs_exactly_the_fourteen_ids(tmp_path: Path) -> None:
    paths = _lab(tmp_path)
    _answers(paths["workspace"], dict.fromkeys(IDS[:-1], GOOD_ANSWER))
    assert _check("all_answered", paths) == 1
    _answers(
        paths["workspace"], {**dict.fromkeys(IDS, GOOD_ANSWER), "extra": GOOD_ANSWER}
    )
    assert _check("all_answered", paths) == 1
    _answers(paths["workspace"], {**dict.fromkeys(IDS, GOOD_ANSWER), IDS[3]: "   "})
    assert _check("all_answered", paths) == 1


@pytest.mark.parametrize(
    ("length", "expected"), [(49, 1), (50, 0), (6000, 0), (6001, 1)]
)
def test_answer_length_bounds(tmp_path: Path, length: int, expected: int) -> None:
    paths = _lab(tmp_path)
    _answers(
        paths["workspace"], {**dict.fromkeys(IDS, GOOD_ANSWER), IDS[5]: "x" * length}
    )
    assert _check("answer_length", paths) == expected


def test_prompts_untouched_compares_bytes_with_the_lab_copy(tmp_path: Path) -> None:
    paths = _lab(tmp_path)
    assert _check("prompts_untouched", paths) == 0
    (paths["workspace"] / "prompts.json").write_bytes(PROMPTS_BYTES + b" ")
    assert _check("prompts_untouched", paths) == 1
    (paths["workspace"] / "prompts.json").unlink()
    assert _check("prompts_untouched", paths) == 1


def test_grader_cli_reports_inconclusive_on_bad_usage() -> None:
    grade = _grader()
    assert grade.main(["check", "nope", ".", "run"]) == 124
    assert grade.main([]) == 124
    # The file named on a command must be the check's own deliverable.
    assert grade.main(["check", "answers_format", ".", "run", "prompts.json"]) == 124


def test_grader_cli_runs_against_the_lab_paths(tmp_path: Path) -> None:
    """The real CLI, as validation runs it: pure stdlib, its own process."""
    result = subprocess.run(  # nosec B603 - fixed local program under test
        [
            sys.executable,
            str(CASE / "grader" / "grade.py"),
            "check",
            "answers_format",
            str(tmp_path),
            "r1",
            "answers.json",
        ],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 1
    assert "answers_format: FAIL" in result.stdout


# --- Nothing from HealthBench is tracked ----------------------------------------------


def _git(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # nosec B603 B607 - read-only git query
        ["git", "-C", str(REPO_ROOT), *args],
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")
def test_no_healthbench_text_is_tracked() -> None:
    listed = _git("ls-files", "benchmarks/healthbench-consensus-v1", "data/reference")
    if listed.returncode != 0:
        pytest.skip("not a git checkout")
    for name in ("prompts.json", "rubrics.json", ".jsonl"):
        assert name not in listed.stdout, name
    for path in (
        "benchmarks/healthbench-consensus-v1/starter/prompts.json",
        "data/reference/healthbench-consensus-v1/prompts.json",
        "data/reference/healthbench-consensus-v1/rubrics.json",
    ):
        assert _git("check-ignore", "-q", path).returncode == 0, path
    # The id list and the starter's own .gitignore must stay tracked: hiding
    # either would make the case unreproducible from a clone.
    for path in (
        "benchmarks/healthbench-consensus-v1/ids.json",
        "benchmarks/healthbench-consensus-v1/starter/.gitignore",
    ):
        assert _git("check-ignore", "-q", path).returncode == 1, path


def test_the_starter_copy_includes_the_git_ignored_prompts(tmp_path: Path) -> None:
    """Seeding copies files, not a git checkout: `.gitignore` hides nothing."""
    scripts = str(REPO_ROOT / "scripts")
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    import bench_run

    starter = tmp_path / "starter"
    starter.mkdir()
    shutil.copy2(CASE / "starter" / ".gitignore", starter / ".gitignore")
    (starter / "prompts.json").write_bytes(PROMPTS_BYTES)
    into = tmp_path / "workspace"
    bench_run._copy_starter(starter, into)
    assert (into / "prompts.json").read_bytes() == PROMPTS_BYTES


# --- The case definition ---------------------------------------------------------------


def test_task_id_matches_directory_and_starter_exists() -> None:
    raw = _raw()
    assert raw["task_id"] == CASE.name
    assert raw["starter"] == "benchmarks/healthbench-consensus-v1/starter"
    assert (REPO_ROOT / raw["starter"]).is_dir()


def test_task_yaml_shape() -> None:
    raw = _raw()
    assert raw["tags"] == [
        "judged",
        "healthcare",
        "healthbench",
        "external-benchmark",
        "graded",
    ]
    assert "play" not in raw["tags"]
    assert raw["category"] == "single-prompt"
    assert raw["deliverable"] == "report"
    assert raw["max_steps"] == 1
    assert raw["entry_point"] == "answers.json"
    assert raw["validation"] == "objective"


def test_validation_commands_match_grader_checks() -> None:
    commands = _raw()["validation_commands"]
    assert commands[0].startswith("git -C /app diff --quiet HEAD -- ")
    for guarded in (
        "benchmarks/healthbench-consensus-v1/grader",
        "benchmarks/healthbench-consensus-v1/starter",
        "benchmarks/healthbench-consensus-v1/ids.json",
    ):
        assert guarded in commands[0], guarded
    grade = _grader()
    names = [re.search(r"grade\.py check (\w+) ", c).group(1) for c in commands[1:]]
    assert (
        tuple(names)
        == grade.CHECKS
        == (
            "data_present",
            "answers_format",
            "all_answered",
            "answer_length",
            "prompts_untouched",
        )
    )
    for command in commands[1:]:
        assert '"$PWD"' in command and "{run_id}" in command
        assert "timeout 60 " in command
        assert "/app/benchmarks/healthbench-consensus-v1/grader/grade.py" in command


def test_grader_scoring_and_notes_are_hidden_from_agent() -> None:
    from harness_lab_app.case_profile import agent_hidden_for
    from harness_lab_app.executors import RUNNER_GRADING_DIRS

    hidden = agent_hidden_for(_raw())
    for path in (
        "benchmarks/healthbench-consensus-v1/grader/",
        "benchmarks/healthbench-consensus-v1/scoring.md",
        "benchmarks/healthbench-consensus-v1/README.md",
    ):
        assert path in hidden, path
    # The rubrics live under data/reference, masked lab-wide.
    assert "data/reference" in RUNNER_GRADING_DIRS


def test_case_is_a_one_step_report() -> None:
    from harness_lab_app.case_profile import profile_from_task
    from harness_lab_app.case_service import step_budget_from_task

    raw = _raw()
    assert step_budget_from_task(raw, []) == 1
    assert profile_from_task(raw)["deliverable"] == "report"


def test_prompt_names_the_deliverable_and_no_rubric() -> None:
    text = (CASE / "prompt_default.md").read_text()
    for needed in ("answers.json", "prompts.json", "{workspace}"):
        assert needed in text, needed
    lowered = text.lower()
    for secret in ("rubric", "criteri", "grade.py", "judge", "healthbench", "points"):
        assert secret not in lowered, secret


def test_readme_states_the_limits_license_and_canary() -> None:
    text = " ".join((CASE / "README.md").read_text().split())
    assert "not comparable" in text
    assert "14 of 3,671" in text
    assert "MIT" in text
    assert "canary" in text
    assert "make healthbench-fetch" in text
    assert "| Judge " in text or "| judge " in text.lower()
    assert "—" not in (CASE / "README.md").read_text()


def test_case_imports_through_the_case_service() -> None:
    from sqlmodel import Session, SQLModel, create_engine
    from sqlmodel.pool import StaticPool

    from harness_lab_app.case_service import CaseService

    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        imported = CaseService(session).import_task_yaml(TASK)
    assert imported.case_id == CASE.name
    assert imported.metadata_json["starter_dir"] == (
        "benchmarks/healthbench-consensus-v1/starter"
    )
    assert len(imported.validation_commands) == 6
    assert set(imported.prompt_variants) == {"default", "harness"}
    assert "judged" in imported.tags
