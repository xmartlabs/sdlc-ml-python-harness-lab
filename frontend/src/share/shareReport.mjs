/**
 * The words of a shared comparison (ADR-0124): from the lab's numbers to a
 * title, a table, findings and a post, in English or Spanish.
 *
 * Pure: no DOM, no network. Every figure comes from the runs' record, and a
 * finding is only written when the numbers alone say it.
 */

const TEXT = {
  en: {
    and: "and",
    title: (names, name) => `${names}: ${name}`,
    lede: (count, request) => `${count === 2 ? "Both" : `All ${count}`} got the same request: ${request}`,
    ledeCase: (count, name) => `${count === 2 ? "Both" : `All ${count}`} got the same request: ${name}.`,
    alone: (steps) =>
      steps === 1 ? "It took one step, with no human help." : `It took ${steps} steps, with no human help along the way.`,
    checks: "Automated checks passed",
    cost: "Cost",
    time: "Working time",
    of: (passed, total) => `${passed} of ${total}`,
    missing: "not reported",
    estimated: "≈ ",
    allPassed: (count) => `${count === 2 ? "Both" : `All ${count}`} passed every automated check.`,
    most: (name, own) => `${name} passed the most automated checks: ${own}.`,
    fell: (name, best, step, last) => `${name} reached ${best} at step ${step} and finished with ${last}.`,
    more: (name, other, parts) => `${name} ${parts.join(" and ")} than ${other}.`,
    costMore: (percent) => `cost ${percent}% more`,
    timeMore: (percent) => `took ${percent}% longer`,
    note: "This is one run per model: an example, not an average. Another run may turn out differently.",
    noteRuns: "This is one run of each: an example, not an average. Another run may turn out differently.",
    noteShort: "One run of each: an example, not an average.",
    same: (tool) => `Same instructions and same tool (${tool}).`,
    sameTask: "Same instructions; each one with its own tool.",
    pictures: "Pictures from the game itself, at the same spot.",
    ask: (names, request) => `I gave ${names} the same request: ${request}`,
    results: "Results",
    labels: { checks: "Automated checks", cost: "Cost", time: "Time" },
    money: (value) => `US$${value.toFixed(2)}`
  },
  es: {
    and: "y",
    title: (names, name) => `${names}: ${name}`,
    lede: (count, request) => `${count === 2 ? "Los dos" : `Los ${count}`} recibieron el mismo pedido: ${request}`,
    ledeCase: (count, name) => `${count === 2 ? "Los dos" : `Los ${count}`} recibieron el mismo pedido: ${name}.`,
    alone: (steps) =>
      steps === 1 ? "Fue un solo paso, sin ayuda humana." : `Fueron ${steps} pasos, sin ayuda humana en el medio.`,
    checks: "Chequeos automáticos aprobados",
    cost: "Costo",
    time: "Tiempo de trabajo",
    of: (passed, total) => `${passed} de ${total}`,
    missing: "sin dato",
    estimated: "≈ ",
    allPassed: (count) => `${count === 2 ? "Los dos" : `Los ${count}`} aprobaron todos los chequeos automáticos.`,
    most: (name, own) => `${name} aprobó más chequeos automáticos: ${own}.`,
    fell: (name, best, step, last) => `${name} llegó a ${best} en el paso ${step} y terminó con ${last}.`,
    more: (name, other, parts) => `${name} ${parts.join(" y ")} que ${other}.`,
    costMore: (percent) => `costó un ${percent}% más`,
    timeMore: (percent) => `tardó un ${percent}% más`,
    note: "Es una sola corrida por modelo: un ejemplo, no un promedio. Otra corrida puede dar distinto.",
    noteRuns: "Es una sola corrida de cada uno: un ejemplo, no un promedio. Otra corrida puede dar distinto.",
    noteShort: "Una sola corrida de cada uno: un ejemplo, no un promedio.",
    same: (tool) => `Mismas instrucciones y misma herramienta (${tool}).`,
    sameTask: "Mismas instrucciones; cada uno con su propia herramienta.",
    pictures: "Capturas del propio juego, en el mismo lugar.",
    ask: (names, request) => `Les pedí lo mismo a ${names}: ${request}`,
    results: "Resultados",
    labels: { checks: "Chequeos automáticos", cost: "Costo", time: "Tiempo" },
    money: (value) => `US$ ${value.toFixed(2).replace(".", ",")}`
  }
};

