import asyncio
import base64
import json
import socket
import time
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from munshi import app
from munshi import fyers_login as login
from munshi.commands import parse


def fake_token(seconds):
    payload = base64.urlsafe_b64encode(
        json.dumps({"exp": time.time() + seconds}).encode()
    ).decode()
    return f"demo.{payload}.fixture"


@pytest.fixture
def config(monkeypatch, tmp_path, unused_tcp_port):
    env = tmp_path / ".env"
    monkeypatch.setattr(login, "ENV", env)
    redirect = f"http://127.0.0.1:{unused_tcp_port}/callback"
    env.write_text(
        f"FYERS_APP_ID=test\nFYERS_SECRET_KEY=sample\nFYERS_ACCESS_TOKEN={fake_token(-60)}\nFYERS_REDIRECT_URI={redirect}\nOTHER=keep\n"
    )
    monkeypatch.setattr(
        login.webbrowser, "open", lambda url: pytest.fail("unexpected browser")
    )
    return redirect


def test_expiry():
    assert login.needs_login("")
    assert login.needs_login("app:" + fake_token(-60))
    assert not login.needs_login(fake_token(3600))
    assert not login.needs_login("opaque")


@pytest.mark.asyncio
async def test_loopback_login(config, monkeypatch):
    port = urlsplit(config).port
    calls = []

    def browser(url):
        assert url.startswith(login.API + "/generate-authcode?")
        params = parse_qs(urlsplit(url).query)
        assert params["redirect_uri"] == [config]
        state = params["state"][0]

        def send(path, host):
            with socket.create_connection(("127.0.0.1", port), timeout=3) as con:
                con.sendall(f"GET {path} HTTP/1.1\r\nHost: {host}\r\n\r\n".encode())
                return con.recv(4096)

        host = f"127.0.0.1:{port}"
        path = f"/callback?auth_code=example&state={state}"
        assert not send(path, "wrong.invalid")
        assert not send(path.replace("/callback", "/wrong"), host)
        assert not send(path.replace(state, "invalid"), host)
        assert not send(path + "&auth_code=other", host)
        response = send(path, host)
        assert b"200 OK" in response and b"example" not in response
        return True

    def exchange(url, json, timeout):
        assert url == login.API + "/validate-authcode"
        calls.append(json["code"])
        return httpx.Response(
            200, json={"access_token": "new-token"}, request=httpx.Request("POST", url)
        )

    monkeypatch.setattr(login.webbrowser, "open", browser)
    monkeypatch.setattr(login.httpx, "post", exchange)
    await login.sign_in()
    assert calls == ["example"]
    assert login.credentials() == "test:new-token"
    assert "OTHER=keep" in login.ENV.read_text()
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", port), timeout=0.3)


@pytest.mark.asyncio
async def test_timeout_and_cancellation_release_port(config, monkeypatch):
    opened = asyncio.Event()
    loop = asyncio.get_running_loop()

    def browser(url):
        loop.call_soon_threadsafe(opened.set)
        return True

    monkeypatch.setattr(login.webbrowser, "open", browser)
    with pytest.raises(login.LoginError, match="timed out"):
        await login.callback_url("test", config, "state", 0.04)
    opened.clear()
    task = asyncio.create_task(login.sign_in())
    await asyncio.wait_for(opened.wait(), 3)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", urlsplit(config).port))
    assert login.needs_login(login.settings()[1])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "uri",
    [
        "http://0.0.0.0:1234/callback",
        "http://remote.invalid/callback",
        "http://127.0.0.1:8080/x?unsafe=1",
    ],
)
async def test_no_non_loopback_callback(config, uri):
    with pytest.raises(login.LoginError):
        await login.callback_url("test", uri, "state")


