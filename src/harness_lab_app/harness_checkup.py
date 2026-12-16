"""The harness checkup: the deterministic checks, read for a person (ADR-0115).

``harness_checks`` decides, by code, what is wrong in a repository's harness.
This module turns those rows into something a developer or a non-developer can
act on, still without a model:

- each finding gets a **kind** from a fixed table: a *safe* fix (hygiene that
  does not change what the agent reads or is allowed to do), a change worth
  *measuring* first (it changes what the agent reads), or a *team* decision (it
  changes what blocks or what is allowed);
- each finding says what fixing it does to the **objectives** the operator
  chose (token use, speed, quality, security). A token effect is computed from
  the files. Every other effect is a fixed statement of direction, and a
  hypothesis stays labelled as one until a run measures it;
- the **context load** is what each runtime reads before it starts a task;
- the outputs are a **sanitized issue** for the audited repository and a
  **prompt** for the team's own agent.

Pure over ``paths`` and ``read``, like the checks, so every rule is argued
against a few strings in a test.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote

from harness_lab_app import governance_paths as gp
from harness_lab_app.harness_checks import (
    FAIL,
    NOT_APPLICABLE,
    PASS,
    WARN,
    Read,
    rules_budget,
    run_checks,
    secret_spans,
    skill_descriptions,
)
from harness_lab_app.harness_lifecycle.sanitizer import scan_secrets

LANGUAGES = ("en", "es")

# ---- kinds -------------------------------------------------------------------

SAFE = "safe"
MEASURE = "measure"
TEAM = "team"
KINDS = (SAFE, MEASURE, TEAM)

# Decided here, never by a model: a model must not be able to label as safe a
# change that alters how the agent works. An unknown check is a team decision,
# the most cautious kind.
KIND_BY_CHECK: dict[str, str] = {
    "skill_frontmatter": SAFE,
    "mcp_pinned": SAFE,
    "harness_version_declared": SAFE,
    "harness_secrets": SAFE,
    "instruction_budget": MEASURE,
    "hooks_can_block": TEAM,
    "agent_permissions": TEAM,
    "verify_target_exit_code": TEAM,
    "verify_target_read_only": TEAM,
    "ci_runs_gate": TEAM,
    # Same check, another situation (``<check>:<status>``): renaming skills
    # breaks how people call them, and a first rules file changes what the
    # agent reads.
    "skill_frontmatter:warn": TEAM,
    "instruction_budget:fail": MEASURE,
}

# Findings that never go into a public issue: naming the file that holds a
# credential is itself a disclosure.
PRIVATE_CHECKS: frozenset[str] = frozenset({"harness_secrets"})

# ---- objectives --------------------------------------------------------------

TOKENS = "tokens"
SPEED = "speed"
QUALITY = "quality"
SECURITY = "security"
OBJECTIVES = (TOKENS, SPEED, QUALITY, SECURITY)

IMPROVES = "+"
WORSENS = "-"
HYPOTHESIS = "?"
NO_EFFECT = "0"

# What fixing each finding does to each objective. Anything not listed has no
# effect. "?" is a hypothesis until a run measures it.
EFFECT_BY_CHECK: dict[str, dict[str, str]] = {
    "instruction_budget": {TOKENS: IMPROVES, SPEED: HYPOTHESIS, QUALITY: WORSENS},
    "skill_frontmatter": {TOKENS: WORSENS, SPEED: HYPOTHESIS, QUALITY: HYPOTHESIS},
    "mcp_pinned": {QUALITY: IMPROVES, SECURITY: IMPROVES},
    "hooks_can_block": {SPEED: HYPOTHESIS, QUALITY: HYPOTHESIS, SECURITY: IMPROVES},
    "agent_permissions": {SPEED: WORSENS, SECURITY: IMPROVES},
    "harness_secrets": {SECURITY: IMPROVES},
    "verify_target_exit_code": {QUALITY: IMPROVES},
    "verify_target_read_only": {QUALITY: IMPROVES},
    "ci_runs_gate": {QUALITY: IMPROVES},
    "harness_version_declared": {},
    "skill_frontmatter:warn": {},
    # No rules file at all: adding one costs tokens and may help.
    "instruction_budget:fail": {
        TOKENS: WORSENS,
        SPEED: HYPOTHESIS,
        QUALITY: HYPOTHESIS,
    },
}


def _variant(table: dict[str, Any], check_id: str, status: str) -> Any:
    """The entry for this check in this situation, else the check's own."""
    return table.get(f"{check_id}:{status}", table.get(check_id))


