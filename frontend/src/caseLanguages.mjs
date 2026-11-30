// The interview language of a run (ADR-0105).
//
// A case that offers several languages lists their codes in the cases API,
// default first (`languages: ["es", "en"]`; `[]` for a case with one). A run
// form offers the choice only then, and sends the code it picked as the run's
// `case_language`. Kept in plain JS so `node --test` covers it without a browser.

/** Names of the languages the lab ships cases in; any other code shows as itself. */
const NAMES = { es: "Español", en: "English" };

/** The language's own name ("Español", "English"), or its code. */
export function languageLabel(code) {
  return NAMES[code] ?? code;
}

/** The codes a case offers, default first; `[]` when it runs in one language. */
export function caseLanguages(row) {
  const codes = Array.isArray(row?.languages) ? row.languages : [];
  return codes.filter((code) => typeof code === "string" && code !== "");
}

/** Whether a run form should offer the choice: the case has two or more. */
export function offersLanguages(row) {
  return caseLanguages(row).length >= 2;
}

/** The case's default language, or "" when it offers none. */
export function defaultLanguage(row) {
  return caseLanguages(row)[0] ?? "";
}

/**
 * The language a form should hold for this case: the current choice when the
 * case offers it, else the case's default. Switching cases never carries a
 * language the new case cannot run in, which the server would refuse.
 */
export function languageFor(row, current) {
  const codes = caseLanguages(row);
  if (codes.length < 2) return "";
  return codes.includes(current) ? current : codes[0];
}

/**
 * The run-config fields for this choice: `{ case_language }` when the case
 * offers languages and one is chosen, else nothing, so a case with one
 * language sends exactly what it always did.
 */
export function languageOverrides(row, language) {
  const chosen = languageFor(row, language);
  return chosen ? { case_language: chosen } : {};
}
