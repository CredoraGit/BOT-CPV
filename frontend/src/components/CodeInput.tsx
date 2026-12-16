import { useRef } from 'react';
import type { ChangeEvent, KeyboardEvent } from 'react';

const LENGTH = 6;
const POSITIONS = Array.from({ length: LENGTH }, (_, index) => index);

/** Six boxes for an authenticator code. Pasting or autofilling the whole code works in any box. */
export function CodeInput({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  const boxes = useRef<(HTMLInputElement | null)[]>([]);
  const focus = (index: number) => boxes.current[Math.min(index, LENGTH - 1)]?.focus();

  const type = (index: number, event: ChangeEvent<HTMLInputElement>) => {
    const digits = event.target.value.replace(/\D/g, '');
    if (!digits) return;
    // A box that already has a digit reports both; the new digit replaces the old one.
    const old = value[index] ?? '';
    const added = digits.length === 2 && old ? digits.replace(old, '') || old : digits;
    const start = digits.length >= LENGTH ? 0 : Math.min(index, value.length);
    const next = (value.slice(0, start) + added + value.slice(start + added.length)).slice(0, LENGTH);
    onChange(next);
    focus(start + added.length);
  };

  const press = (index: number, event: KeyboardEvent) => {
    if (event.key === 'Backspace') {
      event.preventDefault();
      const target = index < value.length ? index : value.length - 1;
      if (target < 0) return;
      onChange(value.slice(0, target) + value.slice(target + 1));
      focus(target);
    } else if (event.key === 'ArrowLeft') focus(Math.max(index - 1, 0));
    else if (event.key === 'ArrowRight') focus(index + 1);
  };

  return (
    <div className="flex w-full gap-2" role="group" aria-label="6-digit code">
      {POSITIONS.map((index) => (
        <input
          key={index}
          ref={(box) => {
            boxes.current[index] = box;
          }}
          className="code-box"
          aria-label={`Digit ${index + 1}`}
          inputMode="numeric"
          autoComplete={index === 0 ? 'one-time-code' : 'off'}
          autoFocus={index === 0}
          value={value[index] ?? ''}
          onChange={(event) => type(index, event)}
          onKeyDown={(event) => press(index, event)}
          onFocus={(event) => event.target.select()}
        />
      ))}
    </div>
  );
}
