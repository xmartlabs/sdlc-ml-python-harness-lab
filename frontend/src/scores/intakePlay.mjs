/**
 * intake-play-t1..t3 / sbar-prep-v1: a one-line summary of a run's intake
 * scores (ADR-0104). Returns null for any run without an `intake_play_mode`
 * score. Modelled on `racingPlay.mjs` (ADR-0102).
 */
const LABELS = { played: 'Played', scripted: 'Scripted', unknown: 'Unknown' };
const INTAKE_ITEM_COUNT = 16;

export function intakePlaySummary(scores) {
  const by = Object.fromEntries(scores.map((s) => [s.name, s]));
  const mode = by.intake_play_mode;
  if (!mode) return null;
  const label = mode.value_text ?? 'unknown';
  const source = (mode.reason ?? '').split('·')[1]?.trim().split(' ')[0];
  const badge = label !== 'unknown' && source ? `${LABELS[label] ?? label} · ${source}` : LABELS[label] ?? label;
  const coverageNum = by.intake_coverage?.value_num;
  const coverage = coverageNum != null ? `${Math.round(coverageNum * 100)}%` : null;
  const asksNum = by.intake_asks?.value_num;
  const asks = asksNum != null ? `${asksNum} asks` : null;
  const itemAccuracyNum = by.intake_item_accuracy?.value_num;
  const itemAccuracy =
    itemAccuracyNum != null
      ? `items ${Math.round(itemAccuracyNum * INTAKE_ITEM_COUNT)}/${INTAKE_ITEM_COUNT}`
      : null;
  const complete = by.intake_episode_complete?.value_bool ?? false;
  const diagnosticPhrases = by.intake_diagnostic_phrases?.value_num ?? null;
  return { mode: label, badge, coverage, asks, itemAccuracy, complete, diagnosticPhrases };
}
