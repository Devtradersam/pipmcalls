import websockets
import asyncio
import json
import re
import time
import pandas as pd
from dotenv import load_dotenv
import os

load_dotenv()
TOKEN = os.getenv("DERIV_API_TOKEN")
DERIV_APP_ID = os.getenv("DERIV_APP_ID")

# Map of pair names to Deriv symbols
SYMBOLS = {
    # Crash indices
    "Crash 1000": os.getenv("DERIV_CRASH_1000_SYMBOL", "CRASH1000"),
    "Crash 500": os.getenv("DERIV_CRASH_500_SYMBOL", "CRASH500"),
    # Boom indices
    "Boom 1000": os.getenv("DERIV_BOOM_1000_SYMBOL", "BOOM1000"),
    "Boom 500": os.getenv("DERIV_BOOM_500_SYMBOL", "BOOM500"),
    # Volatility indices
    "Volatility 75": "R_75",
    "Volatility 25": "R_25",
    "Volatility 100": "R_100",
    # Volatility (1s)
    "Volatility 50 (1s)": "1HZ50V",
    "Volatility 75 (1s)": "1HZ75V",
    "Volatility 100 (1s)": "1HZ100V",
    "Volatility 25 (1s)": "1HZ25V",
    # Forex pairs
    "EUR/USD": "frxEURUSD",
    "XAU/USD (Gold)": "frxXAUUSD",
    "USD/CHF": "frxUSDCHF",
    # Crypto
    "BTC/USD": "cryBTCUSD",
}

# Deriv occasionally renames/retires the underlying codes behind synthetic
# indices like Crash 1000 (this is what causes "Symbol X is invalid" errors
# even though the pair still exists in the app). Instead of trusting the
# static SYMBOLS map forever, we look the current code up from Deriv's own
# active_symbols list and cache it for a while. If the live lookup fails for
# any reason we fall back to the static map so nothing breaks harder.
_SYMBOL_CACHE: dict[str, tuple[str, float]] = {}
_SYMBOL_CACHE_TTL = 6 * 3600  # 6 hours


def _clean(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (value or "").lower())


async def _fetch_active_symbols() -> list[dict]:
    if not DERIV_APP_ID:
        return []
    url = f"wss://ws.derivws.com/websockets/v3?app_id={DERIV_APP_ID}"
    async with websockets.connect(url, open_timeout=10) as ws:
        await ws.send(json.dumps({"active_symbols": "brief", "req_id": 1}))
        for _ in range(5):  # a stray non-matching message shouldn't hang the request
            data = json.loads(await ws.recv())
            if data.get("error"):
                return []
            if "active_symbols" in data:
                return data["active_symbols"] or []
        return []


async def resolve_symbol_async(pair: str) -> str | None:
    fallback = SYMBOLS.get(pair)
    cached = _SYMBOL_CACHE.get(pair)
    now = time.time()
    if cached and now - cached[1] < _SYMBOL_CACHE_TTL:
        return cached[0]

    try:
        active = await _fetch_active_symbols()
    except Exception:
        active = []

    if not active:
        return fallback

    wanted_code = fallback
    wanted_name = _clean(pair)
    match = (
        next((i for i in active if (i.get("symbol") or i.get("underlying_symbol")) == wanted_code), None)
        or next((i for i in active if _clean(i.get("display_name") or i.get("underlying_symbol_name")) == wanted_name), None)
        or next((i for i in active if wanted_name and wanted_name in _clean(i.get("display_name") or i.get("underlying_symbol_name"))), None)
    )
    resolved = (match.get("symbol") or match.get("underlying_symbol")) if match else fallback
    if resolved:
        _SYMBOL_CACHE[pair] = (resolved, now)
    return resolved


def resolve_symbol(pair: str) -> str | None:
    """Sync wrapper for use from threadpool / non-async call sites."""
    try:
        return asyncio.run(resolve_symbol_async(pair))
    except Exception:
        return SYMBOLS.get(pair)


# Map timeframes to seconds
TIMEFRAMES = {
    "1 minute": 60,
    "5 minutes": 300,
    "15 minutes": 900,
    "1 hour": 3600,
    "4 hours": 14400,
}

async def get_candles(symbol, timeframe_seconds, count=200):
    if not DERIV_APP_ID:
        raise RuntimeError("DERIV_APP_ID is not configured")
    url = f"wss://ws.derivws.com/websockets/v3?app_id={DERIV_APP_ID}"
    async with websockets.connect(url) as ws:
        await ws.send(json.dumps({"authorize": TOKEN}))
        await ws.recv()

        await ws.send(json.dumps({
            "ticks_history": symbol,
            "adjust_start_time": 1,
            "count": count,
            "end": "latest",
            "granularity": timeframe_seconds,
            "style": "candles"
        }))

        response = await ws.recv()
        data = json.loads(response)

        if data.get("error"):
            raise RuntimeError(data["error"].get("message", "Deriv candle request failed"))

        candles = data.get("candles", [])
        if not candles:
            return None

        df = pd.DataFrame(candles)
        df['time'] = pd.to_datetime(df['epoch'], unit='s')
        df = df[['time', 'open', 'high', 'low', 'close']].astype(
            {'open': float, 'high': float, 'low': float, 'close': float}
        )
        return df

def run_get_candles(symbol, timeframe_seconds, count=200):
    return asyncio.run(get_candles(symbol, timeframe_seconds, count=count))


def detect_bos(df):
    """
    Detect the most recent Break of Structure
    
    BULLISH BOS: price breaks above a previous swing high
    → we expect price to shoot up, then come back down to BOS
    → SELL entry ABOVE BOS, TP at BOS level
    
    BEARISH BOS: price breaks below a previous swing low  
    → we expect price to shoot down, then come back up to BOS
    → BUY entry BELOW BOS, TP at BOS level
    """
    highs = df['high'].values
    lows = df['low'].values
    close = df['close'].values

    bos_index = None
    bos_price = None
    direction = None
    last_swing = None

    for i in range(len(df) - 1, len(df) - 80, -1):
        # BULLISH BOS — close breaks above previous 10 candle high
        prev_high = max(highs[max(0, i-10):i])
        prev_low = min(lows[max(0, i-10):i])

        if close[i] > prev_high:
            bos_index = i
            bos_price = prev_high
            direction = "bullish"
            # last low before BOS = lowest low in that window
            last_swing = min(lows[max(0, i-10):i])
            break

        # BEARISH BOS — close breaks below previous 10 candle low
        if close[i] < prev_low:
            bos_index = i
            bos_price = prev_low
            direction = "bearish"
            # last high before BOS
            last_swing = max(highs[max(0, i-10):i])
            break

    return bos_index, bos_price, direction, last_swing


def calculate_levels(bos_price, last_swing, direction):
    """
    Apply the 2.6 formula:
    
    BULLISH BOS (SELL trade):
    - Range = BOS to last low
    - Entry distance = Range ÷ 2.6
    - Entry = BOS + entry distance (ABOVE BOS)
    - Take Profit = BOS level
    - Stop Loss = Entry + small buffer (above entry)

    BEARISH BOS (BUY trade):
    - Range = last high to BOS
    - Entry distance = Range ÷ 2.6
    - Entry = BOS - entry distance (BELOW BOS)
    - Take Profit = BOS level
    - Stop Loss = Entry - small buffer (below entry)
    """
    if direction == "bullish":
        # SELL setup
        range_distance = abs(bos_price - last_swing)
        entry_distance = range_distance / 2.6
        entry = bos_price + entry_distance
        take_profit = bos_price
        stop_loss = entry + (entry_distance * 0.2)
        trade_type = "SELL"

    else:
        # BUY setup
        range_distance = abs(last_swing - bos_price)
        entry_distance = range_distance / 2.6
        entry = bos_price - entry_distance
        take_profit = bos_price
        stop_loss = entry - (entry_distance * 0.2)
        trade_type = "BUY"

    return (
        round(entry, 4),
        round(take_profit, 4),
        round(stop_loss, 4),
        round(entry_distance, 4),
        round(range_distance, 4),
        trade_type
    )


