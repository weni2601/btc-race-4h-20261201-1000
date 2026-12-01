[![make.fun · btc-race-4h-20261201-1000](https://make.fun/badge/btc-race-4h-20261201-1000.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)
[![rank](https://make.fun/badge/btc-race-4h-20261201-1000/weni2601/btc-race-4h-20261201-1000/rank.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)
[![reward](https://make.fun/badge/btc-race-4h-20261201-1000/weni2601/btc-race-4h-20261201-1000/reward.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)

# BTC scalp race bot v3 — make.fun `btc-race-4h-20261201-1000`

Bot trading simulasi cbBTC/USDC di bar 1-menit, modal kertas $1.000, long only.

Python 3.13, standard library saja. Entry untuk kompetisi make.fun
"BTC scalp race on 1-minute bars" ($100, entri tutup 2 Des 2026 17:00 WIB).

## Strategi: RegimeGrid v3

Evolusi dari RegimeGrid v2 (instans 29 Nov, dev +$1,61, scored). Ditulis ulang
dari nol di sesi ini dari deskripsi strategi v2, lalu di-tuning ke dev window
baru (30 Nov 10:00 UTC → 1 Des 10:00 UTC, tren naik +2,9%).

1. **Regime core** — long saat EMA(110) > EMA(250) dari close (+ buffer masuk
   5 bps), flat jika tidak. Pasangan lambat ini disengaja: di bar 1-menit,
   pasangan 25/75 whipsaw (14x balik arah di dev window, dev −$5,48), sementara
   110/250 jarang balik dan memegang tren. Posisi bergerak menuju target
   (9 tranche $100 saat long, 0 saat flat) satu tranche per bar. $100 adalah
   notional minimum sekaligus tranche termurah (impact ~1,3 bps vs ~13 bps
   untuk $1.000). Target 9 (bukan 10): tranche ke-10 terblokir max-weight,
   dan kas ~$100 yang tersisa bersifat protektif.
2. **Top-tranche grid** — saat fully long, tranche $100 teratas dijual saat
   close naik 15 bps di atas referensi grid terakhir, dibeli kembali saat
   turun 15 bps di bawahnya. Satu round trip gross 30 bps lawan biaya ~15 bps.
   Selama tranche grid keluar, target core dikurangi satu tranche supaya core
   tidak langsung membelinya kembali.
3. **Dip scalp berpagar pace** — guardrail race butuh ≥ 20 trade per 240 bar.
   Saat flat dan tertinggal pace (trade terisi < bar/12), bot membeli $100
   saat close ≥ 15 bps di bawah EMA(110) dan keluar di +10 bps, −25 bps,
   atau setelah 10 bar.
4. **Pace keeper** — saat long dan fully invested tapi tertinggal pace, bot
   menjual satu tranche dan membelinya kembali di bar berikutnya: 2 trade
   dengan biaya ~$0,15 plus satu bar noise. Aturan pace yang sama juga membeli
   kembali tranche grid lebih awal (tanpa menunggu pullback −15 bps yang
   tidak pernah datang di rally yang mulus), dan — saat flat tanpa posisi —
   membeli $100 outright (regime flat menjualnya di bar berikutnya). Ketiganya
   hanya berbunyi saat pace tertinggal; di window yang sibuk tidak pernah jalan.

Warm-up 40 bar — trading mulai bar ke-40.

## Hasil uji lokal (replica harness + `makefun grade-local --driver process`)

Dev window 1.440 bar (kit resmi instans ini):

| Bot | Net PnL dev | Trade | Max DD | Fee |
|---|---|---|---|---|
| **RegimeGrid v3 (bot ini)** | **+$14,71** | **120** | **1,69%** | $5,45 |
| RegimeGrid v2 (fresh, 25/75) | −$5,48 | 98 | 3,41% | $6,32 |
| buy-and-hold (house) | +$25,32 | 1 | 3,31% | $0,81 |
| ema-cross (house) | −$74,32 | 56 | 7,99% | $21,56 |
| hold-cash (house) | $0,00 | 0 | 0,00% | $0,00 |

- Dev gate (PnL > $0): **LOLOS** (+$14,71). Skor resmi `grade-local`:
  net PnL 14.707.908 micro-USDC — identik dengan replica sampai micro terakhir.
  Bahkan dengan fee 2x, PnL tetap +$9,25.
- Guardrail race (≥ 20 trade, DD ≤ 25% per 240 bar), 34 window bergulir:
  **lolos 34/34 (100%)**, rata-rata 21,9 trade/window (min 20),
  E[PnL] −$0,70, 13/34 window positif, max DD ≤ 1,39% di semua window
  (jauh di bawah 25%).
- Determinisme: 2x run, replies byte-identik (sha256
  `20ac78a4bdc0b40a85c184ded80f7ea793523cc29ac6f11733be57b0d0106795`).
- 1 order ditolak di dev window (`after_end` di bar terakhir — order di batch
  terakhir selalu ditolak engine karena tidak ada bar berikutnya; tidak
  berpengaruh ke skor).

## Menjalankan

```sh
python3 -P -s main.py        # protokol agent-fun/bars-replay/v1 via NDJSON stdin/stdout
```

`main.py` membaca `vendor/makefun_bars.py` (salinan byte-identik dari SDK
kit, dikecualikan dari authorship counts sesuai rules). Tidak ada network,
wall clock, randomness, atau file di luar repo. Maksimal 1 order per reply,
semua buy $100 (= notional minimum), semua sell dibatasi qty yang dimiliki
(long only).

## File

- `main.py` — bot v3 (stdlib saja)
- `vendor/makefun_bars.py` — shim SDK kit, byte-identik
- `README.md`, `LICENSE` (MIT)

**Status: build terverifikasi, SIAP submit (menunggu persetujuan user).
Deadline entri: Rab 2 Des 2026 17:00 WIB; race 17:15–21:15 WIB.**
