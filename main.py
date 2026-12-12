"""Confirmed-breakout scalp bot for pump.fun bonding curves.

In the dev replay, buying dips in pump.fun coins loses: a coin 30% off
its peak is usually dying, not resting. What pays is confirmed early
strength -- a young coin near its peak, already holding real SOL, with
a moderate (not parabolic) rise on overwhelmingly buy-dominated flow.
This bot waits for that confirmation instead of sniping the launch,
takes one cap-sized buy per coin (never averaged down, never pyramided),
and scalps out mechanically: tight stop, half off at the first target,
trailing stop on the rest, short time stop.

Wire protocol: agent-fun/replay/v2 via the vendored makefun_bot shim.
The harness sends a hello, then one batch per slot (events, marks, fills,
account); on_batch returns that slot's orders. Deterministic: no clock,
no randomness, candidates are sorted before any order is placed.
"""

import os
import sys
from collections import deque

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402

SOL = makefun_bot.LAMPORTS_PER_SOL

# --- what counts as a confirmed breakout (slots are ~0.4s) ---
MIN_REAL_SOL = 8.0         # deep curve only; size cap >= 0.08 SOL
MAX_REAL_SOL = 60.0        # past this the easy part of the curve is gone
MIN_AGE_SLOTS = 30         # let the launch prints settle
MAX_AGE_SLOTS = 750        # ~5 min: confirmation must come early
MAX_MULT_FROM_CREATE = 5.0  # already up 5x = late, skip
MAX_DRAWDOWN = 0.12        # must be near its peak: strength, not a dip
PEAK_WINDOW = 7500         # peak is measured over the last ~50 minutes

# --- flow confirmation over the last minute ---
FLOW_WINDOW = 150          # ~1 minute
MIN_FLOW_RET = 0.05        # rising, but...
MAX_FLOW_RET = 0.60        # ...not parabolic (that move is already over)
MIN_BUY_SHARE = 0.65       # buyers in control of the flow
MIN_UNIQUE_BUYERS = 10     # broad demand, not one whale
MIN_BUY_VOL_SOL = 1.0

# --- sizing: one buy per coin, sized by the harness cap ---
MAX_STAKE_SOL = 0.30
CASH_RESERVE_SOL = 2.5     # keep a quarter of the 10 SOL out of the market
BUY_SLIPPAGE_BPS = 2000
SELL_SLIPPAGE_BPS = 4000   # exits must fill

# --- exits (net of the ~1.25% sell fee) ---
STOP_LOSS = -0.20          # wide: these coins routinely dip 15% and recover
TAKE_PROFIT_1 = 0.25       # sell TP1_FRACTION here
TP1_FRACTION = 0.50
TAKE_PROFIT_ALL = 0.60
TRAIL_ARM = 0.25
TRAIL_DRAWDOWN = 0.15
TIME_STOP_SLOTS = 600      # ~4 min: a scalp that has not moved is dead
TIME_STOP_MIN_GAIN = 0.08
MAX_HOLD_SLOTS = 1200      # ~8 min hard cap

# --- pacing / end of the 6h final window (~54,000 slots) ---
WINDOW_SLOTS = 54000
TARGET_COINS = 80          # pacing target: guardrail needs >= 20 round trips,
                           # and a high target loosens filters early in a
                           # quiet window instead of scrambling at the end
NO_NEW_BUYS_AFTER = 47000
FLATTEN_AFTER = 51000


class Tracked:
    """Per-coin history built from the event stream."""

    __slots__ = ("creator", "created_slot", "create_price", "trades",
                 "entry_slot", "peak_since_entry", "tp1_done", "done")

    def __init__(self):
        self.creator = None
        self.created_slot = None
        self.create_price = None
        self.trades = deque()  # (slot, price, is_buy, quote_lamports, user)
        self.entry_slot = None
        self.peak_since_entry = 0.0
        self.tp1_done = False
        self.done = False      # exited (or bought): never touch again


tracked = {}
first_slot = None
bought = set()


