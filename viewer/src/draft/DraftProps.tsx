/** Properties palette in Draft mode: edit the selected wall, opening, room or zone; with nothing
 *  selected, the sheet's totals and the project's checks. */
import { useEffect, useState, type KeyboardEvent, type ReactNode } from 'react';
import {
  dist, fitOpening, moveNode, openingsOn, renameRoom, setOpening, setWall, wallEnds, type Issue, type Sheet, type SheetCheck, type Vec,
  type ZoneKind,
} from './kernel';
import { selCount, type DraftStore } from './store';
import { THICKNESSES, ZONE_KINDS } from './tools';

interface Props {
  store: DraftStore;
  check: SheetCheck | undefined;
  issues: Issue[];
  onIssue: (i: Issue) => void;
  onClose: () => void;
}

const f2 = (v: number) => v.toFixed(2);
const f3 = (v: number) => v.toFixed(3);

/** A number field that commits on Enter or blur and shows the stored value otherwise. */
export function NumField({ value, onCommit, step = 0.01, min, max, label, unit = 'm' }: {
  value: number; onCommit: (v: number) => void; step?: number; min?: number; max?: number; label: string; unit?: string;
}) {
  const [text, setText] = useState(String(+value.toFixed(4)));
  useEffect(() => setText(String(+value.toFixed(4))), [value]);
  const commit = () => {
    const v = Number(text);
    if (!Number.isFinite(v) || v === +value.toFixed(4)) { setText(String(+value.toFixed(4))); return; }
    onCommit(v);
  };
  const key = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter') { e.preventDefault(); commit(); (e.target as HTMLInputElement).blur(); }
    if (e.key === 'Escape') { setText(String(+value.toFixed(4))); (e.target as HTMLInputElement).blur(); }
    e.stopPropagation();
  };
  return (
    <span className="dp-num">
      <input type="number" value={text} step={step} min={min} max={max} aria-label={label} onChange={(e) => setText(e.target.value)} onBlur={commit} onKeyDown={key} />
      <span className="dp-unit">{unit}</span>
    </span>
  );
}

function TextField({ value, onCommit, label }: { value: string; onCommit: (v: string) => void; label: string }) {
  const [text, setText] = useState(value);
  useEffect(() => setText(value), [value]);
  const commit = () => { if (text.trim() && text !== value) onCommit(text); else setText(value); };
  return (
    <input
      className="dp-text"
      value={text}
      aria-label={label}
      onChange={(e) => setText(e.target.value)}
      onBlur={commit}
      onKeyDown={(e) => {
        if (e.key === 'Enter') { e.preventDefault(); commit(); (e.target as HTMLInputElement).blur(); }
        if (e.key === 'Escape') { setText(value); (e.target as HTMLInputElement).blur(); }
        e.stopPropagation();
      }}
    />
  );
}

export const Row = ({ k, children }: { k: string; children: ReactNode }) => (
  <div className="kv-row"><dt>{k}</dt><dd>{children}</dd></div>
);

/** Move a wall's end b so the wall has length L (a stays put). */
function setLength(s: Sheet, wid: string, L: number): Sheet {
  if (!(L > 0.05)) throw new Error('a wall must be longer than 50 mm');
  const [a, b] = wallEnds(s, wid);
  const d = dist(a, b);
  const p: Vec = [a[0] + ((b[0] - a[0]) / d) * L, a[1] + ((b[1] - a[1]) / d) * L];
  return moveNode(s, s.walls[wid].b, p);
}

function WallProps({ store, wid }: { store: DraftStore; wid: string }) {
  const s = store.sheet;
  const w = s.walls[wid];
  const [a, b] = wallEnds(s, wid);
  const L = dist(a, b);
  const ang = (Math.atan2(b[1] - a[1], b[0] - a[0]) * 180) / Math.PI;
  const ops = openingsOn(s, wid);
  const thick = THICKNESSES.includes(w.t) ? THICKNESSES : [...THICKNESSES, w.t].sort((x, y) => x - y);
  return (
    <>
      <h4>Wall {wid}</h4>
      <dl className="kv">
        <Row k="Thickness">
          <select value={w.t} onChange={(e) => store.edit('Wall thickness', (sh) => setWall(sh, wid, { t: Number(e.target.value) }))} aria-label="Wall thickness">
            {thick.map((t) => <option key={t} value={t}>{Math.round(t * 1000)} mm</option>)}
          </select>
        </Row>
        <Row k="Length"><NumField label="Wall length" value={L} onCommit={(v) => store.edit('Wall length', (sh) => setLength(sh, wid, v))} /></Row>
        <Row k="Angle">{f2(ang)}°</Row>
        <Row k="Start X, Y">
          <NumField label="Start X" value={a[0]} onCommit={(v) => store.edit('Move wall end', (sh) => moveNode(sh, w.a, [v, a[1]]))} />
          <NumField label="Start Y" value={a[1]} onCommit={(v) => store.edit('Move wall end', (sh) => moveNode(sh, w.a, [a[0], v]))} />
        </Row>
        <Row k="End X, Y">
          <NumField label="End X" value={b[0]} onCommit={(v) => store.edit('Move wall end', (sh) => moveNode(sh, w.b, [v, b[1]]))} />
          <NumField label="End Y" value={b[1]} onCommit={(v) => store.edit('Move wall end', (sh) => moveNode(sh, w.b, [b[0], v]))} />
        </Row>
        <Row k="Openings">{ops.length ? ops.map(([id, o]) => (
          <button key={id} type="button" className="link-btn" onClick={() => store.setSel({ openings: [id] })}>{id} {o.kind} {f2(o.end - o.start)}</button>
        )) : 'none'}</Row>
      </dl>
    </>
  );
}

