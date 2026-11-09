"""`parlance ui` / `parlance serve` (PAR-103): server lifecycle around the native window.

The window itself is not opened: a fake `webview` module records what
`run_desktop` asks for. The background server is real, on loopback.
"""

from typing import Any

import httpx
import pytest
from typer.testing import CliRunner

from parlance.cli import app
from parlance.ui import desktop
from parlance.ui.desktop import BackgroundServer, DesktopUnavailableError, run_desktop

runner = CliRunner()


class FakeWebview:
    def __init__(self, on_start: Any = None) -> None:
        self.settings: dict[str, Any] = {"ALLOW_DOWNLOADS": False}
        self.windows: list[tuple[str, str, dict[str, Any]]] = []
        self.on_start = on_start

    def create_window(self, title: str, url: str, **kwargs: Any) -> None:
        self.windows.append((title, url, kwargs))

    def start(self, **kwargs: Any) -> None:
        if self.on_start is not None:
            self.on_start(self)


class FakeServer:
    def __init__(self, host: str, port: int) -> None:
        self.url = f"http://{host}:{port}"
        self.events: list[str] = []

    def start(self) -> None:
        self.events.append("start")

    def stop(self) -> None:
        self.events.append("stop")


def test_window_opens_the_ui_and_the_server_stops_when_it_closes() -> None:
    webview = FakeWebview()
    servers: list[FakeServer] = []

    def make_server(host: str, port: int) -> Any:
        servers.append(FakeServer(host, port))
        return servers[-1]

    url = run_desktop(port=8123, load_webview=lambda: webview, make_server=make_server)

    assert url == "http://127.0.0.1:8123/ui"
    [(title, window_url, options)] = webview.windows
    assert (title, window_url) == ("Parlance", url)
    assert options["text_select"] is True  # pywebview disables selection by default
    assert webview.settings["ALLOW_DOWNLOADS"] is True  # report downloads (PAR-101)
    assert servers[0].events == ["start", "stop"]


def test_server_stops_even_if_the_window_fails() -> None:
    def crash(_: FakeWebview) -> None:
        raise RuntimeError("WebView2 runtime missing")

    server = FakeServer("127.0.0.1", 8124)
    with pytest.raises(RuntimeError):
        run_desktop(
            port=8124, load_webview=lambda: FakeWebview(crash), make_server=lambda h, p: server
        )
    assert server.events == ["start", "stop"]


def test_missing_extra_fails_before_starting_a_server() -> None:
    def missing() -> Any:
        raise DesktopUnavailableError(desktop.INSTALL_HINT)

    def no_server(host: str, port: int) -> Any:
        raise AssertionError("no server without a window")

    with pytest.raises(DesktopUnavailableError, match="uv sync --extra ui"):
        run_desktop(load_webview=missing, make_server=no_server)


def test_background_server_serves_the_ui_and_stops() -> None:
    server = BackgroundServer("127.0.0.1", desktop.free_port())
    server.start()
    try:
        response = httpx.get(f"{server.url}/ui", timeout=10)
        assert response.status_code == 200
        assert '<p lang="th">' in response.text
    finally:
        server.stop()
    assert not server._thread.is_alive()


def test_cli_ui_without_the_extra_prints_how_to_install(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing() -> Any:
        raise DesktopUnavailableError(desktop.INSTALL_HINT)

    monkeypatch.setattr(desktop, "import_webview", missing)
    result = runner.invoke(app, ["ui"])
    assert result.exit_code == 1
    assert "uv sync --extra ui" in result.output


def test_cli_serve_runs_the_app_on_loopback_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(desktop, "serve", lambda **kwargs: calls.append(kwargs))
    result = runner.invoke(app, ["serve", "--port", "8765"])
    assert result.exit_code == 0, result.output
    assert calls == [{"host": "127.0.0.1", "port": 8765, "reload": False}]
    assert "http://127.0.0.1:8765/ui" in result.output
