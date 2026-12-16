/**
 * Live 3D of the project being drawn: each level's walls rise to the level above, cut at doors and
 * windows, and each floor gets a slab over the rooms of the storey below. Rebuilt on every edit.
 */
import { useEffect, useImperativeHandle, useMemo, useRef, type Ref } from 'react';
import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import type { CanvasHandle } from '../cad/types';
import { usePalette } from '../theme/ThemeContext';
import { dot, findFaces, openingsOn, sub, toSheet, unit, wallEnds, wallOutlines, type Vec } from './kernel';
import { sortLevels } from './levels';
import type { ProjectDoc } from './model';

interface Props {
  doc: ProjectDoc;
  active: boolean;
  ref?: Ref<CanvasHandle>;
}

const SLAB_T = 0.15;

/** Keep the part of a polygon where lo <= dot(p - a, u) <= hi (Sutherland–Hodgman, two half-planes). */
function clipBand(poly: Vec[], a: Vec, u: Vec, lo: number, hi: number): Vec[] {
  const cut = (pts: Vec[], keep: (d: number) => boolean, edge: number): Vec[] => {
    const out: Vec[] = [];
    for (let i = 0; i < pts.length; i++) {
      const p = pts[i], q = pts[(i + 1) % pts.length];
      const dp = dot(sub(p, a), u), dq = dot(sub(q, a), u);
      const ip = keep(dp), iq = keep(dq);
      if (ip) out.push(p);
      if (ip !== iq) {
        const t = (edge - dp) / (dq - dp);
        out.push([p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t]);
      }
    }
    return out;
  };
  let r = Number.isFinite(lo) ? cut(poly, (d) => d >= lo, lo) : poly;
  if (r.length >= 3 && Number.isFinite(hi)) r = cut(r, (d) => d <= hi, hi);
  return r;
}

const shapeOf = (ring: Vec[], holes: Vec[][] = []) => {
  const s = new THREE.Shape(ring.map(([x, y]) => new THREE.Vector2(x, y)));
  for (const h of holes) s.holes.push(new THREE.Path(h.map(([x, y]) => new THREE.Vector2(x, y))));
  return s;
};

/** A prism over `ring` from z0 to z1, in three.js axes (Y up, plan Y towards -Z). */
function prism(ring: Vec[], z0: number, z1: number, holes: Vec[][] = []): THREE.BufferGeometry | null {
  if (ring.length < 3 || z1 - z0 < 1e-4) return null;
  const g = new THREE.ExtrudeGeometry(shapeOf(ring, holes), { depth: z1 - z0, bevelEnabled: false });
  g.rotateX(-Math.PI / 2);
  g.translate(0, z0, 0);
  return g;
}

