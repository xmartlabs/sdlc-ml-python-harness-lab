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
