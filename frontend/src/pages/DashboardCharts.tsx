import { useState } from 'react';
import type { CSSProperties, KeyboardEvent, PointerEvent } from 'react';

import { linePath } from '../components/chart';
import { OUTCOMES, count, momentLabel, percent, series, sum, total } from './dashboardData';
import type { DashboardData, DashboardRow, FigureName } from './dashboardData';

/** Received cases as a small line. The numbers are in the trend chart. */
export function Sparkline({ data }: { data: DashboardData }) {
  const line = linePath(series(data, 'received'), { width: 120, height: 34, pad: 2 });
  return (
    <svg viewBox="0 0 120 34" preserveAspectRatio="none" height={34} className="chart" aria-hidden="true">
      <path className="area-received" d={`${line} L120 34 L0 34 Z`} />
      <path className="line line-received" d={line} />
    </svg>
  );
}

const MAX_BARS = 30;

export function RateBars({ data }: { data: DashboardData }) {
  const received = series(data, 'received');
  const verified = series(data, 'verified');
  // A long period would give bars that are too thin to see.
  const size = Math.ceil(received.length / MAX_BARS);
  const bars = [];
  for (let at = 0; at < received.length; at += size) {
    const all = sum(received.slice(at, at + size));
    const done = sum(verified.slice(at, at + size));
    const rate = all ? done / all : 0;
    const title = `${momentLabel(data.moments[at]!)}: ${percent(done, all)}`;
    bars.push(<span key={at} title={title} data-good={rate >= 0.7} style={{ height: `${Math.max(4, rate * 100)}%` }} />);
  }
  return (
    <div className="rate-bars" aria-hidden="true">
      {bars}
    </div>
  );
}

