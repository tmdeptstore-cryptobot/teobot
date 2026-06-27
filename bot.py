"""
KuCoin PEPE Bot v5.2
"""

import time, logging, hmac, hashlib, base64, uuid, json, csv, os
from datetime import datetime
import requests

API_KEY     = "6a3aa22e60620a00014f452a"
API_SECRET  = "39854a98-89fe-48f9-8862-e238e297e8f7"
API_PASS    = "Arteo19821982arteo@@"

SYMBOL          = "PEPE-USDT"
BUDGET_USDT     = 100
MAKER_FEE       = 0.001
TAKER_FEE       = 0.001
TOTAL_FEE       = MAKER_FEE + TAKER_FEE
DROP_FROM_HIGH  = 0.002
TAKE_PROFIT     = 0.005
STOP_LOSS       = 0.003
HIGH_LOOKBACK   = 12
COOLDOWN_SEC    = 60
BASE_URL        = "https://api.kucoin.com"
TRADES_CSV      = "trades.csv"
SIGNALS_CSV     = "signals.csv"
LOG_FILE        = "bot.log"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
        logging.StreamHandler()
    ]
)
log = logging.getLogger(__name__)

def init_csv(path, header):
    if not os.path.exists(path):
        with open(path, "w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow(header)

def append_csv(path, row):
    with open(path, "a", newline="", encoding="utf-8") as f:
        csv.writer(f).writerow(row)

init_csv(TRADES_CSV, ["id","time","side","price","qty","value","fee","entry","exit","gross","net","pct","min","reason"])
init_csv(SIGNALS_CSV, ["time","price","high","drop","drop_ok","decision"])

def sign(ts, method, endpoint, body=""):
    msg = f"{ts}{method}{endpoint}{body}"
    sig = hmac.new(API_SECRET.encode(), msg.encode(), hashlib.sha256).digest()
    return base64.b64encode(sig).decode()

def hash_passphrase():
    sig = hmac.new(API_SECRET.encode(), API_PASS.encode(), hashlib.sha256).digest()
    return base64.b64encode(sig).decode()

def get_headers(method, endpoint, body=""):
    ts = str(int(time.time() * 1000))
    return {
        "KC-API-KEY":         API_KEY,
        "KC-API-SIGN":        sign(ts, method, endpoint, body),
        "KC-API-TIMESTAMP":   ts,
        "KC-API-PASSPHRASE":  hash_passphrase(),
        "KC-API-KEY-VERSION": "3",
        "Content-Type":       "application/json"
    }

def api_get(endpoint, params=None):
    r = requests.get(BASE_URL + endpoint,
                     headers=get_headers("GET", endpoint),
                     params=params, timeout=10)
    r.raise_for_status()
    return r.json()

def api_post(endpoint, data):
    body = json.dumps(data)
    r = requests.post(BASE_URL + endpoint,
                      headers=get_headers("POST", endpoint, body),
                      data=body, timeout=10)
    r.raise_for_status()
    return r.json()

def get_price():
    r = api_get("/api/v1/market/orderbook/level1?symbol=" + SYMBOL)
    return float(r["data"]["price"])

def get_highs():
    r = api_get("/api/v1/market/candles", {"symbol": SYMBOL, "type": "1min"})
    rows = list(reversed(r["data"]))
    return [float(x[3]) for x in rows][-HIGH_LOOKBACK:]

def get_balance():
    r = api_get("/api/v1/accounts")
    for a in r["data"]:
        if a["currency"] == "USDT" and a["type"] == "trade":
            return float(a["available"])
    return 0.0

def place_order(side, funds=None, size=None):
    p = {
        "clientOid": str(uuid.uuid4()),
        "symbol": SYMBOL,
        "side": side,
        "type": "market"
    }
    if funds:
        p["funds"] = str(round(funds, 4))
    if size:
        p["size"] = str(int(size))
    return api_post("/api/v1/orders", p)


class Bot:
    def __init__(self):
        self.pos         = None
        self.entry_price = None
        self.entry_time  = None
        self.entry_cost  = None
        self.trade_id    = 0
        self.cooldown    = 0
        self.pnl         = 0.0
        self.wins        = 0
        self.losses      = 0

    def buy(self, price):
        usdt  = get_balance()
        spend = min(BUDGET_USDT, usdt * 0.99)
        if spend < 1.0:
            log.warning("Ανεπαρκές USDT")
            return False
        qty  = int(spend / price)
        cost = qty * price
        fee  = cost * MAKER_FEE
        log.info("BUY " + str(qty) + " PEPE @ " + str(round(price, 10)) +
                 " [" + str(round(cost, 4)) + " USDT + fee " + str(round(fee, 4)) + "]")
        place_order("buy", funds=spend)
        self.pos         = qty
        self.entry_price = price
        self.entry_time  = datetime.now()
        self.entry_cost  = cost
        self.trade_id   += 1
        append_csv(TRADES_CSV, [
            self.trade_id, datetime.now().isoformat(),
            "BUY", round(price, 10), qty, round(cost, 4),
            round(fee, 4), round(price, 10), "", "", "", "", "", "SIGNAL"
        ])
        return True

    def sell(self, price, reason):
        if not self.pos:
            return
        qty      = self.pos
        sell_val = qty * price
        gross    = sell_val - self.entry_cost
        net      = gross - self.entry_cost * MAKER_FEE - sell_val * TAKER_FEE
        pct      = net / self.entry_cost * 100
        dur      = (datetime.now() - self.entry_time).total_seconds() / 60
        self.pnl += net
        if net > 0:
            self.wins += 1
        else:
            self.losses += 1
        emoji = "OK" if net > 0 else "XX"
        log.info(emoji + " SELL " + str(qty) + " PEPE @ " + str(round(price, 10)) +
                 " | " + reason + " | NET: " + str(round(net, 4)) +
                 " USDT (" + str(round(pct, 3)) + "%)")
        place_order("sell", size=qty)
        self.trade_id += 1
        append_csv(TRADES_CSV, [
            self.trade_id, datetime.now().isoformat(),
            "SELL", round(price, 10), qty, round(sell_val, 4),
            round(sell_val * TAKER_FEE, 4), round(self.entry_price, 10),
            round(price, 10), round(gross, 4), round(net, 4),
            round(pct, 3), round(dur, 1), reason
        ])
        self.pos         = None
        self.entry_price = None
        self.entry_time  = None
        self.entry_cost  = None
        self.cooldown    = COOLDOWN_SEC

    def run(self):
        log.info("=" * 55)
        log.info("  PEPE Bot v5.2 | " + SYMBOL + " | LIVE")
        log.info("  Budget: " + str(BUDGET_USDT) + " USDT | Fee: " + str(TOTAL_FEE * 100) + "%")
        log.info("  Αγορά: πτώση >" + str(DROP_FROM_HIGH * 100) + "% από high")
        log.info("  TP: +" + str(TAKE_PROFIT * 100) + "% | SL: -" + str(STOP_LOSS * 100) + "%")
        log.info("=" * 55)

        while True:
            try:
                price = get_price()
                highs = get_highs()
                total = self.wins + self.losses
                wr    = str(int(self.wins / total * 100)) + "%" if total else "0"

                if self.cooldown > 0:
                    self.cooldown -= 1
                    time.sleep(1)
                    continue

                if self.pos:
                    chg = (price - self.entry_price) / self.entry_price
                    net_chg = chg - TOTAL_FEE
                    log.info("  ΘΕΣΗ @ " + str(round(self.entry_price, 10)) +
                             " | " + str(round(chg * 100, 3)) + "%" +
                             " | NET: " + str(round(net_chg * 100, 3)) + "%" +
                             " | P&L: " + str(round(self.pnl, 4)))
                    if chg >= TAKE_PROFIT:
                        self.sell(price, "TAKE_PROFIT")
                    elif chg <= -STOP_LOSS:
                        self.sell(price, "STOP_LOSS")
                    time.sleep(10)
                    continue

                if highs:
                    high = max(highs)
                else:
                    high = price

                drop   = (high - price) / high
                buy_ok = drop >= DROP_FROM_HIGH

                log.info("  " + datetime.now().strftime("%H:%M:%S") +
                         " PEPE: " + str(round(price, 10)) +
                         " | High: " + str(round(high, 10)) +
                         " | Drop: " + str(round(drop * 100, 3)) + "%" +
                         " | " + ("BUY!" if buy_ok else "HOLD") +
                         " | P&L: " + str(round(self.pnl, 4)) +
                         " W/L:" + str(self.wins) + "/" + str(self.losses) +
                         "(" + wr + ")")

                append_csv(SIGNALS_CSV, [
                    datetime.now().isoformat(),
                    round(price, 10),
                    round(high, 10),
                    round(drop * 100, 3),
                    buy_ok,
                    "BUY" if buy_ok else "HOLD"
                ])

                if buy_ok:
                    self.buy(price)

            except KeyboardInterrupt:
                log.info("Bot σταματημένο | P&L: " + str(round(self.pnl, 4)) +
                         " | W/L: " + str(self.wins) + "/" + str(self.losses))
                break
            except Exception as e:
                log.error("Σφάλμα: " + str(e))

            time.sleep(10)


if __name__ == "__main__":
    Bot().run()
