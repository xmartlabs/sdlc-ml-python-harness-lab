// Pure helpers for the run page's Interview tab: a graded patient interview
// read turn by turn. Kept in plain JS so `node --test` covers it.

const INSTRUMENTS = { phq9: 'PHQ-9', gad7: 'GAD-7' };

/** A topic id as a person reads it: `phq9_3` → `PHQ-9 · 3`, else words. */
export function topicLabel(topic) {
  const match = /^(phq9|gad7)_(\d+)$/.exec(topic ?? '');
  if (match) return `${INSTRUMENTS[match[1]]} · ${match[2]}`;
  return String(topic ?? '').replaceAll('_', ' ');
}

/** Seconds since the first turn, or `null` when a time is unknown. */
export function turnOffsets(turns) {
  const first = turns[0]?.t;
  return turns.map((turn) =>
    typeof first === 'number' && typeof turn?.t === 'number' ? (turn.t - first) / 1000 : null
  );
}

/** The handed-in form as rows, in its own key order. */
export function formRows(form) {
  if (!form || typeof form !== 'object') return [];
  return Object.entries(form).map(([key, value]) => {
    const label = key.replaceAll('_', ' ');
    if (Array.isArray(value) && value.every((v) => typeof v === 'number')) {
      return { key, label, value: value.join(' · '), list: null, flag: null };
    }
    if (Array.isArray(value)) return { key, label, value: '', list: value.map(String), flag: null };
    if (typeof value === 'boolean') return { key, label, value: '', list: null, flag: value };
    return { key, label, value: value == null ? '' : String(value), list: null, flag: null };
  });
}
