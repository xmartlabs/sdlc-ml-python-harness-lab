#!/usr/bin/env python3
"""address_review mechanics: review threads in, reply bodies and memory checks out.

Python 3 standard library only, no network. The agent fetches with `gh` and
passes the JSON in; this script never calls GitHub.

Subcommands:

  open     <graphql.json> [--only URL]  open threads to address, as JSON
  reply    --outcome fixed|not-changed  the reply body, with the marker
  similar  --query TEXT FILE...         memory headings and pattern bullets that
                                        share words with TEXT
  entry    --title ... --fact ...       a learnings entry in memory/README.md's format
  pattern  --title ... --rule ...       a patterns bullet

The marker `<!-- address_review:v1 -->` is a contract: a measurement of the
review loop (for example a weekly report) counts replies that carry it. Change
it only together with any such reader, and bump the version.
"""

# The CLI's interface is stdout: it prints the JSON or text the agent reads.
# ruff: noqa: T201

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

MARKER = "<!-- address_review:v1 -->"
MEMORY_FILES = {"learnings": "memory/learnings.md", "patterns": "memory/patterns.md"}
_SHA = re.compile(r"^[0-9a-f]{7,40}$")
_WORD = re.compile(r"[a-z0-9_]{3,}")
_STOP = frozenset(
    [
        "the",
        "and",
        "for",
        "that",
        "this",
        "with",
        "from",
        "when",
        "are",
        "not",
        "but",
        "its",
        "was",
        "has",
        "have",
        "into",
        "only",
        "than",
        "then",
        "them",
        "they",
        "their",
        "there",
        "which",
        "while",
        "would",
        "should",
        "could",
        "does",
        "done",
        "use",
        "uses",
        "used",
        "one",
        "two",
        "all",
        "any",
        "can",
        "may",
        "must",
        "per",
        "via",
        "out",
        "new",
        "old",
    ]
)


def _comments(thread: dict) -> list[dict]:
    return (thread.get("comments") or {}).get("nodes") or []


def _login(comment: dict) -> str:
    return ((comment.get("author") or {}).get("login")) or "ghost"


def _is_bot(comment: dict) -> bool:
    author = comment.get("author") or {}
    return author.get("__typename") == "Bot" or _login(comment).endswith("[bot]")


def _answered(comments: list[dict], author: str) -> bool:
    """The thread's last word is the author's reply carrying the marker.

    A reviewer who answers after that reply reopens the thread, and a marker
    quoted by anyone but the author hides nothing.
    """
    last = comments[-1]
    return _login(last) == author and MARKER in (last.get("body") or "")


def open_threads(doc: dict, only: str | None = None) -> dict:
    """Normalise a reviewThreads GraphQL answer into the threads to address.

    A thread is to address when it is unresolved, it was opened by someone
    other than the PR author, and its last comment is not the author's reply
    with the marker. Everything else is listed under `skipped` with the
    reason, so the counts add up. `only` keeps the one thread that has a
    comment with that URL; no such thread is an error, not "nothing open".
    """
    pr = ((doc.get("data") or {}).get("repository") or {}).get("pullRequest")
    if not pr:
        raise ValueError("no data.repository.pullRequest in the GraphQL answer")
    author = ((pr.get("author") or {}).get("login")) or ""
    out: dict = {
        "pr": pr.get("number"),
        "author": author,
        "headSha": pr.get("headRefOid"),
        "open": [],
        "skipped": [],
    }
    for thread in (pr.get("reviewThreads") or {}).get("nodes") or []:
        comments = _comments(thread)
        if not comments:
            continue
        if only is not None and only not in {c.get("url") for c in comments}:
            continue
        first = comments[0]
        base = {
            "threadId": thread.get("id"),
            "commentId": first.get("databaseId"),
            "path": thread.get("path"),
            "url": first.get("url"),
        }
        if thread.get("isResolved"):
            out["skipped"].append({**base, "reason": "resolved"})
        elif _login(first) == author:
            out["skipped"].append({**base, "reason": "opened-by-author"})
        elif _answered(comments, author):
            out["skipped"].append({**base, "reason": "already-answered"})
        else:
            out["open"].append(
                {
                    **base,
                    "line": thread.get("line") or thread.get("originalLine"),
                    "outdated": bool(thread.get("isOutdated")),
                    "reviewer": _login(first),
                    "reviewerKind": "bot" if _is_bot(first) else "person",
                    "body": first.get("body") or "",
                    "replies": [
                        {"author": _login(c), "body": c.get("body") or ""}
                        for c in comments[1:]
                    ],
                }
            )
    out["counts"] = {"open": len(out["open"]), "skipped": len(out["skipped"])}
    if only is not None and not (out["open"] or out["skipped"]):
        raise ValueError(f"no review thread has a comment at {only}")
    return out


