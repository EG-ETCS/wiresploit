# Wiresploit frontend (live timeline)

React + Vite UI for the live-timeline backend in `../backend`.

## Run (development)

Terminal 1, the backend:
    cd backend
    pip install -r requirements.txt
    uvicorn app.main:app --host 0.0.0.0 --port 8000 --env-file .env --timeout-graceful-shutdown 3

Terminal 2, the frontend:
    cd frontend
    npm install
    npm run dev
Open http://localhost:5173 and press Start capture.

Terminal 3, test packets (after Configure session, Confirm and Start capture;
the nodes must be running, e.g. `python tools/fake_pi_node.py --events off`):
    cd backend
    python tools/late_demo.py

## How it talks to the backend

- The UI calls `/api/...`; Vite (and nginx in Docker) forwards it to the
  backend with `/api` removed, e.g. `/api/stream` -> `/stream`.
- `/stream` sends batches (JSON arrays). The UI gives each packet an id of
  `node_id-timestamp_ns` and a running number for the No. column.
- Start/Stop capture start and stop the session on the backend
  (`/sessions/{id}/start` and `/stop`, see `src/features/session/api.js`); the
  table only keeps packets stamped with that session's ID.
- The Analysis engines pages need `/findings` and `/context-analysis`, which
  this backend does not have yet, so they show an error for now.
- The Injection pages call `/api/injection/...`, which goes to a separate
  injection backend on port 8100 (not in this repo).

## Project structure

The code is grouped by feature. Each feature folder matches a module of the
backend, so a feature's frontend and backend code are easy to find together.

```
src/
  main.jsx, App.jsx   entry point and app shell
  app/                app-wide plumbing: AppContext, viewRegistry (the main tabs), Navbar
  shared/             generic building blocks with no feature knowledge
    api/http.js         base URL + JSON helper for the main backend
    components/         TabBar, LaneTag, BrandMark
    hooks/              useMeasuredWidth
    lib/                format, eventJson
    theme/              tokens.css, lanes.js, base.css, components.css
  features/
    liveTimeline/       <-> backend app/live_timeline (/stream) and app/session (/sessions/{id}/events, /search, /psf-keys)
      LiveTimelineView.jsx, api.js, components/, hooks/useCapture.js, lib/packetOrder.js
    analysis/           <-> backend analysis module     (/findings, /context-analysis)
      AnalysisView.jsx, api.js, engineRegistry.js, findings/, context/
    injection/          <-> injection backend (:8100)   (/api/injection/...)
      InjectionView.jsx, injectionDomains.js, api/, components/, hooks/, lib/, pages/, types/
```

Rules:

- **A feature owns its code**: its view, its requests (`api.js`), components,
  hooks and helpers live in its folder.
- **Features don't import from each other.** Code needed by more than one
  feature, or with no feature knowledge, goes to `shared/`.
- **`shared/` never imports from `app/` or `features/`.**
- `features/injection/` is owned by the Injection team and written in
  TypeScript; the rest is JavaScript. Vite builds both.

| To add… | Do this |
|---|---|
| A main tab | Create `src/features/<name>/<Name>View.jsx`, then add one entry to `VIEWS` in `src/app/viewRegistry.js` |
| An analysis engine | Create `src/features/analysis/<name>/<Name>Engine.jsx`, then add one entry to `ENGINES` in `engineRegistry.js` |
| An injection domain (e.g. SPI) | Create `src/features/injection/pages/<Name>Injection.tsx`, then add one entry to `INJECTION_DOMAINS` in `injectionDomains.js` |
| A backend request | Add a function to the feature's `api.js`, built on `shared/api/http.js` |
| A colour or size | Change `src/shared/theme/tokens.css` (lanes go in `lanes.js`) |

See CHANGES.md for the theme and naming rules.
