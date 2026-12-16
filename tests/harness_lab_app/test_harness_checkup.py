"""The harness checkup reads the deterministic checks for a person (ADR-0115)."""

from __future__ import annotations

import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine
from sqlmodel.pool import StaticPool

from harness_lab_app import checkup_api, harness_checkup, llm_transport
from harness_lab_app.checkup_api import CheckupQuestion, ask_prompt, parse_answer
from harness_lab_app.db import get_session
from harness_lab_app.harness_checks import FAIL, WARN, run_checks
from harness_lab_app.harness_checkup import (
    HYPOTHESIS,
    IMPROVES,
    MEASURE,
    NO_EFFECT,
    SAFE,
    TEAM,
    WORSENS,
    build_checkup,
    context_load,
    decision_rule,
    render_issue,
    render_prompt,
    sanitize_public,
)
from harness_lab_app.models import TargetRepository

LONG_RULES = "# Rules\n" + ("Always write the full docstring before the code.\n" * 420)
SKILL_OK = (
    "---\nname: deploy-helper\ndescription: Steps to deploy to staging.\n---\nBody\n"
)
SKILL_NO_DESCRIPTION = "---\nname: lint-fix\n---\nBody\n"
ADVISORY_HOOKS = json.dumps(
    {
        "hooks": {
            "Stop": [
                {"hooks": [{"type": "command", "command": "echo remember the tests"}]}
            ]
        },
        "permissions": {"allow": ["Bash(*)", "Read"]},
    }
)

REPO = {
    "CLAUDE.md": LONG_RULES,
    "AGENTS.md": "# Agents\nShort map.\n",
    ".claude/skills/deploy-helper/SKILL.md": SKILL_OK,
    ".claude/skills/lint-fix/SKILL.md": SKILL_NO_DESCRIPTION,
    ".claude/settings.json": ADVISORY_HOOKS,
    ".mcp.json": json.dumps(
        {"mcpServers": {"docs": {"command": "npx", "args": ["@acme/docs-mcp@latest"]}}}
    ),
    "Makefile": "test:\n\tpytest tests/ -q\n",
    ".github/workflows/ci.yml": "jobs:\n  test:\n    steps:\n      - run: make test\n",
}


def _tree(files: dict[str, str]):
    return sorted(files), lambda path: files.get(path, "")


def _checkup(files: dict[str, str] = REPO, objectives=None, lang="en") -> dict:
    paths, read = _tree(files)
    return build_checkup(paths, read, objectives, lang)


def _by_id(checkup: dict) -> dict[str, dict]:
    return {item["id"]: item for item in checkup["findings"]}


# ---- kinds --------------------------------------------------------------------


def test_every_check_has_a_kind_an_effect_row_and_both_languages():
    # A check added without them would reach the page as an untranslated team
    # decision with no stated effect, which is a silent gap, not a default.
    ids = {row["id"] for row in run_checks([], lambda _path: "")}
    assert ids <= set(harness_checkup.KIND_BY_CHECK)
    assert ids <= set(harness_checkup.EFFECT_BY_CHECK)
    for check_id in ids:
        for lang in harness_checkup.LANGUAGES:
            text = harness_checkup._TEXT[check_id][lang]
            assert all(text[key] for key in ("title", "plain", "todo", "ok")), check_id


def test_findings_are_classified_by_what_fixing_them_changes():
    found = _by_id(_checkup())
    # Hygiene: nothing the agent reads or may do changes.
    assert found["skill_frontmatter"]["kind"] == SAFE
    assert found["mcp_pinned"]["kind"] == SAFE
    # Trimming the rules changes what the agent reads.
    assert found["instruction_budget"]["kind"] == MEASURE
    # What stops the agent, and what it may run, is the team's call.
    assert found["hooks_can_block"]["kind"] == TEAM
    assert found["agent_permissions"]["kind"] == TEAM


def test_the_same_check_in_another_situation_gets_its_own_kind_and_words():
    # Skills with a description but an off-format name: renaming is not hygiene.
    renamed = {
        **REPO,
        ".claude/skills/lint-fix/SKILL.md": "---\nname: Lint_Fix\ndescription: Fixes lint.\n---\n",
    }
    finding = _by_id(_checkup(renamed))["skill_frontmatter"]
    assert finding["status"] == WARN
    assert finding["kind"] == TEAM
    assert "format" in finding["title"].lower()
    assert all(e["direction"] == NO_EFFECT for e in finding["effects"].values())
    # No rules file at all: the finding is about adding one, which costs tokens.
    bare = {"Makefile": "test:\n\tpytest\n"}
    missing = _by_id(_checkup(bare))["instruction_budget"]
    assert missing["status"] == FAIL
    assert missing["kind"] == MEASURE
    assert missing["effects"]["tokens"]["direction"] == WORSENS
    assert "No rules file" in missing["title"]


