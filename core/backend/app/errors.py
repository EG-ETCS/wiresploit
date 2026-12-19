"""Domain errors raised by the services, and how the API turns them into HTTP.

Services raise these; they never build HTTP responses themselves. The mapping
lives here, in one place:

  NotFound            404  the DUT or session does not exist
  Conflict            409  the request is valid but not allowed right now
  Invalid             422  the request does not fit the Node it is for
  NodeCommandFailed   502  one or more nodes refused or did not answer
  StorageUnavailable  503  Elasticsearch is unreachable or answered badly
"""
from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse


class NotFound(Exception):
    pass


class Conflict(Exception):
    pass


class Invalid(Exception):
    pass


class StorageUnavailable(Exception):
    pass


class NodeCommandFailed(Exception):
    """A command could not be carried out on every node.

    stage is which step failed ("session", "start" or "stop"); results has one
    entry per node: {"node_id", "ok", "error"}.
    """

    def __init__(self, message: str, stage: str, results: list[dict[str, Any]]):
        super().__init__(message)
        self.stage = stage
        self.results = results


def register_error_handlers(app: FastAPI) -> None:
    def simple(status: int):
        async def handler(_: Request, exc: Exception) -> JSONResponse:
            return JSONResponse(status_code=status, content={"detail": str(exc)})
        return handler

    async def node_failed(_: Request, exc: NodeCommandFailed) -> JSONResponse:
        return JSONResponse(
            status_code=502,
            content={"detail": str(exc), "stage": exc.stage, "nodes": exc.results},
        )

    app.add_exception_handler(NotFound, simple(404))
    app.add_exception_handler(Conflict, simple(409))
    app.add_exception_handler(Invalid, simple(422))
    app.add_exception_handler(StorageUnavailable, simple(503))
    app.add_exception_handler(NodeCommandFailed, node_failed)
