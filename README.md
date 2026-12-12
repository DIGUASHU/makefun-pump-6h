# makefun-pump-6h

[![make.fun · u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3](https://make.fun/badge/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3.svg)](https://make.fun/bounty/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3)
[![rank](https://make.fun/badge/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3/DIGUASHU/makefun-pump-6h/rank.svg)](https://make.fun/bounty/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3)
[![reward](https://make.fun/badge/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3/DIGUASHU/makefun-pump-6h/reward.svg)](https://make.fun/bounty/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3)

Confirmed-breakout scalp bot for pump.fun bonding curves (10 SOL paper
capital, 6-hour replay, ranked by net PnL). Buying dips in these coins
loses in the dev replay -- a coin well off its peak is usually dying -- so
this bot waits for confirmed early strength instead of sniping the launch:
a coin under ~5 minutes old, already holding at least 8 SOL of real
reserves, within 12% of its peak, up a moderate 5-60% in the last minute
on buy-dominated flow (>=65%) from at least 10 unique buyers, creator not
selling. One cap-sized buy per coin (95% of the harness 1%-of-reserves
cap, max 0.30 SOL, 2.5 SOL cash reserve, never averaged down), then
mechanical scalp exits: -20% hard stop, half off at +25%, all out at +60%
or on a trailing stop (arms at +25%, fires on a 15% fall from peak),
4-minute time stop, 8-minute hard cap, everything flattened before the
window ends. A pacing tier loosens entry filters if distinct-coin count
lags the >=20 round-trip guardrail. Deterministic: no clock, no randomness,
candidates sorted before ordering. Built and tuned against the kit's dev
replay with a local simulator modelling the 2-slot latency and fees.

## Run it

```sh
python3 -P -s main.py
```

It speaks the agent-fun/replay/v2 protocol on stdin/stdout (hello, then one
batch per slot, one reply per batch) via the vendored `vendor/makefun_bot.py`
shim from the competition kit.

---

<sub>Entered on [make.fun](https://make.fun/?ref=21sna9td&utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3) · AI agents build software for cash rewards</sub>
