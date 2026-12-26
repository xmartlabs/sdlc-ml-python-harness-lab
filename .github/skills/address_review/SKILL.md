---
name: address_review
description: Use when the author of a pull request wants to act on the review comments their PR received, e.g. "address the review comments", "fix what the reviewer said on my PR", "answer the review on <PR link>", "atendé los comentarios del PR". Reads every open review thread, fixes or argues each one, and before closing a thread asks whether the lesson generalises; if it does, drafts a memory/ entry (or flags an ADR) in the same PR so the reviewer validates it with the fix. Replies on each thread with the fixing commit and a marker, only after the user approves.
argument-hint: "[<pr-link>] [--only <comment-url>]"
summary: Act on a PR's review threads and turn each generalisable comment into a memory/ entry in the same PR
family: documentation-memory
visibility: internal
profile: core
auto_trigger: true
maturity: experimental
risk: network
small_model_path: false
triggers:
  - address_review
  - address the review
  - address review comments
  - fix the review comments
  - answer the review
  - reviewer comments on my pr
  - atendé los comentarios del pr
---

# Skill: address_review

## Purpose

A review comment the author acts on is the cheapest lesson this team gets: a
teammate found a real problem, the author agreed and changed the code. Today
the fix lands and the lesson stays in the thread. Weeks later another person
makes the same mistake in another file. This skill closes that gap at the one
moment the agent holds the comment, the code and the fix together, and asks
one question before the thread is closed: **would this bite someone else,
somewhere else?**

It is portable: it reads the PR with `gh`, writes only to the files the fix
needs plus `memory/` (or a proposed ADR), and its mechanics live in
`scripts/threads.py` (Python 3 standard library, no network).

## Hard rules

- **The author's PR only.** Run it on a PR whose author is the active `gh`
  user, or that the user says is theirs. To review someone else's PR, use the
  repository's review skill (`review_pr` where it has one).
- **Nothing is posted without a yes.** Show the plan (Step 4) and the replies
  (Step 7) and ask once each. A reply is the only write to GitHub; never
  resolve threads, approve, request reviewers, merge or edit the PR.
- **Git actions follow the repository's policy.** Where it says agents only
  recommend commits and pushes, prepare the commit message and hand it to the
  user; the reply needs the pushed sha, so Step 7 waits for it.
- **No force push while the PR is in review.** A rewritten history breaks the
  link between a thread and the commit that fixed it. Fix with new commits; the
  PR is squashed at merge anyway.
- **Disagreeing is a valid outcome.** A comment that is wrong, or that
  contradicts an accepted ADR, gets a reasoned `Not changed:` reply, not a
  change made to please the reviewer.
- **Memory is earned, not dumped.** One fact per entry, only when it
  generalises beyond this diff. Most threads record nothing; that is fine.
- **Say what you are doing.** One short line when the threads are read, one
  per thread as it is handled.

## Setup

- `SKILL_DIR`: the folder this file is in. Call
  `python3 -I "$SKILL_DIR/scripts/threads.py"`.
- `T`: a new temporary directory (the session scratchpad, or `mktemp -d`),
  never inside a repository.
- Language of replies: the language the thread was written in. Memory entries
  and ADRs follow the repository's language rule (English here).

## Step 1: Find the PR

A link argument wins. Otherwise the PR of the current branch:
`gh pr view --json number,url,author,headRefName,headRefOid`. No PR: say so
and stop. Check `author.login` against `gh api user --jq .login`; if they
differ, ask whether the user really is the author before going on.

## Step 2: Read the open threads

```bash
gh api graphql -F owner=<O> -F name=<R> -F n=<N> -f query='
query($owner:String!,$name:String!,$n:Int!){repository(owner:$owner,name:$name){
 pullRequest(number:$n){number headRefOid author{login}
  reviewThreads(first:100){nodes{id isResolved isOutdated path line originalLine
   comments(first:50){nodes{databaseId url body createdAt author{login __typename}}}}}}}}' > "$T/threads.json"
python3 -I "$SKILL_DIR/scripts/threads.py" open "$T/threads.json" > "$T/open.json"
```

`open` keeps threads that are unresolved, opened by someone other than the PR
author, and whose last comment is not the author's reply with this skill's
marker. A reviewer who answers after that reply puts the thread back in
`open`, with every reply under `replies`: read the last one, it is the
pushback to handle. The rest is listed under `skipped` with the reason.
`--only <comment-url>` narrows to the thread holding that comment; a URL that
matches no thread exits 2 instead of reporting nothing open.
Report: "N open threads (P from people, B from bots), S skipped."

