"""FYERS browser sign-in with a short-lived, loopback-only OAuth callback."""

import asyncio
import base64
import hashlib
import json
import os
import secrets
import time
import webbrowser
from getpass import getpass
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
from dotenv import dotenv_values, set_key

API = "https://api-t1.fyers.in/api/v3"
ENV = Path(".env")
DEFAULT_REDIRECT = "http://127.0.0.1:8765/callback"


class LoginError(ValueError):
    """A safe message for the terminal. Never include response bodies or URLs."""


def login_config():
    local = dotenv_values(ENV, interpolate=False)

    def read(key):
        return (local.get(key) or os.getenv(key, "")).strip()

    return read("FYERS_SECRET_KEY"), read("FYERS_REDIRECT_URI") or DEFAULT_REDIRECT


def needs_login(token):
    """Use exp only to schedule sign-in. FYERS validates all credentials."""
    if not token:
        return True
    try:
        _, payload, _ = token.split(".")
        expiry = json.loads(base64.urlsafe_b64decode(payload + "==="))["exp"]
        return float(expiry) <= time.time()
    except (ValueError, KeyError, TypeError, OverflowError):
        # Opaque tokens may still be valid. Wait for a broker rejection.
        return False


def settings():
    local = dotenv_values(ENV, interpolate=False)

    return (
        (local.get("FYERS_APP_ID") or os.getenv("FYERS_APP_ID", "")).strip(),
        (
            local.get("FYERS_ACCESS_TOKEN", os.getenv("FYERS_ACCESS_TOKEN", "")) or ""
        ).strip(),
    )


def credentials():
    app, token = settings()
    if not app or needs_login(token):
        raise ValueError("FYERS sign-in required. Enter LOGIN.")
    return f"{app}:{token.removeprefix(app + ':')}"


def checked_code(redirect, callback, state):
    endpoint = urlsplit(redirect)
    received = urlsplit(callback)
    args = parse_qs(received.query, keep_blank_values=True)
    if (
        (endpoint.scheme, endpoint.netloc, endpoint.path)
        != (received.scheme, received.netloc, received.path)
        or args.get("state") != [state]
        or len(args.get("auth_code", [])) != 1
        or not args["auth_code"][0]
        or received.fragment
    ):
        raise ValueError("Invalid callback")
    return args["auth_code"][0]


def exchange_code(app, secret, redirect, callback, state):
    code = checked_code(redirect, callback, state)
    response = httpx.post(
        API + "/validate-authcode",
        json={
            "grant_type": "authorization_code",
            "appIdHash": hashlib.sha256(f"{app}:{secret}".encode()).hexdigest(),
            "code": code,
        },
        timeout=15,
    )
    response.raise_for_status()
    token = response.json()["access_token"]
    if (
        not isinstance(token, str)
        or not token
        or not token.isprintable()
        or needs_login(token)
    ):
        raise ValueError("Invalid token")
    return token


def authorization_url(app, redirect, state):
    params = urlencode(
        {
            "client_id": app,
            "redirect_uri": redirect,
            "response_type": "code",
            "state": state,
        }
    )
    return API + "/generate-authcode?" + params


async def callback_url(app, redirect, state, timeout=180):
    endpoint = urlsplit(redirect)
    if (
        endpoint.scheme != "http"
        or not endpoint.port
        or endpoint.netloc != f"127.0.0.1:{endpoint.port}"
        or endpoint.query
        or endpoint.fragment
        or not endpoint.path.startswith("/")
        or endpoint.path.startswith("//")
    ):
        raise LoginError("Register an HTTP redirect on 127.0.0.1 with a port and path.")
    result = asyncio.get_running_loop().create_future()

    async def handle(reader, writer):
        try:
            async with asyncio.timeout(4):
                headers = (
                    (await reader.readuntil(b"\r\n\r\n")).decode("ascii").split("\r\n")
                )
            method, target, version = headers[0].split()
            hosts = [
                line.partition(":")[2].strip()
                for line in headers[1:]
                if line.lower().startswith("host:")
            ]
            if (
                method != "GET"
                or version not in ("HTTP/1.0", "HTTP/1.1")
                or hosts != [endpoint.netloc]
                or target.partition("?")[0] != endpoint.path
                or result.done()
            ):
                return
            args = parse_qs(urlsplit(target).query, keep_blank_values=True)
            if args.get("state") != [state]:
                return
            if "error" in args or args.get("s") == ["error"]:
                result.set_result(None)
            else:
                callback = redirect + "?" + target.partition("?")[2]
                checked_code(redirect, callback, state)
                result.set_result(callback)
            writer.write(
                b"HTTP/1.1 200 OK\r\nContent-Type: text/plain; charset=utf-8\r\n"
                b"Cache-Control: no-store\r\nReferrer-Policy: no-referrer\r\n"
                b"Connection: close\r\n\r\nReturn to Munshi to check sign-in. You can close this tab."
            )
            await writer.drain()
        except (
            TimeoutError,
            ValueError,
            asyncio.IncompleteReadError,
            asyncio.LimitOverrunError,
            OSError,
        ):
            pass
        finally:
            writer.close()

    try:
        server = await asyncio.start_server(
            handle, "127.0.0.1", endpoint.port, limit=16384
        )
    except OSError:
        raise LoginError(
            "FYERS callback port unavailable. Finish any other login and retry LOGIN."
        ) from None
    async with server:
        if not await asyncio.to_thread(
            webbrowser.open, authorization_url(app, redirect, state)
        ):
            raise LoginError("Could not open browser. Retry LOGIN.")
        try:
            callback = await asyncio.wait_for(result, timeout)
        except TimeoutError:
            raise LoginError("FYERS sign-in timed out. Enter LOGIN to retry.") from None
    if not callback:
        raise LoginError("FYERS sign-in cancelled. Enter LOGIN to retry.")
    return callback


async def sign_in(prompt=False):
    app, _ = settings()
    secret, redirect = login_config()
    if not app:
        raise LoginError("Set FYERS_APP_ID locally, then enter LOGIN.")
    if prompt and not secret:
        secret = getpass("FYERS app secret (hidden) > ")
    if not secret:
        raise LoginError(
            "Set FYERS_SECRET_KEY in .env and register the redirect. See HELP."
        )
    state = secrets.token_urlsafe(24)
    try:
        if prompt and urlsplit(redirect).hostname != "127.0.0.1":
            if not webbrowser.open(authorization_url(app, redirect, state)):
                raise LoginError("Could not open browser.")
            callback = getpass("Redirected URL (hidden) > ").strip()
        else:
            callback = await callback_url(app, redirect, state)
        token = await asyncio.to_thread(
            exchange_code, app, secret, redirect, callback, state
        )
        if settings()[0] != app:
            raise LoginError("FYERS app changed during login. Retry LOGIN.")
        saved, _, _ = set_key(str(ENV), "FYERS_ACCESS_TOKEN", token)
        if not saved or settings()[1] != token:
            raise LoginError("Could not save FYERS token. Check .env permissions.")
    except LoginError:
        raise
    except (
        httpx.HTTPError,
        KeyError,
        ValueError,
        TypeError,
        OSError,
        webbrowser.Error,
    ):
        raise LoginError(
            "FYERS sign-in failed. Check local app settings and retry LOGIN."
        ) from None


def main():
    try:
        asyncio.run(sign_in(prompt=True))
    except LoginError as exc:
        raise SystemExit(str(exc)) from None
    print("Token saved in .env. Enter REFRESH in Munshi.")


if __name__ == "__main__":
    main()
