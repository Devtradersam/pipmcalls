"""Pipmcalls Trading AI FastAPI application."""
from __future__ import annotations
import os
import secrets
import asyncio
import json
import requests
from datetime import datetime
from pathlib import Path
from typing import Any
from fastapi import Depends, FastAPI, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
import websockets
from auth import ADMIN_PASSWORD
from database import (create_user, delete_user, generate_access_code, get_all_trades,
    get_all_users, get_login_stats, get_report_data, init_auth_tables, save_analysis,
    toggle_user_status, update_outcome, validate_login, audit, create_marketplace_strategy,
    list_marketplace_strategies, set_strategy_status, trader_dashboard, create_payment, get_payment, complete_payment)
from strategy import (SYMBOLS, TIMEFRAMES, advanced_smc_signal, apa_fx_signal,
    apa_synthetic_signal, calculate_levels, detect_bos, detect_confluence,
    crt_signal, detect_crash_spike, get_current_price, olex_mnsr_signal, rsi_bb_signal, run_get_candles,
    vwap_rsi_signal, DERIV_APP_ID, resolve_symbol, resolve_symbol_async)

BASE_DIR = Path(__file__).resolve().parent
SESSION_COOKIE = "pipmcalls_session"
sessions: dict[str, dict[str, Any]] = {}
app = FastAPI(title="Pipmcalls Trading AI", version="2.0.0")
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")

class LoginRequest(BaseModel):
    access_code: str = Field(default="", max_length=100)
    admin_password: str | None = Field(default=None, max_length=200)
class AnalyzeRequest(BaseModel):
    pair: str
    timeframe: str
    strategy: str
class OutcomeRequest(BaseModel):
    outcome: str
    notes: str = ""
class UserRequest(BaseModel):
    username: str = Field(min_length=1, max_length=80)
    expiry_date: str | None = None
    notes: str = Field(default="", max_length=300)
class MarketplaceStrategyRequest(BaseModel):
    name: str = Field(min_length=3, max_length=100)
    rules: str = Field(min_length=20, max_length=5000)
    entry_rules: str = Field(min_length=10, max_length=3000)
    exit_rules: str = Field(min_length=10, max_length=3000)
    risk_rules: str = Field(min_length=10, max_length=3000)
    examples: str = Field(default="", max_length=5000)
    price_usd: int = Field(ge=5, le=20)
    verified_win_rate: float = Field(ge=0, le=100)
