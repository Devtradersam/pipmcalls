"""
Quick diagnostic: run this directly on your machine (same venv) to figure out
whether the HTTP 401 is caused by YOUR app_id specifically, or something
about the connection itself (headers / network / IP block).

Usage:
    python3 deriv_diagnose.py
"""
import asyncio
import json
import os
import websockets
from dotenv import load_dotenv

load_dotenv()
MY_APP_ID = os.getenv("DERIV_APP_ID")


async def try_connect(label: str, app_id: str, headers: dict | None = None):
    url = f"wss://ws.derivws.com/websockets/v3?app_id={app_id}"
    print(f"\n--- {label} (app_id={app_id!r}) ---")
    try:
        kwargs = {"open_timeout": 10}
        if headers:
            kwargs["additional_headers"] = headers
        async with websockets.connect(url, **kwargs) as ws:
            await ws.send(json.dumps({"ping": 1}))
            resp = json.loads(await ws.recv())
            print("SUCCESS:", resp)
    except Exception as e:
        print("FAILED:", type(e).__name__, e)


async def main():
    print(f"DERIV_APP_ID from .env: {MY_APP_ID!r}")

    # 1. Public test app_id, no extra headers — the exact snippet from Deriv's own docs.
    await try_connect("Public test app_id, no extra headers", "1089")

    # 2. Public test app_id, with a browser-like User-Agent — tests whether
    #    Deriv's edge/WAF is blocking requests that don't look like a browser.
    await try_connect(
        "Public test app_id, with User-Agent header",
        "1089",
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"},
    )

    # 3. Your own app_id, no extra headers.
    if MY_APP_ID:
        await try_connect("Your DERIV_APP_ID, no extra headers", MY_APP_ID)
        await try_connect(
            "Your DERIV_APP_ID, with User-Agent header",
            MY_APP_ID,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"},
        )
    else:
        print("\nDERIV_APP_ID is not set in your .env — that alone could be the issue.")


if __name__ == "__main__":
    asyncio.run(main())
