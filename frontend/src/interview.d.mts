export interface InterviewTurnLike {
  t?: number | null;
}
export interface FormRow {
  key: string;
  label: string;
  value: string;
  list: string[] | null;
  flag: boolean | null;
}
export function topicLabel(topic: string | null | undefined): string;
export function turnOffsets(turns: InterviewTurnLike[]): (number | null)[];
export function formRows(form: Record<string, unknown> | null | undefined): FormRow[];
