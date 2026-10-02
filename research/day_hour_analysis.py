import sys, io, os
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
import pandas as pd
import numpy as np

# ── Configuracion por asset (parametros de los modulos auto_*.py) ─────────────
# NOTA: close en los parquets es precio raw del asset (ETH=1766-4248, SOL, XRP)
# NO el precio del token de Polymarket. El win condition es "siguiente vela" (15m).
CONFIGS = {
    'ETH': {
        'parquet': 'research/eth_ohlcv_15m.parquet',
        'bb_std': 1.5, 'os': 35, 'ob': 65, 'vol_mult': 1.05,
        'rsi_up_max': 50, 'rsi_dn_min': 55,
        'excl_hours': {22, 1, 19, 3, 13, 16},   # v1.5 filtro
        'excl_days': {1},                          # Martes
        'label': 'ETH v1.6',
    },
    'SOL': {
        'parquet': 'research/sol_ohlcv_15m.parquet',
        'bb_std': 2.0, 'os': 25, 'ob': 75, 'vol_mult': 1.1,
        'rsi_up_max': 50, 'rsi_dn_min': 50,
        'excl_hours': {1, 2, 3, 7, 9, 11},
        'excl_days': set(),
        'label': 'SOL v1.8',
    },
    'XRP': {
        'parquet': 'research/xrp_ohlcv_15m.parquet',
        'bb_std': 2.0, 'os': 25, 'ob': 75, 'vol_mult': 1.1,
        'rsi_up_max': 50, 'rsi_dn_min': 50,
        'excl_hours': {0, 1, 2, 3, 4, 5},
        'excl_days': set(),
        'label': 'XRP v1.7',
    },
}

FEE         = 0.02
WIN_RETURN  = 1 - FEE   # ~$7.84 por $8
LOSS_RETURN = -1.0       # -$8.00
BREAKEVEN   = 51.02      # WR% minimo para EV>0 con fee=2%

DAYS = {0:'Lun', 1:'Mar', 2:'Mie', 3:'Jue', 4:'Vie', 5:'Sab', 6:'Dom'}

