"""Check that every completed session's event_count is correct (C-21).

Module: tools/check_event_counts.py
Purpose: Compare each completed session's stored event_count in
    wiresploit-session with the number of its events in wiresploit-event,
    using the same count as Core. Read only: it never writes.
Owner: Core team.

Run (from core/backend/, with ES_URL and ES_API_KEY in .env):
    set -a; . ./.env; set +a
    python tools/check_event_counts.py

Exit status 0 when every count is correct, 1 when one or more differ. Core
corrects a wrong count by itself within about a minute while it runs.
"""

import asyncio
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from app.database import ElasticsearchStore  # noqa: E402
from app.models.session import SESSION_INDEX  # noqa: E402
from app.session.repository import (  # noqa: E402
    STORED_SESSION_LIMIT,
    ElasticsearchEventRepository,
    _build_stored_sessions_query,
)

DEFAULT_ES_URL = "http://localhost:9200"
NAME_WIDTH = 28


async def read_count_problems(store: ElasticsearchStore) -> list[str]:
    """Print every completed session's stored and real count.

    Args:
        store: Elasticsearch, used for reads only.

    Returns:
        The IDs of the sessions whose stored event_count is wrong.

    Raises:
        StorageUnavailable: If Elasticsearch cannot answer.
    """
    sessions, _ = await store.scan(
        SESSION_INDEX,
        _build_stored_sessions_query(),
        [{"started_at": "desc"}],
        STORED_SESSION_LIMIT,
    )
    events = ElasticsearchEventRepository(store)
    wrong = []
    print(f"{'session':16} {'name':{NAME_WIDTH}} {'stored':>8} {'events':>8}  result")
    for session in sessions:
        session_id = session["session_id"]
        stored = session["event_count"]
        real = await events.count_for_session(session_id)
        result = "OK" if stored == real else f"WRONG ({real - stored:+d})"
        if stored != real:
            wrong.append(session_id)
        name = str(session.get("name", ""))[:NAME_WIDTH]
        print(f"{session_id:16} {name:{NAME_WIDTH}} {stored:>8} {real:>8}  {result}")
    print(f"{len(sessions)} completed sessions, {len(wrong)} with a wrong event_count")
    return wrong


async def main() -> int:
    """Run the check against the Elasticsearch in the environment.

    Returns:
        The exit status: 0 if every count is correct, 1 otherwise.
    """
    store = ElasticsearchStore(
        os.environ.get("ES_URL", DEFAULT_ES_URL), api_key=os.environ.get("ES_API_KEY")
    )
    try:
        wrong = await read_count_problems(store)
    finally:
        await store.close()
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
