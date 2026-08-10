import asyncio
import json
import os

import websockets
from dotenv import load_dotenv

load_dotenv()
TOKEN = os.getenv("DERIV_API_TOKEN")
APP_ID = os.getenv("DERIV_APP_ID")

SYMBOL_MAP = {
    "Crash 1000": "CRASH1000",
    "Crash 500": "CRASH500",
    "Boom 1000": "BOOM1000",
    "Boom 500": "BOOM500",
    "Volatility 75": "R_75",
    "Volatility 25": "R_25",
    "Volatility 100": "R_100",
    "Volatility 50 (1s)": "1HZ50V",
    "Volatility 75 (1s)": "1HZ75V",
    "Volatility 100 (1s)": "1HZ100V",
    "Volatility 25 (1s)": "1HZ25V",
    "EUR/USD": "frxEURUSD",
    "XAU/USD (Gold)": "frxXAUUSD",
    "USD/CHF": "frxUSDCHF",
}


async def authorize(ws):
    await ws.send(json.dumps({"authorize": TOKEN}))
    response = await ws.recv()
    data = json.loads(response)
    if "error" in data:
        return False, data["error"]["message"]
    return True, data.get("authorize", {}).get("balance", 0)


async def get_balance(ws):
    await ws.send(json.dumps({"balance": 1, "subscribe": 0}))
    response = await ws.recv()
    data = json.loads(response)
    return round(data.get("balance", {}).get("balance", 0), 2)


async def place_single_trade(symbol_name, trade_type, stake):
    """Place one trade and wait for result."""
    symbol = SYMBOL_MAP.get(symbol_name, "CRASH1000")
    contract_type = "CALL" if trade_type == "BUY" else "PUT"
    if not APP_ID:
        return {"success": False, "error": "DERIV_APP_ID is not configured.", "balance": 0, "profit": 0}
    url = f"wss://ws.binaryws.com/websockets/v3?app_id={APP_ID}"

    try:
        async with websockets.connect(url, open_timeout=15) as ws:
            ok, balance = await authorize(ws)
            if not ok:
                return {
                    "success": False,
                    "error": f"Auth failed: {balance}",
                    "balance": 0,
                    "profit": 0,
                }

            starting_balance = await get_balance(ws)

            await ws.send(json.dumps({
                "buy": 1,
                "price": stake,
                "parameters": {
                    "amount": stake,
                    "basis": "stake",
                    "contract_type": contract_type,
                    "currency": "USD",
                    "duration": 1,
                    "duration_unit": "m",
                    "symbol": symbol,
                },
            }))

            response = await ws.recv()
            data = json.loads(response)

            if "error" in data:
                return {
                    "success": False,
                    "error": data["error"]["message"],
                    "balance": starting_balance,
                    "profit": 0,
                }

            contract_id = data.get("buy", {}).get("contract_id")
            buy_price = data.get("buy", {}).get("buy_price", stake)

            if not contract_id:
                return {
                    "success": False,
                    "error": "No contract ID received",
                    "balance": starting_balance,
                    "profit": 0,
                }

            await asyncio.sleep(65)

            await ws.send(json.dumps({
                "proposal_open_contract": 1,
                "contract_id": contract_id,
                "subscribe": 0,
            }))

            result_response = await ws.recv()
            result_data = json.loads(result_response)
            contract = result_data.get("proposal_open_contract", {})

            profit = round(contract.get("profit", 0), 2)
            status = contract.get("status", "unknown")
            payout = round(contract.get("payout", 0), 2)
            ending_balance = await get_balance(ws)

            return {
                "success": True,
                "contract_id": contract_id,
                "profit": profit,
                "payout": payout,
                "status": status,
                "buy_price": buy_price,
                "starting_balance": starting_balance,
                "ending_balance": ending_balance,
                "won": profit > 0,
            }

    except Exception as e:
        return {
            "success": False,
            "error": str(e),
            "balance": 0,
            "profit": 0,
        }


def run_single_trade(symbol_name, trade_type, stake):
    """Synchronous wrapper for API callers."""
    return asyncio.run(place_single_trade(symbol_name, trade_type, stake))