def detect_confluence(df, entry, direction):
    """
    Score the trade based on confluence factors:
    - Strong rejection candle near entry
    - Entry near demand/supply zone
    - Rally Base Rally or Drop Base Drop pattern
    - Clean BOS with momentum
    """
    score = 0
    reasons = []

    # Base score — BOS detected
    score += 20
    reasons.append("✅ BOS clearly detected")

    # Check for strong rejection candle near entry (within 0.3%)
    for i in range(len(df) - 50, len(df)):
        candle_range = df['high'].iloc[i] - df['low'].iloc[i]
        body = abs(df['close'].iloc[i] - df['open'].iloc[i])
        wick = candle_range - body

        if abs(df['high'].iloc[i] - entry) / entry < 0.003 or \
           abs(df['low'].iloc[i] - entry) / entry < 0.003:
            if wick > body * 1.5:
                score += 25
                reasons.append("✅ Strong rejection candle at entry zone")
                break

    # Check if entry is near a previous structure level (demand/supply)
    recent_lows = df['low'].tail(100)
    for low in recent_lows:
        if abs(low - entry) / entry < 0.003:
            score += 20
            reasons.append("✅ Entry aligns with demand zone")
            break

    recent_highs = df['high'].tail(100)
    for high in recent_highs:
        if abs(high - entry) / entry < 0.003:
            score += 20
            reasons.append("✅ Entry aligns with supply zone")
            break

    # Rally Base Rally — strong bullish momentum before BOS
    last_10 = df.tail(10)
    bullish_count = sum(
        1 for _, r in last_10.iterrows() if r['close'] > r['open']
    )

    if direction == "bullish" and bullish_count >= 6:
        score += 25
        reasons.append("✅ Rally Base Rally detected — strong bullish momentum")
    elif direction == "bearish" and bullish_count <= 3:
        score += 25
        reasons.append("✅ Drop Base Drop detected — strong bearish momentum")

    # Clean BOS — large candle that broke structure
    last_candle = df.iloc[-1]
    candle_size = abs(last_candle['close'] - last_candle['open'])
    avg_candle = df['close'].sub(df['open']).abs().tail(20).mean()
    if candle_size > avg_candle * 1.5:
        score += 10
        reasons.append("✅ Strong momentum candle confirmed BOS")

    score = min(score, 100)
    return score, reasons


def calculate_vwap(df):
    """Calculate VWAP — Volume Weighted Average Price"""
    # Deriv has no volume so we use typical price rolling mean as VWAP
    df = df.copy()
    df['typical_price'] = (df['high'] + df['low'] + df['close']) / 3
    df['vwap'] = df['typical_price'].rolling(window=20).mean()
    return df


def calculate_rsi(df, period=14):
    """Calculate RSI"""
    df = df.copy()
    delta = df['close'].diff()
    gain = delta.where(delta > 0, 0).rolling(window=period).mean()
    loss = -delta.where(delta < 0, 0).rolling(window=period).mean()
    rs = gain / loss
    df['rsi'] = 100 - (100 / (1 + rs))
    return df


def calculate_atr(df, period=14):
    """Calculate ATR — Average True Range (average candle size)"""
    df = df.copy()
    df['tr'] = (df['high'] - df['low']).abs()
    df['atr'] = df['tr'].rolling(window=period).mean()
    return df


def vwap_rsi_signal(df):
    """
    VWAP + RSI Scalping Strategy:

    BUY signal:
    - Price is above VWAP (bullish bias)
    - RSI is below 35 (oversold — price dipped, about to bounce)
    - Last candle is bullish (close > open)

    SELL signal:
    - Price is below VWAP (bearish bias)
    - RSI is above 65 (overbought — price spiked, about to drop)
    - Last candle is bearish (close < open)

    Entry = current close price
    TP = entry + (ATR * 1.5)
    SL = entry - (ATR * 0.8)
    """
    # Calculate indicators
    df = calculate_vwap(df)
    df = calculate_rsi(df)
    df = calculate_atr(df)

    # Get latest values
    last = df.iloc[-1]
    current_price = last['close']
    vwap = last['vwap']
    rsi = last['rsi']
    atr = last['atr']

    signal = None
    trade_type = None
    entry = round(current_price, 4)
    score = 0
    reasons = []

    # BUY condition
    if current_price > vwap and rsi < 35:
        signal = "bullish"
        trade_type = "BUY"
        tp = round(entry + (atr * 1.5), 4)
        sl = round(entry - (atr * 0.8), 4)
        score += 30
        reasons.append("✅ Price is above VWAP — bullish bias")
        reasons.append(f"✅ RSI is {round(rsi, 1)} — oversold, bounce expected")

    # SELL condition
    elif current_price < vwap and rsi > 65:
        signal = "bearish"
        trade_type = "SELL"
        tp = round(entry - (atr * 1.5), 4)
        sl = round(entry + (atr * 0.8), 4)
        score += 30
        reasons.append("✅ Price is below VWAP — bearish bias")
        reasons.append(f"✅ RSI is {round(rsi, 1)} — overbought, drop expected")

    else:
        return None, None, None, None, None, None, None, None, 0, ["⚠️ No clear VWAP + RSI signal right now"]

    # Extra confluence — last candle confirms direction
    if trade_type == "BUY" and last['close'] > last['open']:
        score += 20
        reasons.append("✅ Last candle is bullish — confirms BUY")
    elif trade_type == "SELL" and last['close'] < last['open']:
        score += 20
        reasons.append("✅ Last candle is bearish — confirms SELL")

    # RSI strength bonus
    if trade_type == "BUY" and rsi < 25:
        score += 20
        reasons.append("✅ RSI extremely oversold — strong bounce signal")
    elif trade_type == "SELL" and rsi > 75:
        score += 20
        reasons.append("✅ RSI extremely overbought — strong drop signal")

    # ATR momentum check
    if atr > df['atr'].tail(20).mean() * 1.2:
        score += 15
        reasons.append("✅ High volatility — good scalping conditions")

    score = min(score, 100)

    return (
        signal,
        trade_type,
        entry,
        tp,
        sl,
        round(vwap, 4),
        round(rsi, 2),
        round(atr, 4),
        score,
        reasons
    )


def get_current_price(symbol):
    """Fetch the current live price for a symbol"""
    import requests
    try:
        response = requests.get(
            f"https://ws.derivws.com/websockets/v3",
            timeout=10
        )
    except:
        pass

    async def _fetch():
        if not DERIV_APP_ID:
            return None
        url = f"wss://ws.derivws.com/websockets/v3?app_id={DERIV_APP_ID}"
        try:
            async with websockets.connect(url, open_timeout=10) as ws:
                await ws.send(json.dumps({"authorize": TOKEN}))
                await ws.recv()
                await ws.send(json.dumps({
                    "ticks_history": symbol,
                    "count": 1,
                    "end": "latest",
                    "granularity": 60,
                    "style": "candles"
                }))
                response = await ws.recv()
                data = json.loads(response)
                candles = data.get("candles", [])
                if candles:
                    return float(candles[-1]['close'])
                return None
        except Exception as e:
            return None

    try:
        return asyncio.run(_fetch())
    except Exception:
        return None


def detect_crash_spike(df):
    """
    Crash 1000 Spike Recovery Strategy for 1m timeframe.
    
    Logic:
    - Detect a recent sharp sell spike (big bearish candle)
    - Calculate safe buy zone below the spike
    - Entry = bottom of spike + safer buffer
    - TP = 50% spike recovery
    - SL = below spike low by 35% of spike size
    """
    
    candles = df.copy()
    candles['body'] = abs(candles['close'] - candles['open'])
    candles['avg_body'] = candles['body'].rolling(window=20).mean()
    
    spike_index = None
    spike_candle = None
    
    # Look for spike in last 10 candles
    # A spike = bearish candle whose body is 3x the average body size
    for i in range(len(candles) - 1, len(candles) - 10, -1):
        candle = candles.iloc[i]
        avg = candles['avg_body'].iloc[i]
        
        is_bearish = candle['close'] < candle['open']
        is_spike = candle['body'] > avg * 3
        
        if is_bearish and is_spike:
            spike_index = i
            spike_candle = candle
            break
    
    if spike_candle is None:
        return None, None, None, None, None, None, 0, ["⚠️ No spike detected recently. Wait for next spike."]

    # Calculate levels
    spike_size = abs(spike_candle['open'] - spike_candle['close'])
    spike_low = spike_candle['low']
    spike_high = spike_candle['open']  # top of spike = where price was before drop

    # Check if price has already started recovering
    current_price = candles['close'].iloc[-1]
    price_recovering = current_price > spike_low

    # Entry = just above the spike low + 15% buffer
    # Wider buffer to avoid getting caught in secondary spike
    entry = round(spike_low + (spike_size * 0.15), 4)

    # TP = only 50% recovery — not full spike
    # Safer because we take profit before full recovery
    # Avoids getting wiped by secondary spikes on the way up
    half_recovery = spike_size * 0.50
    take_profit = round(spike_low + half_recovery, 4)

    # SL = below spike low by 35% of spike size
    # Wider SL to survive secondary spikes
    stop_loss = round(spike_low - (spike_size * 0.35), 4)
    
    # How many candles ago was the spike
    candles_ago = len(candles) - 1 - spike_index
    
    # Confluence scoring
    score = 0
    reasons = []
    
    # Base — spike detected
    score += 30
    reasons.append(f"✅ Crash spike detected {candles_ago} candle(s) ago")
    
    # Spike size score — bigger spike = stronger recovery expected
    if spike_size > candles['avg_body'].iloc[-1] * 5:
        score += 30
        reasons.append("✅ Very large spike — strong recovery expected")
    elif spike_size > candles['avg_body'].iloc[-1] * 3:
        score += 20
        reasons.append("✅ Clear spike — good recovery expected")
    
    # Fresh spike bonus
    if candles_ago <= 2:
        score += 25
        reasons.append("✅ Very fresh spike — best time to enter")
    elif candles_ago <= 5:
        score += 15
        reasons.append("✅ Recent spike — still good entry")
    else:
        score += 5
        reasons.append("⚠️ Spike was a while ago — recovery may already be underway")

    # Recovery already started — price bounced off spike low
    if price_recovering:
        score += 20
        reasons.append("✅ Price already recovering from spike low — good confirmation")
    else:
        reasons.append("⚠️ Price still at spike low — wait for first bounce candle")

    # Spike size warning — very large spikes are riskier
    if spike_size > candles['avg_body'].iloc[-1] * 8:
        score -= 10
        reasons.append("⚠️ Very large spike — higher risk of secondary spike, reduce stake")
    
    # Current price near entry zone
    if abs(current_price - entry) / entry < 0.002:
        score += 15
        reasons.append("✅ Current price is near entry zone — good timing")
    
    score = min(score, 100)
    
    return (
        "bullish",
        "BUY",
        entry,
        take_profit,
        stop_loss,
        spike_candle,
        score,
        reasons
    )