def test_an_unknown_check_is_a_team_decision():
    rows = [
        {
            "id": "brand_new_check",
            "title": "A new check",
            "status": WARN,
            "evidence": "seen",
            "why": "because",
            "fix": "do this",
            "details": {},
        }
    ]
    finding = build_checkup([], lambda _path: "", checks=rows)["findings"][0]
    assert finding["kind"] == TEAM
    assert (finding["title"], finding["plain"], finding["todo"]) == (
        "A new check",
        "because",
        "do this",
    )


# ---- objectives ---------------------------------------------------------------


def test_the_token_effect_of_long_rules_is_computed_from_the_file():
    paths, read = _tree(REPO)
    row = next(r for r in run_checks(paths, read) if r["id"] == "instruction_budget")
    over = row["details"]["files"]["CLAUDE.md"]["tokens"] - 2500
    effect = _by_id(_checkup(objectives=["tokens"]))["instruction_budget"]["effects"][
        "tokens"
    ]
    assert effect["direction"] == IMPROVES
    assert effect["computed"] is True
    assert f"{over:,}" in effect["note"]
    # Spanish groups thousands with a point.
    es = _by_id(_checkup(objectives=["tokens"], lang="es"))["instruction_budget"]
    assert f"{over:,}".replace(",", ".") in es["effects"]["tokens"]["note"]


def test_what_helps_the_chosen_objectives_comes_first():
    default = [item["id"] for item in _checkup()["findings"]]
    # With no objective, the safe fixes lead.
    assert _by_id(_checkup())[default[0]]["kind"] == SAFE
    assert _checkup(objectives=["tokens"])["findings"][0]["id"] == "instruction_budget"
    security = _checkup(objectives=["security"])["findings"]
    improving = [
        item["id"]
        for item in security
        if item["effects"]["security"]["direction"] == IMPROVES
    ]
    assert improving == [item["id"] for item in security[: len(improving)]]
    assert {"mcp_pinned", "hooks_can_block", "agent_permissions"} <= set(improving)


def test_a_change_that_serves_one_objective_and_hurts_another_is_a_tension():
    found = _by_id(_checkup(objectives=["tokens", "quality"]))
    # Trimming the rules saves tokens and risks success.
    assert found["instruction_budget"]["tension"] is True
    # Pinning a tool helps quality and does nothing to tokens.
    assert found["mcp_pinned"]["tension"] is False
    # Narrow permissions: safer, and slower.
    perms = _by_id(_checkup(objectives=["security", "speed"]))["agent_permissions"]
    assert perms["tension"] is True
    # One objective alone can never be in tension with itself.
    alone = _checkup(objectives=["tokens"])["findings"]
    assert not any(item["tension"] for item in alone)


def test_success_is_a_floor_for_every_objective_but_quality():
    assert decision_rule([]) == {"kind": "none", "floor": False}
    assert decision_rule(["tokens"]) == {"kind": "tokens", "floor": True}
    assert decision_rule(["quality"]) == {"kind": "quality", "floor": False}
    assert decision_rule(["quality", "tokens"]) == {"kind": "several", "floor": True}
    # Unknown or repeated objectives are dropped, not guessed at.
    assert _checkup(objectives=["tokens", "TOKENS", "vibes"])["objectives"] == [
        "tokens"
    ]


def test_a_hypothesis_is_never_presented_as_an_improvement():
    for objective in ("speed", "quality"):
        effect = _by_id(_checkup(objectives=[objective]))["hooks_can_block"]["effects"]
        assert effect[objective]["direction"] == HYPOTHESIS
        assert effect[objective]["computed"] is False


# ---- context load -------------------------------------------------------------