@pytest.mark.asyncio
async def test_exchange_failure_preserves_existing_token(config, monkeypatch):
    before = login.ENV.read_bytes()

    async def callback(app, redirect, state):
        return config + f"?auth_code=example&state={state}"

    def failure(*args, **kwargs):
        raise httpx.ConnectError("sensitive response")

    monkeypatch.setattr(login, "callback_url", callback)
    monkeypatch.setattr(login.httpx, "post", failure)
    with pytest.raises(login.LoginError) as exc:
        await login.sign_in()
    assert "sensitive" not in str(exc.value)
    assert login.ENV.read_bytes() == before


@pytest.mark.asyncio
async def test_startup_refresh_and_manual_retry(config, monkeypatch):
    calls = []
    sessions = []

    async def sign_in():
        calls.append(1)
        await asyncio.sleep(0.05)
        login.set_key(str(login.ENV), "FYERS_ACCESS_TOKEN", fake_token(300))

    async def ticks(symbols):
        sessions.append(login.settings()[1])
        yield {"symbol": "NSE:NIFTY50-INDEX", "ltp": 23000}

    monkeypatch.setattr(login, "sign_in", sign_in)
    monkeypatch.setattr(app.world, "world_quotes", list)
    monkeypatch.setattr(
        app.fyers, "quotes", lambda _: {"NSE:NIFTY50-INDEX": {"ltp": 22900}}
    )
    monkeypatch.setattr(app.stream, "ticks", ticks)
    terminal = app.Terminal(parse("INDIA"), auto_login=True)

    async def settled():
        async with asyncio.timeout(5):
            while terminal.login_active or not sessions:
                await asyncio.sleep(0.02)
        await asyncio.sleep(0.05)

    async with terminal.run_test() as pilot:
        await settled()
        assert len(calls) == 1 and sessions
        assert all(not login.needs_login(t) for t in sessions)
        terminal.check_login()
        await pilot.pause()
        assert len(calls) == 1
        terminal.action_execute("LOGIN")
        terminal.action_execute("LOGIN")
        await settled()
        assert len(calls) == 2
        assert terminal.current.code == "INDIA"
        login.set_key(str(login.ENV), "FYERS_ACCESS_TOKEN", fake_token(-60))
        terminal.check_login()
        await settled()
        assert len(calls) == 3


@pytest.mark.asyncio
async def test_failed_login_does_not_loop(config, monkeypatch):
    attempts = []

    async def fail():
        attempts.append(1)
        raise login.LoginError("Retry LOGIN")

    monkeypatch.setattr(login, "sign_in", fail)
    monkeypatch.setattr(app.world, "world_quotes", list)
    terminal = app.Terminal(parse("HELP"), auto_login=True)
    async with terminal.run_test() as pilot:
        await pilot.pause()
        terminal.check_login()
        terminal.check_login(rejected=True)
        assert len(attempts) == 1
        await pilot.press("f9")
        await pilot.pause()
        assert len(attempts) == 2
        assert terminal.current.code == "HELP"


@pytest.mark.asyncio
async def test_active_paper_order_not_repeated_on_login(config, monkeypatch, tmp_path):
    from munshi.simulator import Simulator

    async def sign_in():
        login.set_key(str(login.ENV), "FYERS_ACCESS_TOKEN", fake_token(300))

    async def ticks(symbols):
        yield {"symbol": "NSE:NIFTY50-INDEX", "ltp": 23000}

    monkeypatch.setattr(app, "Simulator", lambda: Simulator(tmp_path / "paper.db"))
    monkeypatch.setattr(app.world, "world_quotes", list)
    monkeypatch.setattr(login, "sign_in", sign_in)
    monkeypatch.setattr(app.stream, "ticks", ticks)
    terminal = app.Terminal(parse("BUY RELIANCE 1 MKT"), auto_login=True)
    async with terminal.run_test() as pilot:
        async with asyncio.timeout(5):
            while (
                terminal.login_active
                or not terminal.sim.state
                or not terminal.sim.state["pending"]
            ):
                await asyncio.sleep(0.01)
        await pilot.pause()
        assert terminal.current.code == "ORDERS" and not terminal.current.action
        assert len(terminal.sim.state["orders"]) == 1
