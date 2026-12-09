import type { ReactNode } from 'react';
import type { Check, MemberStatus } from '../types';
import { isAdvisory, reviewState, type ReviewState } from '../lib';

const STATE_TEXT: Record<ReviewState, { icon: string; text: string }> = {
  ok: { icon: '✓', text: 'OK' },
  warn: { icon: '!', text: 'OK · advisory' },
  fail: { icon: '✗', text: 'FAIL' },
};

/** Status pill. Always icon + text, never colour alone. */
export function StatusTag({ status, checks, compact }: { status: MemberStatus; checks?: Check[]; compact?: boolean }) {
  const st = reviewState(status, checks);
  const t = STATE_TEXT[st];
  // Unknown engine statuses (e.g. footing "combine") are shown verbatim.
  let label = status !== 'ok' && status !== 'fail' ? String(status).toUpperCase() : t.text;
  if (compact && st === 'warn') label = 'OK';
  const title = `engine status: ${status}${st === 'warn' ? ' · has advisory checks' : ''}`;
  return (
    <span className={`tag tag-${st}`} title={title}>
      <span className="tag-icon" aria-hidden="true">{t.icon}</span>
      {label}
    </span>
  );
}

export function StateTag({ state, text }: { state: ReviewState; text?: string }) {
  const t = STATE_TEXT[state];
  return (
    <span className={`tag tag-${state}`}>
      <span className="tag-icon" aria-hidden="true">{t.icon}</span>
      {text ?? t.text}
    </span>
  );
}

export function PassFail({ ok, okText = 'OK', failText = 'FAIL' }: { ok: boolean; okText?: string; failText?: string }) {
  return <StateTag state={ok ? 'ok' : 'fail'} text={ok ? okText : failText} />;
}

export function ChecksList({ checks }: { checks: Check[] | undefined }) {
  if (!checks || checks.length === 0) return <p className="muted small">No checks exported.</p>;
  return (
    <ul className="checks">
      {checks.map((c, i) => {
        const st: ReviewState = c.ok ? 'ok' : isAdvisory(c) ? 'warn' : 'fail';
        const icon = st === 'ok' ? '✓' : st === 'warn' ? '!' : '✗';
        const sr = st === 'ok' ? 'passes' : st === 'warn' ? 'advisory' : 'fails';
        return (
          <li key={i} className={`check check-${st}`}>
            <span className="check-icon" aria-label={sr}>{icon}</span>
            <span className="check-text">{c.text}</span>
          </li>
        );
      })}
    </ul>
  );
}

export function KV({ rows }: { rows: [ReactNode, ReactNode][] }) {
  return (
    <dl className="kv">
      {rows.map(([k, v], i) => (
        <div className="kv-row" key={i}>
          <dt>{k}</dt>
          <dd>{v}</dd>
        </div>
      ))}
    </dl>
  );
}

export function Card({ title, children, actions, className }: { title?: ReactNode; children: ReactNode; actions?: ReactNode; className?: string }) {
  return (
    <section className={`card ${className ?? ''}`}>
      {(title || actions) && (
        <header className="card-head">
          {title && <h3>{title}</h3>}
          {actions && <div className="card-actions">{actions}</div>}
        </header>
      )}
      <div className="card-body">{children}</div>
    </section>
  );
}

export function Segmented<T extends string>({
  value,
  options,
  onChange,
  label,
}: {
  value: T;
  options: { value: T; label: ReactNode; title?: string }[];
  onChange: (v: T) => void;
  label?: string;
}) {
  return (
    <div className="segmented" role="radiogroup" aria-label={label}>
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          role="radio"
          aria-checked={value === o.value}
          className={value === o.value ? 'on' : ''}
          title={o.title}
          onClick={() => onChange(o.value)}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}
