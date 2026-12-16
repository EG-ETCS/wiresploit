"""HTTP API of the Node agent.

Module: agent_api
Purpose: The FastAPI routes Core calls, the bearer token check and the one
    error format (D-33).
Owner: node

Base path ``/api/v1``. JSON both ways. Every route needs
``Authorization: Bearer <NODE_TOKEN>`` except ``GET /node``, which answers
identity and state without it and the full body with it.

A paired Node accepts the token Core gave it at pairing, or ``NODE_TOKEN``
when that override is set. An unpaired Node accepts only ``NODE_TOKEN``.

Routes (Actions come in a later step):

- ``GET  /api/v1/node``
- ``POST /api/v1/pair``: pair with Core; needs the pairing code, not a token
- ``DELETE /api/v1/pairing``: unpair; needs the token
- ``POST /api/v1/identify``: light the LED; no token while not paired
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
from datetime import UTC, datetime

import agent_errors as errs
from agent_errors import AgentError
from agent_models import (
    LED_COLORS,
    SESSION_ID_PATTERN,
    CaptureConfig,
    CreateSession,
    IdentifyBody,
    PairBody,
)
from fastapi import Depends, FastAPI, Header, Path, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pairing import Pairing, code_matches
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


def create_app(agent, token, pairing_file=None, pairing_code="", identify=None):
    """Build the FastAPI app around one ``NodeAgent``.

    Args:
        agent: The ``NodeAgent`` that carries out the orders.
        token: ``NODE_TOKEN``, the override token. Empty: only the paired
            token is accepted.
        pairing_file: The ``PairingFile`` that keeps the pairing record. None
            means pairing is not available (every ``pair`` is refused).
        pairing_code: The code on the sticker (``PAIRING_CODE``).
        identify: ``identify(color, seconds)``, which lights the LED. None:
            identify is accepted and does nothing.

    Returns:
        The FastAPI application.
    """
    app = FastAPI(
        title="Wiresploit Node agent",
        version="1",
        description="Orders from Core to one Node. See docs/proposals/core-node-control/.",
    )

    pairing_lock = agent.pairing_lock

    def authorized(authorization):
        """Whether the header carries the paired token or ``NODE_TOKEN``."""
        pairing = agent.pairing
        by_pairing = pairing is not None and token_matches(authorization, pairing.token)
        by_override = token_matches(authorization, token)
        return by_pairing or by_override

    def require_token(authorization: str = Header(default="")):
        if not authorized(authorization):
            raise AgentError(401, errs.UNAUTHORIZED, "missing or wrong token")

    def check_color(color, field):
        if color not in LED_COLORS:
            raise AgentError(
                422,
                errs.INVALID_CONFIG,
                f"{field}: must be one of {', '.join(LED_COLORS)}",
                field=field,
            )

    def pairing_changed():
        if agent.on_pairing_change is not None:
            agent.on_pairing_change()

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
        return agent.node_info(full=authorized(authorization))

    @app.post(API_PREFIX + "/pair")
    def pair(body: PairBody):
        """Pair with Core. The sticker code is the credential."""
        check_color(body.led_color, "led_color")
        with pairing_lock:
            if pairing_file is None or not code_matches(pairing_code, body.code):
                raise AgentError(403, "wrong pairing code", "wrong pairing code")
            current = agent.pairing
            if current is not None and current.core_id != body.core_id:
                raise AgentError(
                    409,
                    "already paired with another Core",
                    "already paired with another Core",
                )
            if current is not None:
                # The same Core again: a retry with the same token is fine;
                # a different token would take the pairing over.
                if not hmac.compare_digest(
                    current.token.encode(), body.token.encode()
                ):
                    raise AgentError(
                        409,
                        "already paired with this Core",
                        "already paired with this Core",
                    )
                return {"paired": True}
            record = Pairing(
                core_id=body.core_id,
                token=body.token,
                led_color=body.led_color,
                paired_at=datetime.now(UTC).isoformat(timespec="seconds"),
            )
            pairing_file.save(record)
            agent.pairing = record
        pairing_changed()
        return {"paired": True}

    @app.delete(API_PREFIX + "/pairing", dependencies=[Depends(require_token)])
    def unpair():
        """Forget the Core this Node is paired with."""
        with pairing_lock:
            if pairing_file is not None:
                pairing_file.clear()
            agent.pairing = None
        pairing_changed()
        agent.on_core_lost()  # Core is gone: end Capture and close the session
        return {"paired": False}

    def require_token_when_paired(authorization: str = Header(default="")):
        # A dependency, so a wrong token gets 401 before the body is checked.
        if agent.pairing is not None and not authorized(authorization):
            raise AgentError(401, errs.UNAUTHORIZED, "missing or wrong token")

    @app.post(
        API_PREFIX + "/identify", dependencies=[Depends(require_token_when_paired)]
    )
    def identify_node(body: IdentifyBody):
        """Show a colour on the Node's LED for a few seconds."""
        check_color(body.color, "color")
        if not 1 <= body.seconds <= 30:
            raise AgentError(
                422, errs.INVALID_CONFIG, "seconds: must be 1 to 30", field="seconds"
            )
        if identify is not None:
            identify(body.color, body.seconds)
        return {"identify": True, "color": body.color, "seconds": body.seconds}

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