def kind_of(check_id: str, status: str) -> str:
    """The kind of a finding: a team decision when the check is unknown."""
    return _variant(KIND_BY_CHECK, check_id, status) or TEAM


_ORDER_WEIGHT = {IMPROVES: 3, HYPOTHESIS: 2, WORSENS: 0, NO_EFFECT: 0}
_KIND_ORDER = {SAFE: 0, MEASURE: 1, TEAM: 2}
_STATUS_ORDER = {FAIL: 0, WARN: 1}

# ---- text --------------------------------------------------------------------

# One catalogue for the page, the issue and the prompt, in both languages the
# lab's UI speaks. ``title`` and ``plain`` describe the finding to someone who
# does not program; ``todo`` is the next step; ``ok`` is the line shown when the
# check passes.
_TEXT: dict[str, dict[str, dict[str, str]]] = {
    "instruction_budget": {
        "en": {
            "title": "Instructions that are too long",
            "plain": "The agent reads its rules file before every task. This one is "
            "longer than recommended: it costs more on each task and the "
            "important rules get lost among the rest.",
            "todo": "Move procedures and style rules into guides (skills) that load "
            "only when needed. Trimming can change how the agent works, so "
            "measure it first.",
            "ok": "The rules file is short enough to be read on every task.",
        },
        "es": {
            "title": "Instrucciones demasiado largas",
            "plain": "El agente lee su archivo de reglas antes de cada tarea. Este es "
            "más largo de lo recomendado: cuesta más en cada tarea y las reglas "
            "importantes se pierden entre las demás.",
            "todo": "Pasar los procedimientos y las reglas de estilo a guías (skills) "
            "que se cargan solo cuando hacen falta. Recortar puede cambiar cómo "
            "trabaja el agente, así que conviene medirlo antes.",
            "ok": "El archivo de reglas es corto: se puede leer en cada tarea.",
        },
    },
    "instruction_budget:fail": {
        "en": {
            "title": "No rules file for the agent",
            "plain": "Nothing in the repository tells an agent what it is, how to "
            "verify a change or where the rules live, so every session starts "
            "from zero.",
            "todo": "Add a short rules file. It changes what the agent reads, so "
            "compare the repository with and without it.",
            "ok": "",
        },
        "es": {
            "title": "No hay archivo de reglas para el agente",
            "plain": "Nada en el repositorio le dice a un agente qué es, cómo verificar "
            "un cambio ni dónde están las reglas, así que cada sesión arranca "
            "de cero.",
            "todo": "Agregar un archivo de reglas corto. Cambia lo que lee el agente, "
            "así que conviene comparar el repositorio con y sin él.",
            "ok": "",
        },
    },
    "skill_frontmatter:warn": {
        "en": {
            "title": "Guide names outside the standard format",
            "plain": "Some guides (skills) have names that are not lowercase words "
            "joined by hyphens, the format the tools expect.",
            "todo": "Decide with the team whether to rename them: a rename changes "
            "how people and other files call them.",
            "ok": "",
        },
        "es": {
            "title": "Nombres de guías fuera del formato estándar",
            "plain": "Algunas guías (skills) tienen nombres que no son palabras en "
            "minúscula unidas por guiones, el formato que esperan las "
            "herramientas.",
            "todo": "Decidir con el equipo si se renombran: un cambio de nombre cambia "
            "cómo las llaman las personas y otros archivos.",
            "ok": "",
        },
    },
    "verify_target_exit_code:warn": {
        "en": {
            "title": "No command to verify a change",
            "plain": "The repository has no test or check command, so the agent has "
            "no way to confirm that what it wrote works.",
            "todo": "Agree with the team on one command that verifies a change.",
            "ok": "",
        },
        "es": {
            "title": "No hay un comando para verificar un cambio",
            "plain": "El repositorio no tiene un comando de test o de chequeo, así que "
            "el agente no puede confirmar que lo que escribió funciona.",
            "todo": "Acordar con el equipo un comando que verifique un cambio.",
            "ok": "",
        },
    },
    "skill_frontmatter": {
        "en": {
            "title": "Guides without a description",
            "plain": "Some work guides (skills) do not say what they are for, so the "
            "agent cannot tell when to use them.",
            "todo": "Add a name and a one-line description to each one.",
            "ok": "Every guide (skill) says what it is for.",
        },
        "es": {
            "title": "Guías sin descripción",
            "plain": "Algunas guías de trabajo (skills) no dicen para qué sirven, así "
            "que el agente no sabe cuándo usarlas.",
            "todo": "Agregar un nombre y una línea de descripción a cada una.",
            "ok": "Todas las guías (skills) dicen para qué sirven.",
        },
    },
    "mcp_pinned": {
        "en": {
            "title": "A tool without a fixed version",
            "plain": "A tool connected to the agent updates by itself. It can change "
            "from one day to the next without anyone deciding it.",
            "todo": "Pin the version.",
            "ok": "Connected tools run a fixed version.",
        },
        "es": {
            "title": "Una herramienta sin versión fija",
            "plain": "Una herramienta conectada al agente se actualiza sola. Puede "
            "cambiar de un día para otro sin que nadie lo decida.",
            "todo": "Fijar la versión.",
            "ok": "Las herramientas conectadas corren una versión fija.",
        },
    },
    "hooks_can_block": {
        "en": {
            "title": "Checks that warn but do not stop",
            "plain": "The automatic checks only print a reminder: the agent can "
            "ignore them.",
            "todo": "Decide with the team whether they should stop the agent or be "
            "removed.",
            "ok": "At least one automatic check can stop the agent.",
        },
        "es": {
            "title": "Avisos que no frenan",
            "plain": "Los controles automáticos solo imprimen un recordatorio: el "
            "agente puede ignorarlos.",
            "todo": "Decidir con el equipo si tienen que frenar al agente o si sobran.",
            "ok": "Al menos un control automático puede frenar al agente.",
        },
    },
    "agent_permissions": {
        "en": {
            "title": "Permissions that are too broad",
            "plain": "The agent can run any command on the machine without asking.",
            "todo": "Decide with the team which commands it may run without asking.",
            "ok": "The agent asks before running commands outside its allow list.",
        },
        "es": {
            "title": "Permisos muy amplios",
            "plain": "El agente puede ejecutar cualquier comando en la máquina sin "
            "pedir confirmación.",
            "todo": "Decidir con el equipo qué comandos puede correr sin preguntar.",
            "ok": "El agente pregunta antes de correr comandos fuera de su lista.",
        },
    },
    "harness_secrets": {
        "en": {
            "title": "A credential in the agent's files",
            "plain": "A key or token is written in a file every agent session reads. "
            "It ends up in prompts and logs.",
            "todo": "Rotate the credential, remove it from the file and read it from "
            "the environment. Report it privately, not in a public issue.",
            "ok": "No credential was found in the agent's files.",
        },
        "es": {
            "title": "Una credencial en los archivos del agente",
            "plain": "Hay una clave o token escrito en un archivo que lee cada sesión "
            "del agente. Termina en prompts y logs.",
            "todo": "Rotar la credencial, sacarla del archivo y leerla del entorno. "
            "Avisar por un canal privado, no en un issue público.",
            "ok": "No se encontró ninguna credencial en los archivos del agente.",
        },
    },
    "verify_target_exit_code": {
        "en": {
            "title": "A verification that cannot fail",
            "plain": "The command that verifies a change reports success even when "
            "something is broken, so neither the agent nor CI finds out.",
            "todo": "Agree with the team to let it fail. Failures that were hidden "
            "will show up.",
            "ok": "The verification fails when something is broken.",
        },
        "es": {
            "title": "Una verificación que no puede fallar",
            "plain": "El comando que verifica un cambio dice que todo salió bien aunque "
            "algo esté roto, así que ni el agente ni CI se enteran.",
            "todo": "Acordar con el equipo que pueda fallar. Van a aparecer fallas que "
            "estaban escondidas.",
            "ok": "La verificación falla cuando algo está roto.",
        },
    },
    "verify_target_read_only": {
        "en": {
            "title": "A verification that rewrites the code",
            "plain": "The command that verifies a change also reformats or fixes "
            "files, so what was verified is not what was written.",
            "todo": "Agree with the team to split checking from fixing.",
            "ok": "The verification only checks: it does not rewrite files.",
        },
        "es": {
            "title": "Una verificación que reescribe el código",
            "plain": "El comando que verifica un cambio también reformatea o arregla "
            "archivos, así que lo verificado no es lo que se escribió.",
            "todo": "Acordar con el equipo separar el chequeo del arreglo.",
            "ok": "La verificación solo chequea: no reescribe archivos.",
        },
    },
    "ci_runs_gate": {
        "en": {
            "title": "CI does not run what the agent runs",
            "plain": "CI does not run the command the agent uses to verify its work, "
            "or there is no CI, so a change can pass locally and fail later.",
            "todo": "Agree with the team to make CI call the same command.",
            "ok": "CI runs the same verification the agent runs.",
        },
        "es": {
            "title": "CI no corre lo mismo que el agente",
            "plain": "CI no corre el comando que usa el agente para verificar su "
            "trabajo, o no hay CI, así que un cambio puede pasar en local y "
            "fallar después.",
            "todo": "Acordar con el equipo que CI llame al mismo comando.",
            "ok": "CI corre la misma verificación que el agente.",
        },
    },
    "harness_version_declared": {
        "en": {
            "title": "The harness version is not recorded",
            "plain": "Nothing says which version of the rules and guides this "
            "repository uses, so results cannot be tied to one.",
            "todo": "Record the version the harness came from.",
            "ok": "The harness version is recorded.",
        },
        "es": {
            "title": "No se registra la versión del harness",
            "plain": "Nada dice qué versión de las reglas y guías usa este repositorio, "
            "así que los resultados no se pueden atar a una.",
            "todo": "Registrar la versión de la que salió el harness.",
            "ok": "La versión del harness está registrada.",
        },
    },
}