def detect_fvg(df, direction):
    """
    Detect Fair Value Gap (FVG)

    Bullish FVG:
    - Gap between candle 1 high and candle 3 low
    - Candle 3 low > Candle 1 high = gap exists

    Bearish FVG:
    - Gap between candle 1 low and candle 3 high
    - Candle 3 high < Candle 1 low = gap exists
    """
    fvgs = []

    for i in range(2, len(df) - 1):
        c1 = df.iloc[i - 2]
        c3 = df.iloc[i]

        if direction == "bullish":
            if c3['low'] > c1['high']:
                fvgs.append({
                    "top": round(c3['low'], 5),
                    "bottom": round(c1['high'], 5),
                    "index": i,
                    "time": c3['time']
                })
        else:
            if c3['high'] < c1['low']:
                fvgs.append({
                    "top": round(c1['low'], 5),
                    "bottom": round(c3['high'], 5),
                    "index": i,
                    "time": c3['time']
                })

    return fvgs[-3:] if fvgs else []


def detect_order_block(df, direction):
    """
    Detect Order Block

    Bullish OB:
    - Last bearish candle before strong bullish displacement

    Bearish OB:
    - Last bullish candle before strong bearish displacement
    """
    obs = []
    avg_body = df['close'].sub(df['open']).abs().rolling(20).mean()

    for i in range(1, len(df) - 1):
        body = abs(df['close'].iloc[i] - df['open'].iloc[i])
        next_body = abs(df['close'].iloc[i+1] - df['open'].iloc[i+1])
        avg = avg_body.iloc[i]

        if direction == "bullish":
            # Bearish candle followed by strong bullish displacement
            is_bearish = df['close'].iloc[i] < df['open'].iloc[i]
            next_bullish = df['close'].iloc[i+1] > df['open'].iloc[i+1]
            strong_move = next_body > avg * 1.5

            if is_bearish and next_bullish and strong_move:
                obs.append({
                    "top": round(df['open'].iloc[i], 5),
                    "bottom": round(df['close'].iloc[i], 5),
                    "index": i,
                    "time": df['time'].iloc[i]
                })
        else:
            # Bullish candle followed by strong bearish displacement
            is_bullish = df['close'].iloc[i] > df['open'].iloc[i]
            next_bearish = df['close'].iloc[i+1] < df['open'].iloc[i+1]
            strong_move = next_body > avg * 1.5

            if is_bullish and next_bearish and strong_move:
                obs.append({
                    "top": round(df['open'].iloc[i], 5),
                    "bottom": round(df['close'].iloc[i], 5),
                    "index": i,
                    "time": df['time'].iloc[i]
                })

    return obs[-3:] if obs else []


def detect_liquidity_sweep(df, direction):
    """
    Detect if liquidity was recently swept

    Bullish: price swept equal lows or previous day low
    Bearish: price swept equal highs or previous day high
    """
    recent = df.tail(20)
    prev = df.iloc[-21:-1]

    if direction == "bullish":
        prev_low = prev['low'].min()
        current_low = recent['low'].min()
        swept = current_low < prev_low and df['close'].iloc[-1] > prev_low
        sweep_level = round(prev_low, 5)
    else:
        prev_high = prev['high'].max()
        current_high = recent['high'].max()
        swept = current_high > prev_high and df['close'].iloc[-1] < prev_high
        sweep_level = round(prev_high, 5)

    return swept, sweep_level


def detect_mss(df, direction):
    """
    Detect Market Structure Shift (MSS)

    Bullish MSS:
    - Strong bullish candle breaks recent lower high

    Bearish MSS:
    - Strong bearish candle breaks recent higher low
    """
    closes = df['close'].values
    highs = df['high'].values
    lows = df['low'].values
    avg_body = abs(df['close'] - df['open']).rolling(20).mean().iloc[-1]

    if direction == "bullish":
        for i in range(len(df) - 1, len(df) - 20, -1):
            if highs[i] < highs[i-1]:
                lower_high = highs[i]
                last_body = abs(closes[-1] - df['open'].iloc[-1])
                if closes[-1] > lower_high and last_body > avg_body:
                    return True, round(lower_high, 5)
        return False, None
    else:
        for i in range(len(df) - 1, len(df) - 20, -1):
            if lows[i] > lows[i-1]:
                higher_low = lows[i]
                last_body = abs(closes[-1] - df['open'].iloc[-1])
                if closes[-1] < higher_low and last_body > avg_body:
                    return True, round(higher_low, 5)
        return False, None


async def get_htf_bias(symbol, htf_seconds=3600):
    """Get HTF bias from 1H candles"""
    df_htf = await get_candles(symbol, htf_seconds, count=50)
    if df_htf is None:
        return None, None

    closes = df_htf['close'].values
    highs = df_htf['high'].values
    lows = df_htf['low'].values

    # Check HH/HL for bullish or LL/LH for bearish
    last_high = highs[-1]
    prev_high = max(highs[-10:-1])
    last_low = lows[-1]
    prev_low = min(lows[-10:-1])

    daily_open = df_htf['open'].iloc[0]
    current_price = closes[-1]

    if current_price > daily_open and last_high > prev_high:
        return "bullish", round(daily_open, 5)
    elif current_price < daily_open and last_low < prev_low:
        return "bearish", round(daily_open, 5)
    else:
        return "neutral", round(daily_open, 5)


def advanced_smc_signal(symbol):
    """
    Advanced SMC Strategy — full 7 step analysis

    Step 1: HTF Bias (1H)
    Step 2: Market Structure
    Step 3: Liquidity Sweep
    Step 4: MSS confirmation
    Step 5: FVG detection
    Step 6: Order Block detection
    Step 7: Entry calculation
    """
    async def _run():
        # Step 1 — Get HTF bias
        htf_bias, daily_open = await get_htf_bias(symbol)

        if htf_bias is None:
            return None, None, None, None, None, {}, 0, \
                   ["❌ Could not fetch HTF data"]

        # Step 2 — Get entry TF data (5m)
        df_5m = await get_candles(symbol, 300, count=200)
        # Also get 1m for precision
        df_1m = await get_candles(symbol, 60, count=100)

        if df_5m is None or df_1m is None:
            return None, None, None, None, None, {}, 0, \
                   ["❌ Could not fetch entry TF data"]

        score = 0
        reasons = []
        details = {
            "htf_bias": htf_bias,
            "daily_open": daily_open,
            "df_5m": df_5m,
            "df_1m": df_1m
        }

        # HTF bias score
        if htf_bias == "neutral":
            return None, None, None, None, None, details, 0, [
                "⚠️ HTF bias is neutral — no clear direction",
                f"Daily open: {daily_open:,.5f}",
                "Wait for clear bullish or bearish bias on 1H"
            ]

        score += 15
        reasons.append(f"✅ HTF Bias: {htf_bias.upper()} (Daily open: {daily_open:,.5f})")

        direction = htf_bias

        # Step 3 — Liquidity sweep
        swept, sweep_level = detect_liquidity_sweep(df_5m, direction)
        if swept:
            score += 20
            reasons.append(f"✅ Liquidity swept at {sweep_level:,.5f}")
        else:
            reasons.append(f"⚠️ No liquidity sweep yet at {sweep_level:,.5f}")

        # Step 4 — MSS
        mss_confirmed, mss_level = detect_mss(df_1m, direction)
        if mss_confirmed:
            score += 20
            reasons.append(f"✅ MSS confirmed at {mss_level:,.5f}")
        else:
            reasons.append("⚠️ MSS not yet confirmed — wait for structure shift")

        # Step 5 — FVG
        fvgs = detect_fvg(df_1m, direction)
        details['fvgs'] = fvgs
        if fvgs:
            score += 15
            reasons.append(f"✅ FVG detected — {len(fvgs)} gap(s) found")
        else:
            reasons.append("⚠️ No FVG detected yet")

        # Step 6 — Order Block
        obs = detect_order_block(df_1m, direction)
        details['obs'] = obs
        if obs:
            score += 15
            reasons.append(f"✅ Order Block detected — {len(obs)} block(s) found")
        else:
            reasons.append("⚠️ No Order Block detected")

        # Step 7 — Entry calculation
        current_price = df_1m['close'].iloc[-1]
        atr = df_1m['high'].sub(df_1m['low']).rolling(14).mean().iloc[-1]

        # Entry at FVG or OB if available
        if fvgs and mss_confirmed:
            latest_fvg = fvgs[-1]
            if direction == "bullish":
                entry = round((latest_fvg['top'] + latest_fvg['bottom']) / 2, 5)
            else:
                entry = round((latest_fvg['top'] + latest_fvg['bottom']) / 2, 5)
        else:
            entry = round(current_price, 5)

        # SL and TP
        if direction == "bullish":
            trade_type = "BUY"
            sl = round(df_1m['low'].tail(20).min() - atr * 0.2, 5)
            risk = abs(entry - sl)
            tp = round(entry + risk * 3, 5)
        else:
            trade_type = "SELL"
            sl = round(df_1m['high'].tail(20).max() + atr * 0.2, 5)
            risk = abs(entry - sl)
            tp = round(entry - risk * 3, 5)

        # RR check
        rr = abs(tp - entry) / abs(entry - sl) if abs(entry - sl) > 0 else 0
        if rr >= 3:
            score += 15
            reasons.append(f"✅ RR: 1:{round(rr, 1)} — minimum 1:3 met")

        score = min(score, 100)

        return (
            direction,
            trade_type,
            entry,
            tp,
            sl,
            details,
            score,
            reasons
        )

    return asyncio.run(_run())