const HARNESS_NAMES = {
  claude: "Claude Code",
  codex: "Codex CLI",
  gemini: "Gemini CLI",
  opencode: "OpenCode",
  antigravity_cli: "Antigravity CLI"
};

export const harnessName = (harness) => HARNESS_NAMES[harness] ?? harness;

/** `claude-opus-5-6` → `Claude Opus 5.6`; an id it does not know stays as it is. */
export function modelName(id) {
  const bare = String(id ?? "").split("/").pop() ?? "";
  const claude = bare.match(/^claude-([a-z]+)-(\d+)(?:-(\d{1,2}))?(?:-\d{8})?$/);
  if (claude) {
    const family = claude[1][0].toUpperCase() + claude[1].slice(1);
    return `Claude ${family} ${claude[2]}${claude[3] ? `.${claude[3]}` : ""}`;
  }
  const gpt = bare.match(/^gpt-(.+)$/);
  return gpt ? `GPT-${gpt[1].replace("-", " ")}` : bare;
}

/** One label per run, telling them apart by whatever sets them apart. */
export function defaultLabels(runs) {
  const unique = (labels) => new Set(labels).size === labels.length;
  const models = runs.map((run) => modelName(run.model) || run.run_id);
  if (unique(models)) return models;
  const tools = runs.map((run, i) => `${models[i]} (${harnessName(run.harness)})`);
  if (unique(tools)) return tools;
  const efforts = runs.map((run, i) => (run.effort ? `${models[i]} (${run.effort})` : models[i]));
  return unique(efforts) ? efforts : runs.map((run) => run.run_id);
}

export function duration(minutes) {
  const total = Math.round(minutes);
  if (total < 1) return "< 1 min";
  if (total < 60) return `${total} min`;
  return total % 60 ? `${Math.floor(total / 60)} h ${total % 60} min` : `${total / 60} h`;
}

const join = (names, and) =>
  names.length < 2 ? names.join("") : `${names.slice(0, -1).join(", ")} ${and} ${names[names.length - 1]}`;

/** The labels without a first word they all share: "Opus 5.5", not "Claude Opus 5.5". */
export function shortLabels(labels) {
  const first = labels.map((label) => label.split(" ")[0]);
  const shared = new Set(first).size === 1 && labels.every((label) => label.split(" ").length > 2);
  return shared ? labels.map((label) => label.slice(first[0].length + 1)) : labels;
}

const measured = (values) => values.every((value) => typeof value === "number");

/** The one run that beats every other, or null for a tie or a missing value. */
function winner(values, better) {
  if (!measured(values)) return null;
  const best = better === "high" ? Math.max(...values) : Math.min(...values);
  return values.filter((value) => value === best).length === 1 ? values.indexOf(best) : null;
}

function percentMore(value, other) {
  const percent = other > 0 ? Math.round((value / other - 1) * 100) : 0;
  return percent >= 1 ? percent : 0;
}