export function DraftView3D({ doc, active, ref }: Props) {
  const pal = usePalette();
  const hostRef = useRef<HTMLDivElement>(null);
  const three = useRef<{
    renderer: THREE.WebGLRenderer; scene: THREE.Scene; camera: THREE.PerspectiveCamera; controls: OrbitControls;
    group: THREE.Group; raf: number; box: THREE.Box3;
  } | null>(null);
  const activeRef = useRef(active);
  activeRef.current = active;

  const fitCam = () => {
    const t = three.current;
    if (!t || t.box.isEmpty()) return;
    const c = t.box.getCenter(new THREE.Vector3());
    const r = t.box.getSize(new THREE.Vector3()).length() / 2;
    const dist = r / Math.sin((t.camera.fov * Math.PI) / 360) * 1.05;
    t.camera.position.copy(c.clone().add(new THREE.Vector3(0.9, 0.75, 1.0).normalize().multiplyScalar(dist)));
    t.camera.near = dist / 100;
    t.camera.far = dist * 20;
    t.camera.updateProjectionMatrix();
    t.controls.target.copy(c);
    t.controls.update();
  };

  useImperativeHandle(ref, () => ({
    zoom: (k: number) => {
      const t = three.current;
      if (!t) return;
      const off = t.camera.position.clone().sub(t.controls.target).multiplyScalar(1 / k);
      t.camera.position.copy(t.controls.target.clone().add(off));
      t.controls.update();
    },
    fit: fitCam,
  }), []);

  // renderer, camera and loop: once
  useEffect(() => {
    const host = hostRef.current;
    if (!host) return;
    const renderer = new THREE.WebGLRenderer({ antialias: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.domElement.className = 'three-canvas';
    host.appendChild(renderer.domElement);
    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(35, 1, 0.1, 2000);
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.dampingFactor = 0.12;
    controls.screenSpacePanning = true;
    const group = new THREE.Group();
    scene.add(group);
    const t = { renderer, scene, camera, controls, group, raf: 0, box: new THREE.Box3() };
    three.current = t;
    const ro = new ResizeObserver(() => {
      const r = host.getBoundingClientRect();
      const w = Math.max(1, r.width), h = Math.max(1, r.height);
      renderer.setSize(w, h, false);
      renderer.domElement.style.width = `${w}px`;
      renderer.domElement.style.height = `${h}px`;
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
    });
    ro.observe(host);
    const tick = () => {
      t.raf = requestAnimationFrame(tick);
      if (!activeRef.current) return;
      controls.update();
      renderer.render(scene, camera);
    };
    tick();
    return () => {
      cancelAnimationFrame(t.raf);
      ro.disconnect();
      controls.dispose();
      group.traverse((o) => {
        const m = o as THREE.Mesh;
        m.geometry?.dispose();
        const mat = m.material as THREE.Material | THREE.Material[] | undefined;
        if (Array.isArray(mat)) mat.forEach((x) => x.dispose()); else mat?.dispose();
      });
      renderer.dispose();
      renderer.domElement.remove();
      three.current = null;
    };
  }, []);

  // lights and background follow the palette
  useEffect(() => {
    const t = three.current;
    if (!t) return;
    t.renderer.setClearColor(pal.viewBg, 1);
    for (const l of t.scene.children.filter((c) => (c as THREE.Light).isLight)) t.scene.remove(l);
    t.scene.add(new THREE.HemisphereLight(pal.lightSky, pal.lightGround, 2.2));
    const sun = new THREE.DirectionalLight(pal.lightSky, 1.4);
    sun.position.set(30, 50, 20);
    t.scene.add(sun);
  }, [pal]);

  // the model: rebuilt when the document changes
  const geometry = useMemo(() => {
    const walls: THREE.BufferGeometry[] = [];
    const slabs: THREE.BufferGeometry[] = [];
    const levels = sortLevels(doc.levels);
    levels.forEach((lv, i) => {
      const next = levels[i + 1];
      const z0 = lv.z;
      const top = next ? next.z - SLAB_T : lv.z + (doc.parapet_height ?? 1);
      if (lv.sheet && doc.sheets[lv.sheet]) {
        const s = toSheet(doc.sheets[lv.sheet]);
        const h = top - z0;
        for (const [wid, o] of wallOutlines(s)) {
          const [a, b] = wallEnds(s, wid);
          const u = unit(sub(b, a));
          const ops = next ? openingsOn(s, wid) : [];
          let from = -Infinity;
          const solid = (lo: number, hi: number, za: number, zb: number) => {
            const g = prism(clipBand(o.poly, a, u, lo, hi), za, zb);
            if (g) walls.push(g);
          };
          for (const [, op] of ops) {
            solid(from, op.start, z0, top);
            const sill = Math.min(op.sill ?? 0, h), head = Math.min(op.head ?? 2.1, h);
            if (sill > 0.01) solid(op.start, op.end, z0, z0 + sill);
            if (head < h - 0.01) solid(op.start, op.end, z0 + head, top);
            from = op.end;
          }
          solid(from, Infinity, z0, top);
        }
      }
      // a slab at every level above the plinth, over the rooms of the storey below
      const below = levels[i - 1];
      if (below && below.sheet && doc.sheets[below.sheet]) {
        for (const f of findFaces(toSheet(doc.sheets[below.sheet]))) {
          const g = prism(f.ring, z0 - SLAB_T, z0, f.holes);
          if (g) slabs.push(g);
        }
      }
    });
    return { walls, slabs };
  }, [doc]);

  useEffect(() => {
    const t = three.current;
    if (!t) return;
    t.group.traverse((o) => {
      const m = o as THREE.Mesh;
      if (m.geometry) m.geometry.dispose();
      const mat = m.material as THREE.Material | undefined;
      mat?.dispose?.();
    });
    t.group.clear();
    const wallMat = new THREE.MeshStandardMaterial({ color: pal.utilNone, roughness: 0.9, metalness: 0, side: THREE.DoubleSide });
    const slabMat = new THREE.MeshStandardMaterial({ color: pal.slab, roughness: 0.9, metalness: 0, side: THREE.DoubleSide, transparent: true, opacity: 0.78, depthWrite: false });
    const edgeMat = new THREE.LineBasicMaterial({ color: pal.edge, transparent: true, opacity: 0.45 });
    for (const g of geometry.walls) {
      const m = new THREE.Mesh(g, wallMat);
      m.add(new THREE.LineSegments(new THREE.EdgesGeometry(g, 30), edgeMat));
      t.group.add(m);
    }
    for (const g of geometry.slabs) {
      const m = new THREE.Mesh(g, slabMat);
      m.add(new THREE.LineSegments(new THREE.EdgesGeometry(g, 30), edgeMat));
      t.group.add(m);
    }
    const hadBox = !t.box.isEmpty();
    t.box = new THREE.Box3().setFromObject(t.group);
    if (!hadBox) fitCam();
  }, [geometry, pal]);

  const nWalls = geometry.walls.length;
  return (
    <div className="view3d draft-3d">
      <div className="three-host" ref={hostRef} />
      <div className="vp-label">
        <span className="vp-chip dv-mode">Drawing · 3D</span>
        <span className="vp-chip">{sortLevels(doc.levels).length} levels</span>
        {nWalls === 0 && <span className="vp-hint">Nothing to show yet: draw walls on a sheet that a level stands on.</span>}
      </div>
    </div>
  );
}
