import { usePalette } from '../theme/ThemeContext';
import { useEffect, useImperativeHandle, useMemo, useRef, useState, type Ref } from 'react';
import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import type { MemberKind, Results, Selection } from '../types';
import {
  stateColor,
  fmt,
  circleRing,
  columnSize,
  footingColumns,
  isCircular,
  reviewState,
  utilColor,
  type ColorMode,
  type Index,
  type ReviewState,
} from '../lib';
import { Legend } from '../components/Legend';
import type { Layers, View3DHandle, ViewPreset } from '../cad/types';

interface Props {
  data: Results;
  idx: Index;
  selection: Selection | null;
  onSelect: (s: Selection | null) => void;
  colorMode: ColorMode;
  setColorMode: (m: ColorMode) => void;
  layers: Layers;
  /** index of the highest level shown */
  upTo: number;
  modeOn: boolean;
  modeIdx: number;
  amp: number;
  legendOpen: boolean;
  setLegendOpen: (v: boolean) => void;
  ref?: Ref<View3DHandle>;
}

interface MeshInfo {
  sel: Selection;
  kind: MemberKind;
  levelIdx: number;
  state: ReviewState;
  util: number | null;
  label: string;
}

interface SceneRefs {
  renderer: THREE.WebGLRenderer;
  scene: THREE.Scene;
  camera: THREE.PerspectiveCamera;
  controls: OrbitControls;
  members: THREE.Group;
  meshes: THREE.Mesh[];
  frame: THREE.Group;
  frameLines: THREE.LineSegments | null;
  basePos: Float32Array | null;
  dirty: boolean;
  center: THREE.Vector3;
  radius: number;
  raf: number;
}

const PRESETS: { id: ViewPreset; label: string; title: string }[] = [
  { id: 'iso', label: 'Iso', title: 'Isometric (VIEW ISO)' },
  { id: 'top', label: 'Top', title: 'From above (VIEW TOP)' },
  { id: 'front', label: 'Front', title: 'Looking along −Y, elevation on X (VIEW FRONT)' },
  { id: 'side', label: 'Side', title: 'Looking along −X, elevation on Y (VIEW SIDE)' },
];

/** engine axes in three.js space, for the axis tripod */
const AXES: { key: 'x' | 'y' | 'z'; v: THREE.Vector3 }[] = [
  { key: 'x', v: new THREE.Vector3(1, 0, 0) },
  { key: 'y', v: new THREE.Vector3(0, 0, -1) },
  { key: 'z', v: new THREE.Vector3(0, 1, 0) },
];
const TRIPOD = { c: 34, len: 22 };

const STATE_TEXT: Record<ReviewState, string> = { ok: '✓ OK', warn: '! OK, advisory', fail: '✗ FAIL' };

/** engine (x, y, z-up) -> three (x, z, -y) */
function v3(x: number, y: number, z: number): THREE.Vector3 {
  return new THREE.Vector3(x, z, -y);
}

