import { useMemo, useState, type ReactNode } from 'react';

export interface Col<T> {
  key: string;
  label: ReactNode;
  /** tooltip on the header, e.g. units */
  title?: string;
  render: (row: T) => ReactNode;
  /** sort value; omit to make the column unsortable */
  sort?: (row: T) => number | string | null | undefined;
  /** right-aligned, tabular numerals */
  num?: boolean;
  className?: string;
}

interface Props<T> {
  rows: T[];
  cols: Col<T>[];
  rowKey: (row: T) => string;
  onRowClick?: (row: T) => void;
  isSelected?: (row: T) => boolean;
  rowClass?: (row: T) => string | undefined;
  initialSort?: { key: string; dir: 1 | -1 };
  empty?: ReactNode;
  caption?: ReactNode;
  dense?: boolean;
}

const collator = new Intl.Collator('en', { numeric: true, sensitivity: 'base' });

function cmp(a: unknown, b: unknown): number {
  const na = a === null || a === undefined || (typeof a === 'number' && !Number.isFinite(a));
  const nb = b === null || b === undefined || (typeof b === 'number' && !Number.isFinite(b));
  if (na && nb) return 0;
  if (na) return 1;
  if (nb) return -1;
  if (typeof a === 'number' && typeof b === 'number') return a - b;
  return collator.compare(String(a), String(b));
}

/** Sortable table with sticky header. Sorting is stable; nulls sort last. */
export function DataTable<T>({ rows, cols, rowKey, onRowClick, isSelected, rowClass, initialSort, empty, caption, dense }: Props<T>) {
  const [sort, setSort] = useState<{ key: string; dir: 1 | -1 } | null>(initialSort ?? null);

  const sorted = useMemo(() => {
    if (!sort) return rows;
    const col = cols.find((c) => c.key === sort.key);
    if (!col?.sort) return rows;
    const f = col.sort;
    return rows
      .map((r, i) => ({ r, i, v: f(r) }))
      .sort((a, b) => {
        const c = cmp(a.v, b.v);
        if (c !== 0) {
          // keep nulls last in both directions
          const an = a.v === null || a.v === undefined;
          const bn = b.v === null || b.v === undefined;
          if (an !== bn) return c;
          return c * sort.dir;
        }
        return a.i - b.i;
      })
      .map((x) => x.r);
  }, [rows, cols, sort]);

  const toggle = (key: string) => {
    setSort((s) => (s && s.key === key ? (s.dir === 1 ? { key, dir: -1 } : null) : { key, dir: 1 }));
  };

  return (
    <div className="table-wrap">
      <table className={`data ${dense ? 'dense' : ''} ${onRowClick ? 'clickable' : ''}`}>
        {caption && <caption>{caption}</caption>}
        <thead>
          <tr>
            {cols.map((c) => {
              const active = sort?.key === c.key;
              const ariaSort = active ? (sort!.dir === 1 ? 'ascending' : 'descending') : undefined;
              return (
                <th key={c.key} className={`${c.num ? 'num' : ''} ${c.className ?? ''}`} title={c.title} aria-sort={ariaSort}>
                  {c.sort ? (
                    <button type="button" className={`th-sort ${active ? 'active' : ''}`} onClick={() => toggle(c.key)}>
                      {c.label}
                      <span className="sort-ind" aria-hidden="true">{active ? (sort!.dir === 1 ? '▲' : '▼') : '↕'}</span>
                    </button>
                  ) : (
                    c.label
                  )}
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {sorted.length === 0 && (
            <tr>
              <td colSpan={cols.length} className="empty">{empty ?? 'No rows.'}</td>
            </tr>
          )}
          {sorted.map((r) => {
            const sel = isSelected?.(r);
            return (
              <tr
                key={rowKey(r)}
                className={`${sel ? 'selected' : ''} ${rowClass?.(r) ?? ''}`}
                onClick={onRowClick ? () => onRowClick(r) : undefined}
                tabIndex={onRowClick ? 0 : undefined}
                onKeyDown={onRowClick ? (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onRowClick(r); } } : undefined}
                aria-selected={onRowClick ? !!sel : undefined}
              >
                {cols.map((c) => (
                  <td key={c.key} className={`${c.num ? 'num' : ''} ${c.className ?? ''}`}>{c.render(r)}</td>
                ))}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
