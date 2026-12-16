---
title: Stambh3D
emoji: 🏗️
colorFrom: green
colorTo: gray
sdk: docker
app_port: 7860
pinned: false
short_description: Floor plans to IS 456 / IS 13920 structural design
---

# Stambh3D

**Architectural floor plans in, Indian Standard structural design out.**

Draw a floor plan in the browser, or start from a template or a DXF, and Stambh3D works out a column and beam scheme. It then loads it, analyses it in 3D and designs every member to IS 456 / IS 13920 / IS 1893 / IS 875. The outputs are schedules, a bar bending schedule, quantities, DXF drawings, a design report and an interactive 3D viewer.

> **Draft for review.** Stambh3D is a Phase 0 prototype. Every output is a draft for review, completion and signature by a registered structural engineer. Code tables were transcribed for the prototype and must be checked against licensed BIS copies before any real use.

## Using this Space

- **Home page:** run the bundled G+4 sample, or upload your own project.json and DXF sheets.
- **Viewer** (`/viewer/`):
  - **Draw** workspace: draw or import a plan, with a live 3D view.
  - **Results** workspace: the designed structure, schedules and the report.
- **Saving:** SAVE in the Draw workspace stores the project on this Space, keeping each revision. Saved projects last until the Space restarts, unless the Space has persistent storage (then they are kept in `/data/projects`).

## How it runs

One Docker image (`Dockerfile`) holds:
- the Rust analysis kernel (built with maturin);
- the React viewer (built with Vite);
- the Python engine, served by FastAPI on port 7860.

This Space is deployed from the project repository with `deploy/huggingface/deploy.sh`.