def detect_support_resistance(df, lookback=100):
    """
    Detect key support and resistance zones from swing highs and lows
    """
    highs = df['high'].values
    lows = df['low'].values
    zones = []

    for i in range(2, min(lookback, len(df) - 2)):
        idx = len(df) - 1 - i

        # Swing high — higher than 2 candles on each side
        if (highs[idx] > highs[idx-1] and highs[idx] > highs[idx-2] and
                highs[idx] > highs[idx+1] and highs[idx] > highs[idx+2]):
            zones.append({"type": "resistance", "price": round(highs[idx], 5),
                          "index": idx})

        # Swing low — lower than 2 candles on each side
        if (lows[idx] < lows[idx-1] and lows[idx] < lows[idx-2] and
                lows[idx] < lows[idx+1] and lows[idx] < lows[idx+2]):
            zones.append({"type": "support", "price": round(lows[idx], 5),
                          "index": idx})

    # Remove duplicate zones that are too close together (within 0.1%)
    filtered = []
    for z in zones:
        too_close = False
        for f in filtered:
            if abs(z['price'] - f['price']) / f['price'] < 0.001:
                too_close = True
                break
        if not too_close:
            filtered.append(z)

    return filtered


def detect_choch(df, direction):
    """
    Detect Change of Character (CHOCH)

    Bullish CHOCH:
    - Price at support
    - Forms higher low
    - Breaks recent lower high

    Bearish CHOCH:
    - Price at resistance
    - Forms lower high
    - Breaks recent higher low
    """
    highs = df['high'].values
    lows = df['low'].values
    closes = df['close'].values

    if direction == "bullish":
        # Look for recent lower high that got broken
        for i in range(len(df) - 1, len(df) - 30, -1):
            # Find a recent lower high
            if highs[i] < highs[i-1] and highs[i] < highs[i-2]:
                lower_high = highs[i]
                # Check if recent close broke above it
                if closes[-1] > lower_high:
                    return True, round(lower_high, 5)
        return False, None

    else:  # bearish
        # Look for recent higher low that got broken
        for i in range(len(df) - 1, len(df) - 30, -1):
            # Find a recent higher low
            if lows[i] > lows[i-1] and lows[i] > lows[i-2]:
                higher_low = lows[i]
                # Check if recent close broke below it
                if closes[-1] < higher_low:
                    return True, round(higher_low, 5)
        return False, None


def olex_mnsr_signal(df):
    """
    OLEX/MNSR Strategy:

    1. Identify key S/R zones
    2. Wait for price to reach zone
    3. Look for CHOCH confirmation
    4. Entry after CHOCH
    5. SL below swing low (buy) or above swing high (sell)
    6. TP at 1:3 RR
    """
    if len(df) < 50:
        return None, None, None, None, None, None, None, 0, \
               ["⚠️ Not enough data"]

    current_price = df['close'].iloc[-1]
    atr = df['high'].sub(df['low']).rolling(14).mean().iloc[-1]

    # Step 1 — Get S/R zones
    zones = detect_support_resistance(df)

    if not zones:
        return None, None, None, None, None, None, None, 0, \
               ["⚠️ No clear S/R zones found"]

    # Step 2 — Check if price is near any zone (within 0.3%)
    near_zone = None
    zone_type = None
    for z in zones:
        distance = abs(current_price - z['price']) / current_price
        if distance < 0.003:
            near_zone = z['price']
            zone_type = z['type']
            break

    if near_zone is None:
        # Find nearest zone for info
        nearest = min(zones, key=lambda z: abs(z['price'] - current_price))
        return None, None, None, None, None, None, zones, 0, [
            f"⚠️ Price not at any key zone yet.",
            f"Nearest zone: {nearest['type'].upper()} at {nearest['price']:,.5f}",
            "Wait for price to reach a zone before entering."
        ]

    # Step 3 — Determine direction based on zone type
    direction = "bullish" if zone_type == "support" else "bearish"

    # Step 4 — Check for CHOCH
    choch_confirmed, choch_level = detect_choch(df, direction)

    score = 0
    reasons = []

    # Base — at S/R zone
    score += 25
    reasons.append(f"✅ Price at key {zone_type.upper()} zone: {near_zone:,.5f}")

    if not choch_confirmed:
        score += 10
        reasons.append("⚠️ CHOCH not yet confirmed — wait for structure break")
        # Still give partial signal for awareness
    else:
        score += 35
        reasons.append(f"✅ CHOCH confirmed — structure broken at {choch_level:,.5f}")

    # Step 5 — Calculate entry, SL, TP
    if direction == "bullish":
        trade_type = "BUY"
        # Conservative entry — wait for retracement
        entry = round(current_price, 5)
        # SL below swing low
        swing_low = df['low'].tail(20).min()
        sl = round(swing_low - (atr * 0.2), 5)
        # TP at 1:3 RR
        risk = abs(entry - sl)
        tp = round(entry + (risk * 3), 5)
    else:
        trade_type = "SELL"
        entry = round(current_price, 5)
        # SL above swing high
        swing_high = df['high'].tail(20).max()
        sl = round(swing_high + (atr * 0.2), 5)
        risk = abs(entry - sl)
        tp = round(entry - (risk * 3), 5)

    # RR confirmation
    rr = abs(tp - entry) / abs(entry - sl) if abs(entry - sl) > 0 else 0
    if rr >= 3:
        score += 20
        reasons.append(f"✅ Risk/Reward ratio: 1:{round(rr, 1)} — meets minimum 1:3")
    else:
        reasons.append(f"⚠️ RR ratio: 1:{round(rr, 1)} — below 1:3 minimum")

    # Liquidity sweep check
    prev_high = df['high'].tail(50).max()
    prev_low = df['low'].tail(50).min()
    if direction == "bullish" and df['low'].iloc[-2] < prev_low:
        score += 20
        reasons.append("✅ Liquidity sweep detected — swept previous lows")
    elif direction == "bearish" and df['high'].iloc[-2] > prev_high:
        score += 20
        reasons.append("✅ Liquidity sweep detected — swept previous highs")

    score = min(score, 100)

    return (
        direction,
        trade_type,
        entry,
        tp,
        sl,
        near_zone,
        zones,
        score,
        reasons
    )


def get_crt_candle(df_htf):
    """
    Get the previous HTF candle range
    Returns the high, low, midpoint of the previous candle
    """
    if len(df_htf) < 2:
        return None

    prev_candle = df_htf.iloc[-2]  # Previous completed candle

    high = round(prev_candle['high'], 5)
    low = round(prev_candle['low'], 5)
    open_price = round(prev_candle['open'], 5)
    close_price = round(prev_candle['close'], 5)
    midpoint = round((high + low) / 2, 5)
    candle_range = round(high - low, 5)

    return {
        "high": high,
        "low": low,
        "open": open_price,
        "close": close_price,
        "midpoint": midpoint,
        "range": candle_range
    }


def detect_crt_sweep(df_ltf, crt_candle):
    """
    Detect if price has swept above the CRT high or below the CRT low

    Bullish sweep: price went below CRT low then came back above
    Bearish sweep: price went above CRT high then came back below
    """
    highs = df_ltf['high'].values
    lows = df_ltf['low'].values
    closes = df_ltf['close'].values
    current_price = closes[-1]

    crt_high = crt_candle['high']
    crt_low = crt_candle['low']

    # Check last 20 candles for sweep
    recent_lows = lows[-20:]
    recent_highs = highs[-20:]

    # Bullish sweep — price went below CRT low but current close is back above
    bullish_sweep = (min(recent_lows) < crt_low and current_price > crt_low)

    # Bearish sweep — price went above CRT high but current close is back below
    bearish_sweep = (max(recent_highs) > crt_high and current_price < crt_high)

    if bullish_sweep:
        swept_level = round(min(recent_lows), 5)
        return "bullish", swept_level
    elif bearish_sweep:
        swept_level = round(max(recent_highs), 5)
        return "bearish", swept_level

    return None, None


