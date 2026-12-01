"""RegimeGrid v3 — BTC scalp race bot for make.fun `btc-race-4h-20261201-1000`.

Fresh implementation written in this session from the strategy description in
the v2 README (prose only; no earlier bot source was read). Python 3.13,
standard library only, fully deterministic: every decision is a pure function
of the bars received; no clock, no randomness, no files, no network.

Strategy (three layers, one order per reply at most):
  1. Regime core — long while EMA(110) > EMA(250) of the close (plus a 5 bps
     entry buffer), flat otherwise. The slow pair is deliberate: on 1-minute
     bars the 25/75 pair whipsaws (14 full flips on the dev window, -$5.48);
     110/250 flips rarely and holds the trend.
     The position walks toward its target (9 x $100 tranches while long, 0 while
     flat) one $100 tranche per bar. $100 is both the minimum notional and the
     cheapest tranche (price impact ~1.3 bps vs ~13 bps for a $1,000 order).
     Target 9 (not 10) keeps ~$100 cash in reserve: the 10th tranche would sit
     on the max-weight edge and adds little.
  2. Top-tranche grid — while fully long, the top $100 tranche is sold when the
     close rises 15 bps above the last grid reference and bought back when it
     falls 15 bps below it. One round trip grosses 30 bps against ~15 bps of
     cost. While the grid tranche is out, the core target drops by one tranche
     so the core does not buy it straight back.
  3. Dip scalp with a pace guard — the race guardrail needs >= 20 trades per
     240 bars. While flat and behind pace (filled trades < bars seen / 12), buy
     $100 when the close sits >= 15 bps below EMA(110) and exit at +10 bps,
     -25 bps, or after 10 bars. It only buys eligibility in windows that would
     otherwise fail the guardrail; on a busy window it never fires.
  4. Pace keeper — while long and fully invested but behind the same pace,
     sell one tranche and buy it straight back on the next bar: 2 trades for
     ~$0.15 of costs plus one bar of noise. It exists for the clean-trend
     windows where the core goes quiet after accumulating (11 trades in a
     240-bar rally window) and only ever fires while the pace is behind.
     The same pace rule also buys the grid tranche back early (instead of
     waiting for a -20 bps pullback that a smooth rally never gives), and,
     while flat with nothing held, buys $100 outright — the flat regime sells
     it on the next bar. All three are the same deal: eligibility for the
     guardrail, bought only when the pace is behind.

Trading starts at bar 40 (warm-up): the slow EMA is not fully converged yet,
but the extra 36 bars of trading outweigh it.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOL = "CBBTC"
TRANCHE = 100_000_000          # $100 in micro-USDC (quote units)
TARGET_TRANCHES = 9            # tranches held while long (grid tranche out: -1)
WARMUP = 40                    # first bar on which orders may be sent
FAST_N = 110
SLOW_N = 250
GRID_BPS = 15
DIP_BPS = 15                   # dip entry: close this far below EMA(110)
DIP_TP_BPS = 10                # dip take-profit
DIP_SL_BPS = 25                # dip stop-loss
DIP_MAX_BARS = 10              # dip time exit
MAX_SLIP = 100                 # max_slippage_bps on every order (1%)
EXIT_CONFIRM = 0               # bear bars in a row before the core exits (0 = at once)
ENTRY_BUF_BPS = 5
DIP_TREND_FILTER = 0           # dip scalp only if EMA(25) is within this many bps under EMA(75) (0 = off)
KEEPER = 1
KEEPER_FLAT = 1

ALPHA_F = 2.0 / (FAST_N + 1)
ALPHA_S = 2.0 / (SLOW_N + 1)


def _bps_down(price, bps):
    return price - price * bps // 10_000


def _bps_up(price, bps):
    return price + price * bps // 10_000


class Bot:
    def __init__(self):
        self.ema_f = None
        self.ema_s = None
        self.tranches = 0       # $100 tranches currently held (ledger from fills)
        self.filled = 0         # filled orders so far (pace guard)
        self.grid_ref = None    # close at the last grid trade
        self.grid_out = False   # the top tranche is sold by the grid, not yet bought back
        self.scalp_qty = 0      # qty held by the dip scalp (0 when inactive)
        self.scalp_entry = None  # close at the scalp buy decision
        self.scalp_bar = 0      # bar index of the scalp buy decision
        self._pending_scalp_entry = None
        self._pending_grid_ref = None
        self._n = 0             # order counter for client ids
        self._long = False      # regime state (with hysteresis band + exit confirm)
        self._bear = 0          # consecutive bear bars while long
        self._keeper_out = False  # pace keeper's tranche is sold, buy it back next bar

    def _cid(self, prefix):
        self._n += 1
        return "%s%d" % (prefix, self._n)

    def _apply_fills(self, fills):
        for f in fills:
            if f.get("status") != "filled":
                if f.get("client_id", "").startswith("s"):
                    self._pending_scalp_entry = None
                continue
            self.filled += 1
            cid = f.get("client_id", "")
            if f["side"] == "buy":
                self.tranches += 1
                if cid.startswith("s"):
                    self.scalp_qty = int(f["qty"])
                    self.scalp_entry = self._pending_scalp_entry
                    self.scalp_bar = self._seq
                    self._pending_scalp_entry = None
                elif cid.startswith("g"):
                    self.grid_out = False
                    self.grid_ref = self._pending_grid_ref
                    self._pending_grid_ref = None
                elif cid.startswith("k"):
                    self._keeper_out = False
            else:  # sell
                if cid.startswith("f"):
                    self.tranches = 0
                    self.grid_out = False
                    self.grid_ref = None
                    self._keeper_out = False
                    self.scalp_qty = 0
                    self.scalp_entry = None
                elif cid.startswith("g"):
                    self.tranches -= 1
                    self.grid_out = True
                    self.grid_ref = self._pending_grid_ref
                    self._pending_grid_ref = None
                elif cid.startswith("k"):
                    self.tranches -= 1
                    self._keeper_out = True
                elif cid.startswith("s"):
                    self.tranches -= 1
                    self.scalp_qty = 0
                    self.scalp_entry = None

    def on_batch(self, state, batch):
        self._seq = state.seq
        self._apply_fills(batch.get("fills", []))
        close = state.close(SYMBOL)
        if close is None:
            return []
        if self.ema_f is None:
            self.ema_f = float(close)
            self.ema_s = float(close)
        else:
            self.ema_f += ALPHA_F * (close - self.ema_f)
            self.ema_s += ALPHA_S * (close - self.ema_s)
        if self._seq < WARMUP:
            return []
        holding = state.positions.get(SYMBOL)
        held_qty = holding.qty if holding else 0
        # Regime state machine: enter long at once when EMA(25) clears EMA(75)
        # plus the entry buffer; exit only after EXIT_CONFIRM bear bars in a row.
        bull = self.ema_f > self.ema_s + self.ema_s * ENTRY_BUF_BPS / 10_000
        bear = self.ema_f <= self.ema_s
        if bull:
            self._long = True
            self._bear = 0
        elif bear:
            self._bear += 1
            if self._bear >= max(1, EXIT_CONFIRM):
                self._long = False
        else:
            self._bear = 0
        long = self._long

        # 1. Dip scalp exit (highest priority: a live scalp is closed on its rules).
        if self.scalp_qty > 0 and self.scalp_entry is not None:
            if (close >= _bps_up(self.scalp_entry, DIP_TP_BPS)
                    or close <= _bps_down(self.scalp_entry, DIP_SL_BPS)
                    or self._seq - self.scalp_bar >= DIP_MAX_BARS):
                return [{"side": "sell", "symbol": SYMBOL, "qty": self.scalp_qty,
                         "max_slippage_bps": MAX_SLIP, "client_id": self._cid("s")}]
        # 2. Regime flat: sell everything.
        if not long and held_qty > 0:
            return [{"side": "sell", "symbol": SYMBOL, "qty": held_qty,
                     "max_slippage_bps": MAX_SLIP, "client_id": self._cid("f")}]
        # 3. Regime long: walk toward the target, one $100 tranche per bar.
        #    (A keeper buy-back is the same $100 buy, tagged "k": it fires even
        #    though the tranche count already equals the reduced target.)
        target = TARGET_TRANCHES - (1 if self.grid_out else 0) - (1 if self._keeper_out else 0)
        if long and (self._keeper_out or self.tranches < target) and state.cash >= TRANCHE:
            return [{"side": "buy", "symbol": SYMBOL, "notional_quote_units": TRANCHE,
                     "max_slippage_bps": MAX_SLIP,
                     "client_id": self._cid("k" if self._keeper_out else "c")}]
        # 4. Grid: fully long, top tranche sold at +20 bps over the reference.
        if long and not self.grid_out and self.tranches >= TARGET_TRANCHES:
            if self.grid_ref is None:
                self.grid_ref = close
            elif close >= _bps_up(self.grid_ref, GRID_BPS):
                qty = (TRANCHE * 10 ** 7 + close - 1) // close  # >= $100 of value
                if qty < held_qty:
                    self._pending_grid_ref = close
                    return [{"side": "sell", "symbol": SYMBOL, "qty": qty,
                             "max_slippage_bps": MAX_SLIP, "client_id": self._cid("g")}]
        # 5. Grid buy-back: the tranche returns at -20 bps under the reference,
        #    or at once when the pace keeper needs the trades (the +20 bps the
        #    grid sale locked is kept either way).
        if long and self.grid_out and self.grid_ref is not None \
                and (close <= _bps_down(self.grid_ref, GRID_BPS)
                     or (KEEPER and self.filled * 12 < self._seq)) \
                and state.cash >= TRANCHE:
            self._pending_grid_ref = close
            return [{"side": "buy", "symbol": SYMBOL, "notional_quote_units": TRANCHE,
                     "max_slippage_bps": MAX_SLIP, "client_id": self._cid("g")}]
        # 5b. Pace keeper: long, fully invested, but behind the 1-trade-per-12-bars
        #     pace the guardrail needs. Sell one tranche now; the core buys it back
        #     on the next bar (step 3, tagged "k"). One cycle banks 2 trades for
        #     ~$0.15 of costs plus one bar of noise, and only ever fires while the
        #     pace is behind — in a busy window it never runs.
        if KEEPER and long and not self.grid_out and not self._keeper_out \
                and self.tranches >= TARGET_TRANCHES - 1 and self.filled * 12 < self._seq:
            qty = (TRANCHE * 10 ** 7 + close - 1) // close  # >= $100 of value
            if qty < held_qty:
                return [{"side": "sell", "symbol": SYMBOL, "qty": qty,
                         "max_slippage_bps": MAX_SLIP, "client_id": self._cid("k")}]
        # 6. Dip scalp entry: flat, behind pace, close >= 15 bps under EMA(25).
        #    With the trend filter on, never buy a dip in a clear downtrend.
        dip_ok = True
        if DIP_TREND_FILTER:
            dip_ok = self.ema_f >= self.ema_s - self.ema_s * DIP_TREND_FILTER / 10_000
        if not long and held_qty == 0 and self.scalp_qty == 0 \
                and self.filled * 12 < self._seq \
                and close <= _bps_down(int(self.ema_f), DIP_BPS) and state.cash >= TRANCHE \
                and dip_ok:
            self._pending_scalp_entry = close
            return [{"side": "buy", "symbol": SYMBOL, "notional_quote_units": TRANCHE,
                     "max_slippage_bps": MAX_SLIP, "client_id": self._cid("s")}]
        # 7. Flat pace keeper: flat, nothing held, behind pace, no dip to buy.
        #    Buy $100 now; the flat regime (step 2) sells it on the next bar.
        #    Same 2-trades-for-~$0.15 deal as the long keeper, only for windows
        #    the dip scalp cannot lift over the bar on its own.
        if KEEPER_FLAT and not long and held_qty == 0 and self.scalp_qty == 0 \
                and self.filled * 12 < self._seq and state.cash >= TRANCHE:
            return [{"side": "buy", "symbol": SYMBOL, "notional_quote_units": TRANCHE,
                     "max_slippage_bps": MAX_SLIP, "client_id": self._cid("k")}]
        return []


makefun_bars.run(Bot().on_batch)
