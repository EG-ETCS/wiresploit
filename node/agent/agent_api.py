"""HTTP API of the Node agent.

Module: agent_api
Purpose: The FastAPI routes Core calls, the bearer token check and the one
    error format (D-33).
Owner: node

Base path ``/api/v1``. JSON both ways. Every route needs
``Authorization: Bearer <NODE_TOKEN>`` except ``GET /node``, which answers
identity and state without it and the full body with it.

Routes (pairing and Actions come in later steps):

- ``GET  /api/v1/node``
- ``POST /api/v1/sessions``
- ``GET  /api/v1/sessions/{session_id}``
- ``POST /api/v1/sessions/{session_id}/capture/start``
- ``POST /api/v1/sessions/{session_id}/capture/stop``
- ``POST /api/v1/sessions/{session_id}/close``

Every error has the body ``{"error", "detail", "state", ...}``. A request
that fails the models is ``400 invalid_config`` with ``field`` naming the
first bad field.

The routes are plain ``def`` functions, so FastAPI runs them in its thread
pool: a stop that waits 10 s for pi5la never blocks other requests.
"""

import hmac

import agent_errors as errs
from agent_errors import AgentError
from agent_models import SESSION_ID_PATTERN, CaptureConfig, CreateSession
from fastapi import Depends, FastAPI, Header, Path, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

API_PREFIX = "/api/v1"
SessionId = Path(pattern=SESSION_ID_PATTERN)


def token_matches(authorization, token):
    """Return whether an ``Authorization`` header carries the token.

    Compared in constant time. An empty configured token matches nothing.
    """
    if not token or not authorization:
        return False
    scheme, _, value = authorization.partition(" ")
    if scheme.lower() != "bearer":
        return False
    return hmac.compare_digest(value.strip().encode(), token.encode())


def create_app(agent, token):
    """Build the FastAPI app around one ``NodeAgent``.

    Args:
        agent: The ``NodeAgent`` that carries out the orders.
        token: ``NODE_TOKEN``. Requests must send it as a bearer token.

    Returns:
        The FastAPI application.
    """
    app = FastAPI(
        title="Wiresploit Node agent",
        version="1",
        description="Orders from Core to one Node. See docs/proposals/core-node-control/.",
    )

    def require_token(authorization: str = Header(default="")):
        if not token_matches(authorization, token):
            raise AgentError(401, errs.UNAUTHORIZED, "missing or wrong token")

    @app.exception_handler(AgentError)
    def agent_error(_request: Request, exc: AgentError):
        return JSONResponse(exc.body(agent.state), status_code=exc.status)

    @app.exception_handler(RequestValidationError)
    def invalid_request(_request: Request, exc: RequestValidationError):
        problems = exc.errors()
        first = problems[0] if problems else {}
        location = [
            str(part) for part in first.get("loc", ()) if part not in ("body", "path")
        ]
        field = ".".join(location)
        detail = first.get("msg", "invalid request")
        if field:
            detail = f"{field}: {detail}"
        error = AgentError(400, errs.INVALID_CONFIG, detail, field=field)
        return JSONResponse(error.body(agent.state), status_code=400)

    @app.exception_handler(StarletteHTTPException)
    def http_error(_request: Request, exc: StarletteHTTPException):
        code = errs.NOT_FOUND if exc.status_code == 404 else f"http_{exc.status_code}"
        error = AgentError(exc.status_code, code, str(exc.detail))
        return JSONResponse(error.body(agent.state), status_code=exc.status_code)

    @app.get(API_PREFIX + "/node")
    def get_node(authorization: str = Header(default="")):
        """Who the Node is, what it can do, and its state."""
        return agent.node_info(full=token_matches(authorization, token))

    @app.post(
        API_PREFIX + "/sessions", status_code=201, dependencies=[Depends(require_token)]
    )
    def create_session(body: CreateSession):
        """Open a session with the common session config."""
        status, result = agent.create_session(
            body.session_id, body.config.model_dump(exclude_none=True)
        )
        return JSONResponse(result, status_code=status)

    @app.get(
        API_PREFIX + "/sessions/{session_id}", dependencies=[Depends(require_token)]
    )
    def get_session(session_id: str = SessionId):
        """The session, Capture and Actions state."""
        return agent.session_body(session_id)

    @app.post(
        API_PREFIX + "/sessions/{session_id}/capture/start",
        dependencies=[Depends(require_token)],
    )
    def capture_start(body: CaptureConfig, session_id: str = SessionId):
        """Start pi5la with the capture config. Answers once it is running."""
        return agent.capture_start(session_id, body.model_dump(exclude_none=True))

    @app.post(
        API_PREFIX + "/sessions/{session_id}/capture/stop",
        dependencies=[Depends(require_token)],
    )
    def capture_stop(session_id: str = SessionId):
        """Stop pi5la. Answers once it has exited (up to 10 s)."""
        return agent.capture_stop(session_id)

    @app.post(
        API_PREFIX + "/sessions/{session_id}/close",
        dependencies=[Depends(require_token)],
    )
    def close_session(session_id: str = SessionId):
        """Stop everything and close the session."""
        return agent.close_session(session_id)

    return app