def detect_crt_rejection(df_ltf, direction):
    """
    Detect rejection candle after sweep

    Bullish: long lower wick or bullish engulfing
    Bearish: long upper wick or bearish engulfing
    """
    last = df_ltf.iloc[-1]
    prev = df_ltf.iloc[-2]

    body = abs(last['close'] - last['open'])
    lower_wick = last['open'] - last['low'] if last['close'] > last['open'] else last['close'] - last['low']
    upper_wick = last['high'] - last['close'] if last['close'] > last['open'] else last['high'] - last['open']

    if direction == "bullish":
        # Long lower wick
        long_wick = lower_wick > body * 1.5
        # Bullish engulfing
        engulfing = (last['close'] > last['open'] and
                     last['close'] > prev['open'] and
                     last['open'] < prev['close'])
        return long_wick or engulfing

    else:
        # Long upper wick
        long_wick = upper_wick > body * 1.5
        # Bearish engulfing
        engulfing = (last['close'] < last['open'] and
                     last['close'] < prev['open'] and
                     last['open'] > prev['close'])
        return long_wick or engulfing


def crt_signal(symbol):
    """
    CRT — Candle Range Theory Strategy

    Step 1: Get previous 1H candle range (HTF)
    Step 2: Wait for liquidity sweep on 1M (LTF)
    Step 3: Check for rejection candle
    Step 4: Confirm MSS
    Step 5: Check for FVG
    Step 6: Entry at extreme, TP at opposite side
    """
    async def _run():
        # Get HTF candles (1H)
        df_htf = await get_candles(symbol, 3600, count=10)
        # Get LTF candles (1M)
        df_ltf = await get_candles(symbol, 60, count=100)

        if df_htf is None or df_ltf is None:
            return None, None, None, None, None, None, None, 0, \
                   ["❌ Could not fetch data"]

        # Step 1 — Get CRT candle range
        crt_candle = get_crt_candle(df_htf)
        if crt_candle is None:
            return None, None, None, None, None, None, None, 0, \
                   ["❌ Could not identify CRT candle"]

        score = 0
        reasons = []
        current_price = df_ltf['close'].iloc[-1]

        reasons.append(f"📊 CRT Range: High={crt_candle['high']:,.5f} | Low={crt_candle['low']:,.5f}")
        reasons.append(f"📊 Midpoint: {crt_candle['midpoint']:,.5f} | Range: {crt_candle['range']:,.5f} pts")

        # Step 2 — Detect sweep
        sweep_direction, swept_level = detect_crt_sweep(df_ltf, crt_candle)

        if sweep_direction is None:
            # No sweep yet — show the range and wait
            return None, None, None, None, None, crt_candle, df_ltf, 0, [
                "⚠️ No liquidity sweep yet.",
                f"📊 CRT Range: {crt_candle['low']:,.5f} — {crt_candle['high']:,.5f}",
                f"📊 Midpoint: {crt_candle['midpoint']:,.5f}",
                f"👀 Watching for sweep above {crt_candle['high']:,.5f} or below {crt_candle['low']:,.5f}",
                "Wait for price to sweep one side then reject."
            ]

        score += 25
        if sweep_direction == "bullish":
            reasons.append(f"✅ Bullish sweep — price swept below {swept_level:,.5f} and rejected")
        else:
            reasons.append(f"✅ Bearish sweep — price swept above {swept_level:,.5f} and rejected")

        direction = sweep_direction

        # Step 3 — Rejection candle
        rejection = detect_crt_rejection(df_ltf, direction)
        if rejection:
            score += 20
            reasons.append("✅ Rejection candle confirmed after sweep")
        else:
            reasons.append("⚠️ No clear rejection candle yet")

        # Step 4 — MSS confirmation
        mss_confirmed, mss_level = detect_mss(df_ltf, direction)
        if mss_confirmed:
            score += 20
            reasons.append(f"✅ MSS confirmed at {mss_level:,.5f}")
        else:
            reasons.append("⚠️ MSS not yet confirmed")

        # Step 5 — FVG
        fvgs = detect_fvg(df_ltf, direction)
        if fvgs:
            score += 15
            reasons.append(f"✅ FVG detected — {len(fvgs)} gap(s) found")
        else:
            reasons.append("⚠️ No FVG detected")

        # Step 6 — Entry and levels
        atr = df_ltf['high'].sub(df_ltf['low']).rolling(14).mean().iloc[-1]

        if direction == "bullish":
            trade_type = "BUY"
            entry = round(current_price, 5)
            # TP = opposite side of CRT candle (the high)
            tp = crt_candle['high']
            # SL = below swept low
            sl = round(swept_level - (atr * 0.3), 5)
        else:
            trade_type = "SELL"
            entry = round(current_price, 5)
            # TP = opposite side of CRT candle (the low)
            tp = crt_candle['low']
            # SL = above swept high
            sl = round(swept_level + (atr * 0.3), 5)

        # RR check
        risk = abs(entry - sl)
        rr = abs(tp - entry) / risk if risk > 0 else 0
        if rr >= 2:
            score += 20
            reasons.append(f"✅ RR: 1:{round(rr, 1)} — meets minimum 1:2")
        else:
            reasons.append(f"⚠️ RR: 1:{round(rr, 1)} — below minimum 1:2")

        # Midpoint check
        if direction == "bullish" and current_price > crt_candle['midpoint']:
            score += 10
            reasons.append("✅ Price above midpoint — bullish bias confirmed")
        elif direction == "bearish" and current_price < crt_candle['midpoint']:
            score += 10
            reasons.append("✅ Price below midpoint — bearish bias confirmed")

        score = min(score, 100)

        return (
            direction,
            trade_type,
            entry,
            tp,
            sl,
            crt_candle,
            df_ltf,
            score,
            reasons
        )

    return asyncio.run(_run())


def calculate_bollinger_bands(df, period=20, std_dev=2):
    """Calculate Bollinger Bands"""
    df = df.copy()
    df['bb_mid'] = df['close'].rolling(window=period).mean()
    df['bb_std'] = df['close'].rolling(window=period).std()
    df['bb_upper'] = df['bb_mid'] + (df['bb_std'] * std_dev)
    df['bb_lower'] = df['bb_mid'] - (df['bb_std'] * std_dev)
    return df


def calculate_ema(df, period=200):
    """Calculate EMA"""
    df = df.copy()
    df[f'ema_{period}'] = df['close'].ewm(span=period, adjust=False).mean()
    return df


def rsi_bb_signal(df):
    """
    Extreme RSI + Bollinger Bands Strategy

    BUY Setup:
    - RSI below 10 (extremely oversold)
    - Price at or below lower Bollinger Band
    - RSI starting to curve upward
    - Price above 200 EMA (trend filter)

    SELL Setup:
    - RSI above 90 (extremely overbought)
    - Price at or above upper Bollinger Band
    - RSI starting to curve downward
    - Price below 200 EMA (trend filter)

    Multiple TP levels based on RSI:
    - TP1 = RSI 25
    - TP2 = RSI 40
    - TP3 = RSI 60
    - TP4 = RSI 77
    """
    if len(df) < 200:
        return None, None, None, None, None, None, None, None, 0, \
               ["⚠️ Need at least 200 candles for this strategy"]

    # Calculate indicators
    df = calculate_rsi(df, period=14)
    df = calculate_bollinger_bands(df, period=20, std_dev=2)
    df = calculate_ema(df, period=200)

    last = df.iloc[-1]
    prev = df.iloc[-2]
    prev2 = df.iloc[-3]

    current_price = last['close']
    current_rsi = last['rsi']
    prev_rsi = prev['rsi']
    prev2_rsi = prev2['rsi']

    bb_upper = last['bb_upper']
    bb_lower = last['bb_lower']
    bb_mid = last['bb_mid']
    ema_200 = last['ema_200']

    score = 0
    reasons = []

    # Check RSI curve direction
    rsi_curving_up = current_rsi > prev_rsi and prev_rsi < prev2_rsi
    rsi_curving_down = current_rsi < prev_rsi and prev_rsi > prev2_rsi

    signal = None
    trade_type = None

    # BUY conditions
    if current_rsi < 10:
        signal = "bullish"
        trade_type = "BUY"
        score += 30
        reasons.append(f"✅ RSI extremely oversold: {round(current_rsi, 2)}")

        if current_price <= bb_lower:
            score += 25
            reasons.append(f"✅ Price at lower Bollinger Band: {round(bb_lower, 5):,.5f}")
        else:
            reasons.append(f"⚠️ Price above lower BB: {round(bb_lower, 5):,.5f}")

        if rsi_curving_up:
            score += 25
            reasons.append("✅ RSI curving upward — momentum reversing")
        else:
            reasons.append("⚠️ RSI not yet curving up — wait for confirmation")

        if current_price > ema_200:
            score += 20
            reasons.append(f"✅ Price above 200 EMA — bullish trend filter confirmed")
        else:
            reasons.append(f"⚠️ Price below 200 EMA — against trend, trade with caution")

    # SELL conditions
    elif current_rsi > 90:
        signal = "bearish"
        trade_type = "SELL"
        score += 30
        reasons.append(f"✅ RSI extremely overbought: {round(current_rsi, 2)}")

        if current_price >= bb_upper:
            score += 25
            reasons.append(f"✅ Price at upper Bollinger Band: {round(bb_upper, 5):,.5f}")
        else:
            reasons.append(f"⚠️ Price below upper BB: {round(bb_upper, 5):,.5f}")

        if rsi_curving_down:
            score += 25
            reasons.append("✅ RSI curving downward — momentum reversing")
        else:
            reasons.append("⚠️ RSI not yet curving down — wait for confirmation")

        if current_price < ema_200:
            score += 20
            reasons.append(f"✅ Price below 200 EMA — bearish trend filter confirmed")
        else:
            reasons.append(f"⚠️ Price above 200 EMA — against trend, trade with caution")

    else:
        # No signal — show current RSI info
        return None, None, None, None, None, None, \
               round(current_rsi, 2), round(bb_lower, 5), 0, [
            f"⚠️ No extreme RSI signal yet.",
            f"Current RSI: {round(current_rsi, 2)}",
            f"Need RSI below 10 for BUY or above 90 for SELL",
            f"Lower BB: {round(bb_lower, 5):,.5f}",
            f"Upper BB: {round(bb_upper, 5):,.5f}",
            f"200 EMA: {round(ema_200, 5):,.5f}"
        ]

    # Calculate entry and SL
    atr = df['high'].sub(df['low']).rolling(14).mean().iloc[-1]

    if trade_type == "BUY":
        entry = round(current_price, 5)
        sl = round(bb_lower - (atr * 0.5), 5)

        # Multiple TPs based on RSI levels
        # We estimate price levels where RSI will reach target values
        # Using BB bands and midpoint as proxies
        tp1 = round(entry + (atr * 1.0), 5)   # RSI 25
        tp2 = round(entry + (atr * 2.0), 5)   # RSI 40
        tp3 = round(bb_mid, 5)                # RSI 60 — back to midline
        tp4 = round(bb_upper, 5)              # RSI 77 — upper band

    else:
        entry = round(current_price, 5)
        sl = round(bb_upper + (atr * 0.5), 5)

        tp1 = round(entry - (atr * 1.0), 5)   # RSI 77
        tp2 = round(entry - (atr * 2.0), 5)   # RSI 60
        tp3 = round(bb_mid, 5)                # RSI 40 — midline
        tp4 = round(bb_lower, 5)              # RSI 25 — lower band

    score = min(score, 100)

    return (
        signal,
        trade_type,
        entry,
        sl,
        tp1, tp2, tp3, tp4,
        score,
        reasons,
        round(current_rsi, 2),
        round(bb_upper, 5),
        round(bb_lower, 5),
        round(bb_mid, 5),
        round(ema_200, 5),
        df
    )

