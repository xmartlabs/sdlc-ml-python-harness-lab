"""The interview language is part of the arm (ADR-0105).

A healthtech interview case can run in more than one language: its
``task.yaml`` maps each language to the starter the workspace is seeded from,
the run picks one (``case_language``), and the grader reads the resolved
language from ``case_spec.json`` to pick the persona. Colloquial Rioplatense
Spanish is part of what t2/t3 measure, so an English run is a different
measurement: the language is locked and hashed like ``executor_effort``.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from sqlalchemy import text
from sqlmodel import Session, SQLModel, create_engine

from harness_lab_app import (
    db as db_module,
    tasks,
)
from harness_lab_app.case_language import (
    CaseLanguageError,
    language_codes,
    resolve_language,
)
from harness_lab_app.case_service import CaseService
from harness_lab_app.experiment_service import (
    CONDITION_FIELDS,
    ExperimentDesignError,
    ExperimentError,
    ExperimentService,
    validate_design,
)
from harness_lab_app.models import (
    Case,
    CaseType,
    ConditionRole,
    ExperimentMode,
    Run,
    RunConfig,
)
from harness_lab_app.provenance import compute_condition_hash
from harness_lab_app.run_service import (
    RunPreflightError,
    RunService,
    _preflight_key,
    _resume_config,
)
from harness_lab_app.schemas import (
    ExperimentConditionCreate,
    ExperimentCreate,
    RunConfigCreate,
    RunCreate,
)

_SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

import bench_run  # noqa: E402

PAIRS = [
    ["es", "benchmarks/talk-v1/starter"],
    ["en", "benchmarks/talk-v1/starter-en"],
]


def _session() -> Session:
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(engine)
    return Session(engine)


def _case(case_id: str = "talk-v1", languages: list | None = None) -> Case:
    meta: dict = {"starter_dir": "benchmarks/talk-v1/starter"}
    if languages is not None:
        meta["languages"] = languages
    return Case(
        case_id=case_id,
        name=case_id,
        type=CaseType.single_prompt,
        prompt_variants={"default": "Interview the patient."},
        max_steps=1,
        metadata_json=meta,
    )


def _config(**over) -> RunConfigCreate:
    base = {
        "case_id": "talk-v1",
        "prompt_variant": "default",
        "harness": "claude",
        "executor_model": "claude-opus-5-5",
        "dry_run": True,
    }
    return RunConfigCreate(**{**base, **over})


# --------------------------------------------------------------------------
# task.yaml → Case.metadata_json["languages"]
# --------------------------------------------------------------------------


def _write_task(root: Path, **fields) -> Path:
    case_dir = root / "benchmarks" / "talk-v1"
    case_dir.mkdir(parents=True, exist_ok=True)
    raw = {
        "task_id": "talk-v1",
        "starter": "benchmarks/talk-v1/starter",
        "prompts": {"default": "benchmarks/talk-v1/prompt_default.md"},
        **fields,
    }
    raw = {key: value for key, value in raw.items() if value is not None}
    task = case_dir / "task.yaml"
    task.write_text(yaml.safe_dump(raw, sort_keys=False))
    return task


@pytest.fixture
def lab(tmp_path, monkeypatch) -> Path:
    settings = SimpleNamespace(repo_root=tmp_path)
    monkeypatch.setattr("harness_lab_app.case_service.get_settings", lambda: settings)
    return tmp_path


@pytest.mark.parametrize(
    "mapping",
    [
        {"es": "benchmarks/talk-v1/starter", "en": "benchmarks/talk-v1/starter-en"},
        {"en": "benchmarks/talk-v1/starter", "es": "benchmarks/talk-v1/starter-es"},
    ],
)
def test_import_stores_the_languages_in_file_order(lab, mapping):
    """A list of pairs, so the default (the first) survives the JSON column."""
    task = _write_task(lab, languages=mapping)
    with _session() as session:
        case = CaseService(session).import_task_yaml(task)
    assert case.metadata_json["languages"] == [list(item) for item in mapping.items()]
    assert language_codes(case) == list(mapping)


def test_a_case_without_languages_stores_none(lab):
    task = _write_task(lab)
    with _session() as session:
        case = CaseService(session).import_task_yaml(task)
    assert "languages" not in case.metadata_json
    assert language_codes(case) == []


@pytest.mark.parametrize(
    ("fields", "match"),
    [
        ({"languages": {"es": "benchmarks/talk-v1/starter"}}, "at least 2"),
        ({"languages": ["es", "en"]}, "mapping"),
        (
            {
                "languages": {
                    "ES": "benchmarks/talk-v1/starter",
                    "en": "benchmarks/talk-v1/starter-en",
                }
            },
            "language code",
        ),
        (
            {
                "languages": {
                    "es": "benchmarks/talk-v1/starter",
                    "spa": "benchmarks/talk-v1/starter-es",
                }
            },
            "language code",
        ),
        (
            {
                "languages": {
                    "es": "benchmarks/talk-v1/starter",
                    "en": "src/harness_lab_app",
                }
            },
            "benchmarks/",
        ),
        (
            {
                "languages": {
                    "es": "benchmarks/talk-v1/starter",
                    "en": "benchmarks/../etc",
                }
            },
            "benchmarks/",
        ),
        (
            {
                "languages": {
                    "es": "benchmarks/talk-v1/starter",
                    "en": "/abs/benchmarks/x",
                }
            },
            "benchmarks/",
        ),
        (
            {
                "languages": {
                    "en": "benchmarks/talk-v1/starter-en",
                    "es": "benchmarks/talk-v1/starter",
                }
            },
            "starter",
        ),
        (
            {
                "starter": None,
                "languages": {
                    "es": "benchmarks/talk-v1/starter",
                    "en": "benchmarks/talk-v1/starter-en",
                },
            },
            "starter",
        ),
    ],
)
def test_a_bad_mapping_is_an_import_error(lab, fields, match):
    task = _write_task(lab, **fields)
    with _session() as session, pytest.raises(ValueError, match=match):
        CaseService(session).import_task_yaml(task)


def test_reseeding_refreshes_the_languages_and_drops_them_with_the_yaml(lab):
    task = _write_task(lab)
    with _session() as session:
        service = CaseService(session)
        case = service.import_task_yaml(task)
        assert "languages" not in case.metadata_json

        _write_task(
            lab,
            languages={
                "es": "benchmarks/talk-v1/starter",
                "en": "benchmarks/talk-v1/starter-en",
            },
        )
        service.seed_benchmark_cases()
        session.refresh(case)
        assert case.metadata_json["languages"] == PAIRS

        _write_task(lab)
        service.seed_benchmark_cases()
        session.refresh(case)
        assert "languages" not in case.metadata_json
        # Only the language key goes; the starter stays authored.
        assert case.metadata_json["starter_dir"] == "benchmarks/talk-v1/starter"


def test_reseeding_refuses_a_bad_mapping(lab):
    task = _write_task(lab)
    with _session() as session:
        service = CaseService(session)
        service.import_task_yaml(task)
        _write_task(lab, languages={"es": "benchmarks/talk-v1/starter"})
        with pytest.raises(ValueError, match="at least 2"):
            service.seed_benchmark_cases()


# --------------------------------------------------------------------------
# Resolution
# --------------------------------------------------------------------------


def test_resolution_picks_the_default_the_choice_or_nothing():
    case = _case(languages=PAIRS)
    assert resolve_language(case, "") == ("es", "benchmarks/talk-v1/starter")
    assert resolve_language(case, "en") == ("en", "benchmarks/talk-v1/starter-en")
    assert resolve_language(_case(), "") == ("", "")
    with pytest.raises(CaseLanguageError, match="one language"):
        resolve_language(_case(), "en")
    with pytest.raises(CaseLanguageError, match="offers: es, en"):
        resolve_language(case, "fr")


def test_a_malformed_stored_mapping_reads_as_no_languages():
    """The column is editable JSON; a broken value must not become a language."""
    assert language_codes(_case(languages="es,en")) == []
    assert language_codes(_case(languages=[["es"], "en"])) == []


# --------------------------------------------------------------------------
# RunService refuses what the case cannot run
# --------------------------------------------------------------------------


def test_create_run_refuses_a_language_on_a_case_without_languages():
    with _session() as session:
        session.add(_case())
        session.commit()
        with pytest.raises(RunPreflightError, match="one language"):
            RunService(session).create_run(
                RunCreate(run_id="l-1", config=_config(case_language="en"))
            )


def test_create_run_refuses_a_language_the_case_does_not_offer():
    with _session() as session:
        session.add(_case(languages=PAIRS))
        session.commit()
        with pytest.raises(RunPreflightError, match="offers: es, en"):
            RunService(session).create_run(
                RunCreate(run_id="l-2", config=_config(case_language="fr"))
            )


def test_create_run_stores_the_language_as_given():
    """The default spelled out is stored as such: not normalised to ""."""
    with _session() as session:
        session.add(_case(languages=PAIRS))
        session.commit()
        service = RunService(session)
        explicit = service.create_run(
            RunCreate(run_id="l-3", config=_config(case_language="es"))
        )
        implicit = service.create_run(RunCreate(run_id="l-4", config=_config()))
        assert service.get_run_config(explicit.run_config_id).case_language == "es"
        assert service.get_run_config(implicit.run_config_id).case_language == ""


def test_preflight_key_distinguishes_languages_and_their_case():
    assert _preflight_key(_config(case_language="es")) != _preflight_key(
        _config(case_language="en")
    )
    # The answer depends on the case once a language is asked for.
    assert _preflight_key(_config(case_language="en")) != _preflight_key(
        _config(case_language="en", case_id="other-v1")
    )


def test_retry_clone_and_continuation_carry_the_language(monkeypatch):
    with _session() as session:
        session.add(_case(languages=PAIRS))
        session.commit()
        service = RunService(session)
        run = service.create_run(
            RunCreate(run_id="l-5", config=_config(case_language="en"))
        )
        stored = service.get_run_config(run.run_config_id)
        assert _resume_config(stored).case_language == "en"
        clone = service.clone_run(run.run_id)
        assert service.get_run_config(clone.run_config_id).case_language == "en"

        from harness_lab_app import run_service as run_service_module

        run.state = run_service_module.RunState.completed
        session.add(run)
        session.commit()
        monkeypatch.setattr(
            run_service_module, "continuation_source_dir", lambda _run_id: Path("/x")
        )
        child = service.continue_run(run.run_id, "Ask about sleep.")
        assert service.get_run_config(child.run_config_id).case_language == "en"
        assert tasks._config_payload(session, child).case_language == "en"


# --------------------------------------------------------------------------
# case_spec.json: the language, and the starter of that language
# --------------------------------------------------------------------------


def _spec(session, tmp_path, monkeypatch, run_id: str, **kwargs) -> dict:
    runs_dir = tmp_path / "runs"
    monkeypatch.setattr(
        tasks,
        "get_settings",
        lambda: SimpleNamespace(data_runs_dir=runs_dir, repo_root=tmp_path),
    )
    tasks._write_case_spec(session, run_id, "talk-v1", "default", **kwargs)
    return json.loads((runs_dir / run_id / "case_spec.json").read_text())


def test_the_spec_carries_the_chosen_language_and_its_starter(tmp_path, monkeypatch):
    with _session() as session:
        session.add(_case(languages=PAIRS))
        session.commit()
        chosen = _spec(session, tmp_path, monkeypatch, "r-en", case_language="en")
        default = _spec(session, tmp_path, monkeypatch, "r-def")
    # Written to data/runs/<run_id>/, where the grader reads `language`.
    assert chosen["language"] == "en"
    assert chosen["starter_dir"] == "benchmarks/talk-v1/starter-en"
    assert default["language"] == "es"
    assert default["starter_dir"] == "benchmarks/talk-v1/starter"


def test_a_case_without_languages_keeps_its_spec_unchanged(tmp_path, monkeypatch):
    """No `language` key at all: the spec is hashed as the run's case, and a
    key every other case gained would re-bin every arm in the lab."""
    with _session() as session:
        session.add(_case())
        session.commit()
        spec = _spec(session, tmp_path, monkeypatch, "r-none")
    assert "language" not in spec
    assert spec["starter_dir"] == "benchmarks/talk-v1/starter"


def test_the_spec_refuses_a_language_the_case_no_longer_offers(tmp_path, monkeypatch):
    """Created when the case offered it, run after its task.yaml dropped it:
    fail the run rather than interview in a language nobody chose."""
    with _session() as session:
        session.add(_case())
        session.commit()
        with pytest.raises(CaseLanguageError):
            _spec(session, tmp_path, monkeypatch, "r-gone", case_language="en")


def test_the_diff_is_taken_against_the_languages_own_starter(tmp_path, monkeypatch):
    """bench_run seeds from the spec's starter_dir and diffs against the same
    spec, so a run in English is not charged with the English starter files."""
    lab = tmp_path / "lab"
    for name, body in (("starter", "hola"), ("starter-en", "hello")):
        starter = lab / "benchmarks" / "talk-v1" / name
        starter.mkdir(parents=True)
        (starter / "patient.txt").write_text(f"{body}\n")
    with _session() as session:
        session.add(_case(languages=PAIRS))
        session.commit()
        spec = _spec(session, lab, monkeypatch, "r-diff", case_language="en")
    monkeypatch.setattr(bench_run, "REPO_ROOT", lab)
    out_dir = lab / "runs" / "r-diff"
    assert (
        bench_run.starter_source(spec)
        == (lab / "benchmarks" / "talk-v1" / "starter-en").resolve()
    )
    dest = out_dir / "workspace"
    assert bench_run.seed_workspace(dest, spec) == 1
    (dest / "form.json").write_text("{}\n")

    bench_run.write_diff_patch(out_dir, dest)
    patch = (out_dir / "diff.patch").read_text()

    assert "form.json" in patch
    assert "patient.txt" not in patch


def test_bench_run_reads_the_resolved_language_from_the_spec():
    assert bench_run.spec_language({"language": "en"}) == "en"
    assert bench_run.spec_language({}) == ""
    assert bench_run.spec_language(None) == ""
    assert bench_run.spec_language({"language": 3}) == ""


# --------------------------------------------------------------------------
# The language is part of the arm
# --------------------------------------------------------------------------


def test_condition_hash_is_unchanged_without_a_language_and_flips_with_it():
    model = {"executor_model": "claude-opus-5-5", "planner_model": None}
    base = compute_condition_hash("h", model, "p", "c")
    assert compute_condition_hash("h", model, "p", "c", case_language="") == base
    es = compute_condition_hash("h", model, "p", "c", case_language="es")
    en = compute_condition_hash("h", model, "p", "c", case_language="en")
    assert len({base, es, en}) == 3


def test_an_experiment_may_hold_or_vary_the_language():
    assert "case_language" in CONDITION_FIELDS


def test_a_harness_evaluation_may_not_also_vary_the_language():
    conditions = [
        {
            "label": "full",
            "role": ConditionRole.control,
            "overrides": {"skills_disabled": [], "case_language": "es"},
        },
        {
            "label": "ablated",
            "role": ConditionRole.treatment,
            "overrides": {"skills_disabled": ["x"], "case_language": "en"},
        },
    ]
    with pytest.raises(ExperimentDesignError, match="case_language"):
        validate_design(ExperimentMode.harness_evaluation, conditions)


def _language_design(service: ExperimentService, experiment_id: str) -> None:
    service.create_experiment(
        ExperimentCreate(
            experiment_id=experiment_id,
            name="Language lock",
            question="Does ablating x change the interview?",
            mode=ExperimentMode.harness_evaluation,
            case_ids=["talk-v1"],
            repetitions=1,
            conditions=[
                ExperimentConditionCreate(
                    label="baseline", role=ConditionRole.control, overrides={}
                ),
                ExperimentConditionCreate(
                    label="ablated",
                    role=ConditionRole.treatment,
                    overrides={"skills_disabled": ["brainstorm_quick"]},
                ),
            ],
        )
    )


def test_relaunching_in_another_language_is_refused(session):
    session.add(_case(languages=PAIRS))
    session.commit()
    service = ExperimentService(session)
    _language_design(service, "langlock")
    base = {"executor_model": "stub-executor", "max_steps": 1, "dry_run": False}
    service.launch(
        "langlock",
        RunConfigCreate(
            **{
                **_config().model_dump(),
                **base,
                "harness": "opencode",
                "case_language": "en",
            }
        ),
    )
    with pytest.raises(ExperimentError, match="case_language"):
        service.launch(
            "langlock",
            RunConfigCreate(
                **{
                    **_config().model_dump(),
                    **base,
                    "harness": "opencode",
                    "case_language": "es",
                }
            ),
        )
    assert service.launch_config("langlock")["case_language"] == "en"


def test_a_model_comparison_may_pin_the_language_in_every_arm():
    from harness_lab_app.model_comparison import model_comparison_shape_errors

    arms = [
        (
            label,
            "treatment",
            {"harness": "claude", "executor_model": model, "case_language": "en"},
        )
        for label, model in (
            ("opus", "claude-opus-5-5"),
            ("sonnet", "claude-sonnet-5-5"),
        )
    ]
    assert model_comparison_shape_errors("subject_validation", arms) == []


def test_the_harness_ladder_pins_the_language_in_every_arm():
    from harness_lab_app.harness_levels import ladder_designs

    designs = ladder_designs(
        case_id="talk-v1",
        model="claude-opus-5-5",
        harness="claude",
        levels=["bare", "minimal", "full"],
        reps=1,
        minimal_disabled=["x"],
        case_language="en",
    )
    for design in designs:
        for condition in design.conditions:
            assert condition.overrides["case_language"] == "en"
    plain = ladder_designs(
        case_id="talk-v1",
        model="claude-opus-5-5",
        harness="claude",
        levels=["minimal", "full"],
        reps=1,
        minimal_disabled=["x"],
    )
    assert all("case_language" not in c.overrides for c in plain[0].conditions)


# --------------------------------------------------------------------------
# API: what the browser reads
# --------------------------------------------------------------------------


def _endpoint(path: str, method: str = "GET"):
    from harness_lab_app.api import create_app

    for route in create_app().router.routes:
        if getattr(route, "path", None) == path and method in getattr(
            route, "methods", set()
        ):
            return route.endpoint
    raise AssertionError(f"Route not found: {method} {path}")


def test_the_cases_api_lists_the_language_codes_default_first(session):
    session.add(_case(languages=[PAIRS[1], PAIRS[0]]))
    session.add(_case("plain-v1"))
    session.commit()
    rows = {
        row["case_id"]: row
        for row in _endpoint("/api/cases")(origin_target_id="", session=session)
    }
    assert rows["talk-v1"]["languages"] == ["en", "es"]
    assert rows["plain-v1"]["languages"] == []
    one = _endpoint("/api/cases/{case_id}")("talk-v1", session=session)
    assert one["languages"] == ["en", "es"]
    assert one["case_id"] == "talk-v1"


def test_the_run_context_names_the_language_asked_and_resolved(session):
    session.add(_case(languages=PAIRS))
    for run_id, language in (("ctx-1", ""), ("ctx-2", "en")):
        row = RunConfig(
            case_id="talk-v1", prompt_variant="default", case_language=language
        )
        session.add(row)
        session.commit()
        session.refresh(row)
        session.add(Run(run_id=run_id, run_config_id=row.id or 0))
    session.commit()
    context = _endpoint("/api/runs/{run_id}/context")
    default = context("ctx-1", session)
    english = context("ctx-2", session)
    assert (default["case_language"], default["language"]) == ("", "es")
    assert (english["case_language"], english["language"]) == ("en", "en")


# --------------------------------------------------------------------------
# Historical rows
# --------------------------------------------------------------------------


def test_migration_backfills_the_default_language(tmp_path, monkeypatch):
    from tests.harness_lab_app.test_db_migrations import _legacy_runconfig_engine

    engine = _legacy_runconfig_engine(tmp_path)
    SQLModel.metadata.create_all(engine)
    monkeypatch.setattr(db_module, "engine", engine)
    monkeypatch.setattr(
        db_module,
        "get_settings",
        lambda: SimpleNamespace(database_url=f"sqlite:///{tmp_path}/targets.db"),
    )

    db_module._apply_sqlite_compat_migrations()
    db_module._apply_sqlite_compat_migrations()  # idempotent

    with engine.begin() as connection:
        language = connection.execute(
            text("SELECT case_language FROM runconfig")
        ).scalar()
    # Every historical run ran in its case's one language; "" says exactly that.
    assert language == ""
