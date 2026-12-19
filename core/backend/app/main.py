"""App entry point.  Run (from backend/):
    uvicorn app.main:app --host 0.0.0.0 --port 8000 --env-file .env --timeout-graceful-shutdown 3
(--timeout-graceful-shutdown: the open /stream connection would otherwise block every stop or reload.)

Ordering is "show now, fix later": packets are released as soon as they
arrive (each 20 ms tick is sorted), and the frontend inserts any packet that
belongs before ones already shown at its place, so the view stays sorted.

REORDER_DELAY_MS (default 0 = show now): optional hold before release. Raising
it (e.g. 150, longer than Fluent Bit's Flush) means fewer rows move in the UI,
at the cost of that much extra delay. Ordering is correct either way.

Sessions and DUTs: see app/config.py for their settings (ES_URL, ES_API_KEY,
ES_USER, ES_PASS, WIRESPLOIT_NODES, NODE_TIMEOUT_S, SESSION_SYNC_S).

WIRESPLOIT_LOG_LEVEL (default INFO): level of the app.* logs, which include one
timing line per Start capture and per order sent to a Node (app/timing.py).
"""
import asyncio
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.config import load_settings
from app.database import ElasticsearchStore
from app.errors import register_error_handlers
from app.live_timeline.reorder_buffer import ReorderBuffer
from app.live_timeline.router import router as live_timeline_router
from app.live_timeline.service import STOP_GRACE_S, LiveTimelineService
from app.node.advertiser import CoreAdvertiser
from app.node.client import NodeClient
from app.node.configuration_repository import ElasticsearchNodeConfigurationRepository
from app.node.configuration_router import router as node_configuration_router
from app.node.configuration_service import NodeConfigurationService
from app.node.core_identity import load_core_id
from app.node.directory import (
    AnnouncedNodeDirectory,
    CompositeNodeDirectory,
    EnvNodeDirectory,
    PairedNodeDirectory,
)
from app.node.pairing_router import router as pairing_router
from app.node.pairing_store import PairingStore
from app.node.service import NodeService
from app.node.status_router import router as node_status_router
from app.node.unpaired import UnpairedNodes
from app.session.export import SessionExporter
from app.session.repository import (
    ElasticsearchDutRepository,
    ElasticsearchEventRepository,
    ElasticsearchSessionRepository,
)
from app.session.router import router as session_router
from app.session.service import DutService, SessionService
from app.timing import configure_app_logging

configure_app_logging()

log = logging.getLogger(__name__)

REORDER_DELAY_MS = int(os.environ.get("REORDER_DELAY_MS", "0"))


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Parsed first: a typo in WIRESPLOIT_NODES stops startup with a clear error.
    settings = load_settings()
    environment_nodes = EnvNodeDirectory.from_string(settings.nodes)
    app.state.core_id = load_core_id(settings.data_dir)
    advertiser = None
    if settings.mdns:
        advertiser = CoreAdvertiser(
            app.state.core_id,
            settings.api_port,
            settings.events_port,
            interfaces=list(settings.mdns_interfaces),
        )
        try:
            await advertiser.start()
        except Exception as error:  # no multicast interface, socket errors
            log.warning(
                "mDNS advertising failed: %s; Nodes need CORE_URL "
                "(set WIRESPLOIT_MDNS=off to silence)",
                error,
            )
            advertiser = None
    else:
        log.info("mDNS advertising is off (WIRESPLOIT_MDNS=off)")

    buffer = ReorderBuffer(delay_ns=REORDER_DELAY_MS * 1_000_000)
    app.state.live_timeline = LiveTimelineService(buffer)
    await app.state.live_timeline.start()

    store = ElasticsearchStore(
        settings.es_url, settings.es_user, settings.es_pass, api_key=settings.es_api_key
    )
    node_configuration_repository = ElasticsearchNodeConfigurationRepository(store)
    # Paired Nodes (their tokens and LED colours) live in the data folder; an
    # unpaired Node announces itself and is listed for 30 s. A Node with the
    # shared token still announces itself with its status (D-37);
    # WIRESPLOIT_NODES is optional. Saved node records (roles) do not list
    # Nodes: Elasticsearch may be shared by several Cores.
    app.state.announced_nodes = AnnouncedNodeDirectory()
    app.state.pairing_store = PairingStore(settings.data_dir / "paired_nodes.json")
    app.state.unpaired_nodes = UnpairedNodes()
    node_directory = CompositeNodeDirectory(
        PairedNodeDirectory(app.state.pairing_store), app.state.announced_nodes, environment_nodes
    )
    node_client = NodeClient(timeout_s=settings.node_timeout_s, token=settings.node_token)
    app.state.node_client = node_client
    node_service = NodeService(node_directory, node_client)
    app.state.node_configuration_service = NodeConfigurationService(
        node_configuration_repository, node_directory, node_client, node_service,
        pairing_store=app.state.pairing_store,
    )
    # Start sends each Node the capture config saved for it (D-34).
    node_service.capture_configs = app.state.node_configuration_service.capture_body
    app.state.node_service = node_service
    app.state.node_token = settings.node_token
    app.state.dut_service = DutService(ElasticsearchDutRepository(store))
    app.state.session_service = SessionService(
        ElasticsearchSessionRepository(store),
        app.state.dut_service,
        node_service,
        ElasticsearchEventRepository(store),
        recording=app.state.live_timeline,   # shows only the recording session's events
        # Count a session's events once the last ones are stored (Fluent Bit
        # flushes every 1 s; Elasticsearch makes them searchable ~1 s later).
        count_after_s=STOP_GRACE_S + 2.0,
    )
    # Each counted session is written to settings.export_dir (Task 12).
    app.state.session_service.exporter = SessionExporter(
        app.state.session_service, settings.export_dir
    )
    # Late events of a stopped session: its event_count is counted again (C-21).
    app.state.live_timeline.on_events_outside_recording = (
        app.state.session_service.schedule_recount
    )
    # Retries Nodes not recording the open session, stops Nodes still recording
    # an ended one, counts stopped sessions and keeps their counts correct
    # (see SessionService.run_sync).
    sync_task = asyncio.create_task(app.state.session_service.run_sync(settings.session_sync_s))
    yield
    sync_task.cancel()
    if advertiser is not None:
        await advertiser.stop()
    app.state.session_service.cancel_scheduled_recount()
    await node_client.close()
    await store.close()
    await app.state.live_timeline.stop()


app = FastAPI(title="Wiresploit Core", lifespan=lifespan)
register_error_handlers(app)
app.include_router(live_timeline_router)
app.include_router(session_router)
# The pairing router goes before the configuration router: GET /nodes/unpaired
# must win over GET /nodes/{node_id}.
app.include_router(pairing_router)
app.include_router(node_configuration_router)
app.include_router(node_status_router)
