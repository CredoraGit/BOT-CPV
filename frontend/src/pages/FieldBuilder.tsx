import { useEffect, useRef, useState } from 'react';
import type { KeyboardEvent } from 'react';

import { DragIcon, PlusIcon, TrashIcon } from '../components/icons';
import { Button, ErrorNote } from '../components/ui';
import type { FieldType, MasterField } from './CpvMasters';

const TYPES: Record<FieldType, string> = {
  TEXT: 'Text',
  MOBILE: 'Mobile',
  EMAIL: 'Email',
  CUSTOMER_NAME: 'Customer name',
  REFERENCE: 'Reference',
  BOOKING_DATE: 'Booking date',
};

const GUESSES: [FieldType, RegExp][] = [
  ['MOBILE', /\b(mobile|phone)\b/i],
  ['EMAIL', /\be-?mail\b/i],
  ['CUSTOMER_NAME', /\b(customer|full|client|applicant) name\b/i],
  ['REFERENCE', /\b(ref|reference)\b/i],
  ['BOOKING_DATE', /\bbooking date\b/i],
];

/** Suggests a type from the name. Each special type is suggested once; the Admin can change it. */
export function guessType(name: string, fields: MasterField[]): FieldType {
  const guess = GUESSES.find(([type, words]) => words.test(name) && !fields.some((field) => field.type === type));
  return guess?.[0] ?? 'TEXT';
}

function moved(fields: MasterField[], from: number, to: number): MasterField[] {
  if (to < 0 || to >= fields.length) return fields;
  const copy = [...fields];
  copy.splice(to, 0, ...copy.splice(from, 1));
  return copy;
}

interface Props {
  fields: MasterField[];
  draft: string;
  onChange: (fields: MasterField[]) => void;
  onDraft: (draft: string) => void;
}

export function FieldBuilder({ fields, draft, onChange, onDraft }: Props) {
  const [dragged, setDragged] = useState<number | null>(null);
  const [error, setError] = useState('');
  const list = useRef<HTMLOListElement>(null);
  const masked = fields.filter((field) => field.masked).length;

  const add = () => {
    const name = draft.trim();
    if (!name) return;
    if (fields.some((field) => field.name.toLowerCase() === name.toLowerCase())) {
      setError(`The field "${name}" already exists.`);
      return;
    }
    setError('');
    onChange([...fields, { name, type: guessType(name, fields), masked: false }]);
    onDraft('');
  };
  const change = (index: number, values: Partial<MasterField>) =>
    onChange(fields.map((field, position) => (position === index ? { ...field, ...values } : field)));
  // The whole window is followed, because the handle itself moves during the drag.
  useEffect(() => {
    if (dragged === null) return;
    const move = (event: PointerEvent) => {
      const rows = [...list.current!.children].map((row) => row.getBoundingClientRect());
      const over = rows.findIndex((row) => event.clientY >= row.top && event.clientY <= row.bottom);
      if (over === -1 || over === dragged) return;
      onChange(moved(fields, dragged, over));
      setDragged(over);
    };
    const stop = () => setDragged(null);
    window.addEventListener('pointermove', move);
    window.addEventListener('pointerup', stop);
    window.addEventListener('pointercancel', stop);
    return () => {
      window.removeEventListener('pointermove', move);
      window.removeEventListener('pointerup', stop);
      window.removeEventListener('pointercancel', stop);
    };
  }, [dragged, fields, onChange]);
  const moveWithKeys = (index: number, event: KeyboardEvent) => {
    const step = { ArrowUp: -1, ArrowDown: 1 }[event.key];
    if (!step) return;
    event.preventDefault();
    onChange(moved(fields, index, index + step));
  };

  return (
    <section className="card rise flex flex-col gap-4 p-6">
      <div className="flex flex-wrap items-baseline justify-between gap-3">
        <h2 className="section-title">Fields</h2>
        <span className="text-[13px] text-ink-muted">
          {fields.length} {fields.length === 1 ? 'field' : 'fields'} · {masked} masked
        </span>
      </div>
      {fields.length > 0 && (
        <ol ref={list} className="flex flex-col gap-2">
          {fields.map((field, index) => (
            <li
              // Names are unique, so a row keeps its keyboard focus while it moves.
              key={field.name}
              className={`field-row ${dragged === index ? 'is-dragged' : ''}`}
            >
              <button
                type="button"
                className="cursor-grab touch-none p-2 text-line-strong active:cursor-grabbing"
                aria-label={`Move ${field.name}. Use the arrow keys up and down.`}
                title="Drag to move, or use the arrow keys"
                onPointerDown={() => setDragged(index)}
                onKeyDown={(event) => moveWithKeys(index, event)}
              >
                <DragIcon />
              </button>
              <span className="w-5 text-xs text-ink-muted">{index + 1}</span>
              <span className="min-w-[120px] flex-1 font-medium break-words">{field.name}</span>
              {field.masked && <span className="font-mono text-xs text-ink-muted max-[620px]:hidden">•••••• 4821</span>}
              <select
                aria-label={`Type of ${field.name}`}
                className={`type-select ${field.type === 'TEXT' ? '' : 'is-special'}`}
                value={field.type}
                onChange={(event) => change(index, { type: event.target.value as FieldType })}
              >
                {Object.entries(TYPES).map(([type, label]) => (
                  <option key={type} value={type}>
                    {label}
                  </option>
                ))}
              </select>
              <label className="mask-toggle">
                <input
                  type="checkbox"
                  className="size-[15px] accent-brand"
                  aria-label={`Mask ${field.name}`}
                  checked={field.masked}
                  onChange={() => change(index, { masked: !field.masked })}
                />
                Mask
              </label>
              <button
                type="button"
                className="cursor-pointer rounded-pill p-2.5 text-ink-muted hover:bg-surface-sunken"
                aria-label={`Remove ${field.name}`}
                onClick={() => onChange(fields.filter((_, position) => position !== index))}
              >
                <TrashIcon />
              </button>
            </li>
          ))}
        </ol>
      )}
      {error && <ErrorNote>{error}</ErrorNote>}
      <div className="flex flex-wrap gap-2">
        <input
          aria-label="New field name"
          placeholder="Field name, e.g. Emirates ID"
          maxLength={100}
          className="input w-auto min-w-0 flex-[1_1_240px]"
          value={draft}
          onChange={(event) => onDraft(event.target.value)}
          onKeyDown={(event) => {
            if (event.key !== 'Enter') return;
            // Enter adds the field instead of saving the whole page.
            event.preventDefault();
            add();
          }}
        />
        <Button onClick={add}>
          <PlusIcon />
          Add field
        </Button>
      </div>
      <p className="text-xs leading-4 text-ink-muted">
        Field names must match the keys Power Automate sends, exactly as written. <strong>Type</strong>: choose one
        Mobile and one Customer name field, so the system knows whom to call. Email and Reference are optional.{' '}
        <strong>Mask</strong>: users see only the last 4 characters unless an admin gives them{' '}
        <strong>View masked data</strong> for this process. Admins always see full values, and the full value is still
        sent to the Email CPV and bot APIs.
      </p>
    </section>
  );
}
