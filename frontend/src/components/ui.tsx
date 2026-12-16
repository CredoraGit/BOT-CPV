import { useEffect, useId, useRef } from 'react';
import type { ButtonHTMLAttributes, InputHTMLAttributes, ReactNode } from 'react';

type Variant = 'primary' | 'secondary' | 'danger';

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant;
}

export function Button({ variant = 'primary', className = '', type = 'button', ...rest }: ButtonProps) {
  return <button type={type} className={`button button-${variant} ${className}`} {...rest} />;
}

interface FieldProps extends InputHTMLAttributes<HTMLInputElement> {
  label: string;
  hint?: string;
  /** Shows a red star after the label. */
  star?: boolean;
}

export function Field({ label, hint, star, className = '', ...input }: FieldProps) {
  const id = useId();
  return (
    <div className="flex flex-col gap-1.5 text-left">
      <label htmlFor={id} className="field-label">
        {label} {star && <span className="text-danger">*</span>}
      </label>
      <input id={id} aria-describedby={hint && `${id}-hint`} className={`input ${className}`} {...input} />
      {hint && (
        <span id={`${id}-hint`} className="text-xs text-ink-muted">
          {hint}
        </span>
      )}
    </div>
  );
}

const TONES = {
  brand: 'bg-brand-soft text-brand',
  neutral: 'bg-surface-sunken text-ink-muted',
  success: 'bg-success-soft text-success',
  warning: 'bg-warning-soft text-warning',
  danger: 'bg-danger-soft text-danger',
};

export function Badge({ tone, children }: { tone: keyof typeof TONES; children: ReactNode }) {
  return (
    <span className={`inline-block rounded-pill px-2.5 whitespace-nowrap py-0.5 text-xs font-semibold ${TONES[tone]}`}>{children}</span>
  );
}

export function ErrorNote({ children }: { children: ReactNode }) {
  return (
    <div role="alert" className="rounded-md bg-danger-soft px-3.5 py-3 text-left text-xs leading-4 text-danger">
      {children}
    </div>
  );
}

interface DialogProps {
  title: string;
  children: ReactNode;
  onClose: () => void;
  /** Stops Escape from closing the window, e.g. while a password is shown only once. */
  mustChoose?: boolean;
}

/** A window above the page. It is open for as long as it is rendered. */
export function Dialog({ title, children, onClose, mustChoose = false }: DialogProps) {
  const dialog = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  useEffect(() => {
    const element = dialog.current;
    if (element && !element.open) element.showModal();
  }, []);
  return (
    <dialog
      ref={dialog}
      aria-labelledby={titleId}
      className="dialog"
      onCancel={(event) => {
        event.preventDefault();
        if (!mustChoose) onClose();
      }}
    >
      <h2 id={titleId} className="section-title">
        {title}
      </h2>
      {children}
    </dialog>
  );
}