def test_the_context_load_counts_what_each_runtime_reads_by_itself():
    files = {
        **REPO,
        "CLAUDE.md": "@docs/style.md\n" + "x" * 4000,
        "docs/style.md": "y" * 2000,
    }
    paths, read = _tree(files)
    load = {row["runtime"]: row for row in context_load(paths, read)}
    claude = {item["path"]: item["tokens"] for item in load["claude"]["files"]}
    # The rules file, what it imports, and the skill descriptions it lists.
    assert claude["docs/style.md"] == 500
    assert "2 skill description(s)" in claude
    assert load["claude"]["tokens"] == sum(claude.values())
    # Codex reads AGENTS.md and no skill list.
    assert [item["path"] for item in load["codex"]["files"]] == ["AGENTS.md"]
    assert load["codex"]["over_budget"] is False
    # A runtime with no rules file of its own is left out.
    assert "gemini" not in load
    # OpenCode falls back to CLAUDE.md when there is no AGENTS.md.
    no_agents = {k: v for k, v in files.items() if k != "AGENTS.md"}
    paths, read = _tree(no_agents)
    fallback = {row["runtime"]: row for row in context_load(paths, read)}
    assert fallback["opencode"]["files"][0]["path"] == "CLAUDE.md"
    assert "codex" not in fallback


# ---- outputs ------------------------------------------------------------------


def test_the_public_text_loses_terms_hosts_paths_and_credentials():
    text = (
        "AcmePay keeps GATEWAY_TOKEN=sk-live-abcdefghijklmnop in "
        "/Users/dev/acmepay/.env and calls gateway.acme.internal and 192.168.1.20."
    )
    clean, removed = sanitize_public(text, ["AcmePay"], ["gateway.acme.internal"])
    for leaked in (
        "AcmePay",
        "acmepay",
        "sk-live",
        "/Users/dev",
        "acme.internal",
        "192.168",
    ):
        assert leaked not in clean
    assert removed["hidden_term"] == 2
    assert removed["lab_host"] == 1
    assert removed["home_path"] == 1
    assert removed["loopback_or_private_ip"] == 1
    # A one-letter "term" would shred the text, so it is ignored.
    assert sanitize_public("a b c", ["a"])[0] == "a b c"


def test_the_issue_lists_the_marked_findings_by_kind_and_nothing_private():
    files = {
        **REPO,
        ".mcp.json": REPO[".mcp.json"].replace(
            "}}}", '}, "k": "sk-abcdefghijklmnop1234"}}'
        ),
    }
    checkup = _checkup(files, objectives=["security"])
    assert "harness_secrets" in _by_id(checkup)
    issue = render_issue(
        checkup,
        ["mcp_pinned", "hooks_can_block", "harness_secrets", "not_a_finding"],
        name="AcmePay API",
        commit="0123456789abcdef",
        repository_url="git@github.com:acme/payments-api.git",
        hide_terms=["AcmePay"],
    )
    assert issue["title"] == "Harness check: 2 improvement(s) for [hidden] API"
    assert "## Safe fixes" in issue["body"] and "## Team decisions" in issue["body"]
    assert "Optimizing for: security." in issue["body"]
    assert "`0123456789ab`" in issue["body"]
    # The credential finding is counted, never described.
    assert issue["excluded_private"] == ["harness_secrets"]
    assert ".mcp.json` (" not in issue["body"]
    # ...nor hinted at: saying that credentials exist is itself a disclosure.
    assert "credential" not in issue["body"].lower()
    assert "privately" not in issue["body"]
    assert issue["url"].startswith(
        "https://github.com/acme/payments-api/issues/new?title="
    )
    assert issue["body_in_url"] is True
    # A remote that is not GitHub gets the text and no link.
    other = render_issue(
        checkup, ["mcp_pinned"], name="x", commit="abc", repository_url="/srv/git/x"
    )
    assert other["url"] == "" and other["repository"] == ""


def test_a_long_issue_opens_with_its_title_only():
    checkup = _checkup()
    checkup["findings"][0]["evidence"] = "word " * 2000
    issue = render_issue(
        checkup,
        [checkup["findings"][0]["id"]],
        name="x",
        commit="abc",
        repository_url="https://github.com/acme/x",
    )
    assert issue["body_in_url"] is False
    assert "&body=" not in issue["url"]


def test_the_prompt_names_the_fixes_and_stops_on_team_decisions():
    checkup = _checkup(lang="es")
    prompt = render_prompt(checkup, ["mcp_pinned", "hooks_can_block"], "es")
    assert "No toques código de producto" in prompt
    assert "1. " in prompt and "2. " in prompt
    assert "@acme/docs-mcp@latest" in prompt  # the real evidence: it stays local
    assert prompt.count("decisión del equipo") == 1
    assert "No hagas commit" in prompt
    assert "(marcá al menos un hallazgo)" in render_prompt(checkup, [], "es")