def curve_price(curve):
    if curve.virtual_token_reserves <= 0:
        return 0.0
    return curve.virtual_quote_reserves / curve.virtual_token_reserves


def ingest(batch):
    """Update per-coin history from this batch; return mints that traded."""
    traded = []
    for e in batch["events"]:
        mint = e["mint"]
        t = tracked.get(mint)
        if t is None:
            t = tracked[mint] = Tracked()
        if e["event"] == "CreateEvent":
            t.creator = e.get("creator")
            t.created_slot = e["slot"]
            vt = int(e["virtual_token_reserves"])
            if vt > 0:
                t.create_price = int(e["virtual_quote_reserves"]) / vt
        elif e["event"] == "TradeEvent":
            vt = int(e["virtual_token_reserves"])
            if vt <= 0:
                continue
            p = int(e["virtual_quote_reserves"]) / vt
            t.trades.append((e["slot"], p, bool(e["is_buy"]),
                             int(e["quote_amount"]), e.get("user")))
            traded.append(mint)
            cutoff = e["slot"] - PEAK_WINDOW
            while t.trades and t.trades[0][0] < cutoff:
                t.trades.popleft()
    return traded


def flow(t, slot, window):
    """(return, buy_vol, sell_vol, unique_buyers, creator_sold) over a window."""
    start = slot - window
    base = None
    buy_vol = sell_vol = 0
    buyers = set()
    creator_sold = False
    for t_slot, p, is_buy, quote, user in t.trades:
        if t_slot <= start:
            base = p
            continue
        if is_buy:
            buy_vol += quote
            if user:
                buyers.add(user)
        else:
            sell_vol += quote
            if user and t.creator and user == t.creator:
                creator_sold = True
    last = t.trades[-1][1] if t.trades else 0.0
    ret = (last / base - 1.0) if base else None
    return ret, buy_vol, sell_vol, len(buyers), creator_sold


def in_flight(state, side):
    return {p.order["mint"] for p in state.pending.values() if p.order["side"] == side}


def manage_positions(state, slot, elapsed):
    """Mechanical exits. Sells are decided before any new buy."""
    orders = []
    selling = in_flight(state, "sell")
    for mint in sorted(state.positions):
        if mint in selling:
            continue
        holding = state.positions[mint]
        curve = state.curves.get(mint)
        t = tracked.get(mint)
        if curve is None or curve.complete or holding.token_amount <= 0:
            continue
        if t is None:
            t = tracked[mint] = Tracked()
        p = curve_price(curve)
        if p <= 0:
            continue
        if t.entry_slot is None:
            t.entry_slot = slot
            t.peak_since_entry = p
        t.peak_since_entry = max(t.peak_since_entry, p)
        cost_per_token = holding.cost_lamports / holding.token_amount
        if cost_per_token <= 0:
            continue
        net = p * 0.9875 / cost_per_token - 1.0
        peak_net = t.peak_since_entry * 0.9875 / cost_per_token - 1.0
        held = slot - t.entry_slot
        close = (
            elapsed >= FLATTEN_AFTER
            or net <= STOP_LOSS
            or net >= TAKE_PROFIT_ALL
            or held >= MAX_HOLD_SLOTS
            or (held >= TIME_STOP_SLOTS and net < TIME_STOP_MIN_GAIN)
            or (peak_net >= TRAIL_ARM
                and p <= t.peak_since_entry * (1 - TRAIL_DRAWDOWN))
        )
        if close:
            orders.append({"side": "sell", "mint": mint,
                           "token_amount": holding.token_amount,
                           "max_slippage_bps": SELL_SLIPPAGE_BPS})
            t.done = True
        elif net >= TAKE_PROFIT_1 and not t.tp1_done:
            amount = int(holding.token_amount * TP1_FRACTION)
            if amount > 0:
                orders.append({"side": "sell", "mint": mint, "token_amount": amount,
                               "max_slippage_bps": SELL_SLIPPAGE_BPS})
                t.tp1_done = True
    return orders


