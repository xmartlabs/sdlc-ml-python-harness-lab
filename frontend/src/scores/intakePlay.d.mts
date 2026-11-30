export interface IntakeScoreLike {
  name: string;
  value_num: number | null;
  value_bool: boolean | null;
  value_text: string | null;
  reason: string;
}
export interface IntakePlaySummary {
  mode: string;
  badge: string;
  coverage: string | null;
  asks: string | null;
  itemAccuracy: string | null;
  complete: boolean;
  diagnosticPhrases: number | null;
}
export function intakePlaySummary(scores: IntakeScoreLike[]): IntakePlaySummary | null;
