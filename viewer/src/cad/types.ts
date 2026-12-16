import type { RefObject } from 'react';

/** Shared state shapes of the CAD workspace: views, layers, model-space toggles. */

export type Tab = 'plan' | '3d' | 'analysis' | 'schedules' | 'notes';

export const TABS: { id: Tab; label: string; kind: 'model' | 'sheet' }[] = [
  { id: 'plan', label: 'Plan', kind: 'model' },
  { id: '3d', label: '3D', kind: 'model' },
  { id: 'analysis', label: 'Analysis', kind: 'sheet' },
  { id: 'schedules', label: 'Schedules', kind: 'sheet' },
  { id: 'notes', label: 'Notes', kind: 'sheet' },
];

export type LayerKey = 'walls' | 'grids' | 'slabs' | 'beams' | 'columns' | 'footings' | 'labels';
export type Layers = Record<LayerKey, boolean>;

/** Drawing layers. `code` follows the usual discipline-prefix naming; `in3d` marks layers the 3D view honours. */
export const LAYERS: { key: LayerKey; code: string; label: string; in3d: boolean }[] = [
  { key: 'walls', code: 'A-WALL', label: 'Walls', in3d: false },
  { key: 'grids', code: 'S-GRID', label: 'Grids', in3d: false },
  { key: 'slabs', code: 'S-SLAB', label: 'Slabs', in3d: true },
  { key: 'beams', code: 'S-BEAM', label: 'Beams', in3d: true },
  { key: 'columns', code: 'S-COLS', label: 'Columns', in3d: true },
  { key: 'footings', code: 'S-FNDN', label: 'Footings', in3d: true },
  { key: 'labels', code: 'S-ANNO', label: 'Labels', in3d: false },
];

export const ALL_LAYERS_ON: Layers = {
  walls: true, grids: true, slabs: true, beams: true, columns: true, footings: true, labels: true,
};

export type ViewPreset = 'iso' | 'top' | 'front' | 'side';

/** Model-space drafting aids. */
export interface Aids {
  grid: boolean;
  snap: boolean;
  crosshair: boolean;
}

/** Imperative controls of the plan and 3D canvases, used by the ribbon and the command line. */
export interface CanvasHandle {
  zoom(k: number): void;
  fit(): void;
}

export interface View3DHandle extends CanvasHandle {
  preset(p: ViewPreset): void;
}

/** Elements the canvases write live cursor values into, without re-rendering the app. */
export interface StatusOut {
  coords: RefObject<HTMLSpanElement | null>;
  scale: RefObject<HTMLSpanElement | null>;
}
