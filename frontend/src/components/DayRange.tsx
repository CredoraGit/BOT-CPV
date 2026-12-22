export const PERIODS = [
  ['all', 'All dates'],
  ['today', 'Today'],
  ['7d', 'Last 7 days'],
  ['month', 'This month'],
] as const;
export type Period = (typeof PERIODS)[number][0] | 'custom';

/** Today in Dubai, as YYYY-MM-DD. */
export function dubaiToday(now = new Date()): string {
  return new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Dubai' }).format(now);
}

/** The first and last day of a period, both included. */
export function periodDates(period: Period, today = dubaiToday()): { from: string; to: string } {
  if (period === 'today') return { from: today, to: today };
  if (period === '7d') {
    const start = new Date(`${today}T00:00:00Z`);
    start.setUTCDate(start.getUTCDate() - 6);
    return { from: start.toISOString().slice(0, 10), to: today };
  }
  if (period === 'month') return { from: `${today.slice(0, 8)}01`, to: today };
  return { from: '', to: '' };
}

export interface Days {
  period: Period;
  /** YYYY-MM-DD, or empty for no limit. */
  from: string;
  to: string;
}

export const ALL_DAYS: Days = { period: 'all', from: '', to: '' };

export function wrongOrder(days: Days): boolean {
  return Boolean(days.from && days.to && days.from > days.to);
}

/** The period buttons and the From and To dates of a date filter (plan v2.5 and v2.6). */
export function DayRange({ days, onChange }: { days: Days; onChange: (days: Days) => void }) {
  return (
    <>
      <div className="flex flex-wrap gap-1.5">
        {PERIODS.map(([key, label]) => (
          <button
            key={key}
            type="button"
            className="chip chip-small"
            aria-pressed={days.period === key}
            onClick={() => onChange({ period: key, ...periodDates(key) })}
          >
            {label}
          </button>
        ))}
      </div>
      <div className="flex flex-wrap items-center gap-2 text-[13px]">
        <label className="date-input">
          From
          <input
            type="date"
            aria-label="From date"
            value={days.from}
            max={days.to || undefined}
            onChange={(event) => onChange({ ...days, period: 'custom', from: event.target.value })}
          />
        </label>
        <label className="date-input">
          To
          <input
            type="date"
            aria-label="To date"
            value={days.to}
            min={days.from || undefined}
            onChange={(event) => onChange({ ...days, period: 'custom', to: event.target.value })}
          />
        </label>
      </div>
    </>
  );
}
