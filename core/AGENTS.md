# Core and web application context

Shared context for changes under `core/`. Read the root `AGENTS.md` first for
terminology, branch workflow, coding rules and design system requirements.

## What this is

Core is the central Wiresploit system. Its Backend receives and orders live
events, reads session data from Elasticsearch, and exposes session and Node
APIs. Its web application presents the Live timeline, Nodes panel, analysis and
injection views.

## Build and test

- Backend: from `core/backend/`, install `requirements.txt` and run
  `uvicorn app.main:app --reload` with the required Elasticsearch and Node
  settings from `app/config.py`.
- Frontend: from `core/frontend/`, run `npm install` and `npm run dev`.
- Frontend tests use the scripts in `package.json`; Backend tests are under
  `core/backend/tests/`.

## Paths and settings

- Elasticsearch connection settings are environment variables documented in
  `core/backend/app/config.py`.
- Captured events are stored in the `wiresploit-event` index. Session events
  are matched by the exact `session_id` value.
- Live timeline preferences are stored in this browser's local storage under
  `wiresploit.liveTimeline.preferences`; they are not synced between browsers.

## Architecture

- `core/backend/app/live_timeline/` ingests, orders and streams live events.
- `core/backend/app/session/` owns session and event reads, including stored
  event search and PSF field discovery.
- `core/frontend/src/features/liveTimeline/` owns the Live timeline view, its
  event table, protocol lanes, search and column picker.
- Backend requests go through `core/frontend/src/shared/api/http.js` and the
  `/api` proxy. Features own their own request modules and components.

## Critical constraints

- Scope stored-event search and PSF key discovery to the session shown in the
  Live timeline. Never mix events from different sessions.
- Search is a case-insensitive substring match against event values, including
  nested `psf` values. The stored search currently scans at most the first
  100,000 events in timestamp order; the UI reports when that limit is reached.
- Discover PSF keys across all stored events for a session. Flatten nested
  object keys into dotted paths; treat arrays as one field.
- Keep the selected event's details and payload panes in sync when an event is
  selected from either the packet table or the lane view.
- Store columns and filters in browser local storage so they survive view
  changes and reloads. Keep these preferences out of Elasticsearch.

## Safety

Core UI changes do not touch hardware directly. Any future action that sends
commands to a DUT must use the explicit confirmation flow required by the
design system.

## Conventions

- The frontend is React and Vite. Shared components live under `src/shared/`;
  feature-specific components stay inside their feature folder.
- The Backend is FastAPI. Repositories own Elasticsearch queries, services
  coordinate operations, and routers validate HTTP input.
- Use the Wiresploit design tokens and fixed lane order from
  `docs/02_Engineering/02_Design_System.md`.

## File map

- `backend/app/session/repository.py`: Elasticsearch and in-memory event reads.
- `backend/app/session/service.py`: session-level search and event operations.
- `backend/app/session/router.py`: session HTTP endpoints.
- `frontend/src/features/liveTimeline/LiveTimelineView.jsx`: shared filters,
  persisted preferences, lane/table switch and selection state.
- `frontend/src/features/liveTimeline/components/TimelineLanes.jsx`: protocol
  lane visualization.
- `frontend/src/features/liveTimeline/components/PacketTable.jsx`: packet table
  and dynamic PSF columns.

## Documentation

The frontend run and API overview is in `core/frontend/README.md`. Engineering
rules and design tokens are in `docs/02_Engineering/`.

## Status

The Live timeline has a default Lanes view and a Packets view. Search spans all
event values for the session in view. PSF columns are discovered from stored
session events and preferences persist in the current browser.