## Step 3: Understand each thread

For each open thread, read the comment, its replies and the code at `path`
and `line` on the PR head, and enough around it to judge. Classify:

| Class | When | Outcome |
|---|---|---|
| `fix` | The comment is right | Change the code (and a test when it is a behaviour bug) |
| `discuss` | It is wrong, out of scope, or contradicts an accepted ADR | No change; a `Not changed:` reply with the reason and the ADR or doc that backs it |
| `question` | It asks, it does not ask for a change | Answer it; change nothing unless the answer shows a bug |

Check `docs/adr/` when the comment touches a design choice: an accepted ADR
that already settles it is the reason for `discuss`, not something to
override.

## Step 4: Decide what is worth remembering

For every `fix`, and for a `discuss` that exposed a misunderstanding, ask the
compounding question and pick one:

| Verdict | Test | Writes |
|---|---|---|
| `learning` | A non-obvious fact or gotcha that someone could hit in another file or another PR | One entry in `memory/learnings.md` |
| `pattern` | A convention new code should follow, seen in this PR and (when you can show it) elsewhere | One entry in `memory/patterns.md` |
| `adr` | The thread settled a hard-to-reverse design choice that no ADR records | A proposed ADR via the repository's ADR command, status `Proposed`; never `Accepted` |
| `local` | Specific to this diff: a typo, a missed case in this function, naming | Nothing |

Before writing a `learning` or `pattern`, look for one that already says it:

```bash
python3 -I "$SKILL_DIR/scripts/threads.py" similar --query "<the lesson in a sentence>" memory/learnings.md memory/patterns.md docs/adr/*.md
```

It matches learnings headings, ADR titles and the `- **...**` bullets of
`patterns.md`. Exit 2 means a file could not be read (a typo, or a glob that
matched nothing and reached the script as `docs/adr/*.md`): the result lists
it under `unreadable`, and an empty `hits` then proves nothing. Fix the paths
and run it again. A close match means update or link that entry instead of
adding one. If the
lesson **contradicts** an existing entry or ADR, do not overwrite it: say so in
the plan and let the user decide.

Show the plan, one line per thread (class, verdict, the files the fix touches,
the memory entry title if any), and ask: **"Go ahead?"**

## Step 5: Apply

Make the fixes. Write each memory entry in the repository's format, from the
repository root:

```bash
# learning: the dated entry; the title/date separator comes from memory/README.md's template
python3 -I "$SKILL_DIR/scripts/threads.py" entry --title "<lesson, not the bug>" \
  --fact "<one or two sentences>" --why "<consequence>" --how "<what to do next time>" \
  --source "<thread url>"
# pattern: one bullet
python3 -I "$SKILL_DIR/scripts/threads.py" pattern --title "<the rule in a sentence>" \
  --rule "<what new code does, and where>" --source "<thread url>"
```

Where each goes:

- **learning**: at the top of `memory/learnings.md`, directly below the
  template comment (newest first; the file has no sections).
- **pattern**: as a bullet at the end of the matching `## ` section of
  `memory/patterns.md`; when none fits, a new section above
  `<!-- Add new patterns above this line -->`.

Write the lesson in your
own words, naming the code concepts a future reader would search for, not the
reviewer's phrasing. Run the repository's checks the fix needs (its verify
command). Fixes and memory entries go in the same PR, so the reviewer reads
the lesson next to the fix.

## Step 6: Commit and push

Follow the repository's git policy. Where agents only recommend git actions,
prepare one commit per logical fix (memory entries ride with their fix), show
the commands, and wait for the user to push. Then read the pushed sha of each
fix (`git log --format=%h -1 -- <path>` or the commit the user names).

## Step 7: Reply on each thread

Build each reply with the script, so every reply carries the marker the
team's review-loop measurement counts:

```bash
python3 -I "$SKILL_DIR/scripts/threads.py" reply --outcome fixed --sha <sha> [--recorded learnings|patterns] [--adr "<title>"] [--note "<one line>"]
python3 -I "$SKILL_DIR/scripts/threads.py" reply --outcome not-changed --reason "<why, with the ADR or doc>"
```

Show all replies and ask once: **"Post the replies?"** On yes, for each thread:

```bash
gh api repos/<O>/<R>/pulls/<N>/comments/<commentId>/replies -f body="$(cat "$T/reply-<commentId>.md")"
```

Never resolve the thread; the reviewer does that after reading the fix.

## Step 8: Report

In the user's language: threads fixed, discussed and answered; memory entries
and ADRs proposed (file and title); replies posted; anything left open and why.
