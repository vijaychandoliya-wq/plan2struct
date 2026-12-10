---
title: Stambh3D
emoji: 🏗️
colorFrom: green
colorTo: gray
sdk: static
pinned: false
short_description: Draw floor plans and view IS-code structural designs
---

# Stambh3D — viewer

**Architectural floor plans in, Indian Standard structural design out.** This Space is the Stambh3D viewer on its own, running entirely in the browser.

> **Draft for review.** Stambh3D is a Phase 0 prototype. Every design it shows is a draft for review, completion and signature by a registered structural engineer.

## What works here

- **Draw:**
  - draw a floor plan, or start from a template (1BHK, 2BHK, 3BHK, a row of shops, the G+4 sample);
  - set levels and sheets;
  - watch it in 3D as you draw;
  - trace over an image (CALIBRATE, ALIGN);
  - check the plan is ready to frame;
  - EXPORT it as a `project.json`.
- **Results:**
  - explore the bundled G+4 design in plan and 3D, with its analysis, schedules and notes;
  - OPEN your own `results.json` from a design run.

## What needs the full app

Running a design, SAVE/PROJECTS and DXF underlays need the Stambh3D server. Run it locally with `p2s serve`, then open http://127.0.0.1:8765/viewer/.

This Space is deployed with `deploy/huggingface/deploy.sh --static` from the project repository.