_EFFECT_NOTE: dict[str, dict[str, dict[str, str]]] = {
    "instruction_budget": {
        SPEED: {
            "en": "Hypothesis: less text, shorter turns.",
            "es": "Hipótesis: menos texto, turnos más cortos.",
        },
        QUALITY: {
            "en": "Risk: trimming can lower success. Measure before accepting.",
            "es": "Riesgo: recortar puede bajar el éxito. Se mide antes de aceptar.",
        },
    },
    "skill_frontmatter": {
        TOKENS: {
            "en": "Each description adds a few tokens to every task.",
            "es": "Cada descripción suma unos pocos tokens a cada tarea.",
        },
        SPEED: {
            "en": "Hypothesis: the agent finds the guide without searching.",
            "es": "Hipótesis: el agente encuentra la guía sin buscar.",
        },
        QUALITY: {
            "en": "Hypothesis: guides get used when they apply.",
            "es": "Hipótesis: las guías se usan cuando corresponde.",
        },
    },
    "mcp_pinned": {
        QUALITY: {
            "en": "A tool no longer changes between one run and the next.",
            "es": "Una herramienta deja de cambiar entre una corrida y la siguiente.",
        },
        SECURITY: {
            "en": "A pinned version does not pull code nobody reviewed.",
            "es": "Una versión fija no trae código que nadie revisó.",
        },
    },
    "hooks_can_block": {
        SPEED: {
            "en": "Hypothesis: stopping early avoids rework.",
            "es": "Hipótesis: frenar antes evita retrabajo.",
        },
        QUALITY: {
            "en": "Hypothesis: a check that stops keeps broken work from shipping.",
            "es": "Hipótesis: un control que frena evita entregar algo roto.",
        },
        SECURITY: {
            "en": "If they start stopping. If they are removed, it worsens.",
            "es": "Si pasan a frenar. Si se sacan, empeora.",
        },
    },
    "agent_permissions": {
        SPEED: {
            "en": "Asking for confirmation stops the agent at each new command.",
            "es": "Pedir confirmación frena al agente en cada comando nuevo.",
        },
        SECURITY: {
            "en": "The agent stops running any command without asking.",
            "es": "El agente deja de correr cualquier comando sin preguntar.",
        },
    },
    "harness_secrets": {
        SECURITY: {
            "en": "The credential stops travelling in prompts and logs.",
            "es": "La credencial deja de viajar en prompts y logs.",
        },
    },
    "verify_target_exit_code": {
        QUALITY: {
            "en": "The agent and CI find out when a change is broken.",
            "es": "El agente y CI se enteran cuando un cambio está roto.",
        },
    },
    "verify_target_read_only": {
        QUALITY: {
            "en": "What is verified is what is committed.",
            "es": "Lo que se verifica es lo que se commitea.",
        },
    },
    "ci_runs_gate": {
        QUALITY: {
            "en": "A change that passes locally also passes in CI.",
            "es": "Un cambio que pasa en local también pasa en CI.",
        },
    },
}

