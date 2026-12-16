import { beamLevelAt, columnStoreyAt, reviewState, type Index, type ReviewState } from '../lib';
import type { Results } from '../types';

/** What one plan level holds, and how its designs stand. */
export interface LevelStat {
  columns: number;
  /** storey whose columns the plan shows, e.g. "Ground" or "Fourth (below this level)" */
  columnStorey: string;
  beams: number;
  slabs: number;
  footings: number;
  walls: number;
  fail: number;
  warn: number;
}

export function levelStats(data: Results, idx: Index): Map<string, LevelStat> {
  const out = new Map<string, LevelStat>();
  for (const lv of idx.levels) {
    const states: ReviewState[] = [];
    let columns = 0;
    let columnStorey = '';
    for (const c of data.columns) {
      const at = columnStoreyAt(c, lv);
      if (!at) continue;
      columns++;
      if (!columnStorey) columnStorey = `${at.storey.storey}${at.below ? ' (below this level)' : ''}`;
      states.push(reviewState(at.storey.status, at.storey.checks));
    }
    let beams = 0;
    for (const b of data.beams) {
      const bl = beamLevelAt(b, lv.name);
      if (!bl) continue;
      beams++;
      states.push(reviewState(bl.status, bl.checks));
    }
    const slabs = idx.slabsByLevel.get(lv.name) ?? [];
    for (const s of slabs) states.push(reviewState(s.status, s.checks));
    const footings = lv.kind === 'foundation' ? data.footings : [];
    for (const f of footings) states.push(reviewState(f.status, f.checks));
    const sheet = lv.sheet ? data.drawings?.[lv.sheet] : null;
    out.set(lv.name, {
      columns,
      columnStorey: columnStorey || 'none',
      beams,
      slabs: slabs.length,
      footings: footings.length,
      walls: sheet?.walls?.length ?? 0,
      fail: states.filter((s) => s === 'fail').length,
      warn: states.filter((s) => s === 'warn').length,
    });
  }
  return out;
}