def _one_line(text: str, what: str) -> str:
    text = " ".join((text or "").split())
    if not text:
        raise ValueError(f"{what} is empty")
    return text.rstrip(".")


def reply_body(
    *,
    outcome: str,
    sha: str | None = None,
    reason: str | None = None,
    note: str | None = None,
    recorded: list[str] | None = None,
    adr: str | None = None,
) -> str:
    """The reply posted on a thread. First line is the outcome; the marker closes it."""
    if outcome == "fixed":
        if not sha or not _SHA.match(sha):
            raise ValueError("outcome fixed needs --sha, a 7 to 40 hex commit id")
        lines = [f"Addressed in {sha}."]
    elif outcome == "not-changed":
        lines = [f"Not changed: {_one_line(reason or '', '--reason')}."]
    else:
        raise ValueError(f"unknown outcome {outcome!r}")
    if note:
        lines.append(_one_line(note, "--note") + ".")
    for kind in recorded or []:
        if kind not in MEMORY_FILES:
            raise ValueError(f"--recorded takes {sorted(MEMORY_FILES)}, not {kind!r}")
        lines.append(f"Recorded in {MEMORY_FILES[kind]}.")
    if adr:
        lines.append(f"ADR candidate: {_one_line(adr, '--adr')}.")
    lines.append(MARKER)
    return "\n".join(lines)


def _words(text: str) -> set[str]:
    return {w for w in _WORD.findall(text.lower()) if w not in _STOP}


_HEADING = re.compile(r"^#{1,2} (\S.*)$")
#: A patterns.md entry: `- **Rule in a sentence.** Detail...`
_BULLET = re.compile(r"^- \*\*(.+?)\*\*")


def similar(query: str, files: list[Path], limit: int = 5) -> dict:
    """Memory and ADR entries that share words with the query, best first.

    A cheap duplicate check before writing an entry: it reads `# ` and `## `
    headings (learnings entries, ADR titles) and `- **...**` bullets
    (patterns), and scores by shared words. A file it cannot read is listed
    under `unreadable`: an empty `hits` then does not mean "nothing similar".
    """
    want = _words(query)
    hits = []
    unreadable = []
    for path in files:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            unreadable.append(str(path))
            continue
        for number, line in enumerate(text.splitlines(), 1):
            match = _HEADING.match(line) or _BULLET.match(line)
            if match is None:
                continue
            heading = match[1].strip()
            shared = want & _words(heading)
            if shared:
                hits.append(
                    {
                        "file": str(path),
                        "line": number,
                        "heading": heading,
                        "shared": sorted(shared),
                        "score": len(shared),
                    }
                )
    hits.sort(key=lambda h: (-h["score"], h["file"], h["line"]))
    return {"hits": hits[:limit], "unreadable": unreadable}


#: The entry template in memory/README.md: `## <short title><separator><YYYY-MM-DD>`.
_TEMPLATE = re.compile(r"^## <short title>(.+?)<YYYY-MM-DD>\s*$", re.MULTILINE)


