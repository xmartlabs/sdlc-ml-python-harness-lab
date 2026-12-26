"""threads.py: which threads to address, the reply marker and the memory checks."""

from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

_SPEC = importlib.util.spec_from_file_location(
    "threads", Path(__file__).resolve().parents[1] / "scripts" / "threads.py"
)
threads = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(threads)


def _comment(login: str, body: str, typename: str = "User", cid: int = 1) -> dict:
    return {
        "databaseId": cid,
        "author": {"login": login, "__typename": typename},
        "body": body,
        "url": f"https://example.test/c/{cid}",
    }


def _thread(tid: str, comments: list[dict], resolved: bool = False) -> dict:
    return {
        "id": tid,
        "isResolved": resolved,
        "isOutdated": False,
        "path": "src/a.py",
        "line": 10,
        "originalLine": 10,
        "comments": {"nodes": comments},
    }


def _doc(nodes: list[dict], author: str = "dev") -> dict:
    return {
        "data": {
            "repository": {
                "pullRequest": {
                    "number": 7,
                    "author": {"login": author},
                    "headRefOid": "a" * 40,
                    "reviewThreads": {"nodes": nodes},
                }
            }
        }
    }


class OpenThreads(unittest.TestCase):
    def test_keeps_an_unresolved_reviewer_thread(self) -> None:
        out = threads.open_threads(
            _doc([_thread("T1", [_comment("rev", "Off by one")])])
        )
        self.assertEqual(out["counts"], {"open": 1, "skipped": 0})
        self.assertEqual(out["open"][0]["reviewerKind"], "person")
        self.assertEqual(out["open"][0]["commentId"], 1)

    def test_skips_resolved_author_and_answered_threads_with_reasons(self) -> None:
        answered = [
            _comment("rev", "Rename it"),
            _comment("dev", "Addressed in abc1234.\n" + threads.MARKER, cid=2),
        ]
        out = threads.open_threads(
            _doc(
                [
                    _thread("T1", [_comment("rev", "x")], resolved=True),
                    _thread("T2", [_comment("dev", "note to self")]),
                    _thread("T3", answered),
                ]
            )
        )
        reasons = sorted(s["reason"] for s in out["skipped"])
        self.assertEqual(reasons, ["already-answered", "opened-by-author", "resolved"])
        self.assertEqual(out["open"], [])

    def test_a_reviewer_reply_after_the_marker_reopens_the_thread(self) -> None:
        pushback = [
            _comment("rev", "Rename it"),
            _comment("dev", "Addressed in abc1234.\n" + threads.MARKER, cid=2),
            _comment("rev", "This does not fix the null case", cid=3),
        ]
        out = threads.open_threads(_doc([_thread("T1", pushback)]))
        self.assertEqual(out["counts"], {"open": 1, "skipped": 0})
        self.assertEqual(
            out["open"][0]["replies"][-1]["body"], "This does not fix the null case"
        )

    def test_a_marker_quoted_by_someone_else_does_not_hide_the_thread(self) -> None:
        quoted = [
            _comment("rev", "Rename it"),
            _comment("rev", "Earlier you wrote " + threads.MARKER, cid=2),
        ]
        out = threads.open_threads(_doc([_thread("T1", quoted)]))
        self.assertEqual(out["counts"], {"open": 1, "skipped": 0})

    def test_only_narrows_to_one_thread(self) -> None:
        doc = _doc(
            [
                _thread("T1", [_comment("rev", "a", cid=1)]),
                _thread("T2", [_comment("rev", "b", cid=2)]),
            ]
        )
        out = threads.open_threads(doc, only="https://example.test/c/2")
        self.assertEqual([t["threadId"] for t in out["open"]], ["T2"])
        self.assertEqual(out["counts"], {"open": 1, "skipped": 0})

    def test_only_with_an_unknown_url_is_an_error(self) -> None:
        doc = _doc([_thread("T1", [_comment("rev", "a")])])
        with self.assertRaises(ValueError):
            threads.open_threads(doc, only="https://example.test/c/99")

    def test_marks_bots(self) -> None:
        out = threads.open_threads(
            _doc(
                [
                    _thread(
                        "T1",
                        [
                            _comment(
                                "github-advanced-security[bot]",
                                "Clear-text logging",
                                "Bot",
                            )
                        ],
                    )
                ]
            )
        )
        self.assertEqual(out["open"][0]["reviewerKind"], "bot")

    def test_rejects_an_answer_without_a_pull_request(self) -> None:
        with self.assertRaises(ValueError):
            threads.open_threads({"data": {"repository": None}})


