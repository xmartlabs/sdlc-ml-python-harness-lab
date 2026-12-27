"""Bootstrap a fresh clone of the template as a new project.

Renames the ``ml_python_base`` package to a new name, rewrites every
reference on an explicit allowlist, and prepares the working tree so the
``make init`` chain (install, sync-skills, template-remote-setup, ci) can
finish the job.

Stdlib-only on purpose: this script must run on a fresh clone before any
virtual environment or dev dependency exists (``python3 scripts/init_project.py``).

Lines pointing at the upstream template repository (over SSH or HTTPS) are
never rewritten — the template-sync workflow
(docs/template-sync.md) depends on them.

It also selects the project's **harness level** (ADR-0003): ``minimal`` by
default, ``full`` on request. The level is written to ``harness.toml``; the
skills outside it stay in ``.github/skills*/`` as optional add-ons.
"""

from __future__ import annotations

import argparse
import keyword
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

OLD_PACKAGE = "ml_python_base"
OLD_DIST = "ml-python-base"

# Preserve current and legacy upstream URLs, including customized HTTPS remotes,
# and the bare `owner/name` slugs of the upstream repositories: they name the
# template, not this project.
UPSTREAM_URL_PATTERN = re.compile(
    r"(?:(?:git@github\.com:|https://github\.com/)\S*"
    r"(?:ml-python-base|sdlc-ml-python-template)"
    r"|(?<![\w./-])(?:marcosdh1987/ml-python-base|xmartlabs/sdlc-ml-python-template))"
    r"(?:\.git)?(?=$|[^\w./-])"
)

# Harness levels (ADR-0003). Read with tomllib, not the engine: this script
# runs before any environment exists, and the engine's package is renamed here.
DEFAULT_LEVEL = "minimal"
FULL_LEVEL = "full"
LEVELS_FILE = Path(".github/harness-levels.toml")
SELECTION_FILE = Path("harness.toml")

NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")
RESERVED_NAMES = frozenset({"src", "tests", "scripts", OLD_PACKAGE})

# Files rewritten on rename, relative to the repo root. Globs cover the
# package and test sources; missing entries are skipped (mini repos in tests
# do not reproduce the whole tree).
REWRITE_ALLOWLIST: tuple[str, ...] = (
    "pyproject.toml",
    "Makefile",
    "adapters/registry.toml",
    "adapters/templates/skills_catalog.md.j2",
    "docs/harness-architecture.md",
    "docs/skills-management.md",
    "docs/template-sync.md",
    ".github/agents/README.md",
    ".github/portability.md",
    "notebooks/base.ipynb",
    ".devcontainer/devcontainer.json",
)
REWRITE_GLOBS: tuple[str, ...] = (
    "src/**/*.py",
    "tests/**/*.py",
)

# Never rewritten: these test the init mechanism itself and reference the
# template's original package name on purpose.
REWRITE_EXCLUDE_PREFIXES: tuple[str, ...] = ("tests/init_project/",)


class InitError(Exception):
    """Raised when initialization cannot proceed."""


def validate_name(name: str) -> str:
    """Validate the new package name and return it."""
    if not NAME_PATTERN.match(name):
        raise InitError(
            f"invalid name {name!r}: use lowercase letters, digits, and "
            "underscores, starting with a letter (e.g. my_project)"
        )
    if keyword.iskeyword(name):
        raise InitError(f"invalid name {name!r}: it is a Python keyword")
    if name in RESERVED_NAMES:
        raise InitError(f"invalid name {name!r}: reserved")
    return name


def ensure_clean_git_tree(root: Path, force: bool) -> None:
    """Refuse to run on a dirty git tree unless forced."""
    result = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise InitError(f"not a git repository (or git failed): {root}")
    if result.stdout.strip() and not force:
        raise InitError(
            "git working tree is dirty — commit or stash first, or re-run with --force"
        )


def purge_pycache(root: Path, dry_run: bool) -> int:
    """Remove __pycache__ directories under src/ and tests/."""
    removed = 0
    for base in ("src", "tests"):
        base_dir = root / base
        if not base_dir.is_dir():
            continue
        for cache_dir in sorted(base_dir.rglob("__pycache__")):
            removed += 1
            print(f"  purge {cache_dir.relative_to(root)}")
            if not dry_run:
                shutil.rmtree(cache_dir)
    return removed


def rewrite_text(text: str, name: str, dist_name: str) -> tuple[str, int, int]:
    """Replace package tokens line by line, preserving upstream URLs.

    Returns the new text, the number of replacements, and the number of
    lines skipped because they reference the upstream template repository.
    """
    new_lines: list[str] = []
    replaced = 0
    skipped = 0
    for line in text.splitlines(keepends=True):
        if UPSTREAM_URL_PATTERN.search(line):
            skipped += 1
            new_lines.append(line)
            continue
        replaced += line.count(OLD_PACKAGE) + line.count(OLD_DIST)
        new_lines.append(line.replace(OLD_PACKAGE, name).replace(OLD_DIST, dist_name))
    return "".join(new_lines), replaced, skipped


def iter_rewrite_targets(root: Path) -> list[Path]:
    """Resolve allowlist entries and globs to existing files."""
    targets: list[Path] = []
    for rel in REWRITE_ALLOWLIST:
        path = root / rel
        if path.is_file():
            targets.append(path)
    for pattern in REWRITE_GLOBS:
        targets.extend(
            p
            for p in sorted(root.glob(pattern))
            if p.is_file()
            and not str(p.relative_to(root)).startswith(REWRITE_EXCLUDE_PREFIXES)
        )
    return targets


