export interface HealthtechCaseLike {
  tags?: string[];
}
export type HealthtechQuestion = 'build' | 'play' | 'judge';
export function isHealthtech(item: HealthtechCaseLike): boolean;
export function healthtechQuestion(item: HealthtechCaseLike): HealthtechQuestion | null;
