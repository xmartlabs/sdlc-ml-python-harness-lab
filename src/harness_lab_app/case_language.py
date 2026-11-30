"""Which language a case's interview runs in (ADR-0105).

A case whose task.yaml declares ``languages`` can run in any of them. Each
language has its own starter directory, because the starter carries the patient
the agent interviews. The run picks one with ``RunConfig.case_language``. An
empty value means the case's default, which is the first language in the file.

``Case.metadata_json["languages"]`` stores the mapping as a list of
``[lang, starter_dir]`` pairs, not a dict. Python dicts keep their order, but a
JSON column round-trip on every backend is not something to rely on: the default
language is the first entry, so the order is part of the data.

Kept apart from ``case_service`` because three callers read it: case import
(validates the mapping), run creation (refuses a language the case does not
offer) and the worker (resolves the starter for ``case_spec.json``).
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from harness_lab_app.skill_import import safe_relpath

if TYPE_CHECKING:
    from pathlib import Path

#: A two-letter, lower-case language code: ``es``, ``en``.
LANGUAGE_RE = re.compile(r"^[a-z]{2}$")

#: Where every language's starter must live, as for ``starter`` (ADR-0068).
_CORPUS_PREFIX = "benchmarks/"


class CaseLanguageError(ValueError):
    """A run asked for a language its case does not offer."""


def languages_from_task(raw: dict[str, Any], task_path: Path | str) -> list[list[str]]:
    """The ``languages`` mapping of a task.yaml as ordered pairs, validated.

    Returns ``[]`` when the case declares none. Raises ``ValueError`` (an import
    error, like any other bad task.yaml field) when the mapping is not a mapping,
    has fewer than two entries, uses a code that is not two lower-case letters,
    names a directory outside ``benchmarks/``, or when its first (default)
    directory is not the case's ``starter``.
    """
    declared = raw.get("languages")
    if declared is None:
        return []
    if not isinstance(declared, dict):
        raise ValueError(
            f"{task_path}: languages must be a mapping of language code to starter dir."
        )
    if len(declared) < 2:
        raise ValueError(
            f"{task_path}: languages needs at least 2 entries; a case with one "
            "language declares only `starter`."
        )
    pairs: list[list[str]] = []
    for code, directory in declared.items():
        code_text = str(code)
        if not LANGUAGE_RE.match(code_text):
            raise ValueError(
                f"{task_path}: '{code_text}' is not a language code (two lower-case "
                "letters, e.g. es or en)."
            )
        relpath = safe_relpath(str(directory or ""))
        if (
            not isinstance(directory, str)
            or relpath is None
            or relpath != directory.rstrip("/")
            or not relpath.startswith(_CORPUS_PREFIX)
        ):
            raise ValueError(
                f"{task_path}: the '{code_text}' starter '{directory}' must be a "
                "directory under benchmarks/."
            )
        pairs.append([code_text, relpath])
    starter = str(raw.get("starter") or "").rstrip("/")
    if pairs[0][1] != starter:
        raise ValueError(
            f"{task_path}: the first language ('{pairs[0][0]}') is the case's default, "
            f"so its directory must be the case's starter ('{starter or 'unset'}')."
        )
    return pairs


def language_pairs(case: Any) -> list[tuple[str, str]]:
    """The case's ``(lang, starter_dir)`` pairs, default first; ``[]`` for none.

    The column is editable JSON, so anything that is not a list of string pairs
    reads as "no languages" rather than as a language nobody declared.
    """
    meta = getattr(case, "metadata_json", None) if case is not None else None
    stored = meta.get("languages") if isinstance(meta, dict) else None
    if not isinstance(stored, list):
        return []
    pairs: list[tuple[str, str]] = []
    for item in stored:
        if (
            not isinstance(item, (list, tuple))
            or len(item) != 2
            or not all(isinstance(part, str) for part in item)
        ):
            return []
        pairs.append((item[0], item[1]))
    return pairs


def language_codes(case: Any) -> list[str]:
    """The languages a case offers, default first; ``[]`` when it has one."""
    return [code for code, _ in language_pairs(case)]


def resolve_language(case: Any, requested: str) -> tuple[str, str]:
    """``(language, starter_dir)`` a run of ``case`` uses; ``("", "")`` for none.

    An empty ``requested`` is the case's default: the first language. Raises
    :class:`CaseLanguageError` for a language on a case that offers none, and for
    one the case does not offer.
    """
    pairs = language_pairs(case)
    case_id = getattr(case, "case_id", "") if case is not None else ""
    if not requested:
        return pairs[0] if pairs else ("", "")
    if not pairs:
        raise CaseLanguageError(
            f"Case '{case_id}' runs in one language only, so it cannot run in "
            f"'{requested}'. Clear the language."
        )
    for code, directory in pairs:
        if code == requested:
            return code, directory
    raise CaseLanguageError(
        f"Case '{case_id}' has no '{requested}' version. It offers: "
        f"{', '.join(code for code, _ in pairs)}."
    )
