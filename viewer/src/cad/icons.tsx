import type { ReactNode } from 'react';

/** Line icons for the ribbon, palettes and status bar. 20 × 20, stroked in the current text colour. */
const I = {
  open: <path d="M2.5 5.5h5l1.5 2h8.5v9h-15z M2.5 9.5h15" />,
  fit: <path d="M3 7V3h4 M13 3h4v4 M17 13v4h-4 M7 17H3v-4 M7.5 7.5h5v5h-5z" />,
  zoomIn: <><circle cx="8.5" cy="8.5" r="5.5" /><path d="M12.5 12.5L17 17 M6 8.5h5 M8.5 6v5" /></>,
  zoomOut: <><circle cx="8.5" cy="8.5" r="5.5" /><path d="M12.5 12.5L17 17 M6 8.5h5" /></>,
  find: <><circle cx="8.5" cy="8.5" r="5.5" /><path d="M12.5 12.5L17 17" /></>,
  layers: <path d="M10 3l7 3.5-7 3.5-7-3.5z M3 10l7 3.5 7-3.5 M3 13.5l7 3.5 7-3.5" />,
  layersOn: <path d="M10 3l7 3.5-7 3.5-7-3.5z M3 10l7 3.5 2-1 M3 13.5l7 3.5 M12.5 15l2 2 3.5-4" />,
  structure: <path d="M4 17V5h12v12 M4 9h12 M2.5 17h15" />,
  properties: <><path d="M3 5h14 M3 10h14 M3 15h14" /><circle cx="7" cy="5" r="1.6" fill="currentColor" /><circle cx="13" cy="10" r="1.6" fill="currentColor" /><circle cx="9" cy="15" r="1.6" fill="currentColor" /></>,
  locate: <><circle cx="10" cy="10" r="5.5" /><circle cx="10" cy="10" r="1" fill="currentColor" /><path d="M10 1.5v4 M10 14.5v4 M1.5 10h4 M14.5 10h4" /></>,
  clear: <path d="M3 3h14v14H3z M7 7l6 6 M13 7l-6 6" strokeDasharray="2 2" />,
  legend: <path d="M3 4h4v3H3z M3 8.5h4v3H3z M3 13h4v3H3z M9.5 5.5h7.5 M9.5 10h7.5 M9.5 14.5h7.5" />,
  util: <path d="M3 14.5h3V17H3z M8.5 11h3v6h-3z M14 6h3v11h-3z" />,
  status: <><circle cx="10" cy="10" r="7" /><path d="M6.5 10.3l2.4 2.4 4.6-5" /></>,
  issue: <path d="M9 3l7.5 13h-15z M9 8v3.5 M9 13.8v.4 M14 4.5h4 M16 2.5l2 2-2 2" />,
  levelUp: <path d="M3 17h14 M3 12h14 M10 9V2.5 M7 5.5l3-3 3 3" />,
  levelDown: <path d="M3 3h14 M3 8h14 M10 11v6.5 M7 14.5l3 3 3-3" />,
  levels: <path d="M3 4.5h14 M3 10h14 M3 15.5h14 M5 4.5v11 M15 4.5v11" />,
  grid: <path d="M3 3h14v14H3z M3 7.7h14 M3 12.3h14 M7.7 3v14 M12.3 3v14" />,
  snap: <path d="M6.5 6.5h7v7h-7z M10 2v3 M10 15v3 M2 10h3 M15 10h3" />,
  crosshair: <path d="M10 1.5v17 M1.5 10h17 M8 8h4v4H8z" />,
  labels: <path d="M4 16L8.5 4h1L14 16 M5.8 12h6.4 M15 13.5l2.5 2.5" />,
  sun: <><circle cx="10" cy="10" r="3.5" /><path d="M10 1.5v2 M10 16.5v2 M1.5 10h2 M16.5 10h2 M4 4l1.4 1.4 M14.6 14.6L16 16 M4 16l1.4-1.4 M14.6 5.4L16 4" /></>,
  moon: <path d="M15.8 12.6A6.8 6.8 0 0 1 7.4 4.2a6.8 6.8 0 1 0 8.4 8.4z" />,
  system: <path d="M2.5 4h15v9.5h-15z M7 17h6 M10 13.5V17" />,
  canvas: <><path d="M3 3h14v14H3z" /><path d="M3 3h14L3 17z" fill="currentColor" fillOpacity={0.45} stroke="none" /></>,
  cube: <path d="M10 2.5l6.5 3.75v7.5L10 17.5l-6.5-3.75v-7.5z M10 10l6.5-3.75 M10 10v7.5 M10 10L3.5 6.25" />,
  top: <><path d="M4 4h12v12H4z" /><path d="M4 4h12v12H4z" fill="currentColor" fillOpacity={0.25} stroke="none" /></>,
  front: <path d="M4 17V6h12v11 M2 17h16 M4 10.5h12 M8 6v11 M12 6v11" />,
  side: <path d="M7 17V6h6v11 M3 17h14 M7 10.5h6 M10 6v11" />,
  home: <path d="M3 10l7-6.5 7 6.5 M5 8.5V17h10V8.5" />,
  plan: <path d="M3 3h14v14H3z M3 9.5h7.5 M10.5 3v9 M10.5 14.5V17 M14 9.5h3" />,
  wave: <path d="M2 10c1.5-5 3.5-5 5 0s3.5 5 5 0 3.5-5 5 0 M2 17h16" />,
  chart: <path d="M3 17h14 M5 14v-4 M9 14V5 M13 14V8 M17 14v-2" />,
  table: <path d="M3 4h14v12H3z M3 8h14 M3 12h14 M8 4v12" />,
  column: <path d="M7 4h6v12H7z M5 3h10 M5 17h10 M7 8h6" />,
  beam: <path d="M3 5h14 M3 15h14 M10 5v10 M3 5v2 M17 5v2 M3 13v2 M17 13v2" />,
  slab: <path d="M2 11l5-4h11l-5 4z M2 11v2.5h11l5-4V7 M13 11v2.5" />,
  footing: <path d="M8 3h4v8H8z M3.5 11h13v5h-13z" />,
  quantities: <path d="M4 3h12v14H4z M7 7h6 M7 10h6 M7 13h3" />,
  notes: <path d="M5 2.5h7l3.5 3.5v11.5h-10.5z M12 2.5v3.5h3.5 M7.5 10h5 M7.5 13h5" />,
  command: <path d="M2.5 4h15v12h-15z M5.5 8l2.5 2-2.5 2 M10 12.5h4" />,
  walls: <path d="M3 6h14v8H3z M3 10h14 M8 6v4 M13 6v4 M5.5 10v4 M10.5 10v4 M15 10v4" />,
  bulb: <path d="M7.5 14.5h5 M8.5 17.5h3 M10 2.5a5 5 0 0 0-3 9v3h6v-3a5 5 0 0 0-3-9z" />,
  chevronUp: <path d="M5 12.5l5-5 5 5" />,
  chevronDown: <path d="M5 7.5l5 5 5-5" />,
  close: <path d="M5 5l10 10 M15 5L5 15" />,
  check: <path d="M4 10.5l4 4 8-9" />,
  building: <path d="M4 17h12 M6 17V3h8v14 M6 7h8 M6 11h8 M9 17v-3h2v3" />,
  menu: <path d="M3 5h14 M3 10h14 M3 15h14" />,
  info: <><circle cx="10" cy="10" r="7.5" /><path d="M10 9v5 M10 6.2v.4" /></>,
} satisfies Record<string, ReactNode>;

export type IconName = keyof typeof I;

export function Icon({ name, size = 16, className }: { name: IconName; size?: number; className?: string }) {
  return (
    <svg
      className={`icon ${className ?? ''}`}
      viewBox="0 0 20 20"
      width={size}
      height={size}
      fill="none"
      stroke="currentColor"
      strokeWidth={1.5}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      {I[name]}
    </svg>
  );
}
