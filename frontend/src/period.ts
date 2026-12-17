const format = (date: Date, timeZone: string, options: Intl.DateTimeFormatOptions) =>
  new Intl.DateTimeFormat('en-GB', { timeZone, day: 'numeric', month: 'short', ...options }).format(date);

/** "2 Jan" or "2 Jan 2030", for a day such as "2030-01-02". */
export const dayLabel = (day: string, withYear = false) =>
  format(new Date(`${day}T00:00:00Z`), 'UTC', withYear ? { year: 'numeric' } : {});

/** "2 Jan 10:18", always Dubai time. A dash when there is nothing. */
export function dayAndTime(time: string | null | undefined): string {
  if (!time) return '—';
  const date = new Date(time);
  const clock = new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Dubai', hour: '2-digit', minute: '2-digit' });
  return `${format(date, 'Asia/Dubai', {})} ${clock.format(date)}`;
}

/** "Today", "Last 7 days", "2 Jan 2030" or "27 Dec 2029 – 2 Jan 2030". */
export function periodLabel(start: string, end: string, today: string): string {
  const days = (Date.parse(end) - Date.parse(start)) / 86_400_000 + 1;
  if (end === today && (days === 7 || days === 30)) return `Last ${days} days`;
  if (start !== end) return `${dayLabel(start, true)} – ${dayLabel(end, true)}`;
  return start === today ? 'Today' : dayLabel(start, true);
}
