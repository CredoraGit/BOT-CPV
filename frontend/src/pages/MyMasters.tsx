import { Link } from 'react-router';

import { Badge, ErrorNote } from '../components/ui';
import type { Tone } from '../components/ui';
import { useLoad } from '../useLoad';
import { CaseTable, SearchBox, useSearchText } from './CaseTable';
import './my-masters.css';

interface Figures {
  received: number;
  verified: number;
  in_progress: number;
  to_review: number;
  tech_errors: number;
  received_per_hour: number[];
  verified_per_hour: number[];
}

interface Overview {
  start_hour: number;
  lanes: {
    process_id: number;
    process_name: string;
    masked_hidden: boolean;
    masters: { id: number; name: string; figures: Figures }[];
  }[];
  activity: { id: number; text: string; tone: Tone }[];
}

/** The CPV Masters a person works on, grouped by process. */
export function MyMasters() {
  const { data, error } = useLoad<Overview>('/cases/overview', { every: 60_000 });
  const { typed, setTyped, text } = useSearchText();
  return (
    <div className="page masters-page">
      <title>CPV Master — Credora CPV</title>
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3.5">
          <h1 className="page-title">CPV Master</h1>
          <span className="live-badge">
            <span aria-hidden="true" />
            LIVE
          </span>
        </div>
        <SearchBox label="Search all my cases" placeholder="Search all my cases…" value={typed} onChange={setTyped} />
      </header>
      {text ? (
        <section aria-label="Search results" className="card overflow-hidden">
          <CaseTable key={text} text={text} empty="No cases found. Hidden (masked) values must be typed completely." />
        </section>
      ) : (
        <>
          {error && <ErrorNote>{error}</ErrorNote>}
          {data && <Ticker activity={data.activity} />}
          {data?.lanes.length === 0 && (
            <p className="card p-8 text-center text-ink-muted">
              There is nothing here yet. Ask your IT admin which processes you should see.
            </p>
          )}
          {data?.lanes.map((lane) => (
            <section key={lane.process_id} aria-label={lane.process_name} className="rise flex flex-col gap-2">
              <div className="flex items-center gap-3">
                <h2 className="font-display text-xl font-medium tracking-[3px]">{lane.process_name}</h2>
                <Badge tone={lane.masked_hidden ? 'neutral' : 'brand'}>
                  {lane.masked_hidden ? 'Masked fields hidden' : 'Full view'}
                </Badge>
              </div>
              <div className="master-cards">
                {lane.masters.map((master) => (
                  <MasterCard
                    key={master.id}
                    id={master.id}
                    name={master.name}
                    figures={master.figures}
                    startHour={data.start_hour}
                  />
                ))}
              </div>
            </section>
          ))}
        </>
      )}
    </div>
  );
}

function Ticker({ activity }: { activity: Overview['activity'] }) {
  if (activity.length === 0) return null;
  const items = activity.map((item) => (
    <span key={item.id}>
      <span className={`ticker-dot tone-${item.tone}`} aria-hidden="true" /> {item.text}
    </span>
  ));
  // The second copy makes the movement endless.
  return (
    <div role="region" aria-label="Recent activity" className="ticker" tabIndex={0}>
      <div>{items}</div>
      <div aria-hidden="true">{items}</div>
    </div>
  );
}

const WIDTH = 300;
const HEIGHT = 110;
const PAD = 8;

/** A line through one value per hour. */
export function linePath(values: number[], max: number): string {
  const points = values.length === 1 ? [values[0]!, values[0]!] : values;
  return points
    .map((value, index) => {
      const x = (index * WIDTH) / (points.length - 1);
      const y = HEIGHT - PAD - (value / max) * (HEIGHT - 2 * PAD);
      return `${index ? 'L' : 'M'}${x.toFixed(1)} ${y.toFixed(1)}`;
    })
    .join(' ');
}

interface CardProps {
  id: number;
  name: string;
  figures: Figures;
  startHour: number;
}

function MasterCard({ id, name, figures, startHour }: CardProps) {
  const max = Math.max(1, ...figures.received_per_hour, ...figures.verified_per_hour) * 1.1;
  const received = linePath(figures.received_per_hour, max);
  const lines: [string, number, string][] = [
    ['Verified', figures.verified, 'success'],
    ['In progress', figures.in_progress, 'info'],
    ['To review', figures.to_review, 'warning'],
  ];
  if (figures.tech_errors > 0) lines.push(['Tech error', figures.tech_errors, 'danger']);
  return (
    <Link to={`/cpv-masters/${id}/cases`} className="master-card" aria-label={`Open cases of ${name}`}>
      <div className="master-chart" aria-hidden="true">
        <div className="flex justify-between font-mono text-[10px] tracking-[1px] text-ink-muted">
          <span>CASES / HOUR</span>
          <span>{String(startHour).padStart(2, '0')}:00 → NOW</span>
        </div>
        <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} height={HEIGHT} preserveAspectRatio="none">
          {[27, 55, 82].map((y) => (
            <line key={y} x1="0" y1={y} x2={WIDTH} y2={y} className="grid-line" />
          ))}
          <path className="received-area" d={`${received} L${WIDTH} ${HEIGHT} L0 ${HEIGHT} Z`} />
          <path className="chart-line received-line" pathLength={1} d={received} />
          <path className="chart-line verified-line" pathLength={1} d={linePath(figures.verified_per_hour, max)} />
        </svg>
        <div className="flex gap-4 text-[11px] text-ink-muted">
          <span className="legend received">Received</span>
          <span className="legend verified">Verified</span>
        </div>
      </div>
      <div className="master-figures">
        <div className="font-display text-lg font-medium break-words">{name}</div>
        <div className="flex items-baseline gap-1.5">
          <span className="font-display text-[32px] leading-9 font-medium">{figures.received}</span>
          <span className="text-[11px] tracking-[1px] text-ink-muted">TODAY</span>
        </div>
        {lines.map(([label, value, tone]) => (
          <div key={label} className="flex items-center gap-2 text-xs text-ink-muted">
            <span className={`ticker-dot tone-${tone}`} aria-hidden="true" />
            {label}
            <strong className="ml-auto text-ink">{value}</strong>
          </div>
        ))}
        <span className="mt-auto pt-1 font-display text-[13px] font-semibold tracking-[.5px] text-brand">
          Open cases →
        </span>
      </div>
    </Link>
  );
}
