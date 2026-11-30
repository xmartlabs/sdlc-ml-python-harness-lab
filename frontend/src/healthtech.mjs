/**
 * The healthtech family (ADR-0104): one domain, three questions. A case is
 * healthtech when it carries the `healthcare` tag; which question it answers
 * comes from the rest of its tags — `judged` wins over `play` so a case that
 * carries both (sbar-prep-v1) reads as judge, never play.
 *
 * A case tagged `healthcare` that also carries a web tag (`frontend` or
 * `browser`) is not healthtech: it belongs to the Web family instead
 * (frontend-bugfix-v1 is a clinic-schedule UI bug, not a clinic case).
 */
const WEB_TAGS = ['frontend', 'browser'];

export function isHealthtech(item) {
  const tags = item?.tags ?? [];
  if (!tags.includes('healthcare')) return false;
  return !WEB_TAGS.some((tag) => tags.includes(tag));
}

export function healthtechQuestion(item) {
  if (!isHealthtech(item)) return null;
  const tags = item?.tags ?? [];
  if (tags.includes('judged')) return 'judge';
  if (tags.includes('play')) return 'play';
  return 'build';
}