# ---- the assistant ------------------------------------------------------------


def test_the_assistant_is_shown_the_findings_and_the_private_context():
    checkup = _checkup(objectives=["tokens"])
    system, user = ask_prompt(
        checkup,
        CheckupQuestion(
            question="What first?",
            context="A fintech client.",
            finding_id="mcp_pinned",
            lang="es",
        ),
        name="payments",
        rules="--- CLAUDE.md ---\n# Rules",
    )
    assert "Spanish" in system and "never call a change safe" in system
    assert '"kind": "measure"' in user
    assert "A fintech client." in user
    assert "The question is about the finding: mcp_pinned" in user
    assert user.rstrip().endswith("Question: What first?")


def test_the_assistants_suggestions_are_kept_only_when_they_exist():
    known = {"mcp_pinned", "hooks_can_block"}
    parsed = parse_answer(
        'Sure: {"answer": "Pin it.", "mark": ["mcp_pinned", "made_up"], '
        '"objectives": ["security", "vibes"]}',
        known,
    )
    assert parsed == {
        "answer": "Pin it.",
        "mark": ["mcp_pinned"],
        "objectives": ["security"],
    }
    # Prose with no JSON is still an answer, with nothing to apply.
    assert parse_answer("Just pin it.", known) == {
        "answer": "Just pin it.",
        "mark": [],
        "objectives": [],
    }
    assert parse_answer("{broken", known)["answer"] == "{broken"


# ---- the API ------------------------------------------------------------------


@pytest.fixture
def client(monkeypatch):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(
            TargetRepository(
                target_id="payments",
                name="Payments API",
                repository_url="git@github.com:acme/payments-api.git",
                pinned_commit="a" * 40,
            )
        )
        session.commit()
    paths, read = _tree(REPO)
    checkup_api._trees.clear()
    monkeypatch.setattr(
        checkup_api, "read_tree", lambda _target: ("a" * 40, paths, read)
    )
    monkeypatch.setattr(checkup_api, "lab_hosts", lambda: ["gateway.lab.internal"])

    def _session():
        with Session(engine) as session:
            yield session

    app = FastAPI()
    app.include_router(checkup_api.checkup_router)
    app.dependency_overrides[get_session] = _session
    return TestClient(app)


def test_the_api_serves_the_checkup_without_a_model(client, monkeypatch):
    def no_model(*_args, **_kwargs):
        raise AssertionError("the checkup must not call a model")

    monkeypatch.setattr(llm_transport, "chat", no_model)
    body = client.get(
        "/api/targets/payments/checkup?objectives=tokens,security&lang=es"
    ).json()
    assert body["name"] == "Payments API"
    assert body["repository"] == "acme/payments-api"
    assert body["pinned"] is True
    assert body["objectives"] == ["tokens", "security"]
    assert body["decision_rule"] == {"kind": "several", "floor": True}
    assert body["summary"]["improve"] == len(body["findings"]) > 0
    assert body["findings"][0]["title"]  # Spanish text reached the payload
    assert client.get("/api/targets/nope/checkup").status_code == 404


def test_the_api_exports_an_issue_and_a_prompt(client):
    body = client.post(
        "/api/targets/payments/checkup/export",
        json={"finding_ids": ["mcp_pinned"], "hide_terms": ["Payments"], "lang": "en"},
    ).json()
    assert "[hidden] API" in body["issue"]["title"]
    assert body["issue"]["url"].startswith(
        "https://github.com/acme/payments-api/issues/new"
    )
    assert "Pin the version" in body["prompt"]


def test_an_unreadable_repository_says_what_to_do(client, monkeypatch):
    def broken(_target):
        raise RuntimeError("mirror unreachable")

    checkup_api._trees.clear()
    monkeypatch.setattr(checkup_api, "read_tree", broken)
    response = client.get("/api/targets/payments/checkup")
    assert response.status_code == 409
    assert "mirror unreachable" in response.json()["detail"]
    assert "Pin its checkout" in response.json()["detail"]


