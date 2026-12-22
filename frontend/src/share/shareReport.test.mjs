import assert from "node:assert/strict";
import test from "node:test";

import { buildPost, buildReport, defaultLabels, duration, modelName, shortLabels } from "./shareReport.mjs";

const run = (over = {}) => ({
  run_id: "r",
  harness: "claude",
  model: "claude-opus-5-5",
  effort: "",
  passed: 45,
  total: 45,
  steps: [],
  step_count: 5,
  interventions: 0,
  continued: false,
  cost_usd: 10,
  cost_estimated: false,
  minutes: 60,
  final_disagrees: false,
  has_workspace: true,
  ...over
});
const facts = (runs, over = {}) => ({
  case_id: "c",
  case_name: "A case",
  same_case: true,
  text: {},
  recordable: false,
  differed: ["executor_model"],
  runs,
  ...over
});
const steps = (...passed) => passed.map((value, i) => ({ step: i + 1, passed: value, total: 45 }));

// The comparison the page was designed on, with its real numbers.
const opus = facts(
  [
    run({ passed: 43, cost_usd: 13.2746, minutes: 99.3, steps: steps(22, 31, 38, 45, 43) }),
    run({ model: "claude-opus-5-6", cost_usd: 14.516691, minutes: 107.7, steps: steps(22, 30, 38, 45, 45) })
  ],
  {
    text: {
      title: { en: "{names} build a city", es: "{names} construyen una ciudad" },
      request: { en: "a city.", es: "una ciudad." },
      credit: { en: "Map © OSM", es: "Mapa © OSM" }
    }
  }
);
const names = ["Claude Opus 5.5", "Claude Opus 5.6"];

test("the report tells the numbers in both languages", () => {
  const es = buildReport(opus, names, "es", true);
  assert.equal(es.title, "Opus 5.5 y Opus 5.6 construyen una ciudad");
  assert.equal(es.lede, "Los dos recibieron el mismo pedido: una ciudad. Fueron 5 pasos, sin ayuda humana en el medio.");
  assert.deepEqual(es.rows.map((row) => row.values), [
    ["43 de 45", "45 de 45"],
    ["US$ 13,27", "US$ 14,52"],
    ["1 h 39 min", "1 h 48 min"]
  ]);
  assert.deepEqual(es.findings, [
    "Opus 5.6 aprobó más chequeos automáticos: 45 de 45.",
    "Opus 5.5 llegó a 45 de 45 en el paso 4 y terminó con 43 de 45.",
    "Opus 5.6 costó un 9% más y tardó un 8% más que Opus 5.5."
  ]);
  const en = buildReport(opus, names, "en", true);
  assert.deepEqual(en.rows[1].values, ["US$13.27", "US$14.52"]);
  assert.equal(en.findings.length, es.findings.length);
  assert.match(en.how, /same tool \(Claude Code\).*Map © OSM\./);
});

test("the post carries the figures, the caveat and the credit", () => {
  const post = buildPost(buildReport(opus, names, "es", false), names, "es");
  assert.match(post, /^Les pedí lo mismo a Claude Opus 5\.5 y Claude Opus 5\.6: una ciudad\./);
  assert.match(post, /Resultados \(Opus 5\.5 → Opus 5\.6\):\n• Chequeos automáticos: 43 de 45 → 45 de 45\n/);
  assert.match(post, /un ejemplo, no un promedio/);
  assert.match(post, /Mapa © OSM\.$/);
});

test("the post says what the page says after an edit", () => {
  const report = { ...buildReport(opus, names, "en", false), findings: ["My own reading."] };
  const post = buildPost(report, names, "en");
  assert.match(post, /My own reading\./);
  assert.doesNotMatch(post, /passed the most/);
});

test("a missing number is said, never shown as zero or compared", () => {
  const report = buildReport(facts([run({ cost_usd: null, minutes: null }), run({ passed: null, total: null })]), ["A", "B"], "en", false);
  assert.deepEqual(report.rows.map((row) => row.values), [
    ["45 of 45", "not reported"],
    ["not reported", "US$10.00"],
    ["not reported", "1 h"]
  ]);
  assert.deepEqual(report.findings, []);
  assert.equal(report.rows[0].best, null);
  const none = facts([run({ cost_usd: null }), run({ cost_usd: null })]);
  assert.deepEqual(buildReport(none, ["A", "B"], "en", false).rows.map((row) => row.key), ["checks", "time"]);
});

test("checks out of different totals are not ranked", () => {
  const report = buildReport(facts([run({ passed: 40, total: 41 }), run({ passed: 43, total: 45 })]), ["A", "B"], "en", false);
  assert.equal(report.rows[0].best, null);
  assert.ok(!report.findings.some((line) => /most/.test(line)));
});

test("an estimated cost is marked and draws no conclusion", () => {
  const report = buildReport(facts([run({ cost_estimated: true }), run({ cost_usd: 20 })]), ["A", "B"], "en", false);
  assert.deepEqual(report.rows[1].values, ["≈ US$10.00", "US$20.00"]);
  assert.ok(!report.findings.some((line) => /cost/.test(line)));
});

test("human help is never denied when there was some", () => {
  for (const helped of [run({ interventions: 1 }), run({ continued: true })]) {
    assert.doesNotMatch(buildReport(facts([run(), helped]), ["A", "B"], "en", false).lede, /no human help/);
  }
});

test("a tie names no winner, and a clean sweep is said once", () => {
  assert.deepEqual(buildReport(facts([run(), run()]), ["A", "B"], "en", false).findings, ["Both passed every automated check."]);
  const tie = buildReport(facts([run({ passed: 40 }), run({ passed: 40 })]), ["A", "B"], "en", false);
  assert.deepEqual(tie.findings, []);
});

test("more than two runs are listed by name", () => {
  const labels = ["A", "B", "C"];
  const report = buildReport(facts([run(), run({ passed: 40 }), run({ passed: 41 })]), labels, "es", false);
  assert.match(report.title, /^A, B y C/);
  assert.match(buildPost(report, labels, "es"), /• Chequeos automáticos: A 45 de 45, B 40 de 45, C 41 de 45/);
});

test("runs are named by what tells them apart", () => {
  assert.deepEqual(defaultLabels([run(), run({ model: "claude-opus-5-6" })]), names);
  assert.deepEqual(defaultLabels([run(), run({ harness: "opencode" })]), [
    "Claude Opus 5.5 (Claude Code)",
    "Claude Opus 5.5 (OpenCode)"
  ]);
  assert.deepEqual(defaultLabels([run({ run_id: "x-1" }), run({ run_id: "x-2" })]), ["x-1", "x-2"]);
});

test("names and durations read like a person wrote them", () => {
  assert.equal(modelName("claude-haiku-5-5-20261001"), "Claude Haiku 5.5");
  assert.equal(modelName("anthropic/claude-fable-5"), "Claude Fable 5");
  assert.equal(modelName("gpt-5.4-mini"), "GPT-5.4 mini");
  assert.equal(modelName("qwen3-coder"), "qwen3-coder");
  assert.deepEqual(shortLabels(["Claude Opus 5.5", "GPT-5.4 mini"]), ["Claude Opus 5.5", "GPT-5.4 mini"]);
  assert.deepEqual([0.4, 59.6, 60, 99.3].map(duration), ["< 1 min", "1 h", "1 h", "1 h 39 min"]);
});
