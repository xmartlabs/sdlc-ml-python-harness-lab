type WithLanguages = { languages?: string[] } | null | undefined;

export function languageLabel(code: string): string;
export function caseLanguages(row: WithLanguages): string[];
export function offersLanguages(row: WithLanguages): boolean;
export function defaultLanguage(row: WithLanguages): string;
export function languageFor(row: WithLanguages, current: string): string;
export function languageOverrides(row: WithLanguages, language: string): { case_language?: string };