# Default strategy parameters — these get overridden by AI improvements
DEFAULT_STRATEGY_PARAMS = {
    "BOS": {
        "bos_lookback": 10,
        "bos_window": 80,
        "min_confluence_score": 60,
        "entry_buffer": 0.2,
        "sl_buffer": 0.2,
        "rejection_wick_ratio": 1.5,
        "zone_proximity": 0.003,
        "rbr_candle_count": 6,
        "momentum_multiplier": 1.5
    },
    "VWAP": {
        "vwap_period": 20,
        "rsi_period": 14,
        "rsi_oversold": 35,
        "rsi_overbought": 65,
        "rsi_extreme_oversold": 25,
        "rsi_extreme_overbought": 75,
        "atr_tp_multiplier": 1.5,
        "atr_sl_multiplier": 0.8,
        "min_confluence_score": 60
    },
    "Crash": {
        "spike_multiplier": 3.0,
        "entry_buffer": 0.15,
        "tp_percentage": 0.50,
        "sl_buffer": 0.35,
        "recovery_confirmation": True,
        "large_spike_threshold": 8.0,
        "min_confluence_score": 60
    },
    "OLEX": {
        "swing_lookback": 100,
        "zone_proximity": 0.003,
        "choch_lookback": 30,
        "rr_minimum": 3.0,
        "liquidity_lookback": 50,
        "atr_sl_buffer": 0.2,
        "min_confluence_score": 60
    },
    "SMC": {
        "htf_seconds": 3600,
        "ltf_seconds": 300,
        "entry_seconds": 60,
        "liquidity_lookback": 20,
        "mss_lookback": 20,
        "rr_minimum": 3.0,
        "momentum_threshold": 1.0,
        "min_confluence_score": 65
    },
    "CRT": {
        "htf_seconds": 3600,
        "entry_seconds": 60,
        "sweep_lookback": 20,
        "wick_ratio": 1.5,
        "rr_minimum": 2.0,
        "atr_sl_buffer": 0.3,
        "min_confluence_score": 60
    },
    "RSI_BB": {
        "rsi_period": 14,
        "bb_period": 20,
        "bb_std": 2,
        "ema_period": 200,
        "rsi_buy_threshold": 10,
        "rsi_sell_threshold": 90,
        "atr_sl_buffer": 0.5,
        "tp1_multiplier": 1.0,
        "tp2_multiplier": 2.0,
        "min_confluence_score": 60
    }
}


def get_strategy_params(strategy_name):
    """
    Get strategy parameters — uses AI improved version if available,
    falls back to defaults
    """
    try:
        from database import get_active_strategy_params
        saved_params = get_active_strategy_params(strategy_name)
        if saved_params:
            # Merge with defaults to ensure all keys exist
            defaults = DEFAULT_STRATEGY_PARAMS.get(strategy_name, {})
            merged = {**defaults, **saved_params}
            return merged
    except:
        pass
    return DEFAULT_STRATEGY_PARAMS.get(strategy_name, {})

