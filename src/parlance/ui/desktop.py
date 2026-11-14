"""`parlance ui` and `parlance serve`: run the API app locally, in a native window or a browser.

`parlance ui` starts uvicorn on a free localhost port in a background thread,
opens `/ui` in a `pywebview` window (Edge WebView2 on Windows) and stops the
server when the window closes. `pywebview` is the optional `ui` extra and is
imported only here, lazily (ADR 0009). `parlance serve` runs the same app in
the foreground for a normal browser. Neither is deployed anywhere: the default
host is loopback.
"""

import importlib
import socket
import threading
import time
from collections.abc import Callable
from typing import Any, Protocol

import uvicorn

APP = "parlance.api.app:app"
LOCALHOST = "127.0.0.1"
WINDOW_TITLE = "Parlance"
STARTUP_TIMEOUT_SECONDS = 30.0
INSTALL_HINT = "The desktop window needs the `ui` extra: uv sync --extra ui"


class DesktopUnavailableError(RuntimeError):
    """`pywebview` is not installed, or the server did not start."""


class Webview(Protocol):
    """The part of the `webview` module `parlance ui` uses (a fake in tests)."""

    settings: dict[str, Any]

    def create_window(self, title: str, url: str, **kwargs: Any) -> Any: ...

    def start(self, **kwargs: Any) -> None: ...


class Server(Protocol):
    """What `run_desktop` needs from the server (`BackgroundServer`, a fake in tests)."""

    url: str

    def start(self) -> None: ...

    def stop(self) -> None: ...


def import_webview() -> Webview:
    try:
        # By name, so mypy and CI (without the extra) never need pywebview installed.
        module: Any = importlib.import_module("webview")
    except ImportError as exc:
        raise DesktopUnavailableError(INSTALL_HINT) from exc
    webview: Webview = module
    return webview


def free_port(host: str = LOCALHOST) -> int:
    """A port nothing listens on right now (the OS picks it)."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind((host, 0))
        port: int = probe.getsockname()[1]
        return port


class BackgroundServer:
    """uvicorn in a daemon thread; `stop()` asks it to exit and waits."""

    def __init__(self, host: str, port: int, app: str = APP) -> None:
        # Access logs carry only method and path (never form bodies), but keep the
        # desktop console quiet: warnings and errors only.
        self.server = uvicorn.Server(uvicorn.Config(app, host=host, port=port, log_level="warning"))
        self.url = f"http://{host}:{port}"
        self._thread = threading.Thread(target=self.server.run, name="parlance-ui", daemon=True)

    def start(self, timeout: float = STARTUP_TIMEOUT_SECONDS) -> None:
        self._thread.start()
        deadline = time.monotonic() + timeout
        while not self.server.started:
            if not self._thread.is_alive() or time.monotonic() > deadline:
                raise DesktopUnavailableError(
                    f"The Parlance server did not start on {self.url}; "
                    "the reason is in the log above (a configuration error stops it at start)"
                )
            time.sleep(0.05)

    def stop(self) -> None:
        self.server.should_exit = True
        self._thread.join(timeout=10)


def run_desktop(
    host: str = LOCALHOST,
    port: int = 0,
    *,
    load_webview: Callable[[], Webview] | None = None,
    make_server: Callable[[str, int], Server] = BackgroundServer,
) -> str:
    """Open the UI in a native window; returns once the window is closed and the server stopped.

    Returns the URL the window showed. `port` 0 picks a free port.
    """
    # Fail before starting a server when the extra is missing.
    webview = (load_webview or import_webview)()
    server = make_server(host, port or free_port(host))
    server.start()
    url = f"{server.url}/ui"
    try:
        # Off by default in pywebview; the terminology QA batch report is a download (PAR-101).
        webview.settings["ALLOW_DOWNLOADS"] = True
        webview.create_window(
            WINDOW_TITLE,
            url,
            width=1280,
            height=860,
            min_size=(720, 480),
            text_select=True,  # translators copy text; pywebview disables selection by default
            zoomable=True,
        )
        webview.start()  # blocks until the last window closes
    finally:
        server.stop()
    return url


def serve(host: str = LOCALHOST, port: int = 8000, reload: bool = False) -> None:
    """The same app in the foreground, for a normal browser."""
    uvicorn.run(APP, host=host, port=port, reload=reload)