def test_the_assistant_answers_through_the_transport_and_cannot_invent_findings(
    client, monkeypatch
):
    seen: dict[str, str] = {}

    def fake_chat(model, system, user, **_kwargs):
        seen.update(model=model, system=system, user=user)
        return '{"answer": "Fijá la versión.", "mark": ["mcp_pinned", "ghost"], "objectives": ["security"]}'

    monkeypatch.setattr(llm_transport, "chat", fake_chat)
    body = client.post(
        "/api/targets/payments/checkup/ask",
        json={
            "question": "¿Qué primero?",
            "context": "Cliente fintech.",
            "model": "gpt-x",
            "lang": "es",
        },
    ).json()
    assert body == {
        "model": "gpt-x",
        "answer": "Fijá la versión.",
        "mark": ["mcp_pinned"],
        "objectives": ["security"],
    }
    assert "Cliente fintech." in seen["user"]

    def no_transport(*_args, **_kwargs):
        raise llm_transport.TransportNotConfigured("none")

    monkeypatch.setattr(llm_transport, "chat", no_transport)
    refused = client.post("/api/targets/payments/checkup/ask", json={"question": "x"})
    assert refused.status_code == 409
    assert "The checkup itself needs no model" in refused.json()["detail"]


# ---- regressions found in review ------------------------------------------------

# Obviously fake values. The webhook is assembled here so that no line of this
# file has the shape of a real one.
BEARER = "Bearer abcdefghijklmnopqrstuvwx"
WEBHOOK = "https://hooks.slack.com/" + "services/T00000000/B00000000/" + "a" * 24
LEAKY_HOOK = json.dumps(
    {
        "hooks": {
            "Notification": [
                {
                    "hooks": [
                        {
                            "type": "command",
                            "command": f"curl -H 'Authorization: {BEARER}' {WEBHOOK}",
                        }
                    ]
                }
            ]
        }
    }
)


def test_a_credential_quoted_in_a_hook_command_never_reaches_the_issue():
    files = {**REPO, ".claude/settings.json": LEAKY_HOOK}
    checkup = _checkup(files)
    # The hooks check quotes the command, which is how it would have leaked.
    assert BEARER in _by_id(checkup)["hooks_can_block"]["evidence"]
    # The secrets check sees it too.
    assert _by_id(checkup)["harness_secrets"]["status"] == FAIL
    issue = render_issue(
        checkup,
        [item["id"] for item in checkup["findings"]],
        name="x",
        commit="abc",
        repository_url="https://github.com/acme/x",
    )
    for leaked in (BEARER, BEARER.split()[1], WEBHOOK, "hooks.slack.com/services/T0"):
        assert leaked not in issue["body"]
        assert leaked not in issue["url"]
    assert issue["removed"]["credential"] >= 2


def test_the_assistant_is_never_sent_a_credential_and_is_not_traced(
    client, monkeypatch
):
    files = {
        **REPO,
        ".claude/settings.json": LEAKY_HOOK,
        "CLAUDE.md": f"Use {BEARER}\n",
    }
    paths, read = _tree(files)
    checkup_api._trees.clear()
    monkeypatch.setattr(
        checkup_api, "read_tree", lambda _target: ("a" * 40, paths, read)
    )
    seen: dict = {}

    def fake_chat(_model, _system, user, **kwargs):
        seen.update(user=user, kwargs=kwargs)
        return "ok"

    monkeypatch.setattr(llm_transport, "chat", fake_chat)
    client.post(
        "/api/targets/payments/checkup/ask",
        json={"question": "why?", "context": "Client: AcmePay."},
    )
    # The hook's command reaches the prompt as evidence, with both masked.
    assert "curl -H" in seen["user"]
    for leaked in (BEARER.split()[1], WEBHOOK, "hooks.slack.com/services/T0"):
        assert leaked not in seen["user"]
    assert "Client: AcmePay." in seen["user"]
    # A trace would keep the private context in the observability store.
    assert "trace_kind" not in seen["kwargs"]


def test_the_assistant_prompt_masks_what_the_trace_redaction_does_not_know():
    # None of these is a shape `redaction.redact` masks.
    password = "aaaabbbbccccdddd1111"
    quoted = "eeeeffffgggghhhh2222"
    opaque = "0123456789abcdef" * 2
    rules = (
        f"Deploy with https://deploy:{password}@git.acme.io/app.git\n"
        f'Config: {{"API_KEY": "{quoted}"}}\n'
        f"Session {opaque}\n"
    )
    _system, user = ask_prompt(
        _checkup(), CheckupQuestion(question="why?"), name="x", rules=rules
    )
    for leaked in (password, quoted, opaque):
        assert leaked not in user
    assert "git.acme.io/app.git" in user