function findings(facts, labels, t) {
  const { runs } = facts;
  const out = [];
  const own = (run) => t.of(run.passed, run.total);
  // Counts out of different totals are not a ranking.
  const ranked = measured(runs.map((r) => r.passed)) && new Set(runs.map((r) => r.total)).size === 1;
  if (ranked && runs.every((run) => run.passed === run.total)) {
    out.push(t.allPassed(runs.length));
  } else if (ranked) {
    const best = winner(runs.map((run) => run.passed), "high");
    if (best !== null) out.push(t.most(labels[best], own(runs[best])));
  }
  runs.forEach((run, i) => {
    const top = run.steps.reduce((a, b) => (a && a.passed >= b.passed ? a : b), null);
    const last = run.steps[run.steps.length - 1];
    // Told with the final grade, so the sentence and the table never disagree.
    if (top && run.passed !== null && top.total === run.total && top.step < last.step && top.passed > run.passed) {
      out.push(t.fell(labels[i], t.of(top.passed, top.total), top.step, own(run)));
    }
  });
  if (runs.length === 2 && !runs.some((run) => run.cost_estimated)) {
    const cost = runs.map((run) => run.cost_usd);
    const time = runs.map((run) => run.minutes);
    for (const [i, j] of [[0, 1], [1, 0]]) {
      const parts = [];
      const dearer = measured(cost) ? percentMore(cost[i], cost[j]) : 0;
      const slower = measured(time) ? percentMore(time[i], time[j]) : 0;
      if (dearer) parts.push(t.costMore(dearer));
      if (slower) parts.push(t.timeMore(slower));
      if (parts.length) out.push(t.more(labels[i], labels[j], parts));
    }
  }
  return out;
}

/** The report in one language. `labels` are the names of the runs, in order. */
export function buildReport(facts, labels, lang, withPictures) {
  const t = TEXT[lang];
  const { runs } = facts;
  const short = shortLabels(labels);
  const names = join(short, t.and);
  const own = facts.text;
  const request = own.request?.[lang];
  const steps = new Set(runs.map((run) => run.step_count));
  const alone =
    steps.size === 1 && runs[0].step_count > 0 && runs.every((run) => run.interventions === 0 && !run.continued);
  const lede = request ? t.lede(runs.length, request) : t.ledeCase(runs.length, facts.case_name);
  const row = (key, label, values, best) => ({ key, label, values, best });
  const checksComparable = new Set(runs.map((run) => run.total)).size === 1;
  const rows = [
    row(
      "checks",
      t.checks,
      runs.map((run) => (run.passed === null ? t.missing : t.of(run.passed, run.total))),
      checksComparable ? winner(runs.map((run) => run.passed), "high") : null
    ),
    row(
      "cost",
      t.cost,
      runs.map((run) =>
        run.cost_usd === null ? t.missing : `${run.cost_estimated ? t.estimated : ""}${t.money(run.cost_usd)}`
      ),
      null
    ),
    row("time", t.time, runs.map((run) => (run.minutes === null ? t.missing : duration(run.minutes))), null)
  ].filter((item) => item.values.some((value) => value !== t.missing));
  const oneTool = new Set(runs.map((run) => run.harness)).size === 1;
  const credit = own.credit?.[lang] ? `${own.credit[lang]}.` : "";
  const oneModelEach = new Set(runs.map((run) => run.model)).size === runs.length;
  return {
    title: own.title ? own.title[lang].replace("{names}", names) : t.title(names, facts.case_name),
    lede: alone ? `${lede} ${t.alone(runs[0].step_count)}` : lede,
    rows,
    findings: findings(facts, short, t),
    note: oneModelEach ? t.note : t.noteRuns,
    noteShort: t.noteShort,
    how: [oneTool ? t.same(harnessName(runs[0].harness)) : t.sameTask, withPictures ? t.pictures : "", credit]
      .filter(Boolean)
      .join(" "),
    credit,
    ask: t.ask(join(labels, t.and), request ?? `${facts.case_name}.`)
  };
}

/** The post: plain text for any network, built from what the page says now. */
export function buildPost(report, labels, lang) {
  const t = TEXT[lang];
  const short = shortLabels(labels);
  const two = labels.length === 2;
  const lines = report.rows.map((row) => {
    const values = two ? row.values.join(" → ") : row.values.map((value, i) => `${short[i]} ${value}`).join(", ");
    return `• ${t.labels[row.key]}: ${values}`;
  });
  const head = two ? `${t.results} (${short.join(" → ")}):` : `${t.results}:`;
  return [report.ask, `${head}\n${lines.join("\n")}`, report.findings.join(" "), report.note, report.credit]
    .filter(Boolean)
    .join("\n\n");
}