_LABELS: dict[str, dict[str, str]] = {
    "en": {
        SAFE: "Safe fixes",
        MEASURE: "Worth measuring first",
        TEAM: "Team decisions",
        TOKENS: "token use",
        SPEED: "speed",
        QUALITY: "quality",
        SECURITY: "security",
        "issue_title": "Harness check: {count} improvement(s) for {name}",
        "issue_intro": "Checked at commit `{commit}` with the Harness Lab's "
        "deterministic checks (decided by code, no model involved).",
        "issue_goals": "Optimizing for: {goals}.",
        "what_to_do": "What to do",
        "seen": "Seen",
        "none": "No finding was selected.",
        "prompt_scope": "Work only on this repository's agent harness (rules files, "
        "skills, hooks, agent settings, MCP configuration). Do not touch product "
        "code.",
        "prompt_changes": "Make these changes:",
        "prompt_none": "(select at least one finding)",
        "prompt_finish": "When you finish, run the repository's own verification "
        "and show me the diff. Do not commit.",
        "prompt_decision": "This one is a team decision. Propose the change and "
        "stop for my confirmation before applying it.",
    },
    "es": {
        SAFE: "Arreglos seguros",
        MEASURE: "Conviene medir antes",
        TEAM: "Decisiones del equipo",
        TOKENS: "uso de tokens",
        SPEED: "velocidad",
        QUALITY: "calidad",
        SECURITY: "seguridad",
        "issue_title": "Chequeo del harness: {count} mejora(s) para {name}",
        "issue_intro": "Revisado en el commit `{commit}` con los chequeos "
        "determinísticos del Harness Lab (los decide el código, sin modelo).",
        "issue_goals": "Objetivos: {goals}.",
        "what_to_do": "Qué hacer",
        "seen": "Visto",
        "none": "No se marcó ningún hallazgo.",
        "prompt_scope": "Trabajá solo sobre el harness de agentes de este repositorio "
        "(archivos de reglas, skills, hooks, configuración del agente y de MCP). "
        "No toques código de producto.",
        "prompt_changes": "Hacé estos cambios:",
        "prompt_none": "(marcá al menos un hallazgo)",
        "prompt_finish": "Al terminar, corré la verificación propia del repositorio y "
        "mostrame el diff. No hagas commit.",
        "prompt_decision": "Esta es una decisión del equipo. Proponé el cambio y "
        "frená para que lo confirme antes de aplicarlo.",
    },
}