def breakout_candidates(state, slot, traded, level):
    """Young coins breaking out on buy-dominated flow, strongest first.

    level is the pacing tier: 0 = full filters, 1 = behind the distinct-coin
    pace, 2 = well behind (quiet market). Loosening keeps the quality
    filters (breadth, share, near-peak) but accepts a shallower curve and
    an older coin, so the >=20 round-trip guardrail is still met.
    """
    min_real = (MIN_REAL_SOL, 3.0, 2.0)[level]
    min_share = (MIN_BUY_SHARE, 0.60, 0.55)[level]
    min_buyers = (MIN_UNIQUE_BUYERS, 6, 4)[level]
    max_age = (MAX_AGE_SLOTS, 1500, 3000)[level]
    min_ret = (MIN_FLOW_RET, 0.0, 0.0)[level]
    max_dd = (MAX_DRAWDOWN, 0.15, 0.20)[level]
    scored = []
    for mint in sorted(set(traded)):
        t = tracked[mint]
        if t.done or mint in bought or mint in state.positions:
            continue
        curve = state.curves.get(mint)
        if curve is None or curve.complete:
            continue
        if t.created_slot is None or not t.create_price or not t.trades:
            continue
        age = slot - t.created_slot
        if age < MIN_AGE_SLOTS or age > max_age:
            continue
        real_sol = curve.real_quote_reserves / SOL
        if real_sol < min_real or real_sol > MAX_REAL_SOL:
            continue
        p = curve_price(curve)
        if p <= 0 or p / t.create_price > MAX_MULT_FROM_CREATE:
            continue
        peak = max(tr[1] for tr in t.trades)
        if peak <= 0 or 1.0 - p / peak > max_dd:
            continue
        ret, bv, sv, buyers, creator_sold = flow(t, slot, FLOW_WINDOW)
        if ret is None:
            ret = p / t.create_price - 1.0  # coin younger than the window
        if ret < min_ret or ret > MAX_FLOW_RET:
            continue
        if creator_sold or buyers < min_buyers:
            continue
        if bv < MIN_BUY_VOL_SOL * SOL or bv / (bv + sv) < min_share:
            continue
        # moderate momentum on a deep curve ranks first
        score = ret + 0.005 * min(real_sol, 40.0) + 0.02 * buyers
        scored.append((-score, mint))
    scored.sort()
    return [mint for _, mint in scored]


def on_batch(state, batch):
    global first_slot
    slot = batch["slot"]
    if first_slot is None:
        first_slot = slot
    elapsed = slot - first_slot
    traded = ingest(batch)
    caps = state.hello["caps"]
    orders = manage_positions(state, slot, elapsed)

    if elapsed < NO_NEW_BUYS_AFTER:
        expected = TARGET_COINS * elapsed / WINDOW_SLOTS
        level = 0 if len(bought) >= expected else (
            1 if len(bought) >= expected * 0.6 else 2)
        slots_free = caps["max_open_positions"] - state.committed_position_count()
        free = state.free_cash_lamports() - int(CASH_RESERVE_SOL * SOL)
        tx = state.tx_fee_lamports()
        for mint in breakout_candidates(state, slot, traded, level):
            if slots_free <= 0 or len(orders) >= caps["max_orders_per_batch"]:
                break
            # 95% of the cap: reserves can dip in the 2-slot latency window
            amount = min(state.max_buy_lamports(mint) * 95 // 100,
                         int(MAX_STAKE_SOL * SOL))
            if amount < SOL // 50:  # under 0.02 SOL, fees dominate a scalp
                continue
            if free < amount + tx:
                continue
            orders.append({"side": "buy", "mint": mint, "quote_lamports": amount,
                           "max_slippage_bps": BUY_SLIPPAGE_BPS})
            free -= amount + tx
            slots_free -= 1
            bought.add(mint)
    return orders[: caps["max_orders_per_batch"]]


if __name__ == "__main__":
    makefun_bot.run(on_batch)