class BuyAccessRequest(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    email: str = Field(min_length=5, max_length=254)
    plan: str

@app.on_event("startup")
async def startup() -> None:
    init_auth_tables()

@app.get("/", response_class=FileResponse)
async def landing_page() -> FileResponse:
    return FileResponse(BASE_DIR / "static" / "index.html")
@app.get('/admin', response_class=FileResponse)
async def admin_page() -> FileResponse:
    return FileResponse(BASE_DIR / 'static' / 'index.html')

PLANS = {'starter': 5, 'pro': 12, 'elite': 20}

def flutterwave_headers() -> dict[str, str]:
    secret = os.getenv('FLUTTERWAVE_SECRET_KEY')
    if not secret:
        raise HTTPException(503, 'Payments are not configured. Add FLUTTERWAVE_SECRET_KEY to .env.')
    return {'Authorization': f'Bearer {secret}', 'Content-Type': 'application/json'}

def send_access_email(recipient: str, name: str, code: str, plan: str) -> None:
    api_key = os.getenv('RESEND_API_KEY')
    sender = os.getenv('EMAIL_FROM')
    if not api_key or not sender:
        raise RuntimeError('Email is not configured. Add RESEND_API_KEY and EMAIL_FROM to .env.')
    response = requests.post('https://api.resend.com/emails', headers={'Authorization': f'Bearer {api_key}', 'Content-Type': 'application/json'},
        json={'from': sender, 'to': [recipient], 'subject': 'Your Pipmcalls access code',
              'html': f'<h2>Welcome to Pipmcalls, {name}</h2><p>Your {plan.title()} access code is:</p><h1>{code}</h1><p>Keep this code private.</p>'}, timeout=15)
    response.raise_for_status()

def verify_and_provision_payment(transaction_id: int) -> dict[str, Any]:
    response = requests.get(f'https://api.flutterwave.com/v3/transactions/{transaction_id}/verify', headers=flutterwave_headers(), timeout=20)
    response.raise_for_status()
    transaction = response.json().get('data', {})
    if transaction.get('status') != 'successful':
        raise HTTPException(400, 'Payment has not been completed.')
    reference = transaction.get('tx_ref')
    payment = get_payment(reference)
    if not payment:
        raise HTTPException(400, 'Unknown payment reference.')
    if payment['status'] == 'successful':
        return {'already_processed': True}
    if transaction.get('currency') != 'USD' or float(transaction.get('amount', 0)) < payment['amount_usd']:
        raise HTTPException(400, 'Payment amount could not be verified.')
    customer = transaction.get('customer') or {}
    email = customer.get('email', '')
    if not email or payment['email_hash'] != __import__('database').hash_code(email.strip().lower()):
        raise HTTPException(400, 'Payment customer could not be verified.')
    code = generate_access_code()
    success, outcome = create_user(payment['user_name'], code, expiry_date=None, notes=f"{payment['plan']} subscription")
    if not success:
        raise HTTPException(400, 'Could not create account. Please contact support with your payment reference.')
    complete_payment(reference, transaction_id)
    audit(outcome, 'payment_completed', reference)
    send_access_email(email, payment['user_name'], code, payment['plan'])
    return {'already_processed': False}

def current_user(request: Request) -> dict[str, Any]:
    user = sessions.get(request.cookies.get(SESSION_COOKIE, ""))
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required")
    return user

def admin_user(user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    if not user.get("is_admin"):
        raise HTTPException(status_code=403, detail="Administrator access required")
    return user

def candles_json(df: Any, limit: int = 100) -> list[dict[str, Any]]:
    if df is None:
        return []
    return [{"time": r.time.isoformat() if hasattr(r.time, "isoformat") else str(r.time),
        "open": float(r.open), "high": float(r.high), "low": float(r.low), "close": float(r.close)}
        for r in df.tail(limit).itertuples()]

def payload(pair: str, timeframe: str, name: str, result: tuple[Any, ...], df: Any,
            score_at: int = 5, reasons_at: int = 6, tp_at: int = 3, sl_at: int = 4) -> dict[str, Any]:
    return {"pair": pair, "timeframe": timeframe, "strategy": name,
        "direction": result[0], "trade_type": result[1], "entry": result[2],
        "take_profit": result[tp_at], "stop_loss": result[sl_at],
        "score": int(result[score_at] or 0), "reasons": result[reasons_at] or [],
        "candles": candles_json(df), "recent_candles": candles_json(df, 10),
        "current_price": float(df.close.iloc[-1]) if df is not None and not df.empty else None,
        "created_at": datetime.now().isoformat()}

def metrics(*items: tuple[str, Any, str]) -> list[dict[str, Any]]:
    """Small, JSON-safe strategy details for the upgraded client."""
    return [{"label": label, "value": value, "tone": tone} for label, value, tone in items]

def run_analysis(data: AnalyzeRequest) -> dict[str, Any]:
    if data.pair not in SYMBOLS or data.timeframe not in TIMEFRAMES:
        raise HTTPException(400, "Unknown pair or timeframe")
    pair, tf, chosen, symbol = data.pair, data.timeframe, data.strategy, resolve_symbol(data.pair)
    df = run_get_candles(symbol, TIMEFRAMES[tf])
    if df is None:
        raise HTTPException(502, "Deriv data is unavailable. Check DERIV_API_TOKEN.")
    if chosen == "BOS — Break of Structure":
        _, bos, direction, swing = detect_bos(df)
        if bos is None:
            return {"pair": pair, "timeframe": tf, "strategy": "BOS", "trade_type": None,
                "score": 0, "reasons": ["No clear break of structure was detected."], "candles": candles_json(df)}
        entry, tp, sl, entry_dist, range_dist, side = calculate_levels(bos, swing, direction)
        score, reasons = detect_confluence(df, entry, direction)
        result = payload(pair, tf, "BOS", (direction, side, entry, tp, sl, score, reasons), df)
        result.update({"details": metrics(("BOS level", bos, "gold"), ("Range (BOS to swing)", range_dist, ""),
                                         ("Range ÷ 2.6", entry_dist, ""))})
    elif chosen == "VWAP + RSI Scalping":
        signal = vwap_rsi_signal(df); result = payload(pair, tf, "VWAP + RSI", signal, df, 8, 9)
        result.update({"details": metrics(("VWAP", signal[5], ""), ("RSI", signal[6], "gold"), ("ATR", signal[7], ""))})
    elif chosen == "Crash 1000 — Spike Recovery":
        df = run_get_candles(resolve_symbol("Crash 1000"), 60)
        signal = detect_crash_spike(df) if df is not None else (None, None, None, None, None, None, 0, ["No data"])
        result = payload("Crash 1000", "1 minute", "Spike Recovery", signal, df, 6, 7)
        if signal[5] is not None:
            result["details"] = metrics(("Spike size", abs(signal[3] - signal[2]), "gold"),
                                        ("Entry zone", signal[2], ""), ("Recovery target", signal[3], ""))
    elif chosen == "OLEX — Support & Resistance":
        signal = olex_mnsr_signal(df); result = payload(pair, tf, "OLEX/MNSR", signal, df, 7, 8)
        risk = abs(signal[2] - signal[4]) if signal[2] is not None and signal[4] is not None else 0
        rr = abs(signal[3] - signal[2]) / risk if risk else 0
        result.update({"details": metrics(("Key zone", signal[5], "gold"), ("Risk", risk, "danger"),
                                           ("Risk / reward", f"1:{rr:.1f}", "")),
                       "zones": signal[6] or []})
    elif chosen == "Advanced SMC":
        signal = advanced_smc_signal(symbol)
        chart_df = signal[5].get("df_5m") if isinstance(signal[5], dict) else df
        result = payload(pair, tf, "Advanced SMC", signal, chart_df, 6, 7)
        details = signal[5] if isinstance(signal[5], dict) else {}
        risk = abs(signal[2] - signal[4]) if signal[2] is not None and signal[4] is not None else 0
        result.update({"details": metrics(("HTF bias", str(details.get("htf_bias", "—")).upper(), "gold"),
                                           ("Daily open", details.get("daily_open"), ""),
                                           ("Risk / reward", f"1:{abs(signal[3] - signal[2]) / risk:.1f}" if risk else "—", "")),
                       "checklist": [{"label": "HTF trend confirmed", "passed": details.get("htf_bias") not in (None, "neutral")},
                                     {"label": "Fair value gap present", "passed": bool(details.get("fvgs"))},
                                     {"label": "Order block present", "passed": bool(details.get("obs"))}]})
    elif chosen == "CRT — Candle Range Theory":
        signal = crt_signal(symbol)
        result = payload(pair, "1M + 1H", "CRT", signal, signal[6] if len(signal) > 6 else df, 7, 8)
        crt = signal[5] if len(signal) > 5 and isinstance(signal[5], dict) else {}
        if crt:
            result["details"] = metrics(("CRT high", crt.get("high"), "gold"), ("CRT low", crt.get("low"), ""),
                                        ("Midpoint", crt.get("midpoint"), ""), ("Range size", crt.get("range"), ""))
    elif chosen == "Extreme RSI + Bollinger Bands":
        signal = rsi_bb_signal(df); result = payload(pair, tf, "RSI + Bollinger Bands", signal, df, 8, 9, 4, 3)
        if len(signal) > 14:
            result.update({"details": metrics(("Current RSI", signal[10], "gold"), ("BB upper", signal[11], ""),
                                               ("BB lower", signal[12], ""), ("200 EMA", signal[14], "")),
                           "targets": [signal[4], signal[5], signal[6], signal[7]]})
    elif chosen == "APA FX":
        signal = apa_fx_signal(df)
        result = payload(pair, tf, "APA FX", signal, df)
        result["checklist"] = [{"label": "Trend identified", "passed": any("structure" in r.lower() or "bias" in r.lower() for r in signal[6])},
                               {"label": "Liquidity swept", "passed": any("sweep" in r.lower() for r in signal[6])},
                               {"label": "Displacement confirmed", "passed": any("displacement" in r.lower() for r in signal[6])},
                               {"label": "Break of structure", "passed": any("bos" in r.lower() for r in signal[6])},
                               {"label": "Fair value gap / order block", "passed": any("fvg" in r.lower() or "order block" in r.lower() for r in signal[6])}]
    elif chosen == "APA Synthetic":
        signal = apa_synthetic_signal(symbol)
        details = signal[5] if isinstance(signal[5], dict) else {}
        chart_df = details.get("df_m1", df)
        result = payload(pair, "M1 + M5 + M15", "APA Synthetic", signal, chart_df, 6, 7)
        result.update({"details": metrics(("M15 trend", str(details.get("m15_trend", "—")).upper(), "gold"),
                                           ("M1 FVG", "Present" if details.get("fvg") else "None", ""),
                                           ("M1 order block", "Present" if details.get("ob") else "None", "")),
                       "checklist": [{"label": "M15 trend confirmed", "passed": details.get("m15_trend") is not None},
                                     {"label": "M5 liquidity swept", "passed": any("sweep" in r.lower() for r in signal[7])},
                                     {"label": "M5 break of structure", "passed": any("bos" in r.lower() for r in signal[7])},
                                     {"label": "M1 FVG / order block", "passed": bool(details.get("fvg") or details.get("ob"))}]})
    else:
        raise HTTPException(400, "Unsupported strategy")
    # Every response, including a "wait" result, keeps the same useful market context.
    result.setdefault("candles", candles_json(df))
    result.setdefault("recent_candles", candles_json(df, 10))
    result.setdefault("current_price", float(df.close.iloc[-1]) if df is not None and not df.empty else None)
    result.setdefault("created_at", datetime.now().isoformat())
    if result.get("trade_type") and result.get("entry") is not None:
        result["trade_id"] = save_analysis(result["pair"], result["timeframe"], result["strategy"],
            result["trade_type"], result["entry"], result["take_profit"], result["stop_loss"], result["score"], result["reasons"])
    return result

@app.post("/api/auth/login")
async def login(data: LoginRequest, response: Response, request: Request) -> dict[str, Any]:
    if data.admin_password is not None:
        if not secrets.compare_digest(data.admin_password, ADMIN_PASSWORD):
            raise HTTPException(401, "Invalid administrator password")
        user = {"id": 0, "username": "Admin", "is_admin": True}
    else:
        ok, user, message = validate_login(data.access_code.strip().upper(), request.client.host if request.client else "unknown")
        if not ok: raise HTTPException(401, message)
    token = secrets.token_urlsafe(32); sessions[token] = user
    response.set_cookie(SESSION_COOKIE, token, httponly=True, samesite="lax", max_age=86400)
    return {"user": user}

@app.post("/api/auth/logout")
async def logout(request: Request, response: Response) -> dict[str, bool]:
    sessions.pop(request.cookies.get(SESSION_COOKIE, ""), None); response.delete_cookie(SESSION_COOKIE); return {"ok": True}
@app.post('/api/payments/access-code')
async def start_access_purchase(data: BuyAccessRequest, request: Request) -> dict[str, str]:
    plan = data.plan.lower()
    if plan not in PLANS:
        raise HTTPException(400, 'Choose Starter, Pro, or Elite.')
    reference = f'pipmcalls-{secrets.token_urlsafe(18)}'
    await run_in_threadpool(create_payment, reference, data.name.strip(), data.email.strip(), plan, PLANS[plan])
    payload = {'tx_ref': reference, 'amount': PLANS[plan], 'currency': os.getenv('FLUTTERWAVE_CURRENCY', 'USD'),
               'redirect_url': str(request.base_url).rstrip('/') + '/?payment=processing',
               'customer': {'email': data.email.strip(), 'name': data.name.strip()},
               'customizations': {'title': 'Pipmcalls access', 'description': f'{plan.title()} monthly plan'}}
    response = await run_in_threadpool(requests.post, 'https://api.flutterwave.com/v3/payments', headers=flutterwave_headers(), json=payload, timeout=20)
    try:
        checkout_url = response.json()['data']['link']
    except (KeyError, ValueError, TypeError):
        raise HTTPException(502, 'Flutterwave could not start checkout. Please try again.')
    if not response.ok:
        raise HTTPException(502, 'Flutterwave could not start checkout. Please try again.')
    audit(None, 'payment_started', reference)
    return {'checkout_url': checkout_url}
@app.post('/api/payments/flutterwave/webhook')
async def flutterwave_webhook(request: Request) -> dict[str, bool]:
    signature = request.headers.get('verif-hash', '')
    webhook_hash = os.getenv('FLUTTERWAVE_WEBHOOK_HASH', '')
    if not webhook_hash or not secrets.compare_digest(signature, webhook_hash):
        raise HTTPException(401, 'Invalid webhook signature')
    body = await request.json()
    data = body.get('data') or {}
    if body.get('event') == 'charge.completed' and data.get('status') == 'successful':
        await run_in_threadpool(verify_and_provision_payment, int(data['id']))
    return {'ok': True}
@app.get("/api/me")
async def me(user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]: return {"user": user}
@app.get("/api/config")
async def config(user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    return {"pairs": list(SYMBOLS), "symbols": SYMBOLS, "timeframes": list(TIMEFRAMES), "strategies": [
        "BOS — Break of Structure", "VWAP + RSI Scalping", "Crash 1000 — Spike Recovery",
        "OLEX — Support & Resistance", "Advanced SMC", "CRT — Candle Range Theory", "Extreme RSI + Bollinger Bands", "APA FX", "APA Synthetic"],
        "report": get_report_data(), "user": user}
@app.post("/api/analyze")
async def analyze(data: AnalyzeRequest, user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    result = await run_in_threadpool(run_analysis, data)
    await run_in_threadpool(audit, user.get('id'), 'analysis_requested', f'{data.pair}|{data.strategy}')
    return result
@app.get("/api/market/price")
async def market_price(pair: str, user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    if pair not in SYMBOLS: raise HTTPException(400, "Unknown pair")
    symbol = await run_in_threadpool(resolve_symbol, pair)
    price = await run_in_threadpool(get_current_price, symbol)
    if price is None: raise HTTPException(502, "Live Deriv price is unavailable")
    return {"pair": pair, "price": price, "checked_at": datetime.now().isoformat()}
@app.get("/api/market/candles")
async def market_candles(pair: str, timeframe: str, user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    if pair not in SYMBOLS or timeframe not in TIMEFRAMES: raise HTTPException(400, "Unknown pair or timeframe")
    symbol = await run_in_threadpool(resolve_symbol, pair)
    df = await run_in_threadpool(run_get_candles, symbol, TIMEFRAMES[timeframe], 100)
    if df is None: raise HTTPException(502, "Live Deriv candles are unavailable")
    return {"pair": pair, "timeframe": timeframe, "candles": candles_json(df),
            "price": float(df.close.iloc[-1]), "checked_at": datetime.now().isoformat()}

@app.websocket("/ws/market/{pair}")
async def live_market(websocket: WebSocket, pair: str) -> None:
    """Authenticated server-side relay of Deriv's streaming tick feed."""
    if pair not in SYMBOLS or not sessions.get(websocket.cookies.get(SESSION_COOKIE, "")):
        await websocket.close(code=1008)
        return
    await websocket.accept()
    if not DERIV_APP_ID:
        await websocket.send_json({"error": "DERIV_APP_ID is not configured."})
        await websocket.close(code=1011)
        return
    try:
        symbol = await resolve_symbol_async(pair) or SYMBOLS[pair]
        async with websockets.connect(f"wss://ws.derivws.com/websockets/v3?app_id={DERIV_APP_ID}", open_timeout=12) as deriv:
            await deriv.send(json.dumps({"ticks": symbol, "subscribe": 1}))
            while True:
                message = json.loads(await deriv.recv())
                if message.get("error"):
                    await websocket.send_json({"error": message["error"].get("message", "Deriv live feed unavailable")})
                    return
                tick = message.get("tick")
                if tick:
                    await websocket.send_json({"price": float(tick["quote"]), "epoch": tick.get("epoch")})
    except (WebSocketDisconnect, asyncio.CancelledError):
        return
    except Exception as exc:
        # Log the real cause server-side so it's visible in the terminal while we
        # debug, but don't leak provider internals to the browser.
        import traceback
        print(f"[live_market] relay for {pair!r} died: {exc!r}")
        traceback.print_exc()
        try:
            await websocket.send_json({"error": f"Server relay error: {exc}"})
        except RuntimeError:
            pass
        try: await websocket.close(code=1011)
        except RuntimeError: pass
@app.get("/api/trades")
async def trades(user: dict[str, Any] = Depends(current_user)) -> list[Any]: return await run_in_threadpool(get_all_trades)
@app.get("/api/report")
async def report(user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]: return await run_in_threadpool(get_report_data)
@app.post("/api/trades/{trade_id}/outcome")
async def outcome(trade_id: int, data: OutcomeRequest, user: dict[str, Any] = Depends(current_user)) -> dict[str, bool]:
    if data.outcome not in {"TP Hit", "SL Hit", "Manual Close"}: raise HTTPException(400, "Invalid outcome")
    await run_in_threadpool(update_outcome, trade_id, data.outcome, data.notes); return {"ok": True}
@app.get("/api/admin/stats")
async def admin_stats(user: dict[str, Any] = Depends(admin_user)) -> dict[str, Any]: return {"stats": get_login_stats(), "users": get_all_users()}
@app.post("/api/admin/users")
async def new_user(data: UserRequest, user: dict[str, Any] = Depends(admin_user)) -> dict[str, Any]:
    code = generate_access_code(); ok, result = create_user(data.username, code, expiry_date=data.expiry_date, notes=data.notes)
    if not ok: raise HTTPException(400, str(result))
    return {"username": data.username, "access_code": code}
@app.patch("/api/admin/users/{user_id}/{active}")
async def set_user(user_id: int, active: bool, user: dict[str, Any] = Depends(admin_user)) -> dict[str, bool]: toggle_user_status(user_id, active); return {"ok": True}
@app.delete("/api/admin/users/{user_id}")
async def remove_user(user_id: int, user: dict[str, Any] = Depends(admin_user)) -> dict[str, bool]: delete_user(user_id); return {"ok": True}
@app.get('/api/marketplace/strategies')
async def marketplace(user: dict[str, Any] = Depends(current_user)) -> list[dict[str, Any]]:
    return await run_in_threadpool(list_marketplace_strategies)
@app.get('/api/trader/dashboard')
async def trader_stats(user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    return await run_in_threadpool(trader_dashboard, user['id'])
@app.post('/api/trader/strategies')
async def submit_strategy(data: MarketplaceStrategyRequest, user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    if user.get('is_admin'):
        raise HTTPException(400, 'Use a trader account to submit a strategy.')
    if data.verified_win_rate < 80:
        raise HTTPException(400, 'A strategy requires at least an 80% verified win rate before review.')
    strategy_id = await run_in_threadpool(create_marketplace_strategy, user['id'], user['username'], data.model_dump())
    return {'id': strategy_id, 'status': 'pending', 'message': 'Submitted for administrator approval.'}
@app.get('/api/admin/strategies')
async def admin_strategies(user: dict[str, Any] = Depends(admin_user)) -> list[dict[str, Any]]:
    return await run_in_threadpool(list_marketplace_strategies, True)
@app.patch('/api/admin/strategies/{strategy_id}/{status}')
async def review_strategy(strategy_id: int, status: str, user: dict[str, Any] = Depends(admin_user)) -> dict[str, bool]:
    if status not in {'approved', 'rejected'}: raise HTTPException(400, 'Invalid review status')
    await run_in_threadpool(set_strategy_status, strategy_id, status, user['id'])
    return {'ok': True}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "app:app", host="127.0.0.1", port=int(os.getenv("PORT", "8000")),
        reload=True,
        # Only watch actual source files. Without this, uvicorn's reloader
        # also watches .venv/.git/__pycache__ and the sqlite trades db —
        # any write to those (e.g. saving a trade) restarts the whole
        # server mid-request, which is what was killing the live WebSocket
        # relay every few seconds.
        reload_includes=["*.py", "static/*"],
        reload_excludes=[".venv/*", ".git/*", "__pycache__/*", "*.db", "*.db-journal", "*.db-wal", "*.db-shm"],
    )