# ─────────────────────────────────────────
# APA FX — Advanced Price Action (Forex)
# ─────────────────────────────────────────
def apa_fx_signal(df):
    """
    APA FX — Advanced Price Action for Forex
    
    Flow: HTF Trend → Liquidity Sweep → Displacement → BOS → FVG/OB Retracement → Entry
    
    Buy:  HH+HL structure → sweep low → bullish displacement → BOS up → retrace to FVG/OB → BUY
    Sell: LL+LH structure → sweep high → bearish displacement → BOS down → retrace to FVG/OB → SELL
    
    SL: beyond swept level (tight)
    TP: next liquidity pool (1:4+ RR)
    """
    if len(df) < 50:
        return None, None, None, None, None, 0, ["⚠️ Not enough data"]

    highs = df['high'].values
    lows = df['low'].values
    closes = df['close'].values
    opens = df['open'].values
    current_price = closes[-1]

    atr = df['high'].sub(df['low']).rolling(14).mean().iloc[-1]
    avg_body = abs(df['close'] - df['open']).rolling(20).mean().iloc[-1]

    score = 0
    reasons = []

    # Step 1 — Market Structure (last 30 candles)
    window = 30
    recent_highs = highs[-window:]
    recent_lows = lows[-window:]

    # Find swing highs and lows
    swing_highs = []
    swing_lows = []
    for i in range(2, len(recent_highs) - 2):
        if recent_highs[i] > recent_highs[i-1] and recent_highs[i] > recent_highs[i-2] and \
           recent_highs[i] > recent_highs[i+1] and recent_highs[i] > recent_highs[i+2]:
            swing_highs.append(recent_highs[i])
        if recent_lows[i] < recent_lows[i-1] and recent_lows[i] < recent_lows[i-2] and \
           recent_lows[i] < recent_lows[i+1] and recent_lows[i] < recent_lows[i+2]:
            swing_lows.append(recent_lows[i])

    # Determine structure
    htf_trend = None
    if len(swing_highs) >= 2 and len(swing_lows) >= 2:
        hh = swing_highs[-1] > swing_highs[-2]
        hl = swing_lows[-1] > swing_lows[-2]
        ll = swing_lows[-1] < swing_lows[-2]
        lh = swing_highs[-1] < swing_highs[-2]

        if hh and hl:
            htf_trend = "bullish"
            score += 15
            reasons.append("✅ Bullish structure: HH + HL confirmed")
        elif ll and lh:
            htf_trend = "bearish"
            score += 15
            reasons.append("✅ Bearish structure: LL + LH confirmed")

    if htf_trend is None:
        # Fallback — use EMA direction
        ema_20 = df['close'].ewm(span=20).mean().iloc[-1]
        ema_50 = df['close'].ewm(span=50).mean().iloc[-1]
        if ema_20 > ema_50:
            htf_trend = "bullish"
            score += 10
            reasons.append("✅ Bullish bias: EMA20 above EMA50")
        else:
            htf_trend = "bearish"
            score += 10
            reasons.append("✅ Bearish bias: EMA20 below EMA50")

    # Step 2 — Liquidity Sweep
    prev_low = min(lows[-20:-3])
    prev_high = max(highs[-20:-3])
    swept_level = None

    if htf_trend == "bullish":
        recent_min = min(lows[-5:])
        if recent_min < prev_low and current_price > prev_low:
            swept_level = round(recent_min, 5)
            score += 25
            reasons.append(f"✅ Liquidity sweep below {swept_level:,.5f} — stops triggered, smart money in")
        else:
            reasons.append(f"⚠️ Watching for sweep below {round(prev_low, 5):,.5f}")
            return None, None, None, None, None, score, reasons
    else:
        recent_max = max(highs[-5:])
        if recent_max > prev_high and current_price < prev_high:
            swept_level = round(recent_max, 5)
            score += 25
            reasons.append(f"✅ Liquidity sweep above {swept_level:,.5f} — stops triggered, smart money distributed")
        else:
            reasons.append(f"⚠️ Watching for sweep above {round(prev_high, 5):,.5f}")
            return None, None, None, None, None, score, reasons

    # Step 3 — Displacement candle
    last_body = abs(closes[-1] - opens[-1])
    prev_body = abs(closes[-2] - opens[-2])
    strong_displacement = last_body > avg_body * 2.0

    if htf_trend == "bullish":
        bullish_disp = closes[-1] > opens[-1] and strong_displacement
        if bullish_disp:
            score += 20
            reasons.append("✅ Bullish displacement candle — strong momentum confirmed")
        else:
            reasons.append("⚠️ Waiting for strong bullish displacement candle")
    else:
        bearish_disp = closes[-1] < opens[-1] and strong_displacement
        if bearish_disp:
            score += 20
            reasons.append("✅ Bearish displacement candle — strong momentum confirmed")
        else:
            reasons.append("⚠️ Waiting for strong bearish displacement candle")

    # Step 4 — BOS confirmation
    bos_confirmed = False
    if htf_trend == "bullish":
        recent_lower_high = max(highs[-15:-3])
        if closes[-1] > recent_lower_high:
            bos_confirmed = True
            score += 20
            reasons.append(f"✅ BOS confirmed — broke above {round(recent_lower_high, 5):,.5f}")
        else:
            reasons.append(f"⚠️ BOS pending — need close above {round(recent_lower_high, 5):,.5f}")
    else:
        recent_higher_low = min(lows[-15:-3])
        if closes[-1] < recent_higher_low:
            bos_confirmed = True
            score += 20
            reasons.append(f"✅ BOS confirmed — broke below {round(recent_higher_low, 5):,.5f}")
        else:
            reasons.append(f"⚠️ BOS pending — need close below {round(recent_higher_low, 5):,.5f}")

    # Step 5 — FVG detection
    fvg_zone = None
    for i in range(len(df) - 4, max(len(df) - 20, 2), -1):
        c1_high = df['high'].iloc[i - 2]
        c1_low = df['low'].iloc[i - 2]
        c3_high = df['high'].iloc[i]
        c3_low = df['low'].iloc[i]

        if htf_trend == "bullish" and c3_low > c1_high:
            fvg_zone = {
                "bottom": round(c1_high, 5),
                "top": round(c3_low, 5),
                "mid": round((c1_high + c3_low) / 2, 5)
            }
            score += 10
            reasons.append(f"✅ Bullish FVG: {fvg_zone['bottom']:,.5f} — {fvg_zone['top']:,.5f}")
            break
        elif htf_trend == "bearish" and c3_high < c1_low:
            fvg_zone = {
                "bottom": round(c3_high, 5),
                "top": round(c1_low, 5),
                "mid": round((c3_high + c1_low) / 2, 5)
            }
            score += 10
            reasons.append(f"✅ Bearish FVG: {fvg_zone['bottom']:,.5f} — {fvg_zone['top']:,.5f}")
            break

    if fvg_zone is None:
        reasons.append("⚠️ No FVG detected — entering at current price")

    # Step 6 — Order Block
    ob_zone = None
    for i in range(len(df) - 3, max(len(df) - 15, 1), -1):
        curr_close = df['close'].iloc[i]
        curr_open = df['open'].iloc[i]
        next_close = df['close'].iloc[i + 1]
        next_open = df['open'].iloc[i + 1]
        next_body = abs(next_close - next_open)

        if htf_trend == "bullish":
            # Last bearish candle before bullish displacement
            if curr_close < curr_open and next_close > next_open and \
               next_body > avg_body * 1.5:
                ob_zone = {
                    "bottom": round(min(curr_close, curr_open), 5),
                    "top": round(max(curr_close, curr_open), 5)
                }
                score += 10
                reasons.append(f"✅ Bullish Order Block: {ob_zone['bottom']:,.5f} — {ob_zone['top']:,.5f}")
                break
        else:
            # Last bullish candle before bearish displacement
            if curr_close > curr_open and next_close < next_open and \
               next_body > avg_body * 1.5:
                ob_zone = {
                    "bottom": round(min(curr_close, curr_open), 5),
                    "top": round(max(curr_close, curr_open), 5)
                }
                score += 10
                reasons.append(f"✅ Bearish Order Block: {ob_zone['bottom']:,.5f} — {ob_zone['top']:,.5f}")
                break

    # Step 7 — Entry levels
    if htf_trend == "bullish":
        trade_type = "BUY"
        if fvg_zone:
            entry = round(fvg_zone['mid'], 5)
        elif ob_zone:
            entry = round((ob_zone['top'] + ob_zone['bottom']) / 2, 5)
        else:
            entry = round(current_price, 5)

        sl = round(swept_level - (atr * 0.15), 5)
        risk = abs(entry - sl)
        tp = round(entry + (risk * 4.0), 5)

    else:
        trade_type = "SELL"
        if fvg_zone:
            entry = round(fvg_zone['mid'], 5)
        elif ob_zone:
            entry = round((ob_zone['top'] + ob_zone['bottom']) / 2, 5)
        else:
            entry = round(current_price, 5)

        sl = round(swept_level + (atr * 0.15), 5)
        risk = abs(entry - sl)
        tp = round(entry - (risk * 4.0), 5)

    rr = abs(tp - entry) / risk if risk > 0 else 0
    if rr >= 3:
        reasons.append(f"✅ RR: 1:{round(rr, 1)} — excellent")
    else:
        reasons.append(f"⚠️ RR: 1:{round(rr, 1)} — below minimum 1:3")

    checklist_passed = sum([
        htf_trend is not None,
        swept_level is not None,
        strong_displacement,
        bos_confirmed,
        fvg_zone is not None or ob_zone is not None,
        rr >= 3
    ])

    if checklist_passed >= 5:
        reasons.append(f"🎯 APA A+ Setup — {checklist_passed}/6 checklist passed")
    elif checklist_passed >= 3:
        reasons.append(f"⚠️ APA B Setup — {checklist_passed}/6 checklist passed")

    score = min(score, 100)
    direction = htf_trend

    return direction, trade_type, entry, tp, sl, score, reasons