/** The shares of all cases, with their names and percentages below. */
export function OutcomeBar({ data }: { data: DashboardData }) {
  const received = total(data, 'received');
  if (!received) return <p className="text-[13px] text-ink-muted">No cases in this period.</p>;
  const parts = OUTCOMES.map(([figure, label]) => ({ figure, label, cases: total(data, figure) })).filter(
    (part) => part.cases > 0,
  );
  return (
    <div>
      <div className="segments h-2.5" aria-hidden="true">
        {parts.map((part) => (
          <span key={part.figure} className={`fill-${part.figure}`} style={{ flexGrow: part.cases }} title={`${part.label}: ${count(part.cases)}`} />
        ))}
      </div>
      <ul className="mt-2.5 flex flex-wrap gap-x-4 gap-y-1.5 text-xs text-ink-muted">
        {parts.map((part) => (
          <li key={part.figure} className="inline-flex items-center gap-1.5">
            <span className={`size-2 rounded-[2px] fill-${part.figure}`} aria-hidden="true" />
            {part.label} <strong className="text-ink">{((part.cases / received) * 100).toFixed(1)}%</strong>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** The outcomes of one row. The chosen outcome is taller. */
export function RowSegments({ row, focus }: { row: DashboardRow; focus: FigureName | null }) {
  return (
    <>
      {OUTCOMES.map(([figure, label]) => {
        const cases = sum(row.figures[figure]);
        if (!cases) return null;
        return (
          <span
            key={figure}
            className={`fill-${figure} ${figure === focus ? 'is-focus' : ''}`}
            style={{ flexGrow: cases }}
            title={`${label}: ${count(cases)}`}
          />
        );
      })}
    </>
  );
}

/** Received and one other figure of a row, on the same scale. */
export function RowChart({ row, figure }: { row: DashboardRow; figure: FigureName }) {
  const { received } = row.figures;
  const other = row.figures[figure];
  const size = { width: 1000, height: 84, pad: 4, max: Math.max(1, ...received, ...other) };
  const line = linePath(received, size);
  return (
    <svg viewBox="0 0 1000 84" preserveAspectRatio="none" height={84} className="chart" aria-hidden="true">
      <line x1="0" y1="42" x2="1000" y2="42" className="grid-line" />
      <line x1="0" y1="84" x2="1000" y2="84" className="base-line" />
      <path className="area-received" d={`${line} L1000 84 L0 84 Z`} />
      <path className="line line-received" d={line} />
      <path className={`line line-${figure}`} d={linePath(other, size)} />
    </svg>
  );
}

// --- Trend -----------------------------------------------------------------------------------

const SERIES: [FigureName, string, string][] = [
  ['received', 'Received', 'Recv'],
  ['email', 'Email CPV', 'Email'],
  ['review', 'Review', 'Rev'],
  ['verified', 'Verified', 'Ver'],
];
const HEIGHT = 150;
const PAD = 4;

export function TrendChart({ data }: { data: DashboardData }) {
  const [hidden, setHidden] = useState<FigureName[]>([]);
  const [asTable, setAsTable] = useState(false);
  const [at, setAt] = useState<number | null>(null);
  const labels = data.moments.map(momentLabel);
  const last = labels.length - 1;
  const lines = SERIES.map(([figure, label]) => ({ figure, label, numbers: series(data, figure) }));
  const shown = lines.filter((line) => !hidden.includes(line.figure));
  const max = Math.max(1, ...shown.flatMap((line) => line.numbers));
  const size = { width: 1000, height: HEIGHT, pad: PAD, max };
  // In percent of the chart, for everything that is drawn on top of it.
  const left = (index: number) => (last ? (index / last) * 100 : 100);
  const top = (number: number) => ((HEIGHT - PAD - (number / max) * (HEIGHT - 2 * PAD)) / HEIGHT) * 100;
  const point = (index: number, number: number): CSSProperties => ({ left: `${left(index)}%`, top: `${top(number)}%` });

  const onMove = (event: PointerEvent<HTMLDivElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    const index = Math.round(((event.clientX - box.left) / box.width) * last);
    setAt(Math.max(0, Math.min(last, index)));
  };
  const onKeyDown = (event: KeyboardEvent) => {
    const step = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
    if (!step) return;
    event.preventDefault();
    setAt(Math.max(0, Math.min(last, (at ?? last) + (at === null ? 0 : step))));
  };
  const received = shown.find((line) => line.figure === 'received')?.numbers;

  return (
    <section aria-labelledby="trend" className="dashboard-box gap-2.5">
      <div className="flex items-center justify-between">
        <h2 id="trend" className="panel-title">
          CPV operations trend
        </h2>
        <button type="button" className="table-button" onClick={() => setAsTable(!asTable)}>
          {asTable ? 'Chart' : 'Table'}
        </button>
      </div>
      <div className="trend">
        <div className="flex min-w-0 flex-[1_1_200px] flex-col gap-1.5">
          <div className="mono-label flex justify-between">
            <span>{data.by_hour ? 'CASES / HOUR' : 'CASES / DAY'}</span>
            <span>
              {labels[0]} → {labels[last]}
            </span>
          </div>
          {asTable ? (
            <div className="trend-table" tabIndex={0} role="region" aria-label="Trend as a table">
              <table>
                <thead>
                  <tr>
                    <th scope="col">When</th>
                    {SERIES.map(([figure, label, short]) => (
                      <th key={figure} scope="col">
                        <abbr title={label}>{short}</abbr>
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {labels.map((label, index) => (
                    <tr key={label}>
                      <th scope="row">{label}</th>
                      {lines.map((line) => (
                        <td key={line.figure}>{count(line.numbers[index]!)}</td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <>
              <div
                className="trend-chart"
                role="group"
                aria-label="Line chart. Use the arrow keys to read the numbers, or choose Table."
                tabIndex={0}
                onPointerMove={onMove}
                onPointerLeave={() => setAt(null)}
                onKeyDown={onKeyDown}
                onBlur={() => setAt(null)}
              >
                <svg viewBox={`0 0 1000 ${HEIGHT}`} preserveAspectRatio="none" height={HEIGHT} className="chart" aria-hidden="true">
                  {[50, 100].map((y) => (
                    <line key={y} x1="0" y1={y} x2="1000" y2={y} className="grid-line" />
                  ))}
                  <line x1="0" y1={HEIGHT} x2="1000" y2={HEIGHT} className="base-line" />
                  {received && (
                    <path className="area-received" d={`${linePath(received, size)} L1000 ${HEIGHT} L0 ${HEIGHT} Z`} />
                  )}
                  {shown.map((line) => (
                    <path key={line.figure} className={`line line-${line.figure}`} d={linePath(line.numbers, size)} />
                  ))}
                </svg>
                {received && at === null && (
                  <span className="trend-end fill-received" style={point(last, received[last]!)} aria-hidden="true" />
                )}
                {at !== null && labels[at] !== undefined && (
                  <>
                    <span className="trend-cursor" style={{ left: `${left(at)}%` }} />
                    {shown.map((line) => (
                      <span key={line.figure} className={`trend-point fill-${line.figure}`} style={point(at, line.numbers[at]!)} />
                    ))}
                    <div
                      role="status"
                      className="trend-tip"
                      style={left(at) > 50 ? { right: `calc(${100 - left(at)}% + 10px)` } : { left: `calc(${left(at)}% + 10px)` }}
                    >
                      <div className="mb-0.5 font-display text-[11px] font-semibold">{labels[at]}</div>
                      {shown.map((line) => (
                        <div key={line.figure} className="flex items-center gap-1.5 text-[11px] leading-[18px]">
                          <span className={`size-[7px] rounded-full fill-${line.figure}`} aria-hidden="true" />
                          {line.label} <strong className="ml-auto">{count(line.numbers[at]!)}</strong>
                        </div>
                      ))}
                    </div>
                  </>
                )}
              </div>
              <div aria-hidden="true" className="flex justify-between font-mono text-[10px] text-ink-muted">
                <span>{labels[0]}</span>
                {last > 1 && <span>{labels[Math.floor(last / 2)]}</span>}
                {last > 0 && <span>{labels[last]}</span>}
              </div>
            </>
          )}
        </div>
        <div className="trend-legend">
          <span className="font-display text-[28px] leading-8 font-medium">{count(total(data, 'received'))}</span>
          <span className="-mt-1 text-[10px] tracking-[1px] text-ink-muted">RECEIVED</span>
          {lines.map(({ figure, label, numbers }) => {
            const on = !hidden.includes(figure);
            return (
              <button
                key={figure}
                type="button"
                aria-pressed={on}
                onClick={() => setHidden(on ? [...hidden, figure] : hidden.filter((name) => name !== figure))}
              >
                <span className={`dot fill-${figure}`} aria-hidden="true" />
                {label}
                <strong>{count(sum(numbers))}</strong>
              </button>
            );
          })}
          <span className="mt-auto text-[10px] text-ink-muted">Tap a series to hide it</span>
        </div>
      </div>
    </section>
  );
}