def _lang(lang: str) -> str:
    return lang if lang in LANGUAGES else "en"


def normalize_objectives(raw: list[str] | None) -> list[str]:
    """The known objectives of ``raw``, in the order chosen, without repeats."""
    chosen: list[str] = []
    for item in raw or []:
        key = (item or "").strip().lower()
        if key in OBJECTIVES and key not in chosen:
            chosen.append(key)
    return chosen


# ---- context load ------------------------------------------------------------

# `@path` anywhere in the text, the way Claude Code reads an import. A match
# only counts when it names a file of the tree, which is what keeps e-mail
# addresses and handles out.
_IMPORT_REF = re.compile(r"(?<![\w`@])@([\w./~-]+)")


def _tokens(text: str) -> int:
    # The same estimate the instruction-budget check uses: ~4 characters each.
    return len(text) // 4


def _with_imports(name: str, path_set: set[str], read: Read) -> list[dict[str, Any]]:
    """``name`` and the files it imports with ``@path``, one level deep."""
    text = _read(read, name)
    files = [{"path": name, "tokens": _tokens(text)}]
    seen = {name}
    for imported in _IMPORT_REF.findall(text):
        target = imported.removeprefix("./").rstrip(".,;:")
        if target in path_set and target not in seen:
            seen.add(target)
            files.append({"path": target, "tokens": _tokens(_read(read, target))})
    return files


def _read(read: Read, path: str) -> str:
    try:
        return read(path) or ""
    except Exception:
        return ""


def context_load(paths: list[str], read: Read) -> list[dict[str, Any]]:
    """What each runtime reads before it starts a task, in estimated tokens.

    Only what is always loaded: the rules file a runtime picks up by itself (and
    what it imports), plus, for a runtime that lists skills, their names and
    descriptions. A runtime whose rules file is absent is left out.
    """
    path_set = set(paths)
    _lines, budget = rules_budget()
    skills = skill_descriptions(paths, read)
    skill_tokens = sum(_tokens(f"{name} {text}") for name, text in skills.items())
    runtimes: list[tuple[str, str, list[str], bool]] = [
        ("claude", "Claude Code", ["CLAUDE.md"], True),
        ("codex", "Codex CLI", ["AGENTS.md"], False),
        # OpenCode reads AGENTS.md and falls back to CLAUDE.md without one.
        ("opencode", "OpenCode", ["AGENTS.md", "CLAUDE.md"], False),
        ("gemini", "Gemini CLI", ["GEMINI.md"], False),
    ]
    rows: list[dict[str, Any]] = []
    for runtime_id, name, candidates, lists_skills in runtimes:
        rules = next((item for item in candidates if item in path_set), None)
        if rules is None:
            continue
        files = _with_imports(rules, path_set, read)
        # The budget is the instruction-budget check's: it is about the rules
        # files, so the skill list never pushes a passing repository over it.
        rules_tokens = sum(item["tokens"] for item in files)
        if lists_skills and skills:
            files.append(
                {"path": f"{len(skills)} skill description(s)", "tokens": skill_tokens}
            )
        rows.append(
            {
                "runtime": runtime_id,
                "name": name,
                "tokens": sum(item["tokens"] for item in files),
                "rules_tokens": rules_tokens,
                "files": files,
                "over_budget": rules_tokens > budget,
            }
        )
    return rows