# ─────────────────────────────────────────
# APA SYNTHETIC — APA for Deriv Synthetics
# ─────────────────────────────────────────
def apa_synthetic_signal(symbol):
    """
    APA Synthetic — Multi-timeframe APA for Deriv Synthetic Indices

    M15 = Direction/Bias
    M5  = Setup (liquidity sweep + BOS)
    M1  = Entry (retracement into FVG/OB)

    Flow: M15 Trend → M5 Sweep → M5 BOS → M1 FVG/OB Retracement → Entry
    SL: beyond M1 sweep low/high (very tight)
    TP: next liquidity pool (1:5+ RR)
    """
    async def _run():
        # Fetch all three timeframes
        df_m15 = await get_candles(symbol, 900, count=100)   # 15M
        df_m5 = await get_candles(symbol, 300, count=100)    # 5M
        df_m1 = await get_candles(symbol, 60, count=100)     # 1M

        if df_m15 is None or df_m5 is None or df_m1 is None:
            return None, None, None, None, None, None, 0, \
                   ["❌ Could not fetch multi-timeframe data"]

        score = 0
        reasons = []
        details = {
            "df_m15": df_m15,
            "df_m5": df_m5,
            "df_m1": df_m1
        }

        atr_m1 = df_m1['high'].sub(df_m1['low']).rolling(14).mean().iloc[-1]
        avg_body_m1 = abs(df_m1['close'] - df_m1['open']).rolling(20).mean().iloc[-1]

        # ── STEP 1: M15 DIRECTION ──
        m15_highs = df_m15['high'].values
        m15_lows = df_m15['low'].values
        m15_closes = df_m15['close'].values

        # Find M15 swing structure
        m15_swing_highs = []
        m15_swing_lows = []
        for i in range(2, len(df_m15) - 2):
            if m15_highs[i] > m15_highs[i-1] and m15_highs[i] > m15_highs[i-2] and \
               m15_highs[i] > m15_highs[i+1] and m15_highs[i] > m15_highs[i+2]:
                m15_swing_highs.append(m15_highs[i])
            if m15_lows[i] < m15_lows[i-1] and m15_lows[i] < m15_lows[i-2] and \
               m15_lows[i] < m15_lows[i+1] and m15_lows[i] < m15_lows[i+2]:
                m15_swing_lows.append(m15_lows[i])

        m15_trend = None
        if len(m15_swing_highs) >= 2 and len(m15_swing_lows) >= 2:
            hh = m15_swing_highs[-1] > m15_swing_highs[-2]
            hl = m15_swing_lows[-1] > m15_swing_lows[-2]
            ll = m15_swing_lows[-1] < m15_swing_lows[-2]
            lh = m15_swing_highs[-1] < m15_swing_highs[-2]

            if hh and hl:
                m15_trend = "bullish"
                score += 15
                reasons.append("✅ M15 Bullish: HH + HL structure confirmed")
            elif ll and lh:
                m15_trend = "bearish"
                score += 15
                reasons.append("✅ M15 Bearish: LL + LH structure confirmed")

        if m15_trend is None:
            ema20 = df_m15['close'].ewm(span=20).mean().iloc[-1]
            ema50 = df_m15['close'].ewm(span=50).mean().iloc[-1]
            m15_trend = "bullish" if ema20 > ema50 else "bearish"
            score += 8
            reasons.append(f"✅ M15 {m15_trend.upper()} bias from EMA")

        details["m15_trend"] = m15_trend

        # ── STEP 2: M5 LIQUIDITY SWEEP ──
        m5_lows = df_m5['low'].values
        m5_highs = df_m5['high'].values
        m5_closes = df_m5['close'].values
        m5_current = m5_closes[-1]

        m5_prev_low = min(m5_lows[-20:-3])
        m5_prev_high = max(m5_highs[-20:-3])
        swept_level = None

        if m15_trend == "bullish":
            recent_min = min(m5_lows[-5:])
            if recent_min < m5_prev_low and m5_current > m5_prev_low:
                swept_level = round(recent_min, 5)
                score += 20
                reasons.append(f"✅ M5 Liquidity sweep below {swept_level:,.5f}")
            else:
                reasons.append(f"⚠️ M5 watching for sweep below {round(m5_prev_low, 5):,.5f}")
                return None, None, None, None, None, details, score, reasons
        else:
            recent_max = max(m5_highs[-5:])
            if recent_max > m5_prev_high and m5_current < m5_prev_high:
                swept_level = round(recent_max, 5)
                score += 20
                reasons.append(f"✅ M5 Liquidity sweep above {swept_level:,.5f}")
            else:
                reasons.append(f"⚠️ M5 watching for sweep above {round(m5_prev_high, 5):,.5f}")
                return None, None, None, None, None, details, score, reasons

        # ── STEP 3: M5 DISPLACEMENT ──
        m5_avg_body = abs(df_m5['close'] - df_m5['open']).rolling(20).mean().iloc[-1]
        m5_last_body = abs(m5_closes[-1] - df_m5['open'].values[-1])
        m5_displacement = m5_last_body > m5_avg_body * 2.0

        if m5_displacement:
            score += 15
            reasons.append("✅ M5 Strong displacement candle confirmed")
        else:
            reasons.append("⚠️ M5 displacement weak — proceed with caution")

        # ── STEP 4: M5 BOS ──
        m5_bos = False
        if m15_trend == "bullish":
            m5_prev_resistance = max(m5_highs[-15:-3])
            if m5_closes[-1] > m5_prev_resistance:
                m5_bos = True
                score += 20
                reasons.append(f"✅ M5 BOS confirmed — broke above {round(m5_prev_resistance, 5):,.5f}")
            else:
                reasons.append(f"⚠️ M5 BOS pending above {round(m5_prev_resistance, 5):,.5f}")
        else:
            m5_prev_support = min(m5_lows[-15:-3])
            if m5_closes[-1] < m5_prev_support:
                m5_bos = True
                score += 20
                reasons.append(f"✅ M5 BOS confirmed — broke below {round(m5_prev_support, 5):,.5f}")
            else:
                reasons.append(f"⚠️ M5 BOS pending below {round(m5_prev_support, 5):,.5f}")

        # ── STEP 5: M1 FVG / ORDER BLOCK ──
        m1_highs = df_m1['high'].values
        m1_lows = df_m1['low'].values
        m1_closes = df_m1['close'].values
        m1_opens = df_m1['open'].values
        m1_current = m1_closes[-1]

        fvg_zone = None
        for i in range(len(df_m1) - 4, max(len(df_m1) - 20, 2), -1):
            c1_high = df_m1['high'].iloc[i - 2]
            c1_low = df_m1['low'].iloc[i - 2]
            c3_high = df_m1['high'].iloc[i]
            c3_low = df_m1['low'].iloc[i]

            if m15_trend == "bullish" and c3_low > c1_high:
                fvg_zone = {
                    "bottom": round(c1_high, 5),
                    "top": round(c3_low, 5),
                    "mid": round((c1_high + c3_low) / 2, 5)
                }
                score += 15
                reasons.append(f"✅ M1 Bullish FVG: {fvg_zone['bottom']:,.5f} — {fvg_zone['top']:,.5f}")
                break
            elif m15_trend == "bearish" and c3_high < c1_low:
                fvg_zone = {
                    "bottom": round(c3_high, 5),
                    "top": round(c1_low, 5),
                    "mid": round((c3_high + c1_low) / 2, 5)
                }
                score += 15
                reasons.append(f"✅ M1 Bearish FVG: {fvg_zone['bottom']:,.5f} — {fvg_zone['top']:,.5f}")
                break

        # M1 Order Block
        ob_zone = None
        m1_avg_body = abs(df_m1['close'] - df_m1['open']).rolling(20).mean().iloc[-1]
        for i in range(len(df_m1) - 3, max(len(df_m1) - 15, 1), -1):
            curr_c = df_m1['close'].iloc[i]
            curr_o = df_m1['open'].iloc[i]
            next_c = df_m1['close'].iloc[i + 1]
            next_o = df_m1['open'].iloc[i + 1]
            next_body = abs(next_c - next_o)

            if m15_trend == "bullish" and curr_c < curr_o and \
               next_c > next_o and next_body > m1_avg_body * 1.5:
                ob_zone = {
                    "bottom": round(min(curr_c, curr_o), 5),
                    "top": round(max(curr_c, curr_o), 5)
                }
                score += 10
                reasons.append(f"✅ M1 Bullish OB: {ob_zone['bottom']:,.5f} — {ob_zone['top']:,.5f}")
                break
            elif m15_trend == "bearish" and curr_c > curr_o and \
                 next_c < next_o and next_body > m1_avg_body * 1.5:
                ob_zone = {
                    "bottom": round(min(curr_c, curr_o), 5),
                    "top": round(max(curr_c, curr_o), 5)
                }
                score += 10
                reasons.append(f"✅ M1 Bearish OB: {ob_zone['bottom']:,.5f} — {ob_zone['top']:,.5f}")
                break

        details["fvg"] = fvg_zone
        details["ob"] = ob_zone

        # ── STEP 6: 3-CANDLE ENTRY TRICK ──
        three_candle_entry = False
        if m15_trend == "bullish":
            if m1_closes[-3] > m1_opens[-3] and \
               m1_closes[-2] < m1_opens[-2] and \
               m1_closes[-1] > m1_closes[-2]:
                three_candle_entry = True
                score += 10
                reasons.append("✅ 3-candle entry confirmed: displacement → pullback → confirm")
        else:
            if m1_closes[-3] < m1_opens[-3] and \
               m1_closes[-2] > m1_opens[-2] and \
               m1_closes[-1] < m1_closes[-2]:
                three_candle_entry = True
                score += 10
                reasons.append("✅ 3-candle entry confirmed: displacement → pullback → confirm")

        # ── STEP 7: ENTRY CALCULATION ──
        if m15_trend == "bullish":
            trade_type = "BUY"
            if fvg_zone:
                entry = round(fvg_zone['mid'], 5)
            elif ob_zone:
                entry = round((ob_zone['top'] + ob_zone['bottom']) / 2, 5)
            else:
                entry = round(m1_current, 5)

            m1_swept = min(m1_lows[-5:])
            sl = round(m1_swept - (atr_m1 * 0.1), 5)
            risk = abs(entry - sl)
            tp = round(entry + (risk * 5.0), 5)

        else:
            trade_type = "SELL"
            if fvg_zone:
                entry = round(fvg_zone['mid'], 5)
            elif ob_zone:
                entry = round((ob_zone['top'] + ob_zone['bottom']) / 2, 5)
            else:
                entry = round(m1_current, 5)

            m1_swept = max(m1_highs[-5:])
            sl = round(m1_swept + (atr_m1 * 0.1), 5)
            risk = abs(entry - sl)
            tp = round(entry - (risk * 5.0), 5)

        rr = abs(tp - entry) / risk if risk > 0 else 0
        if rr >= 3:
            reasons.append(f"✅ RR: 1:{round(rr, 1)} — excellent for synthetics")
        else:
            reasons.append(f"⚠️ RR: 1:{round(rr, 1)}")

        checklist = [
            m15_trend is not None,
            swept_level is not None,
            m5_displacement,
            m5_bos,
            fvg_zone is not None or ob_zone is not None,
            three_candle_entry,
            rr >= 3
        ]
        passed = sum(checklist)

        if passed >= 6:
            reasons.append(f"🎯 APA A+ Setup — {passed}/7 conditions met!")
        elif passed >= 4:
            reasons.append(f"⚠️ APA B Setup — {passed}/7 conditions met")
        else:
            reasons.append(f"❌ APA C Setup — {passed}/7 — consider skipping")

        score = min(score, 100)
        direction = m15_trend

        return direction, trade_type, entry, tp, sl, details, score, reasons

    return asyncio.run(_run())