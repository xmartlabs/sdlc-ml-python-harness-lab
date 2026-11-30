import { useEffect } from "react";

import { caseLanguages, languageFor, languageLabel } from "../caseLanguages.mjs";
import { defineMessages, useMessages } from "../i18n";

type LanguagePickerProps = {
  /** The case the run is of; nothing renders unless it offers 2+ languages. */
  caseRow: { languages?: string[] } | null | undefined;
  value: string;
  onChange: (language: string) => void;
};

const MESSAGES = defineMessages({
  en: {
    label: "Language",
    defaultTag: "default",
    help: "The language the patient and the model speak. It is part of the arm: a run in another language is another measurement, so compare languages like any other factor."
  },
  es: {
    label: "Idioma",
    defaultTag: "por defecto",
    help: "El idioma en que hablan el paciente y el modelo. Es parte del brazo: una corrida en otro idioma es otra medición, así que compará idiomas como cualquier otro factor."
  }
});

/**
 * The interview language of a run (ADR-0105).
 *
 * Renders nothing unless the case offers two or more languages, so every
 * other form looks exactly as it did before. The case's default is preselected,
 * and switching to a case that does not offer the chosen language falls back
 * to that case's default instead of carrying a value the preflight refuses.
 */
export function LanguagePicker({ caseRow, value, onChange }: LanguagePickerProps) {
  const m = useMessages(MESSAGES);
  const codes = caseLanguages(caseRow);
  const resolved = languageFor(caseRow, value);

  useEffect(() => {
    if (resolved !== value) onChange(resolved);
  }, [resolved, value, onChange]);

  if (codes.length < 2) return null;
  return (
    <label>
      <span>{m.label}</span>
      <select onChange={(event) => onChange(event.target.value)} value={resolved}>
        {codes.map((code, index) => (
          <option key={code} value={code}>
            {languageLabel(code)}
            {index === 0 ? ` (${m.defaultTag})` : ""}
          </option>
        ))}
      </select>
      <small className="muted">{m.help}</small>
    </label>
  );
}