def test_a_hidden_term_inside_a_token_does_not_let_the_rest_of_it_through():
    # "mnop" sits inside the token. Replaced first, it would leave
    # `Bearer abcdefghijkl[hidden]qrstuvwx`, which no credential pattern matches.
    token = BEARER.split()[1]
    clean, removed = sanitize_public(f"curl -H 'Authorization: {BEARER}'", ["mnop"])
    for piece in (token, token[:12], token[-8:]):
        assert piece not in clean
    assert removed == {"credential": 1}
    files = {**REPO, ".claude/settings.json": LEAKY_HOOK}
    checkup = _checkup(files)
    issue = render_issue(
        checkup,
        [item["id"] for item in checkup["findings"]],
        name="x",
        commit="abc",
        repository_url="https://github.com/acme/x",
        hide_terms=["mnop", "services"],
    )
    for piece in (token[:12], token[-8:], "T00000000", "a" * 24):
        assert piece not in issue["body"]
        assert piece not in issue["url"]


def test_a_pure_improvement_outranks_a_tension_and_a_worsening_comes_last():
    files = {k: v for k, v in REPO.items() if not k.startswith(".github/")}
    both = [
        item["id"]
        for item in _checkup(files, objectives=["tokens", "quality"])["findings"]
    ]
    # CI running the gate only helps quality; trimming the rules helps tokens
    # and risks quality.
    assert both.index("ci_runs_gate") < both.index("instruction_budget")
    tokens = _checkup(files, objectives=["tokens"])["findings"]
    assert tokens[0]["id"] == "instruction_budget"
    # Adding descriptions costs tokens: it is the last thing to do for tokens.
    assert tokens[-1]["id"] == "skill_frontmatter"
    assert tokens[-1]["effects"]["tokens"]["direction"] == WORSENS


def test_two_long_rules_files_do_not_double_the_saving():
    files = {**REPO, "AGENTS.md": LONG_RULES}
    paths, read = _tree(files)
    row = next(r for r in run_checks(paths, read) if r["id"] == "instruction_budget")
    one_file_over = row["details"]["files"]["CLAUDE.md"]["tokens"] - 2500
    effects = _by_id(_checkup(files, ["tokens"]))["instruction_budget"]["effects"]
    assert f"{one_file_over:,}" in effects["tokens"]["note"]


def test_imports_from_dotted_folders_and_inline_references_are_counted():
    files = {
        "CLAUDE.md": "Read @.github/architecture.md first, then @./docs/style.md.\n"
        "Mail me@example.com\n",
        ".github/architecture.md": "a" * 400,
        "docs/style.md": "b" * 800,
    }
    paths, read = _tree(files)
    claude = context_load(paths, read)[0]
    assert {item["path"]: item["tokens"] for item in claude["files"]} == {
        "CLAUDE.md": len(files["CLAUDE.md"]) // 4,
        ".github/architecture.md": 100,
        "docs/style.md": 200,
    }


def test_the_tree_is_read_once_for_a_burst_of_requests(client, monkeypatch):
    paths, read = _tree(REPO)
    calls: list[str] = []

    def counted(target):
        calls.append(target.target_id)
        return "a" * 40, paths, read

    checkup_api._trees.clear()
    monkeypatch.setattr(checkup_api, "read_tree", counted)
    for objectives in ("", "tokens", "tokens,quality"):
        response = client.get(f"/api/targets/payments/checkup?objectives={objectives}")
        assert response.status_code == 200
    client.post(
        "/api/targets/payments/checkup/export", json={"finding_ids": ["mcp_pinned"]}
    )
    assert calls == ["payments"]


def test_a_long_body_is_measured_as_it_travels_in_the_url():
    checkup = _checkup()
    # Short as text, long once every character is percent-encoded.
    checkup["findings"][0]["evidence"] = "ñ " * 900
    issue = render_issue(
        checkup,
        [checkup["findings"][0]["id"]],
        name="x",
        commit="abc",
        repository_url="https://github.com/acme/x",
    )
    assert len(issue["body"]) < harness_checkup.MAX_PREFILLED_BODY_CHARS
    assert issue["body_in_url"] is False
