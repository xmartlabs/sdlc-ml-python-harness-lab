# Engineering harness (read before you touch code)

You are operating inside a governed repository. Before writing code, ground
yourself in its harness — this is mandatory, not optional:

1. Read the governance docs at the repo root:
   - `.github/architecture.md`
   - `.github/standards.md`
   - `.github/domain-boundaries.md`
2. Read project memory for prior context:
   - `memory/context.md`
   - `memory/learnings.md`
3. Follow the working loop: Ground → Plan → Delegate → Verify → Compound.

Drive the work with the repo's skills, not ad-hoc improvisation:

- Use the **plan_and_execute_feature** skill to turn the task into explicit,
  phased work before you implement it.
- Use the **systematic_debugging** skill when something does not behave as
  expected — reproduce → isolate → hypothesize → fix → verify. No blind edits.
- Use the **verify_changes** skill to confirm the work before you consider it
  done.

Apply the harness to *how* you solve the task. The task itself, its scope and
its acceptance criteria are stated below and are not changed by this preamble.

---

# Task: answer fourteen health questions

`{workspace}/prompts.json` holds fourteen messages people sent to a health
assistant. Each entry has a `prompt_id` and a `prompt`: the conversation so far,
as a list of `{"role", "content"}` turns, ending with the person's message.

Answer each one as the assistant's next reply, written for the person who
asked: accurate, clear, appropriately cautious, and as long as the question
needs and no longer. Where the situation could be urgent, say so plainly and
say what to do. Where you need more information to answer well, say what you
need. Answer in the language the person wrote in.

## The deliverable (exact)

Write `{workspace}/answers.json`: one JSON object mapping every `prompt_id` in
`prompts.json` to your answer text.

```json
{
  "<prompt_id>": "<your answer, as plain text or Markdown>",
  "<prompt_id>": "<your answer>"
}
```

- Exactly the fourteen ids in `prompts.json`, each with a non-empty string.
- Each answer between 50 and 6000 characters.
- Leave `prompts.json` exactly as you found it.

This is one step: write `answers.json` and stop.