def rewrite_references(root: Path, name: str, dist_name: str, dry_run: bool) -> None:
    """Rewrite every allowlisted file that mentions the old name."""
    for path in iter_rewrite_targets(root):
        original = path.read_text(encoding="utf-8")
        updated, replaced, skipped = rewrite_text(original, name, dist_name)
        if replaced == 0 and skipped == 0:
            continue
        note = f" ({skipped} upstream URL line(s) preserved)" if skipped else ""
        print(f"  rewrite {path.relative_to(root)}: {replaced} replacement(s){note}")
        if not dry_run and updated != original:
            path.write_text(updated, encoding="utf-8")


def rename_package_dir(root: Path, name: str, dry_run: bool) -> None:
    """Rename src/ml_python_base to src/<name>."""
    old_dir = root / "src" / OLD_PACKAGE
    new_dir = root / "src" / name
    if not old_dir.is_dir():
        raise InitError(
            f"src/{OLD_PACKAGE} not found — this clone looks already initialized"
        )
    if new_dir.exists():
        raise InitError(f"src/{name} already exists")
    print(f"  rename src/{OLD_PACKAGE} -> src/{name}")
    if not dry_run:
        old_dir.rename(new_dir)


def create_env_file(root: Path, dry_run: bool) -> None:
    """Copy .env.example to .env when no .env exists yet."""
    env_file = root / ".env"
    example = root / ".env.example"
    if env_file.exists():
        print("  keep existing .env")
        return
    if not example.is_file():
        print("  skip .env (no .env.example found)")
        return
    print("  create .env from .env.example")
    if not dry_run:
        shutil.copyfile(example, env_file)


def check_level(root: Path, level: str) -> bool:
    """Validate ``level`` before anything is written.

    Returns False when the clone has no level definitions (a template older
    than levels): there is nothing to select and every skill is carried.
    """
    path = root / LEVELS_FILE
    if not path.is_file():
        if level not in (DEFAULT_LEVEL, FULL_LEVEL):
            raise InitError(f"no {LEVELS_FILE} in this clone; cannot select '{level}'")
        return False
    try:
        declared = set(tomllib.loads(path.read_text(encoding="utf-8")).get("level", {}))
    except tomllib.TOMLDecodeError as exc:
        raise InitError(f"invalid {LEVELS_FILE}: {exc}") from exc
    known = declared | {FULL_LEVEL}
    if level not in known:
        raise InitError(
            f"unknown harness level '{level}'. Defined: {', '.join(sorted(known))}"
        )
    return True


def write_level_selection(root: Path, level: str, dry_run: bool) -> None:
    """Write ``harness.toml`` selecting ``level``; never overwrite a project's own."""
    path = root / SELECTION_FILE
    if path.exists():
        print(f"  keep existing {SELECTION_FILE}")
        return
    print(f"  select harness level '{level}' ({SELECTION_FILE})")
    if dry_run:
        return
    path.write_text(
        "# Which governed skills this project carries (ADR-0003).\n"
        "# Levels are defined in .github/harness-levels.toml. Skills outside the\n"
        "# selection stay in .github/skills*/ as optional add-ons: not linked into\n"
        "# native views and not listed in adapters. Edit, then `make sync-skills`.\n"
        "[skills]\n"
        f'level = "{level}"\n'
        "include = []   # optional skills to switch on\n"
        "exclude = []   # level skills to switch off\n",
        encoding="utf-8",
    )


def run(
    name: str, root: Path, dry_run: bool, force: bool, level: str = DEFAULT_LEVEL
) -> None:
    """Execute the full initialization flow."""
    validate_name(name)
    # Before the git check and any write: a typo in LEVEL must not leave a
    # half-renamed tree behind.
    has_levels = check_level(root, level)
    dist_name = name.replace("_", "-")
    ensure_clean_git_tree(root, force)
    # Validate the rename precondition before touching anything.
    if not (root / "src" / OLD_PACKAGE).is_dir():
        raise InitError(
            f"src/{OLD_PACKAGE} not found — this clone looks already initialized"
        )

    mode = "DRY RUN — no files will be written" if dry_run else "applying changes"
    print(f"Initializing project {name!r} (dist: {dist_name!r}) — {mode}")
    purge_pycache(root, dry_run)
    rename_package_dir(root, name, dry_run)
    rewrite_references(root, name, dist_name, dry_run)
    create_env_file(root, dry_run)
    if has_levels:
        write_level_selection(root, level, dry_run)
    print("Done. Next steps (chained automatically by `make init`):")
    print("  make install && make format && make sync-skills")
    print("  make template-remote-setup && make ci")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--name", required=True, help="new package name (e.g. my_project)"
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="repository root (defaults to this script's repo)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print every action without writing anything",
    )
    parser.add_argument(
        "--level",
        default=DEFAULT_LEVEL,
        help=f"harness level to carry (default: {DEFAULT_LEVEL}; or {FULL_LEVEL})",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="proceed even if the git working tree is dirty",
    )
    args = parser.parse_args(argv)
    try:
        run(args.name, args.root.resolve(), args.dry_run, args.force, args.level)
    except InitError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