export function View3D(props: Props) {
  const pal = usePalette();
  const { data, idx, selection, onSelect, colorMode, setColorMode, layers, upTo, modeOn, modeIdx, amp, legendOpen, setLegendOpen, ref } = props;
  const hostRef = useRef<HTMLDivElement>(null);
  const hoverRef = useRef<HTMLDivElement>(null);
  const tripodRef = useRef<SVGSVGElement>(null);
  const S = useRef<SceneRefs | null>(null);
  const [preset, setPresetState] = useState<ViewPreset>('iso');
  const presetRef = useRef<ViewPreset>('iso');

  const modes = data.model3d?.modes ?? [];
  const modal = data.analysis?.modal ?? [];
  const mode = modes[modeIdx];

  // live values read by the animation loop
  const live = useRef({ modeOn, modeIdx, amp });
  live.current = { modeOn, modeIdx, amp };
  const onSelectRef = useRef(onSelect);
  onSelectRef.current = onSelect;

  const levelIndex = useMemo(() => new Map(idx.levels.map((l, i) => [l.name, i])), [idx]);

  /* ---------------- build scene (once per data set) ---------------- */

  useEffect(() => {
    const host = hostRef.current;
    if (!host) return;

    const renderer = new THREE.WebGLRenderer({ antialias: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setClearColor(pal.viewBg, 1);
    host.appendChild(renderer.domElement);
    renderer.domElement.className = 'three-canvas';

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(35, 1, 0.1, 2000);
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.dampingFactor = 0.12;
    controls.screenSpacePanning = true;

    scene.add(new THREE.HemisphereLight(pal.lightSky, pal.lightGround, 2.2));
    const sun = new THREE.DirectionalLight(pal.lightSky, 1.6);
    sun.position.set(30, 50, 20);
    scene.add(sun);

    const members = new THREE.Group();
    scene.add(members);
    const frame = new THREE.Group();
    frame.visible = false;
    scene.add(frame);

    const unit = new THREE.BoxGeometry(1, 1, 1);
    const unitEdges = new THREE.EdgesGeometry(unit);
    const edgeMat = new THREE.LineBasicMaterial({ color: pal.edge, transparent: true, opacity: 0.35 });
    const meshes: THREE.Mesh[] = [];

    /** A vertical prism on a plan polygon, from level z0 up to z1: trapezoidal and other footings that are not boxes. */
    const addPrism = (poly: [number, number][], z0: number, z1: number, info: MeshInfo) => {
      const shape = new THREE.Shape(poly.map(([x, y]) => new THREE.Vector2(x, y)));
      const geo = new THREE.ExtrudeGeometry(shape, { depth: z1 - z0, bevelEnabled: false });
      geo.rotateX(-Math.PI / 2);   // plan (x, y, up) -> scene (x, up, -y), as v3 does
      geo.translate(0, z0, 0);
      const mat = new THREE.MeshStandardMaterial({ color: pal.utilNone, roughness: 0.85, metalness: 0 });
      const m = new THREE.Mesh(geo, mat);
      m.userData = info;
      m.add(new THREE.LineSegments(new THREE.EdgesGeometry(geo), edgeMat));
      members.add(m);
      meshes.push(m);
    };

    const addBox = (
      pos: THREE.Vector3,
      scale: THREE.Vector3,
      rotY: number,
      info: MeshInfo,
      opts: { transparent?: boolean; edges?: boolean } = {},
    ) => {
      const mat = new THREE.MeshStandardMaterial({ color: pal.utilNone, roughness: 0.85, metalness: 0 });
      if (opts.transparent) {
        mat.transparent = true;
        mat.opacity = 0.55;
        mat.depthWrite = false;
        mat.polygonOffset = true;
        mat.polygonOffsetFactor = 1;
        mat.polygonOffsetUnits = 1;
      }
      const m = new THREE.Mesh(unit, mat);
      m.position.copy(pos);
      m.scale.copy(scale);
      m.rotation.y = rotY;
      m.userData = info;
      if (opts.edges !== false) m.add(new THREE.LineSegments(unitEdges, edgeMat));
      members.add(m);
      meshes.push(m);
    };

    // columns: one box per storey, b along X, d along Y
    for (const c of data.columns) {
      for (const st of c.storeys) {
        const b = (st.b || c.b * 1000) / 1000, d = (st.d || c.d * 1000) / 1000;
        const h = st.z1 - st.z0;
        if (!(h > 0)) continue;
        const info: MeshInfo = {
          sel: { kind: 'column', id: c.id, level: st.level },
          kind: 'column',
          levelIdx: levelIndex.get(st.level) ?? 0,
          state: reviewState(st.status, st.checks),
          util: st.util,
          label: `${c.id} · ${st.storey} · ${columnSize(c, st.b, st.d)} · util ${fmt(st.util, 2)}`,
        };
        if (isCircular(c)) addPrism(circleRing(c.x, c.y, b / 2), st.z0, st.z1, info);
        else addBox(v3(c.x, c.y, (st.z0 + st.z1) / 2), new THREE.Vector3(b, h, d), 0, info);
      }
    }
    // beams: centre-to-centre, top flush with the level
    for (const bm of data.beams) {
      const dx = bm.x2 - bm.x1, dy = bm.y2 - bm.y1;
      const L = Math.hypot(dx, dy);
      if (L < 1e-6) continue;
      const rot = Math.atan2(dy, dx);
      for (const bl of bm.levels) {
        const D = bl.D / 1000, b = bl.b / 1000;
        addBox(v3((bm.x1 + bm.x2) / 2, (bm.y1 + bm.y2) / 2, bl.z - D / 2), new THREE.Vector3(L, D, b), rot, {
          sel: { kind: 'beam', id: bm.id, level: bl.level },
          kind: 'beam',
          levelIdx: levelIndex.get(bl.level) ?? 0,
          state: reviewState(bl.status, bl.checks),
          util: bl.section_util ?? null,
          label: `${bm.id} @ ${bl.level} · ${bl.b}×${bl.D} · section util ${fmt(bl.section_util, 2)} · steel req/prov ${fmt(bl.util, 2)}`,
        });
      }
    }
    // slabs: thin plates, top at the level
    for (const sl of data.slabs) {
      const lv = idx.levelByName.get(sl.level);
      if (!lv) continue;
      const D = sl.D / 1000;
      const info: MeshInfo = {
        sel: { kind: 'slab', id: sl.id, level: sl.level },
        kind: 'slab',
        levelIdx: levelIndex.get(sl.level) ?? 0,
        state: reviewState(sl.status, sl.checks),
        util: null,
        label: `${sl.id} @ ${sl.level}${sl.label ? ` · ${sl.label}` : ''} · D ${sl.D}${sl.rib ? ` · ${sl.rib.kind === 'waffle' ? 'waffle' : 'ribbed'} ${sl.rib.bw} @ ${sl.rib.s}` : ''}`,
      };
      const rb = sl.geometry3d && sl.geometry3d.kind === 'slab' ? sl.geometry3d.rib : undefined;
      if (rb) {
        // a ribbed or waffle slab: the topping, then the ribs below it (and the quarter heads of a waffle on columns)
        const w = Math.abs(sl.x1 - sl.x0), h = Math.abs(sl.y1 - sl.y0), cx = (sl.x0 + sl.x1) / 2, cy = (sl.y0 + sl.y1) / 2;
        const depth = D - rb.df;
        addBox(v3(cx, cy, lv.z - rb.df / 2), new THREE.Vector3(w, rb.df, h), 0, info, { transparent: true, edges: false });
        const alongX = rb.along === 'X' || rb.along === 'both';
        const alongY = rb.along === 'Y' || rb.along === 'both';
        const nAcross = (len: number) => Math.max(1, Math.round(len / rb.s));
        if (alongX) {                      // ribs running along X, spaced across Y
          const n = nAcross(h);
          for (let i = 0; i <= n; i++) {
            const y = sl.y0 + rb.bw / 2 + ((h - rb.bw) * i) / n;     // the edge ribs sit inside the panel edge
            addBox(v3(cx, y, lv.z - rb.df - depth / 2), new THREE.Vector3(w, depth, rb.bw), 0, info, { transparent: true, edges: false });
          }
        }
        if (alongY) {
          const n = nAcross(w);
          for (let i = 0; i <= n; i++) {
            const x = sl.x0 + rb.bw / 2 + ((w - rb.bw) * i) / n;
            addBox(v3(x, cy, lv.z - rb.df - depth / 2), new THREE.Vector3(rb.bw, depth, h), 0, info, { transparent: true, edges: false });
          }
        }
        if (rb.head > 0) {                 // a quarter of the solid head at each corner of the panel
          const q = rb.head / 2;
          for (const [px, py] of [[sl.x0, sl.y0], [sl.x1, sl.y0], [sl.x1, sl.y1], [sl.x0, sl.y1]]) {
            const sx = px === sl.x0 ? 1 : -1, sy = py === sl.y0 ? 1 : -1;
            addBox(v3(px + (sx * q) / 2, py + (sy * q) / 2, lv.z - rb.df - depth / 2), new THREE.Vector3(q, depth, q), 0, info, { transparent: true, edges: false });
          }
        }
        continue;
      }
      addBox(
        v3((sl.x0 + sl.x1) / 2, (sl.y0 + sl.y1) / 2, lv.z - D / 2),
        new THREE.Vector3(Math.abs(sl.x1 - sl.x0), D, Math.abs(sl.y1 - sl.y0)),
        0,
        info,
        { transparent: true, edges: false },
      );
    }
    // drop panels of flat slabs: a box under the slab round each column that has one
    for (const pn of data.punching ?? []) {
      const lv = idx.levelByName.get(pn.level);
      const sl = data.slabs.find((x) => x.level === pn.level && x.flat?.punch.includes(pn.id));
      if (!lv || !sl || !pn.drop || !pn.drop_rect) continue;
      const [x0, y0, x1, y1] = pn.drop_rect;
      const D = sl.D / 1000, dr = pn.drop / 1000;
      addBox(
        v3((x0 + x1) / 2, (y0 + y1) / 2, lv.z - D - dr / 2),
        new THREE.Vector3(Math.abs(x1 - x0), dr, Math.abs(y1 - y0)),
        0,
        {
          sel: { kind: 'slab', id: sl.id, level: sl.level },
          kind: 'slab',
          levelIdx: levelIndex.get(pn.level) ?? 0,
          state: reviewState(sl.status, sl.checks),
          util: null,
          label: `drop panel at ${pn.id} @ ${pn.level} · ${pn.drop} mm below the soffit · punching ${fmt(pn.tau, 2)} / ${fmt(pn.ks_tc, 2)} N/mm²`,
        },
        { transparent: true, edges: false },
      );
    }
    // footings: top at the foundation level
    const fdn = idx.levels.find((l) => l.kind === 'foundation');
    const zf = fdn?.z ?? Math.min(...data.columns.flatMap((c) => c.storeys.map((s) => s.z0)));
    for (const f of data.footings) {
      const D = f.D / 1000;
      const info: MeshInfo = {
        sel: { kind: 'footing', id: f.id },
        kind: 'footing',
        levelIdx: 0,
        state: reviewState(f.status, f.checks),
        util: null,
        label: `${f.id} under ${footingColumns(f).join(', ')}${f.type_label ? ` · ${f.type_label}` : ''} · ${f.Bx}×${f.By} m × ${f.D}`,
      };
      if (!f.outlines?.length) {
        addBox(v3(f.x, f.y, zf - D / 2), new THREE.Vector3(f.Bx, D, f.By), 0, info);
        continue;
      }
      for (const poly of f.outlines) addPrism(poly, zf - D, zf, info);
      for (const p of f.detail?.piles?.layout ?? []) {                  // the piles of a pile cap, below the cap
        const r = p.D / 2000, ring: [number, number][] = Array.from({ length: 16 }, (_, k) => [p.x + r * Math.cos((2 * Math.PI * k) / 16), p.y + r * Math.sin((2 * Math.PI * k) / 16)]);
        addPrism(ring, zf - D - f.detail!.piles!.L, zf - D, info);
      }
      if (f.strap) {
        // the strap beam rides on top of the pads, kept off the soil: its top is level with the pads' top
        const s = f.strap, SD = s.D / 1000, L = Math.hypot(s.x2 - s.x1, s.y2 - s.y1);
        if (L > 1e-6) {
          addBox(v3((s.x1 + s.x2) / 2, (s.y1 + s.y2) / 2, zf - SD / 2), new THREE.Vector3(L, SD, s.b), Math.atan2(s.y2 - s.y1, s.x2 - s.x1), info);
        }
      }
    }

    // model3d line frame for mode shapes
    let frameLines: THREE.LineSegments | null = null;
    let basePos: Float32Array | null = null;
    const nodes = data.model3d?.nodes ?? [];
    const els = data.model3d?.elements ?? [];
    if (nodes.length && els.length) {
      basePos = new Float32Array(els.length * 6);
      els.forEach((e, i) => {
        const a = nodes[e.n1], b = nodes[e.n2];
        if (!a || !b) return;
        basePos!.set([a[0], a[2], -a[1], b[0], b[2], -b[1]], i * 6);
      });
      const ghostGeo = new THREE.BufferGeometry();
      ghostGeo.setAttribute('position', new THREE.BufferAttribute(basePos.slice(), 3));
      frame.add(new THREE.LineSegments(ghostGeo, new THREE.LineBasicMaterial({ color: pal.ghost })));
      const geo = new THREE.BufferGeometry();
      geo.setAttribute('position', new THREE.BufferAttribute(basePos.slice(), 3));
      frameLines = new THREE.LineSegments(geo, new THREE.LineBasicMaterial({ color: new THREE.Color(pal.frame) }));
      frame.add(frameLines);
    }

    // ground grid under the footings
    const box = new THREE.Box3().setFromObject(members);
    const center = box.getCenter(new THREE.Vector3());
    const sizeV = box.getSize(new THREE.Vector3());
    const radius = Math.max(sizeV.x, sizeV.y, sizeV.z) * 0.6 || 10;
    const span = Math.ceil(Math.max(sizeV.x, sizeV.z) * 1.6 / 2) * 2 || 20;
    const grid = new THREE.GridHelper(span, span, pal.gridMajor, pal.gridMinor);
    grid.position.set(center.x, box.min.y - 0.01, center.z);
    scene.add(grid);

    S.current = {
      renderer, scene, camera, controls, members, meshes, frame, frameLines, basePos,
      dirty: true, center, radius, raf: 0,
    };
    setPreset(presetRef.current);

    // sizing
    const resize = () => {
      const r = host.getBoundingClientRect();
      const w = Math.max(1, Math.floor(r.width)), h = Math.max(1, Math.floor(r.height));
      renderer.setSize(w, h, false);
      renderer.domElement.style.width = `${w}px`;
      renderer.domElement.style.height = `${h}px`;
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      if (S.current) S.current.dirty = true;
    };
    const ro = new ResizeObserver(resize);
    ro.observe(host);
    resize();

    // picking
    const ray = new THREE.Raycaster();
    const ndc = new THREE.Vector2();
    const pick = (ev: PointerEvent): THREE.Mesh | null => {
      const r = renderer.domElement.getBoundingClientRect();
      ndc.set(((ev.clientX - r.left) / r.width) * 2 - 1, -((ev.clientY - r.top) / r.height) * 2 + 1);
      ray.setFromCamera(ndc, camera);
      const hits = ray.intersectObjects(meshes.filter((m) => m.visible), false);
      if (!hits.length) return null;
      // Slabs are translucent: a click on a slab edge goes to the beam or column
      // just behind it (within 1 m); a click on the slab field selects the slab.
      const first = hits[0];
      if ((first.object.userData as MeshInfo).kind === 'slab') {
        const behind = hits.find((h) => (h.object.userData as MeshInfo).kind !== 'slab');
        if (behind && behind.distance - first.distance < 1.0) return behind.object as THREE.Mesh;
      }
      return first.object as THREE.Mesh;
    };
    let down: { x: number; y: number } | null = null;
    const onDown = (ev: PointerEvent) => { down = { x: ev.clientX, y: ev.clientY }; };
    const onUp = (ev: PointerEvent) => {
      if (!down) return;
      const moved = Math.hypot(ev.clientX - down.x, ev.clientY - down.y);
      down = null;
      if (moved > 5 || ev.button !== 0) return;
      if (live.current.modeOn) return;
      const m = pick(ev);
      onSelectRef.current(m ? (m.userData as MeshInfo).sel : null);
    };
    let hoverRaf = 0;
    const onMove = (ev: PointerEvent) => {
      if (down || live.current.modeOn) return;
      cancelAnimationFrame(hoverRaf);
      hoverRaf = requestAnimationFrame(() => {
        const m = pick(ev);
        if (hoverRef.current) {
          const info = m ? (m.userData as MeshInfo) : null;
          hoverRef.current.textContent = info ? `${info.label} · ${STATE_TEXT[info.state]}` : '';
          hoverRef.current.style.display = m ? 'block' : 'none';
        }
        renderer.domElement.style.cursor = m ? 'pointer' : '';
      });
    };
    const onLeave = () => { if (hoverRef.current) hoverRef.current.style.display = 'none'; };
    renderer.domElement.addEventListener('pointerdown', onDown);
    renderer.domElement.addEventListener('pointerup', onUp);
    renderer.domElement.addEventListener('pointermove', onMove);
    renderer.domElement.addEventListener('pointerleave', onLeave);

    // axis tripod: the engine axes as the camera sees them
    const qInv = new THREE.Quaternion();
    const tv = new THREE.Vector3();
    const drawTripod = () => {
      const svg = tripodRef.current;
      if (!svg) return;
      qInv.copy(camera.quaternion).invert();
      for (const a of AXES) {
        tv.copy(a.v).applyQuaternion(qInv);
        const x = TRIPOD.c + tv.x * TRIPOD.len, y = TRIPOD.c - tv.y * TRIPOD.len;
        const line = svg.querySelector<SVGLineElement>(`.tri-${a.key} line`);
        const text = svg.querySelector<SVGTextElement>(`.tri-${a.key} text`);
        line?.setAttribute('x2', x.toFixed(1));
        line?.setAttribute('y2', y.toFixed(1));
        text?.setAttribute('x', (TRIPOD.c + tv.x * (TRIPOD.len + 8)).toFixed(1));
        text?.setAttribute('y', (TRIPOD.c - tv.y * (TRIPOD.len + 8)).toFixed(1));
        // axes pointing away from the viewer are drawn fainter
        line?.setAttribute('opacity', tv.z < -0.2 ? '0.45' : '1');
      }
    };

    // loop: render on demand, continuously while a mode shape animates
    const t0 = performance.now();
    const tick = () => {
      const s = S.current;
      if (!s) return;
      s.raf = requestAnimationFrame(tick);
      const moved = controls.update();
      const L = live.current;
      if (L.modeOn && s.frameLines && s.basePos) {
        const md = data.model3d.modes[L.modeIdx];
        if (md) {
          const T = Math.min(3, Math.max(0.6, md.T || 1));
          const k = L.amp * Math.sin(((performance.now() - t0) / 1000) * (2 * Math.PI / T));
          const attr = s.frameLines.geometry.getAttribute('position') as THREE.BufferAttribute;
          const arr = attr.array as Float32Array;
          els.forEach((e, i) => {
            const da = md.disp[e.n1], db = md.disp[e.n2];
            const o = i * 6;
            arr[o] = s.basePos![o] + (da ? da[0] * k : 0);
            arr[o + 1] = s.basePos![o + 1] + (da ? da[2] * k : 0);
            arr[o + 2] = s.basePos![o + 2] - (da ? da[1] * k : 0);
            arr[o + 3] = s.basePos![o + 3] + (db ? db[0] * k : 0);
            arr[o + 4] = s.basePos![o + 4] + (db ? db[2] * k : 0);
            arr[o + 5] = s.basePos![o + 5] - (db ? db[1] * k : 0);
          });
          attr.needsUpdate = true;
        }
        renderer.render(scene, camera);
        drawTripod();
        s.dirty = false;
      } else if (moved || s.dirty) {
        renderer.render(scene, camera);
        drawTripod();
        s.dirty = false;
      }
    };
    tick();

    return () => {
      const s = S.current;
      if (s) cancelAnimationFrame(s.raf);
      cancelAnimationFrame(hoverRaf);
      S.current = null;
      ro.disconnect();
      renderer.domElement.removeEventListener('pointerdown', onDown);
      renderer.domElement.removeEventListener('pointerup', onUp);
      renderer.domElement.removeEventListener('pointermove', onMove);
      renderer.domElement.removeEventListener('pointerleave', onLeave);
      controls.dispose();
      scene.traverse((o) => {
        const anyO = o as THREE.Mesh;
        if (anyO.geometry && anyO.geometry !== unit && anyO.geometry !== unitEdges) anyO.geometry.dispose();
        const mat = anyO.material as THREE.Material | THREE.Material[] | undefined;
        if (Array.isArray(mat)) mat.forEach((m) => m.dispose());
        else mat?.dispose();
      });
      unit.dispose();
      unitEdges.dispose();
      renderer.dispose();
      renderer.domElement.remove();
    };
  }, [data, idx, levelIndex, pal]);

  /* ---------------- camera presets ---------------- */

  function setPreset(p: ViewPreset) {
    presetRef.current = p;
    setPresetState(p);
    const s = S.current;
    if (!s) return;
    const { camera, controls, center, radius } = s;
    const dist = radius * 3.9;
    const dir =
      p === 'top' ? new THREE.Vector3(0, 1, 0.0001)
        : p === 'front' ? new THREE.Vector3(0, 0.08, 1)
          : p === 'side' ? new THREE.Vector3(1, 0.08, 0)
            : new THREE.Vector3(-0.9, 0.75, 1.1);
    dir.normalize();
    camera.position.copy(center).addScaledVector(dir, dist);
    camera.near = Math.max(0.05, dist / 200);
    camera.far = dist * 20;
    camera.updateProjectionMatrix();
    controls.target.copy(center);
    controls.update();
    s.dirty = true;
  }

  useImperativeHandle(ref, () => ({
    preset: setPreset,
    fit: () => setPreset(presetRef.current),
    zoom: (k: number) => {
      const s = S.current;
      if (!s) return;
      const { camera, controls } = s;
      const off = camera.position.clone().sub(controls.target).multiplyScalar(1 / k);
      camera.position.copy(controls.target).add(off);
      controls.update();
      s.dirty = true;
    },
  }));

  /* ---------------- colours, selection, visibility ---------------- */

  useEffect(() => {
    const s = S.current;
    if (!s) return;
    for (const m of s.meshes) {
      const info = m.userData as MeshInfo;
      const mat = m.material as THREE.MeshStandardMaterial;
      let col: string;
      if (colorMode === 'status') col = stateColor(pal, info.state);
      else if (info.state === 'fail') col = pal.error;
      else if (info.kind === 'column' || info.kind === 'beam') col = utilColor(pal, info.util);
      else col = info.kind === 'slab' ? pal.slab : pal.footing;
      const selected =
        !!selection && selection.kind === info.kind && selection.id === info.sel.id &&
        (info.kind !== 'slab' || selection.level === info.sel.level);
      mat.color.set(selected ? pal.accent : col);
      mat.emissive.set(selected ? pal.accent : pal.emissive);
      mat.emissiveIntensity = selected ? 0.35 : 0;
      if (info.kind === 'slab') mat.opacity = selected ? 0.85 : 0.55;

      const lvOk = info.levelIdx <= upTo;
      const kindOk = info.kind === 'slab' ? layers.slabs : info.kind === 'footing' ? layers.footings
        : info.kind === 'beam' ? layers.beams : layers.columns;
      m.visible = lvOk && kindOk;
      for (const ch of m.children) ch.visible = !modeOn;
      if (modeOn) {
        mat.transparent = true;
        mat.opacity = info.kind === 'slab' ? 0.06 : 0.1;
        mat.depthWrite = false;
      } else if (info.kind !== 'slab') {
        mat.transparent = false;
        mat.opacity = 1;
        mat.depthWrite = true;
      }
      mat.needsUpdate = true;
    }
    s.frame.visible = modeOn;
    if (!modeOn && s.frameLines && s.basePos) {
      const attr = s.frameLines.geometry.getAttribute('position') as THREE.BufferAttribute;
      (attr.array as Float32Array).set(s.basePos);
      attr.needsUpdate = true;
    }
    s.dirty = true;
  }, [colorMode, selection, upTo, layers, modeOn, data, pal]);

  const modalRow = mode ? modal.find((m) => m.mode === mode.mode) : undefined;

  return (
    <div className="view3d">
      <div className="three-host" ref={hostRef}>
        {modeOn && mode && (
          <div className="mode-badge">
            <div className="mode-title">Mode {mode.mode}</div>
            <div className="mode-T">T = {fmt(mode.T, 3)} s <span className="muted">(f = {fmt(1 / mode.T, 2)} Hz)</span></div>
            {modalRow && (
              <div className="muted small">
                {modalRow.dominant} · mass X {fmt(modalRow.mx * 100, 1)} % · Y {fmt(modalRow.my * 100, 1)} % · RZ {fmt(modalRow.mrz * 100, 1)} %
              </div>
            )}
            <div className="muted small">peak displacement drawn as {fmt(amp, 1)} m (normalised shape)</div>
          </div>
        )}
        <div className="vp-label">
          <span className="vp-chip">3D</span>
          <div className="vp-seg" role="group" aria-label="3D view">
            {PRESETS.map((v) => (
              <button
                key={v.id}
                type="button"
                className={`vp-chip vp-btn ${preset === v.id ? 'on' : ''}`}
                aria-pressed={preset === v.id}
                onClick={() => setPreset(v.id)}
                title={v.title}
              >
                {v.label}
              </button>
            ))}
          </div>
          <button
            type="button"
            className="vp-chip vp-btn"
            onClick={() => setColorMode(colorMode === 'util' ? 'status' : 'util')}
            title="Colour members by utilisation or by status (COLOR)"
          >
            {colorMode === 'util' ? 'Utilisation' : 'Status'}
          </button>
          {upTo < idx.levels.length - 1 && <span className="vp-hint">up to {idx.levels[upTo]?.name}</span>}
        </div>
        <div className="hover-label" ref={hoverRef} style={{ display: 'none' }} />
        <div className="vp-overlay-tr">
          {legendOpen ? (
            <div className="overlay-card">
              <button type="button" className="overlay-close" onClick={() => setLegendOpen(false)} aria-label="Hide legend">×</button>
              <Legend colorMode={colorMode} setColorMode={setColorMode} />
            </div>
          ) : (
            <button type="button" className="vp-chip vp-btn" onClick={() => setLegendOpen(true)}>Legend</button>
          )}
        </div>
        <svg className="ucs tripod" ref={tripodRef} width={TRIPOD.c * 2} height={TRIPOD.c * 2} viewBox={`0 0 ${TRIPOD.c * 2} ${TRIPOD.c * 2}`} aria-hidden="true">
          <g className="tri-x"><line x1={TRIPOD.c} y1={TRIPOD.c} x2={TRIPOD.c} y2={TRIPOD.c} stroke={pal.axisX} strokeWidth="2" /><text fill={pal.axisX}>X</text></g>
          <g className="tri-y"><line x1={TRIPOD.c} y1={TRIPOD.c} x2={TRIPOD.c} y2={TRIPOD.c} stroke={pal.axisY} strokeWidth="2" /><text fill={pal.axisY}>Y</text></g>
          <g className="tri-z"><line x1={TRIPOD.c} y1={TRIPOD.c} x2={TRIPOD.c} y2={TRIPOD.c} stroke={pal.axisZ} strokeWidth="2" /><text fill={pal.axisZ}>Z</text></g>
          <circle cx={TRIPOD.c} cy={TRIPOD.c} r="2.5" fill={pal.crosshair} />
        </svg>
        <div className="plan-overlay-br vp-hint-br">drag: orbit · right-drag / shift: pan · wheel: zoom · click: select</div>
      </div>
    </div>
  );
}