def _tokens_over_budget(row: dict[str, Any]) -> int:
    """Tokens above the budget in the longest rules file the check read.

    The longest, not the sum: each runtime loads its own rules file, so no task
    pays for two of them.
    """
    _lines, budget = rules_budget()
    files = (row.get("details") or {}).get("files") or {}
    return max(
        (
            max(0, int(info.get("tokens", 0)) - budget)
            for info in files.values()
            if isinstance(info, dict)
        ),
        default=0,
    )


# ---- the checkup -------------------------------------------------------------


def _effects(row: dict[str, Any], lang: str) -> dict[str, dict[str, Any]]:
    check_id, status = row["id"], row["status"]
    table = _variant(EFFECT_BY_CHECK, check_id, status) or {}
    key = f"{check_id}:{status}"
    notes = {} if key in EFFECT_BY_CHECK else _EFFECT_NOTE.get(check_id, {})
    computed: dict[str, str] = {}
    over = _tokens_over_budget(row) if check_id == "instruction_budget" else 0
    if over and table.get(TOKENS) == IMPROVES:
        amount = f"{over:,}" if lang == "en" else f"{over:,}".replace(",", ".")
        computed[TOKENS] = (
            f"Up to ~{amount} tokens less on every task (computed)."
            if lang == "en"
            else f"Hasta ~{amount} tokens menos en cada tarea (calculado)."
        )
    effects: dict[str, dict[str, Any]] = {}
    for objective in OBJECTIVES:
        effects[objective] = {
            "direction": table.get(objective, NO_EFFECT),
            "note": computed.get(objective) or notes.get(objective, {}).get(lang, ""),
            "computed": objective in computed,
        }
    return effects


def _tension(effects: dict[str, dict[str, Any]], objectives: list[str]) -> bool:
    """A change that works against one chosen objective while serving another."""
    chosen = [effects[item]["direction"] for item in objectives]
    return WORSENS in chosen and (IMPROVES in chosen or HYPOTHESIS in chosen)


def decision_rule(objectives: list[str]) -> dict[str, Any]:
    """How a measured change is accepted for the chosen objectives.

    Success is a floor for every objective but quality, whose own rule is that
    success rises (ADR-0086: a smaller or cheaper harness that resolves less is
    a regression).
    """
    if not objectives:
        return {"kind": "none", "floor": False}
    if len(objectives) == 1:
        return {"kind": objectives[0], "floor": objectives[0] != QUALITY}
    return {"kind": "several", "floor": True}