class Reply(unittest.TestCase):
    def test_fixed_reply_starts_with_the_sha_and_ends_with_the_marker(self) -> None:
        body = threads.reply_body(
            outcome="fixed",
            sha="abc1234",
            recorded=["learnings"],
            adr="Keep the unit when the count is missing",
        )
        lines = body.splitlines()
        self.assertEqual(lines[0], "Addressed in abc1234.")
        self.assertIn("Recorded in memory/learnings.md.", lines)
        self.assertIn("ADR candidate: Keep the unit when the count is missing.", lines)
        self.assertEqual(lines[-1], threads.MARKER)

    def test_not_changed_needs_a_reason(self) -> None:
        with self.assertRaises(ValueError):
            threads.reply_body(outcome="not-changed", reason="  ")
        body = threads.reply_body(
            outcome="not-changed", reason="ADR-0023 keeps it open."
        )
        self.assertTrue(body.startswith("Not changed: ADR-0023 keeps it open."))

    def test_fixed_needs_a_real_sha(self) -> None:
        for bad in (None, "HEAD", "xyz1234", "abc"):
            with self.assertRaises(ValueError):
                threads.reply_body(outcome="fixed", sha=bad)

    def test_marker_is_the_v1_contract(self) -> None:
        self.assertEqual(threads.MARKER, "<!-- address_review:v1 -->")


class Memory(unittest.TestCase):
    def test_similar_finds_a_heading_that_shares_words(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "learnings.md"
            path.write_text(
                "# Learnings\n\n## A row-lock race test must wait on the lock: 2026-11-20\n"
                "\n## A Helm chart edit without a version bump: 2026-11-09\n",
                encoding="utf-8",
            )
            out = threads.similar("race between the poll and the row lock", [path])
        self.assertEqual(out["hits"][0]["line"], 3)
        self.assertIn("lock", out["hits"][0]["shared"])
        self.assertEqual(out["unreadable"], [])

    def test_similar_finds_a_pattern_bullet(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "patterns.md"
            path.write_text(
                "# Patterns\n\n## Code & commands\n\n"
                "- **CLI-first workflow.** Prefer `make` targets and `uv` over ad-hoc\n"
                "  commands; check the `Makefile` first.\n\n## Backend service\n\n"
                "- **Telemetry attributes are allowlisted.** Add a name deliberately.\n",
                encoding="utf-8",
            )
            out = threads.similar("telemetry attributes allowlist", [path])
        self.assertEqual(out["hits"][0]["line"], 10)
        self.assertEqual(
            out["hits"][0]["heading"], "Telemetry attributes are allowlisted."
        )

    def test_similar_names_the_files_it_could_not_read(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "learnigs.md"
            out = threads.similar("anything", [missing])
        self.assertEqual(out["unreadable"], [str(missing)])

    def test_similar_exits_2_when_a_file_cannot_be_read(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            # An unmatched shell glob arrives as the literal pattern.
            self.assertEqual(
                threads.main(["similar", "--query", "x", f"{tmp}/docs/adr/*.md"]), 2
            )

    def test_entry_follows_the_readme_separator(self) -> None:
        for separator in (" \N{EM DASH} ", ": "):
            with tempfile.TemporaryDirectory() as tmp:
                readme = Path(tmp) / "README.md"
                readme.write_text(
                    "## How to write a memory entry\n\n```markdown\n"
                    f"## <short title>{separator}<YYYY-MM-DD>\n```\n",
                    encoding="utf-8",
                )
                text = threads.entry(
                    title="Draft edits keep the unit",
                    fact="A missing count drops the unit",
                    why="The bundle can never be approved",
                    how="Read the unit from the rule",
                    date="2026-11-30",
                    source="https://example.test/c/1",
                    readme=readme,
                )
            self.assertTrue(
                text.startswith(f"## Draft edits keep the unit{separator}2026-11-30\n")
            )
            self.assertIn("**Why it matters:** The bundle can never be approved.", text)
            self.assertIn("**How to apply:** Read the unit from the rule.", text)
            self.assertIn("Found in review: https://example.test/c/1.", text)

    def test_entry_without_a_readable_template_is_an_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(ValueError):
            threads.entry(
                title="t",
                fact="f",
                why="w",
                how="h",
                date="2026-11-30",
                readme=Path(tmp) / "README.md",
            )

    def test_pattern_entry_is_a_bullet(self) -> None:
        text = threads.pattern(
            title="Telemetry attributes are allowlisted",
            rule="Add a name to attributes.py deliberately",
            source="https://example.test/c/1",
        )
        self.assertEqual(
            text,
            "- **Telemetry attributes are allowlisted.** Add a name to "
            "attributes.py deliberately. Found in review: "
            "https://example.test/c/1.\n",
        )

    def test_entry_rejects_a_relative_date(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            readme = Path(tmp) / "README.md"
            readme.write_text("## <short title>: <YYYY-MM-DD>\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                threads.entry(
                    title="t",
                    fact="f",
                    why="w",
                    how="h",
                    date="yesterday",
                    readme=readme,
                )


class Cli(unittest.TestCase):
    def test_bad_input_exits_2(self) -> None:
        self.assertEqual(
            threads.main(["reply", "--outcome", "fixed", "--sha", "nope"]), 2
        )

    def test_open_takes_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "threads.json"
            path.write_text(
                json.dumps(_doc([_thread("T1", [_comment("rev", "a")])])),
                encoding="utf-8",
            )
            self.assertEqual(
                threads.main(["open", str(path), "--only", "https://example.test/c/1"]),
                0,
            )
            self.assertEqual(
                threads.main(["open", str(path), "--only", "https://typo"]), 2
            )


if __name__ == "__main__":
    unittest.main()