def analyze(name, cfg):
    if not os.path.exists(cfg['parquet']):
        print(f"[{name}] no encontrado: {cfg['parquet']}")
        return

    df = pd.read_parquet(cfg['parquet'])

    # Usar columnas pre-calculadas del parquet cuando esten disponibles
    c   = df['close']
    rsi = df['rsi14']
    stk = df['stochrsi_k']
    vol = df['volume']

    # BB recalculada con los params correctos del asset
    ma  = c.rolling(20).mean()
    std = c.rolling(20).std()
    bb_up = ma + cfg['bb_std'] * std
    bb_dn = ma - cfg['bb_std'] * std

    vol_ma = vol.rolling(20).mean()
    vol_ok = vol > vol_ma * cfg['vol_mult']

    sig_up = (c < bb_dn) & (stk < cfg['os']) & (rsi < cfg['rsi_up_max']) & vol_ok
    sig_dn = (c > bb_up) & (stk > cfg['ob']) & (rsi > cfg['rsi_dn_min']) & vol_ok

    df2 = df.copy()
    df2['sig']    = sig_up.map({True:'UP'}).fillna(sig_dn.map({True:'DOWN'}))
    df2 = df2[df2['sig'].notna()].copy()

    next_c = c.shift(-1)
    df2['next_close'] = next_c
    df2['won'] = ((df2['sig'] == 'UP')   & (df2['next_close'] > df2['close'])) | \
                 ((df2['sig'] == 'DOWN') & (df2['next_close'] < df2['close']))
    df2['ev']  = df2['won'].map({True: WIN_RETURN, False: LOSS_RETURN})

    # Usar hour_utc y day_of_week del parquet si existen
    if 'hour_utc' in df2.columns:
        df2['hour'] = df2['hour_utc']
    else:
        df2['hour'] = pd.to_datetime(df2['ts_ms'], unit='ms', utc=True).dt.hour

    if 'day_of_week' in df2.columns:
        df2['dow'] = df2['day_of_week']
    else:
        df2['dow'] = pd.to_datetime(df2['ts_ms'], unit='ms', utc=True).dt.dayofweek

    excl_h = cfg['excl_hours']
    excl_d = cfg['excl_days']

    print(f"\n{'='*76}")
    print(f" {cfg['label']} — ANALISIS DIA x HORA")
    print(f" Total senales (sin filtros): {len(df2)}")
    print(f" Horas excluidas: {sorted(excl_h)}")
    print(f" Dias excluidos:  {[DAYS[d] for d in sorted(excl_d)]}")
    print(f"{'='*76}")

    # ── 1. Resumen por dia ──────────────────────────────────────────────────
    print(f"\n{'DIA':<5} {'EXCL':>5} | {'n_bruto':>7} {'WR_bruto%':>10} | "
          f"{'n_filh':>7} {'WR_filh%':>9} {'EV_filh':>8} | nota")
    print(f"{'─'*76}")

    for d in range(7):
        d_all  = df2[df2['dow'] == d]
        d_filt = d_all[~d_all['hour'].isin(excl_h)]
        n_all  = len(d_all)
        n_filt = len(d_filt)
        wr_all  = d_all['won'].mean()*100  if n_all  > 0 else float('nan')
        wr_filt = d_filt['won'].mean()*100 if n_filt > 0 else float('nan')
        ev_filt = d_filt['ev'].mean()       if n_filt > 0 else float('nan')
        mark    = 'EXC' if d in excl_d else ''
        nota = ''
        if n_filt >= 10:
            if wr_filt < BREAKEVEN:
                nota = '<< EV NEGATIVO'
            elif wr_filt < 53.5:
                nota = '~ debil'
        print(f"{DAYS[d]:<5} {mark:>5} | {n_all:>7} {wr_all:>10.1f} | "
              f"{n_filt:>7} {wr_filt:>9.1f} {ev_filt:>8.4f} | {nota}")

    # ── 2. Hora por hora de Lunes (dow=0) ───────────────────────────────────
    lun = df2[df2['dow'] == 0]
    if len(lun) > 0:
        lun_f = lun[~lun['hour'].isin(excl_h)]
        print(f"\n LUNES (dow=0)  — {len(lun)} senales brutas / {len(lun_f)} con filtro hora")
        print(f" {'H':>3} {'n':>5} {'WR%':>7} {'EV':>8}   {'excl?':>6}  nota")
        for h in range(24):
            hd = lun[lun['hour'] == h]
            if len(hd) == 0: continue
            wr = hd['won'].mean()*100
            ev = hd['ev'].mean()
            excl_m = 'EXC' if h in excl_h else ''
            nota = ''
            if h not in excl_h and len(hd) >= 3:
                if ev < 0:      nota = ' <<< EV NEGATIVO — candidata a excluir'
                elif ev > 0.20: nota = ' +++ buena hora'
            print(f" H{h:02d} {len(hd):>5} {wr:>7.1f} {ev:>8.4f}   {excl_m:>6} {nota}")
        print(f"\n >> Lunes bruto:         n={len(lun):>4}, WR={lun['won'].mean()*100:.1f}%, EV={lun['ev'].mean():.4f}")
        print(f" >> Lunes + filtro_hora: n={len(lun_f):>4}, WR={lun_f['won'].mean()*100:.1f}%, EV={lun_f['ev'].mean():.4f}" if len(lun_f) > 0 else "")
        # Baseline (sin ningun filtro de dia/hora)
        base_wr = df2['won'].mean()*100
        base_ev = df2['ev'].mean()
        print(f" >> Baseline (todo):     n={len(df2):>4}, WR={base_wr:.1f}%, EV={base_ev:.4f}")

    # ── 3. Martes: hay horas rescatables? ───────────────────────────────────
    mar = df2[df2['dow'] == 1]
    if len(mar) > 0:
        mar_f = mar[~mar['hour'].isin(excl_h)]
        print(f"\n MARTES (dow=1, EXCLUIDO) — {len(mar)} senales brutas / {len(mar_f)} con filtro hora")
        if len(mar_f) > 0:
            rescatable = mar_f[mar_f['ev'] > 0]
            print(f" Martes + filtro_hora: WR={mar_f['won'].mean()*100:.1f}%, EV={mar_f['ev'].mean():.4f}")
            # Top horas de martes
            mar_h = mar_f.groupby('hour').agg(n=('won','count'), wr=('won','mean'), ev=('ev','mean'))
            mar_h = mar_h[mar_h['n'] >= 3].sort_values('ev', ascending=False)
            if len(mar_h) > 0:
                print(f" Horas Martes (n>=3), ordenadas por EV:")
                for h, r in mar_h.iterrows():
                    nota = ' RESCATABLE!' if r['ev'] > 0.10 else ''
                    print(f"   H{h:02d}: n={int(r['n'])}, WR={r['wr']*100:.1f}%, EV={r['ev']:.4f}{nota}")

for name, cfg in CONFIGS.items():
    analyze(name, cfg)

print("\nFIN ANALISIS")
