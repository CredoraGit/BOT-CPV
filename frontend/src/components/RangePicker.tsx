import { useState } from 'react';

import { Button, Field } from './ui';

export const RANGES = [
  ['today', 'Today'],
  ['7d', '7 days'],
  ['30d', '30 days'],
  ['custom', 'Custom'],
] as const;
export type RangeName = (typeof RANGES)[number][0];

interface Props {
  label: string;
  range: RangeName;
  /** The dates on screen now, as a start for the person's own dates. */
  start?: string;
  end?: string;
  onChoose: (choice: { range: RangeName; start?: string; end?: string }) => void;
}

export function RangePicker({ label, range, start, end, onChoose }: Props) {
  const [open, setOpen] = useState(false);
  return (
    <div className="relative" onKeyDown={(event) => event.key === 'Escape' && setOpen(false)}>
      <div role="group" aria-label={label} className="range-buttons">
        {RANGES.map(([key, name]) => (
          <button
            key={key}
            type="button"
            aria-pressed={range === key}
            aria-expanded={key === 'custom' ? open : undefined}
            onClick={() => {
              if (key === 'custom') return setOpen(!open);
              setOpen(false);
              onChoose({ range: key });
            }}
          >
            {name}
          </button>
        ))}
      </div>
      {open && (
        <form
          aria-label="Custom date range"
          className="range-popup"
          onSubmit={(event) => {
            event.preventDefault();
            const dates = new FormData(event.currentTarget);
            onChoose({ range: 'custom', start: String(dates.get('start')), end: String(dates.get('end')) });
            setOpen(false);
          }}
        >
          <div className="grid grid-cols-2 gap-2.5">
            <Field label="From" name="start" type="date" required autoFocus defaultValue={start} />
            <Field label="To" name="end" type="date" required defaultValue={end} />
          </div>
          <Button type="submit" className="button-small">
            Apply range
          </Button>
        </form>
      )}
    </div>
  );
}