function OpeningProps({ store, oid }: { store: DraftStore; oid: string }) {
  const s = store.sheet;
  const o = s.openings[oid];
  const L = dist(...wallEnds(s, o.wall));
  const width = o.end - o.start;
  const reWidth = (v: number) => store.edit('Opening width', (sh) => {
    const fit = fitOpening(sh, o.wall, (o.start + o.end) / 2, v, oid);
    if (!fit) throw new Error(`a ${f2(v)} m opening does not fit on wall ${o.wall}`);
    return setOpening(sh, oid, fit);
  });
  return (
    <>
      <h4>Opening {oid}</h4>
      <dl className="kv">
        <Row k="Kind">
          <select value={o.kind} onChange={(e) => store.edit('Opening kind', (sh) => setOpening(sh, oid, { kind: e.target.value as typeof o.kind, ...(e.target.value === 'window' ? { sill: o.sill || 0.9 } : { sill: 0 }) }))} aria-label="Opening kind">
            <option value="door">Door</option>
            <option value="window">Window</option>
            <option value="opening">Opening</option>
          </select>
        </Row>
        <Row k="Wall"><button type="button" className="link-btn" onClick={() => store.setSel({ walls: [o.wall] })}>{o.wall}</button> ({f2(L)} m)</Row>
        <Row k="Width"><NumField label="Opening width" value={width} onCommit={reWidth} /></Row>
        <Row k="From start"><NumField label="Distance from the wall start" value={o.start} onCommit={(v) => store.edit('Move opening', (sh) => setOpening(sh, oid, { start: v, end: v + width }))} /></Row>
        <Row k="Sill"><NumField label="Sill height" value={o.sill ?? 0} onCommit={(v) => store.edit('Opening sill', (sh) => setOpening(sh, oid, { sill: v }))} /></Row>
        <Row k="Head"><NumField label="Head height" value={o.head ?? 2.1} onCommit={(v) => store.edit('Opening head', (sh) => setOpening(sh, oid, { head: v }))} /></Row>
      </dl>
    </>
  );
}

function RoomProps({ store, rid, check }: { store: DraftStore; rid: string; check: SheetCheck | undefined }) {
  const r = store.sheet.rooms[rid];
  const fi = check?.rooms.face.get(rid);
  const face = fi !== undefined && fi !== null ? check!.faces[fi] : null;
  return (
    <>
      <h4>Room {rid}</h4>
      <dl className="kv">
        <Row k="Name"><TextField label="Room name" value={r.name} onCommit={(v) => store.edit('Rename room', (sh) => renameRoom(sh, rid, v))} /></Row>
        {face ? (
          <>
            <Row k="Clear area">{f2(face.clearArea)} m²</Row>
            <Row k="Centre-line area">{f2(face.area)} m²</Row>
            <Row k="Bounded by">{face.walls.length} walls</Row>
          </>
        ) : <Row k="Area"><span className="txt-warn">! not inside a closed room</span></Row>}
        <Row k="Label at">{f3(r.seed[0])}, {f3(r.seed[1])}</Row>
      </dl>
    </>
  );
}

function ZoneProps({ store, zid }: { store: DraftStore; zid: string }) {
  const z = store.sheet.zones[zid];
  const xs = (z.poly as Vec[]).map((p) => p[0]), ys = (z.poly as Vec[]).map((p) => p[1]);
  return (
    <>
      <h4>Zone {zid}</h4>
      <dl className="kv">
        <Row k="Kind">
          <select
            value={z.kind}
            aria-label="Zone kind"
            onChange={(e) => store.edit('Zone kind', (sh) => ({ ...sh, zones: { ...sh.zones, [zid]: { ...z, kind: e.target.value as ZoneKind } } }))}
          >
            {ZONE_KINDS.map((k) => <option key={k} value={k}>{k}</option>)}
          </select>
        </Row>
        <Row k="Size">{f2(Math.max(...xs) - Math.min(...xs))} × {f2(Math.max(...ys) - Math.min(...ys))} m</Row>
        <Row k="Corners">{z.poly.length}</Row>
      </dl>
    </>
  );
}

