"""Model backends (live HTTP, scripted, replay) behind one `send(request)` interface."""

from typing import Protocol

from harnesslab.types import ModelRequest, ModelResponse


class ModelBackend(Protocol):
    def send(self, req: ModelRequest) -> ModelResponse:
        """Return a response or raise ModelCallError."""
        ...
