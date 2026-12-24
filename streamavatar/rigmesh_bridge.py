"""Optional bridge letting stream-avatar delegate work to a local rigmesh Node over RM01 loopback IPC.

If external/rigmesh is absent or no rigmesh IPC server is running, callers automatically fall back locally.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any, Callable

_SUBMODULE_CLIENT_SRC = Path(__file__).resolve().parents[1] / "external" / "rigmesh" / "python" / "src"
if _SUBMODULE_CLIENT_SRC.is_dir() and str(_SUBMODULE_CLIENT_SRC) not in sys.path:
    sys.path.insert(0, str(_SUBMODULE_CLIENT_SRC))


def is_submodule_available() -> bool:
    return (_SUBMODULE_CLIENT_SRC / "rigmesh_client" / "__init__.py").is_file()


def create_client(
    host: str = "127.0.0.1",
    port: int | None = None,
    token: str | None = None,
    timeout: float = 2.0,
) -> Any | None:
    """Create a RigmeshClient from explicit arguments or environment variables, or return None if unavailable."""
    if not is_submodule_available():
        return None
    resolved_port = port if port is not None else int(os.environ.get("RIGMESH_IPC_PORT", "0") or 0)
    resolved_token = token if token is not None else os.environ.get("RIGMESH_IPC_TOKEN", "")
    if resolved_port <= 0 or not resolved_token:
        return None

    from rigmesh_client import RigmeshClient

    return RigmeshClient(host=host, port=resolved_port, token=resolved_token, timeout=timeout)


def run_with_fallback(
    client: Any | None,
    workload_id: str,
    payload: bytes,
    local_fallback: Callable[[bytes], bytes],
) -> tuple[bytes, str]:
    """Run a workload through rigmesh if connected, otherwise fall back locally immediately."""
    if client is None:
        return local_fallback(payload), "local-fallback"
    return client.run_with_fallback(workload_id, payload, local_fallback)
