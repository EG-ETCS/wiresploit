"""Errors the Node agent answers with.

Module: agent_errors
Purpose: One exception type that carries everything an error response needs,
    so the state machine never builds HTTP responses itself.
Owner: node

Every error the Node agent sends has the same body (D-33)::

    {"error": "wrong_state", "detail": "...", "state": "Running"}

plus optional fields such as ``field`` or ``gpio``. ``agent_api`` turns an
``AgentError`` into that body; ``agent_state`` raises it.
"""

INVALID_CONFIG = "invalid_config"
UNAUTHORIZED = "unauthorized"
NO_SUCH_SESSION = "no_such_session"
WRONG_STATE = "wrong_state"
START_FAILED = "start_failed"
NOT_FOUND = "not_found"


class AgentError(Exception):
    """An order the Node agent refuses, with its HTTP status and error code.

    Attributes:
        status: The HTTP status code to answer with.
        code: The machine-readable error code, for example ``wrong_state``.
        detail: A sentence for people, shown in Core's UI and logs.
        extra: More fields for the body, for example ``{"field": "rate"}``.
    """

    def __init__(self, status, code, detail, **extra):
        super().__init__(detail)
        self.status = status
        self.code = code
        self.detail = detail
        self.extra = extra

    def body(self, state):
        """Return the JSON error body.

        Args:
            state: The Node state at the moment of the error.

        Returns:
            A dict with ``error``, ``detail``, ``state`` and any extra fields.
        """
        body = {"error": self.code, "detail": self.detail, "state": state}
        body.update(self.extra)
        return body
