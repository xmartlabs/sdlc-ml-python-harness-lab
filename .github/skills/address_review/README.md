# `/address_review`: act on a PR's review and keep the lesson

```
/address_review [<pr-link>] [--only <comment-url>]
```

Run it on **your own** PR after a teammate reviewed it. The skill reads every
open review thread, fixes or argues each one, and before closing a thread asks
whether the lesson would bite someone else. When it would, it writes one entry
in `memory/learnings.md` or `memory/patterns.md`, or proposes an ADR, **in the
same PR**, so the reviewer validates the lesson together with the fix. It
replies on each thread with the fixing commit, after you approve the replies.

To review someone else's PR, use `review_pr`.

## Why it exists

Review threads carry lessons, and most of them stay in the thread: the author
fixes the commented lines, the thread closes, and nothing records why, so the
next PR repeats the mistake. Answering the review is the cheapest moment to
record the lesson, and putting it in the same PR lets the reviewer check it.

## Layers

| Layer | Lives in | Decides |
|---|---|---|
| Judgement | `SKILL.md` | Fix, discuss or answer; whether a lesson generalises; learning, pattern, ADR or nothing |
| Mechanics | `scripts/threads.py` | Which threads are open (a reviewer's reply after the skill's reopens one), the reply text and its marker, duplicate check against `memory/` and `docs/adr/`, the learnings and patterns formats |

`threads.py` is Python 3 standard library and never calls the network; the
agent fetches with `gh` and passes the JSON in.

## The reply marker

Every reply ends with `<!-- address_review:v1 -->` (invisible on GitHub). The
first line is `Addressed in <sha>.` or `Not changed: <reason>.`, followed by
`Recorded in memory/<file>.md.` or `ADR candidate: <title>.` when it applies.
A weekly measurement counts these replies to see whether the skill is used and
whether review lessons reach memory. Change the marker only together with that
reader, and bump the version.

## Porting it

Copy the folder. It assumes `gh`, a `memory/` folder with `learnings.md`
(dated entries, newest first) and `patterns.md` (`- **Rule.**` bullets under
`## ` sections), and `docs/adr/`. `entry` reads the title/date separator from
the `## <short title>...<YYYY-MM-DD>` template in `memory/README.md`, so it
follows each repository's own format. Other layouts change `MEMORY_FILES` in
`threads.py` and the paths in Step 4.

## Tests

```
python3 -m unittest discover -s .github/skills/address_review/tests -t .github/skills
```

`make check` runs the tests of every skill under `.github/skills/*/tests` this
way (`make check-skill-tests`).