function SheetSummary({ store, check, issues, onIssue }: Omit<Props, 'onClose'>) {
  const s = store.sheet;
  const wallLen = Object.keys(s.walls).reduce((t, k) => t + dist(...wallEnds(s, k)), 0);
  const area = check ? check.faces.reduce((t, f) => t + f.clearArea, 0) : 0;
  const blocks = issues.filter((i) => i.severity === 'block');
  const warns = issues.filter((i) => i.severity === 'warn');
  const list = [...blocks, ...warns];
  return (
    <>
      <h4>Sheet {store.sheetName}</h4>
      <dl className="kv">
        <Row k="Walls">{Object.keys(s.walls).length} · {f2(wallLen)} m</Row>
        <Row k="Openings">{Object.keys(s.openings).length}</Row>
        <Row k="Rooms">{check?.faces.length ?? 0} closed · {Object.keys(s.rooms).length} named</Row>
        <Row k="Clear floor area">{f2(area)} m²</Row>
        <Row k="Zones">{Object.keys(s.zones).length}</Row>
      </dl>
      <h4>Checks</h4>
      {blocks.length === 0
        ? <p className="dp-ready txt-ok">✓ Ready to frame{warns.length ? `, with ${warns.length} warning${warns.length === 1 ? '' : 's'}` : ''}</p>
        : <p className="dp-ready txt-fail">✗ {blocks.length} blocking problem{blocks.length === 1 ? '' : 's'} to fix before framing</p>}
      {list.length > 0 && (
        <ul className="dp-issues">
          {list.slice(0, 200).map((i, k) => (
            <li key={k}>
              <button type="button" onClick={() => onIssue(i)} title={i.sheet ? `sheet ${i.sheet}` : undefined}>
                <span className={i.severity === 'block' ? 'txt-fail' : 'txt-warn'}>{i.severity === 'block' ? '✗' : '!'}</span>
                <span>{i.message}{i.sheet && i.sheet !== store.sheetName ? ` (${i.sheet})` : ''}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

export function DraftProps({ store, check, issues, onIssue, onClose }: Props) {
  const sel = store.sel;
  const n = selCount(sel);
  const s = store.sheet;
  let body;
  if (n === 0) body = <SheetSummary store={store} check={check} issues={issues} onIssue={onIssue} />;
  else if (n === 1 && sel.walls?.[0] && s.walls[sel.walls[0]]) body = <WallProps store={store} wid={sel.walls[0]} />;
  else if (n === 1 && sel.openings?.[0] && s.openings[sel.openings[0]]) body = <OpeningProps store={store} oid={sel.openings[0]} />;
  else if (n === 1 && sel.rooms?.[0] && s.rooms[sel.rooms[0]]) body = <RoomProps store={store} rid={sel.rooms[0]} check={check} />;
  else if (n === 1 && sel.zones?.[0] && s.zones[sel.zones[0]]) body = <ZoneProps store={store} zid={sel.zones[0]} />;
  else {
    const walls = sel.walls ?? [];
    body = (
      <>
        <h4>{n} selected</h4>
        <dl className="kv">
          {walls.length > 0 && <Row k="Walls">{walls.length}</Row>}
          {(sel.openings?.length ?? 0) > 0 && <Row k="Openings">{sel.openings!.length}</Row>}
          {(sel.rooms?.length ?? 0) > 0 && <Row k="Rooms">{sel.rooms!.length}</Row>}
          {(sel.zones?.length ?? 0) > 0 && <Row k="Zones">{sel.zones!.length}</Row>}
          {walls.length > 0 && (
            <Row k="Thickness">
              <select
                value=""
                aria-label="Set the thickness of the selected walls"
                onChange={(e) => {
                  const t = Number(e.target.value);
                  store.edit('Wall thickness', (sh) => walls.reduce((acc, id) => (acc.walls[id] ? setWall(acc, id, { t }) : acc), sh));
                }}
              >
                <option value="" disabled>set all…</option>
                {THICKNESSES.map((t) => <option key={t} value={t}>{Math.round(t * 1000)} mm</option>)}
              </select>
            </Row>
          )}
        </dl>
        <p className="muted">MOVE, COPY, ROTATE, MIRROR and ERASE act on the selection.</p>
      </>
    );
  }
  return (
    <aside className="palette palette-right inspector draft-props" aria-label="Properties">
      <header className="palette-head">
        <span className="palette-title">Properties</span>
        <button type="button" className="palette-x" onClick={onClose} aria-label="Close the properties palette" title="Close">×</button>
      </header>
      <div className="inspector-body">{body}</div>
    </aside>
  );
}
