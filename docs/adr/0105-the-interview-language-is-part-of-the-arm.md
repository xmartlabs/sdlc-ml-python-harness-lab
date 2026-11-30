# ADR-0105: The interview language is part of the arm

- **Status:** Accepted
- **Date:** 2026-11-29
- **Deciders:** Marcos Soto
- **Related:** [ADR-0081](0081-reasoning-effort-is-part-of-the-arm.md),
  [ADR-0068](0068-a-case-can-start-from-its-own-files.md),
  [ADR-0104](0104-healthtech-is-a-family-of-three-questions.md)

## Context

The healthtech interview cases (`intake-play-t1` to `intake-play-t3`, `sbar-prep-v1`)
have a synthetic patient who speaks one language. The owner wants to pick the
interview language when creating a run, Spanish or English, so the patient and the
model speak the same language.

The language is not cosmetic. Tiers t2 and t3 are harder partly because the patient
speaks colloquial Rioplatense Spanish. An English run of t2 is therefore a different
measurement, not a translation of the same one. If the language were a free setting
outside the arm, two runs in different languages would share a condition hash, sit in
one arm and be averaged together. Reasoning effort had the same problem
(ADR-0081), and the fix there applies here too.

## Decision

We will make the interview language a per-run, recorded and locked part of the arm.

- **Authoring.** `task.yaml` gains an optional `languages` mapping of language code to
  starter directory. The first key is the case's default language, and its directory
  must equal `starter`. There is one starter per language because the starter carries
  the patient tool and its encoded patient. Every directory must be under
  `benchmarks/`. Codes match `^[a-z]{2}$`, and a mapping needs at least two entries.
  A bad mapping is an import error, like any other bad task.yaml field.
- **Storage.** Case import (create and refresh) stores the mapping in
  `Case.metadata_json["languages"]` as a list of `[lang, dir]` pairs in file order. A
  list, so the default stays first through the JSON column. A refresh removes the key
  when the yaml drops it.
- **The run.** `RunConfig.case_language` (and `RunConfigCreate`) is a new column,
  `VARCHAR NOT NULL DEFAULT ''`. `""` means the case's default language, which is what
  every historical run had. Preflight refuses a language on a case without
  `languages`, and a language the case does not offer, on dry runs too, because the
  value is recorded and hashed. A value equal to the default is stored as given and is
  not normalised to `""`. Retry, clone and continuation carry the value.
- **The runner.** The worker resolves the language (the one asked for, else the first)
  into `data/runs/<run_id>/case_spec.json` as `"language"` and points `"starter_dir"`
  at that language's starter. `bench_run.py` seeds the workspace from `starter_dir`
  and diffs against the same spec, so the diff is taken against that language's own
  starter. A case without `languages` gets no `language` key, so its spec is
  unchanged.
- **The case side.** The grader reads `"language"` from `case_spec.json` to pick the
  persona. Personas live as `grader/persona.json` (the default language) and
  `grader/persona.<lang>.json`. The tamper guard names both starters, and the patient
  tool's `rules` opens with "Interview language: ...".
- **The arm.** `compute_condition_hash` adds the *resolved* language when non-empty,
  so `""` and the default spelled out are the same arm, and every historical or
  one-language run keeps its hash. `case_language` is in `CONDITION_FIELDS`, in the
  experiment launch lock, and in `launch_config`. The model-comparison arm shape and
  the harness-level ladder may pin it. A `harness_evaluation` design that varies it is
  refused, as varying effort is: language and harness effects would be confounded.
- **The UI.** The cases API returns `languages: string[]` (codes, default first;
  `[]` for none). The guided Models flow adds a Language step for a case with two or
  more, with the default preselected, and pins the choice in every arm. The run forms
  that already offer effort get the same selector. The run page's Condition panel
  shows the language.

## Consequences

- A language comparison is a `subject_validation` or `discovery` experiment, or two
  model-comparison families read side by side. It cannot hide inside a harness
  comparison.
- The lock sends the language exactly as the first launch recorded it. A relaunch
  must repeat `""` or the explicit code; the Experiments page does this from
  `launch_config`.
- The worker raises when a queued run names a language its case no longer offers,
  for example after a task.yaml edit between queueing and running. The run fails
  instead of interviewing in a language nobody chose.
- A batch (`POST /api/runs/batch`) has no language axis: its runs speak each case's
  default. Comparing languages goes through experiments.
- Forms whose launch config is shared by several cases (New evaluation, the
  Experiments launch panel) offer the language only for a single case. A shared
  language could otherwise reach a case that does not offer it.

## Alternatives considered

- **Store the mapping as a dict.** Rejected: the default is "the first entry", and
  relying on key order through JSON and every reader is fragile. Pairs make the order
  part of the data.
- **Normalise the default to `""`.** Rejected: the value stays what the person asked
  for, and the hash already treats both spellings as one arm by hashing the resolved
  language.
- **One starter with both personas, language picked at run time by the tool.**
  Rejected: the agent could read the other language's patient, and the diff against
  the starter would mix both.
- **Language as a free run setting outside the hash.** Rejected for the reason in
  Context: two measurements would share one arm.
