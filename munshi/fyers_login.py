"""Interactive local OAuth sign-in. Run separately from Textual Serve."""

import hashlib
import os
import secrets
import webbrowser
from getpass import getpass
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
from dotenv import dotenv_values, set_key

API = "https://api-t1.fyers.in/api/v3"
ENV = Path(".env")


def settings():
    local = dotenv_values(ENV, interpolate=False)

    def read(key):
        return (local.get(key, os.getenv(key, "")) or "").strip()

    return read("FYERS_APP_ID"), read("FYERS_ACCESS_TOKEN")


def credentials():
    app, token = settings()
    if not app or not token:
        raise ValueError(
            "FYERS sign-in required. Run python -m munshi.fyers_login locally, then REFRESH."
        )
    return f"{app}:{token.removeprefix(app + ':')}"


def exchange_code(app, secret, redirect, callback, state):
    endpoint = urlsplit(redirect)
    received = urlsplit(callback)
    args = parse_qs(received.query)
    if (
        (endpoint.scheme, endpoint.netloc, endpoint.path)
        != (received.scheme, received.netloc, received.path)
        or args.get("state") != [state]
        or not args.get("auth_code")
    ):
        raise ValueError("Invalid callback")
    response = httpx.post(
        API + "/validate-authcode",
        json={
            "grant_type": "authorization_code",
            "appIdHash": hashlib.sha256(f"{app}:{secret}".encode()).hexdigest(),
            "code": args["auth_code"][0],
        },
        timeout=15,
    )
    response.raise_for_status()
    token = response.json()["access_token"]
    if not isinstance(token, str) or not token or not token.isprintable():
        raise ValueError("Invalid token")
    return token


def main():
    from dotenv import load_dotenv

    load_dotenv(ENV)
    app, _ = settings()
    if not app:
        raise SystemExit("Set FYERS_APP_ID in .env first.")
    redirect = (
        os.getenv("FYERS_REDIRECT_URI") or input("Registered redirect URI > ").strip()
    )
    secret = os.getenv("FYERS_SECRET_KEY") or getpass("FYERS app secret (hidden) > ")
    state = secrets.token_urlsafe(24)
    params = urlencode(
        {
            "client_id": app,
            "redirect_uri": redirect,
            "response_type": "code",
            "state": state,
        }
    )
    if not webbrowser.open(API + "/generate-authcode?" + params):
        raise SystemExit("Could not open your default browser.")
    print("Sign in with FYERS and copy the entire redirected URL from your browser.")
    callback = getpass("Redirected URL (hidden) > ").strip()
    try:
        token = exchange_code(app, secret, redirect, callback, state)
        set_key(str(ENV), "FYERS_ACCESS_TOKEN", token)
    except (httpx.HTTPError, KeyError, ValueError, TypeError, OSError):
        raise SystemExit(
            "Sign-in failed. Check the app details and try a fresh login."
        ) from None
    print("Token saved in .env. Enter REFRESH in Munshi.")


if __name__ == "__main__":
    main()