def _separator(readme: Path) -> str:
    """The title/date separator memory/README.md's template uses."""
    try:
        text = readme.read_text(encoding="utf-8")
    except OSError as err:
        raise ValueError(f"cannot read the entry template in {readme}: {err}") from err
    match = _TEMPLATE.search(text)
    if match is None:
        raise ValueError(f"no `## <short title>...<YYYY-MM-DD>` template in {readme}")
    return match[1]


def entry(
    *,
    title: str,
    fact: str,
    why: str,
    how: str,
    date: str | None = None,
    source: str | None = None,
    readme: Path = Path("memory/README.md"),
) -> str:
    """A learnings entry in the shape memory/README.md asks for, separator included."""
    day = date or dt.date.today().isoformat()
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", day):
        raise ValueError("--date must be YYYY-MM-DD")
    heading = f"## {_one_line(title, '--title')}{_separator(readme)}{day}"
    body = [heading, "", _one_line(fact, "--fact") + "."]
    if source:
        body[-1] += f" Found in review: {source}."
    body += [
        "",
        f"**Why it matters:** {_one_line(why, '--why')}.",
        f"**How to apply:** {_one_line(how, '--how')}.",
    ]
    return "\n".join(body) + "\n"


def pattern(*, title: str, rule: str, source: str | None = None) -> str:
    """A patterns.md bullet: `- **Title.** Rule.`, to go under the matching section."""
    line = f"- **{_one_line(title, '--title')}.** {_one_line(rule, '--rule')}."
    if source:
        line += f" Found in review: {source}."
    return line + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("open", help="threads to address, from a GraphQL answer")
    p.add_argument("graphql", type=Path)
    p.add_argument("--only", help="the URL of a comment in the one thread to address")

    p = sub.add_parser("reply", help="the reply body for one thread")
    p.add_argument("--outcome", required=True, choices=["fixed", "not-changed"])
    p.add_argument("--sha")
    p.add_argument("--reason")
    p.add_argument("--note")
    p.add_argument("--recorded", action="append", choices=sorted(MEMORY_FILES))
    p.add_argument("--adr")

    p = sub.add_parser("similar", help="existing entries close to a new one")
    p.add_argument("--query", required=True)
    p.add_argument("--limit", type=int, default=5)
    p.add_argument("files", nargs="+", type=Path)

    p = sub.add_parser("entry", help="a learnings entry in the repository's format")
    for name in ("title", "fact", "why", "how"):
        p.add_argument(f"--{name}", required=True)
    p.add_argument("--date")
    p.add_argument("--source", help="the thread URL")
    p.add_argument(
        "--readme",
        type=Path,
        default=Path("memory/README.md"),
        help="the file whose template sets the format",
    )

    p = sub.add_parser("pattern", help="a patterns bullet")
    p.add_argument("--title", required=True)
    p.add_argument("--rule", required=True)
    p.add_argument("--source", help="the thread URL")

    args = parser.parse_args(argv)
    try:
        if args.cmd == "open":
            doc = json.loads(args.graphql.read_text(encoding="utf-8"))
            print(json.dumps(open_threads(doc, only=args.only), indent=2))
        elif args.cmd == "reply":
            print(
                reply_body(
                    outcome=args.outcome,
                    sha=args.sha,
                    reason=args.reason,
                    note=args.note,
                    recorded=args.recorded,
                    adr=args.adr,
                )
            )
        elif args.cmd == "similar":
            found = similar(args.query, args.files, args.limit)
            print(json.dumps(found, indent=2))
            if found["unreadable"]:
                print(
                    "address_review: could not read "
                    + ", ".join(found["unreadable"])
                    + "; the duplicate check is incomplete",
                    file=sys.stderr,
                )
                return 2
        elif args.cmd == "entry":
            print(
                entry(
                    title=args.title,
                    fact=args.fact,
                    why=args.why,
                    how=args.how,
                    date=args.date,
                    source=args.source,
                    readme=args.readme,
                ),
                end="",
            )
        else:
            print(pattern(title=args.title, rule=args.rule, source=args.source), end="")
    except ValueError as err:
        print(f"address_review: {err}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
