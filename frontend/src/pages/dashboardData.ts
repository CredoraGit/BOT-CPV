/** What the server sends for the dashboard, and how the numbers are added and written. */

import { dayLabel, periodLabel } from '../period';

export type FigureName = 'received' | 'verified' | 'progress' | 'review' | 'email' | 'tech' | 'dnc';
export type HealthState = 'ok' | 'warn' | 'down' | 'idle';

export interface DashboardRow {
  name: string;
  master_id: number | null;
  dnc_enabled: boolean;
  /** One number per hour or day, in the order of `moments`. */
  figures: Record<FigureName, number[]>;
}

export interface DashboardData {
  updated_at: string;
  process_id: number | null;
  processes: { id: number; name: string }[];
  start: string;
  end: string;
  by_hour: boolean;
  /** Hours (9, 10, …) or days ("2030-01-02"). */
  moments: (number | string)[];
  rows: DashboardRow[];
  previous_received: number;
  previous_verified: number;
  dnc_limit_percent: number;
  calls: { connect_rate: number | null; average_seconds: number | null; per_case: number | null };
  retries_queued: number;
  attention: { kind: 'review' | 'tech' | 'callback' | 'queued' | 'expiring' | 'backup'; count: number; text: string; master_id: number | null }[];
  health: { name: string; state: HealthState; text: string; average_ms: number | null; ticks: HealthState[] }[];
}

/** Every case is in exactly one of these. */
export const OUTCOMES: [FigureName, string][] = [
  ['verified', 'Verified'],
  ['progress', 'Bot in progress'],
  ['review', 'Manual review'],
  ['email', 'Email CPV'],
  ['tech', 'Tech error'],
];

export const sum = (numbers: number[]) => numbers.reduce((all, number) => all + number, 0);

/** One number per hour or day, of all rows together. */
export const series = (data: DashboardData, figure: FigureName) =>
  data.moments.map((_, index) => sum(data.rows.map((row) => row.figures[figure][index]!)));

export const total = (data: DashboardData, figure: FigureName) => sum(series(data, figure));

export const count = (number: number) => number.toLocaleString('en-US');
export const percent = (part: number, all: number) => (all ? `${Math.round((part / all) * 100)}%` : '–');

export const momentLabel = (moment: number | string) =>
  typeof moment === 'number' ? `${String(moment).padStart(2, '0')}:00` : dayLabel(moment);

/** Taken from the data, so it always fits the numbers. */
export function spanLabel(data: DashboardData): string {
  const today = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Dubai' }).format(new Date(data.updated_at));
  return periodLabel(data.start, data.end, today);
}