def build_checkup(
    paths: list[str],
    read: Read,
    objectives: list[str] | None = None,
    lang: str = "en",
    checks: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """The checkup of one tree: findings ordered for the chosen objectives."""
    lang = _lang(lang)
    chosen = normalize_objectives(objectives)
    rows = checks if checks is not None else run_checks(paths, read)
    findings: list[dict[str, Any]] = []
    passing: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for index, row in enumerate(rows):
        check_id = row["id"]
        text = (_variant(_TEXT, check_id, row["status"]) or {}).get(lang, {})
        ok_text = _TEXT.get(check_id, {}).get(lang, {})
        if row["status"] == PASS:
            passing.append(
                {
                    "id": check_id,
                    "title": ok_text.get("ok") or row["title"],
                    "evidence": row["evidence"],
                }
            )
            continue
        if row["status"] == NOT_APPLICABLE:
            skipped.append(
                {"id": check_id, "title": row["title"], "evidence": row["evidence"]}
            )
            continue
        effects = _effects(row, lang)
        kind = kind_of(check_id, row["status"])
        findings.append(
            {
                "id": check_id,
                "status": row["status"],
                "kind": kind,
                "title": text.get("title") or row["title"],
                "plain": text.get("plain") or row["why"],
                "todo": text.get("todo") or row["fix"],
                "evidence": row["evidence"],
                "why": row["why"],
                "fix": row["fix"],
                "effects": effects,
                "tension": _tension(effects, chosen),
                "private": check_id in PRIVATE_CHECKS,
                "_index": index,
            }
        )

    def sort_key(item: dict[str, Any]) -> tuple[int, int, int, int, int]:
        directions = [item["effects"][objective]["direction"] for objective in chosen]
        helps = IMPROVES in directions
        hurts = WORSENS in directions
        if helps and not hurts:
            tier = 0  # serves an objective and works against none
        elif HYPOTHESIS in directions and not hurts:
            tier = 1  # to measure
        elif hurts and (helps or HYPOTHESIS in directions):
            tier = 2  # a tension: a person decides
        elif not hurts:
            tier = 3  # no effect on what was chosen
        else:
            tier = 4  # only works against an objective
        return (
            tier,
            -sum(_ORDER_WEIGHT[direction] for direction in directions),
            _KIND_ORDER[item["kind"]],
            _STATUS_ORDER.get(item["status"], 2),
            item["_index"],
        )

    findings.sort(key=sort_key)
    for item in findings:
        del item["_index"]
    _lines, budget = rules_budget()
    return {
        "objectives": chosen,
        "decision_rule": decision_rule(chosen),
        "summary": {
            "ok": len(passing),
            "improve": len(findings),
            "not_applicable": len(skipped),
        },
        "findings": findings,
        "passing": passing,
        "not_applicable": skipped,
        "context_load": context_load(paths, read),
        "budget_tokens": budget,
    }


# ---- outputs -----------------------------------------------------------------

_MASKS = {
    "home_path": "[local path]",
    "loopback_or_private_ip": "[private host]",
    "private_repo_link": "[private repository]",
}
_CREDENTIAL_MASK = "[credential]"
_OPAQUE = re.compile(r"\b(?:[A-Fa-f0-9]{32,}|[A-Za-z0-9]{40,})\b")
_TERM_MASK = "[hidden]"
_MIN_TERM_CHARS = 2
# Above this, measured on the encoded body, a prefilled GitHub URL stops being
# reliable; the page then asks the operator to paste the body.
MAX_PREFILLED_BODY_CHARS = 6000

_GITHUB_REMOTE = re.compile(
    r"^(?:https?://github\.com/|git@github\.com:|ssh://git@github\.com/)"
    r"([\w.-]+)/([\w.-]+?)(?:\.git)?/?$"
)


def mask_credentials(text: str) -> tuple[str, int]:
    """``text`` with every credential replaced, and how many were.

    One definition for whatever leaves the lab, an issue or the assistant's
    prompt: the spans the secrets check knows (`harness_checks.secret_spans`),
    longest first so a key inside a longer match is masked once and whole, then
    any long opaque string no pattern named, which is more likely a key than
    prose.
    """
    masked = 0
    spans = sorted(set(secret_spans(text)), key=lambda item: len(item[1]), reverse=True)
    for _kind, match in spans:
        occurrences = text.count(match)
        if occurrences:
            text = text.replace(match, _CREDENTIAL_MASK)
            masked += occurrences
    text, opaque = _OPAQUE.subn(_CREDENTIAL_MASK, text)
    return text, masked + opaque


def sanitize_public(
    text: str, hide_terms: list[str] | None = None, hosts: list[str] | None = None
) -> tuple[str, dict[str, int]]:
    """``text`` safe to paste outside the lab, and what was taken out of it.

    Masks, in this order: credentials, the operator's own terms (a client or
    product name), the lab's hosts, then home paths and private addresses.

    Credentials go first because a mask cuts a pattern: a term that happens to
    sit inside a token would turn `Bearer <token>` into `Bearer [hidden]<rest>`,
    which no credential pattern matches any more. Commit ids in the issue are
    shortened before they get here, so they are not taken for opaque keys.
    """
    removed: dict[str, int] = {}

    def count(kind: str, number: int) -> None:
        if number:
            removed[kind] = removed.get(kind, 0) + number

    text, number = mask_credentials(text)
    count("credential", number)
    for term in sorted({t.strip() for t in hide_terms or []}, key=len, reverse=True):
        if len(term) < _MIN_TERM_CHARS:
            continue
        text, number = re.subn(re.escape(term), _TERM_MASK, text, flags=re.IGNORECASE)
        count("hidden_term", number)
    for host in sorted({h.strip() for h in hosts or []}, key=len, reverse=True):
        if len(host) < 4:
            continue
        text, number = re.subn(re.escape(host), "[lab host]", text, flags=re.IGNORECASE)
        count("lab_host", number)
    for finding in sorted(
        scan_secrets(text), key=lambda item: len(item.match), reverse=True
    ):
        mask = _MASKS.get(finding.kind)
        if mask is None or finding.match not in text:
            continue
        occurrences = text.count(finding.match)
        text = text.replace(finding.match, mask)
        count(finding.kind, occurrences)
    return text, removed


def github_repository(repository_url: str) -> str:
    """``owner/name`` for a GitHub remote, or ``""`` for anything else."""
    match = _GITHUB_REMOTE.match((repository_url or "").strip())
    return f"{match.group(1)}/{match.group(2)}" if match else ""


def _selected(checkup: dict[str, Any], finding_ids: list[str]) -> list[dict[str, Any]]:
    wanted = set(finding_ids)
    return [item for item in checkup["findings"] if item["id"] in wanted]


def render_issue(
    checkup: dict[str, Any],
    finding_ids: list[str],
    *,
    name: str,
    commit: str,
    repository_url: str = "",
    hide_terms: list[str] | None = None,
    hosts: list[str] | None = None,
    lang: str = "en",
) -> dict[str, Any]:
    """A sanitized issue for the audited repository, from the chosen findings.

    Nothing the operator told the assistant is an input here, so the private
    context cannot reach the issue. Findings about credentials are left out
    without a trace in the text: saying that some exist is itself a disclosure.
    They are named in ``excluded_private`` for the page to show the operator.
    """
    lang = _lang(lang)
    labels = _LABELS[lang]
    selected = _selected(checkup, finding_ids)
    public = [item for item in selected if not item["private"]]
    private = [item for item in selected if item["private"]]
    title = labels["issue_title"].format(count=len(public), name=name)
    lines = [labels["issue_intro"].format(commit=commit[:12] or "?")]
    if checkup["objectives"]:
        goals = ", ".join(labels[item] for item in checkup["objectives"])
        lines.append(labels["issue_goals"].format(goals=goals))
    for kind in KINDS:
        group = [item for item in public if item["kind"] == kind]
        if not group:
            continue
        lines += ["", f"## {labels[kind]}", ""]
        for item in group:
            lines.append(f"- **{item['title']}.** {item['plain']}")
            lines.append(f"  - {labels['what_to_do']}: {item['todo']}")
            if item["evidence"]:
                lines.append(f"  - {labels['seen']}: {item['evidence']}")
    if not public:
        lines += ["", labels["none"]]
    body, removed = sanitize_public("\n".join(lines), hide_terms, hosts)
    title, removed_title = sanitize_public(title, hide_terms, hosts)
    for kind, number in removed_title.items():
        removed[kind] = removed.get(kind, 0) + number
    repository = github_repository(repository_url)
    url = ""
    if repository:
        url = (
            f"https://github.com/{repository}/issues/new?title={quote(title, safe='')}"
        )
        encoded = quote(body, safe="")
        if len(encoded) <= MAX_PREFILLED_BODY_CHARS:
            url += f"&body={encoded}"
    return {
        "title": title,
        "body": body,
        "url": url,
        "body_in_url": "&body=" in url,
        "repository": repository,
        "removed": removed,
        "excluded_private": [item["id"] for item in private],
    }


def render_prompt(
    checkup: dict[str, Any], finding_ids: list[str], lang: str = "en"
) -> str:
    """A prompt for the team's own agent, run inside the audited repository.

    It never leaves the operator's machine through the lab, so it is not
    sanitized: it names the real files the agent has to edit.
    """
    lang = _lang(lang)
    labels = _LABELS[lang]
    selected = _selected(checkup, finding_ids)
    lines = [labels["prompt_scope"], ""]
    if not selected:
        lines.append(labels["prompt_none"])
    else:
        lines.append(labels["prompt_changes"])
        for number, item in enumerate(selected, start=1):
            lines.append(f"{number}. {item['title']}: {item['todo']}")
            if item["fix"]:
                lines.append(f"   - {item['fix']}")
            if item["evidence"]:
                lines.append(f"   - {labels['seen']}: {item['evidence']}")
            if item["kind"] == TEAM:
                lines.append(f"   - {labels['prompt_decision']}")
    lines += ["", labels["prompt_finish"]]
    return "\n".join(lines)


def rules_excerpt(paths: list[str], read: Read, limit: int = 6000) -> str:
    """The opening of each rules file, for the assistant to read."""
    path_set = set(paths)
    parts: list[str] = []
    remaining = limit
    for name in gp.RULES_FILES:
        if name not in path_set or remaining <= 0:
            continue
        text = _read(read, name)[: min(remaining, 3000)]
        parts.append(f"--- {name} ---\n{text}")
        remaining -= len(text)
    return "\n\n".join(parts)
