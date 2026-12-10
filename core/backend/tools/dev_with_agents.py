"""Run Core with two real Node agents on this computer, for trying the UI.

No Elasticsearch, no Pi and no Fluent Bit: Core keeps DUTs, sessions and node
metadata in memory, and each Node agent (node/agent/) runs the fake pi5la
from node/agent/tests/. Orders go Core -> agent over D-33 with a shared token,
and each agent pushes its status back to Core, as on the bench.

Run (from core/backend/):
    python tools/dev_with_agents.py
Then start the frontend (core/frontend: npm run dev) and open the Nodes panel.

    Core          http://127.0.0.1:8000   (the frontend proxies /api here)
    Node agents   pi-a http://127.0.0.1:8701, pi-b http://127.0.0.1:8702
    Captures      a temporary folder, printed at start

Not for production: everything is lost when it stops.
"""
import asyncio
import os
import sys
import tempfile
import threading

import uvicorn
from fastapi import FastAPI

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.dirname(HERE)
REPO = os.path.dirname(os.path.dirname(BACKEND))
NODE_ROOT = os.path.join(REPO, "node")
AGENT_DIR = os.path.join(NODE_ROOT, "agent")
sys.path.insert(0, BACKEND)
sys.path.insert(0, AGENT_DIR)

import agent_api  # noqa: E402
from agent_state import NodeAgent, utc_now  # noqa: E402
from capture_runner import CaptureRunner, load_args_module  # noqa: E402
from status_reporter import StatusReporter, status_url  # noqa: E402

from app.errors import register_error_handlers  # noqa: E402
from app.live_timeline.reorder_buffer import ReorderBuffer  # noqa: E402
from app.live_timeline.router import router as live_timeline_router  # noqa: E402
from app.live_timeline.service import LiveTimelineService  # noqa: E402
from app.node.client import NodeClient  # noqa: E402
from app.node.configuration_repository import InMemoryNodeConfigurationRepository  # noqa: E402
from app.node.configuration_router import router as configuration_router  # noqa: E402
from app.node.configuration_service import NodeConfigurationService  # noqa: E402
from app.node.directory import AnnouncedNodeDirectory  # noqa: E402
from app.node.service import NodeService  # noqa: E402
from app.node.status_router import router as status_router  # noqa: E402
from app.session.repository import (  # noqa: E402
    InMemoryDutRepository,
    InMemoryEventRepository,
    InMemorySessionRepository,
)
from app.session.router import router as session_router  # noqa: E402
from app.session.service import DutService, SessionService  # noqa: E402

HOST = "127.0.0.1"
CORE_PORT = 8000
AGENTS = {"pi-a": 8701, "pi-b": 8702}
TOKEN = "dev-node-token"
FAKE_PI5LA = os.path.join(AGENT_DIR, "tests", "fake_pi5la.py")


def start_agents(captures):
    """Start each Node agent's API and status reporter in its own thread."""
    args = load_args_module(NODE_ROOT)
    agents = []
    for name, port in AGENTS.items():
        runner = CaptureRunner(FAKE_PI5LA, args.capture_command)
        folder = os.path.join(captures, name)
        os.makedirs(folder, exist_ok=True)
        agent = NodeAgent(name, folder, runner)
        reporter = StatusReporter(
            agent.status, status_url(f"http://{HOST}:{CORE_PORT}", name), TOKEN,
            f"http://{HOST}:{port}", utc_now,
        )
        agent.on_change = reporter.notify
        server = uvicorn.Server(uvicorn.Config(
            agent_api.create_app(agent, TOKEN), host=HOST, port=port, log_level="warning"))
        threading.Thread(target=server.run, name=f"agent-{name}", daemon=True).start()
        reporter.start()
        agents.append((agent, reporter))
    return agents


def build_core():
    # No list of Nodes: each agent announces itself with its status (D-37).
    directory = AnnouncedNodeDirectory()
    client = NodeClient(token=TOKEN)
    nodes = NodeService(directory, client)
    configs = NodeConfigurationService(
        InMemoryNodeConfigurationRepository(), directory, client, nodes)
    nodes.capture_configs = configs.capture_body

    app = FastAPI(title="Wiresploit Core (dev, in memory)")
    register_error_handlers(app)
    for router in (live_timeline_router, session_router, configuration_router, status_router):
        app.include_router(router)
    app.state.live_timeline = LiveTimelineService(ReorderBuffer(delay_ns=0))
    app.state.announced_nodes = directory
    app.state.node_service = nodes
    app.state.node_token = TOKEN
    app.state.node_configuration_service = configs
    app.state.dut_service = DutService(InMemoryDutRepository())
    app.state.session_service = SessionService(
        InMemorySessionRepository(), app.state.dut_service, nodes, InMemoryEventRepository(),
        recording=app.state.live_timeline,
    )
    app.state.live_timeline.on_events_outside_recording = (
        app.state.session_service.schedule_recount
    )

    @app.on_event("startup")
    async def started():
        await app.state.live_timeline.start()
        asyncio.get_running_loop().create_task(app.state.session_service.run_sync(5))

    return app


def main():
    captures = tempfile.mkdtemp(prefix="wiresploit-dev-")
    print(f"captures: {captures}")
    agents = start_agents(captures)
    try:
        uvicorn.run(build_core(), host=HOST, port=CORE_PORT, log_level="info",
                    timeout_graceful_shutdown=3)
    finally:
        for agent, reporter in agents:
            reporter.stop()
            agent.shutdown()


if __name__ == "__main__":
    main()
