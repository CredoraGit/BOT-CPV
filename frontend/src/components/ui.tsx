import { useEffect, useId, useRef } from 'react';
import type { ButtonHTMLAttributes, InputHTMLAttributes, ReactNode, TextareaHTMLAttributes } from 'react';
import { createPortal } from 'react-dom';
import { Link } from 'react-router';

import { PlusIcon } from './icons';

type Variant = 'primary' | 'secondary' | 'danger';

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant;
}

export function Button({ variant = 'primary', className = '', type = 'button', ...rest }: ButtonProps) {
  return <button type={type} className={`button button-${variant} ${className}`} {...rest} />;
}

interface ButtonLinkProps {
  to: string;
  variant?: Variant;
  children: ReactNode;
}

/** Looks like a button, but opens another page. The main one gets the plus sign of the design. */
export function ButtonLink({ to, variant = 'primary', children }: ButtonLinkProps) {
  return (
    <Link to={to} className={`button button-${variant}`}>
      {variant === 'primary' && <PlusIcon />}
      {children}
    </Link>
  );
}

export function Breadcrumb({ to, parent, current }: { to: string; parent: string; current: string }) {
  return (
    <nav aria-label="Breadcrumb" className="mb-1.5 text-[13px] text-ink-muted">
      <Link to={to} className="text-brand hover:text-brand-hover">
        {parent}
      </Link>{' '}
      / {current}
    </nav>
  );
}

interface LabelProps {
  label: string;
  hint?: string;
  /** Shows a red star after the label. */
  star?: boolean;
}

type FieldProps = LabelProps & InputHTMLAttributes<HTMLInputElement>;
type TextAreaProps = LabelProps & TextareaHTMLAttributes<HTMLTextAreaElement>;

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

export function TextArea({ label, hint, star, className = '', ...input }: TextAreaProps) {
  const id = useId();
  return (
    <div className="flex flex-col gap-1.5">
      <label htmlFor={id} className="field-label">
        {label} {star && <span className="text-danger">*</span>}
      </label>
      <textarea
        id={id}
        aria-describedby={hint && `${id}-hint`}
        className={`input resize-y py-2.5 ${className}`}
        {...input}
      />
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
  info: 'bg-info-soft text-info',
  neutral: 'bg-surface-sunken text-ink-muted',
  success: 'bg-success-soft text-success',
  warning: 'bg-warning-soft text-warning',
  danger: 'bg-danger-soft text-danger',
  // A customer callback (plan v2.4). Not in the design system's tokens.
  callback: 'bg-[#efe7fb] text-[#4b2385]',
};

export type Tone = keyof typeof TONES;

export function Badge({ tone, children }: { tone: Tone; children: ReactNode }) {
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
  wide?: boolean;
}

/** A window above the page. It is open for as long as it is rendered. */
export function Dialog({ title, children, onClose, mustChoose = false, wide = false }: DialogProps) {
  const dialog = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  useEffect(() => {
    const element = dialog.current;
    if (element && !element.open) element.showModal();
  }, []);
  // Placed outside the page, because a form inside a window must not be part of another form.
  return createPortal(
    <dialog
      ref={dialog}
      aria-labelledby={titleId}
      className={`dialog ${wide ? 'max-w-[640px]' : ''}`}
      onCancel={(event) => {
        event.preventDefault();
        if (!mustChoose) onClose();
      }}
    >
      <h2 id={titleId} className="section-title">
        {title}
      </h2>
      {children}
    </dialog>,
    document.body,
  );
}
