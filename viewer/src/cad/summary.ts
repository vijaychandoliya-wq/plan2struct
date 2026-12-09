import { reviewState, type ReviewState } from '../lib';
import type { Results } from '../types';

export const DRAFT_TEXT = 'DRAFT – for review and signature by a registered structural engineer';

export interface Tally { n: number; fail: number; warn: number }

export function tally(states: ReviewState[]): Tally {
  return { n: states.length, fail: states.filter((s) => s === 'fail').length, warn: states.filter((s) => s === 'warn').length };
}

export interface DesignSummary {
  columns: Tally;
  beams: Tally;
  slabs: Tally;
  footings: Tally;
  fail: number;
  warn: number;
}

/** Design states of every member, by kind: column storeys, beam levels, slabs and footings. */
export function designSummary(data: Results): DesignSummary {
  const columns = tally(data.columns.flatMap((c) => c.storeys.map((s) => reviewState(s.status, s.checks))));
  const beams = tally(data.beams.flatMap((b) => b.levels.map((l) => reviewState(l.status, l.checks))));
  const slabs = tally(data.slabs.map((s) => reviewState(s.status, s.checks)));
  const footings = tally(data.footings.map((f) => reviewState(f.status, f.checks)));
  const all = [columns, beams, slabs, footings];
  return {
    columns, beams, slabs, footings,
    fail: all.reduce((a, t) => a + t.fail, 0),
    warn: all.reduce((a, t) => a + t.warn, 0),
  };
}
