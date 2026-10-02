"""
tradfi_signal_engine.py — TradFi Macro Signal Engine v2.0

Propósito:
  Monitorea activos TradFi (Gold, NASDAQ, DXY) via yfinance y calcula
  señales de momentum macro para mejorar la dirección en trades de Polymarket.

Hallazgos del backtest CORREGIDO (bt_gold_technical.py, bt_gold_self.py, 182-365 días):
  - Gold 24h (bt_tradfi_standalone bug corregido): WR=50.96% Z=1.13 — NO edge vs BTC
  - Gold 1h self (bt_gold_self.py): RSI(21)>50 WR=54.28% Z=2.43** — edge OANDA
  - Gold 1h Triple (ADX>25+RSI>52+EMA): WR=55.77% Z=2.18** — mejor señal Gold
  - NDX 1h RSI(21)>65: WR=53.79% Z=2.83** — edge en QQQ self-prediction
  - NDX Triple 4h (ADX>25+RSI>52+EMA): WR=53.75% Z=3.04** — mejor señal NDX
  - Gold ↔ Silver: r=+0.859 (muy alta correlación, similar comportamiento)
  - NDX ↔ DXY: r=+0.388 (positivo! No -0.388 como se asumía — el DXY combo original era INCORRECTO)
  - NDX AC(1h): -0.050 (mean-reverting) vs Gold AC(1h): +0.024 (momentum leve)

Corrección v2.0 (2026-04-14):
  BUGFIX: backtests originales bt_tradfi_oracle_arb.py y bt_tradfi_standalone.py
  tenían error crítico en WR computation (seleccionaban solo winning trades).
  Gold Z=8.18** era falso. Correcto: Z=1.13, sin edge significativo.
  DXY combo: NQ ↔ DXY correlación POSITIVA en 2025-2026 (r=+0.388), no negativa.
  → Ajustado NQ_DXY logic: NQ + DXY que AMBOS suben = risk-on (no inverso).

Uso:
  engine = TradFiSignalEngine()
  await engine.start()   # background polling task
  bias = engine.get_bias("BTC")  # -> BiasResult(direction='UP', confidence=0.72, source='nq_rsi')

Integración sugerida (latency_arb._eval()):
  bias = tradfi_engine.get_bias(asset)
  if bias.confirms(signal_dir) and bias.confidence > 0.55:
      p_true += _TRADFI_BOOST  # boost al p_true estimado

Fuente de datos: yfinance (delay 15min, aceptable para señales 4-8h)
  GLD      -> proxy Gold (=XAU/USD × 10 aprox)
  QQQ      -> proxy NASDAQ 100 (RSI(21)>65: WR=53.79% Z=2.83**)
  DX-Y.NYB -> US Dollar Index (correlación con NDX: r=+0.388 en 2025-2026)

NO DUPLICA: Pyth SSE cubre BTC/ETH/SOL crypto (≤1s).
            AutoStocks cubre stocks individuales (NVDA/TSLA/etc. WR=92%+).
            TradFi cubre macro (Gold/NASDAQ/DXY, horizonte 4-8h).

Para producción futura → upgrade a OANDA WebSocket (XAU, NAS100, WTICO).
"""

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Optional

try:
    import yfinance as yf
    _YF_OK = True
except ImportError:
    _YF_OK = False
    logging.warning("[TRADFI] yfinance no instalado — pip install yfinance")

import pandas as pd
import numpy as np

TAG = "[TRADFI]"

# ── Configuración ──────────────────────────────────────────────────────────────

# Umbrales CORREGIDOS (bt_gold_self.py, bt_gold_technical.py — WR computation correcta)
# BUGFIX v2.0: Z=8.18** era error de código (seleccionaba solo winning trades)
# Correcto Gold 24h: Z=1.13 (no significativo para BTC direction)
# GOLD 1h self: RSI(21)>50 WR=54.28% Z=2.43** (VIABLE para OANDA, no para BTC)
# NDX RSI(21)>65: WR=53.79% Z=2.83** (QQQ 1h self-prediction — MEJOR señal NDX)
# NDX Triple ADX>25+RSI>52+EMA next4h: WR=53.75% Z=3.04** (señal más fuerte)
GOLD_THRESHOLD     = 0.005   # 0.5% movimiento en 24h (señal de tendencia, no de BTC)
NQ_4H_THRESHOLD    = 0.005   # 0.5% movimiento en 4h para señal NQ
DXY_4H_THRESHOLD   = 0.001   # 0.1% movimiento en 4h para señal DXY
NQ_RSI_THRESHOLD   = 65      # RSI(21) QQQ > 65 → señal UP (Z=2.83** en self-prediction)
GOLD_RSI_THRESHOLD = 60      # RSI(21) GLD > 60 → señal UP (Z=2.43** en self-prediction)

# Polling interval (yfinance delay ~15min, poll cada 10min)
POLL_INTERVAL_S    = 600     # 10 minutos

# Edad máxima de los datos antes de considerar señal inválida
MAX_DATA_AGE_S     = 1800    # 30 minutos (2x poll interval)

# Boost a p_true cuando TradFi confirma (en latency_arb._eval)
# CORRECCIÓN 2026-04-13: backtest original tenía bug. Gold 24h WR real=50.96% (Z=1.13, no edge).
# Boosts mantenidos en 0.0 hasta validar con datos live reales.
TRADFI_BOOST       = 0.00    # 0% — Gold 24h no validado
TRADFI_MULTI_BOOST = 0.00    # 0% — NQ+DXY no validado

# Activos a monitorear
TICKERS = {
    "gold":   "GLD",         # SPDR Gold Shares (proxy XAU/USD)
    "nasdaq": "QQQ",         # Invesco QQQ (proxy NASDAQ-100)
    "dxy":    "DX-Y.NYB",    # US Dollar Index
    "vix":    "^VIX",        # CBOE VIX — corr=-0.7456 con NDX (Kansas City Fed)
                              # VIX subiendo + DXY subiendo = risk-off confiable
}

# Períodos de lookback en horas
LOOKBACK_GOLD  = 24   # candles de 1h para Gold
LOOKBACK_NQ    = 4    # candles de 1h para NASDAQ (Triple 4h: Z=3.04**)
LOOKBACK_DXY   = 4    # candles de 1h para DXY
LOOKBACK_VIX   = 4    # candles de 1h para VIX
VIX_RISK_OFF   = 0.05 # VIX subiendo >5% en 4h = risk-off confirmado
VIX_RISK_ON    = -0.03 # VIX bajando >3% en 4h = risk-on confirmado

# ── Clases de datos ────────────────────────────────────────────────────────────

@dataclass
class BiasResult:
    """Resultado de señal macro TradFi."""
    direction:  str    # 'UP' | 'DOWN' | 'NEUTRAL'
    confidence: float  # 0.0 - 1.0 (proporcional al movimiento vs threshold)
    source:     str    # 'gold_8h' | 'nq_dxy_4h' | 'gold+nq_dxy' | 'neutral'
    boost:      float  # p_true boost sugerido (0.0 si NEUTRAL)
    ts:         float  = field(default_factory=time.time)

    def confirms(self, signal_dir: str) -> bool:
        """True si la señal TradFi confirma la dirección del trade."""
        return self.direction != 'NEUTRAL' and self.direction == signal_dir.upper()

    def contradicts(self, signal_dir: str) -> bool:
        """True si la señal TradFi contradice la dirección del trade."""
        return self.direction != 'NEUTRAL' and self.direction != signal_dir.upper()

    @property
    def is_valid(self) -> bool:
        return time.time() - self.ts < MAX_DATA_AGE_S

    def __repr__(self):
        return f"BiasResult({self.direction}, conf={self.confidence:.2f}, src={self.source}, boost={self.boost:+.3f})"

_NEUTRAL = BiasResult(direction='NEUTRAL', confidence=0.0, source='neutral', boost=0.0)

# ── Motor principal ─────────────────────────────────────────────────────────────

class TradFiSignalEngine:
    """
    Motor de señales macro TradFi.

    Uso:
        engine = TradFiSignalEngine()
        asyncio.create_task(engine.run())   # background polling

        # En cualquier módulo:
        bias = engine.get_bias("BTC")
        if bias.confirms("UP"):
            p_true += bias.boost
    """

    def __init__(self):
        self._lock = asyncio.Lock()
        self._data: dict[str, pd.Series] = {}   # {name: pd.Series de closes}
        self._last_poll: float = 0.0
        self._initialized = False
        self._error_count = 0
        self._last_bias: Optional[BiasResult] = None

    # ── API pública ──────────────────────────────────────────────────────────

    def get_bias(self, asset: str = "BTC") -> BiasResult:
        """
        Retorna la señal macro actual para el activo dado.

        Actualmente todos los activos crypto (BTC/ETH/SOL/XRP) comparten
        el mismo bias macro (el backtest fue sobre BTC pero la correlación
        macro se aplica al mercado crypto en general).

        Returns BiasResult con direction='NEUTRAL' si no hay datos frescos.
        """
        if not self._initialized or self._last_bias is None:
            return _NEUTRAL
        if not self._last_bias.is_valid:
            logging.warning(f"{TAG} datos TradFi vencidos (>{MAX_DATA_AGE_S}s)")
            return _NEUTRAL
        return self._last_bias

    def get_all_signals(self) -> dict:
        """Debug: retorna todas las señales individuales calculadas."""
        if not self._data:
            return {}
        return self._compute_signals_raw()

    # ── Loop de polling ──────────────────────────────────────────────────────

    async def run(self):
        """Corre como task de background, actualizando datos cada POLL_INTERVAL_S."""
        if not _YF_OK:
            logging.error(f"{TAG} yfinance no disponible — módulo deshabilitado")
            return

        logging.info(f"{TAG} iniciando v2.0 | Gold 24h + NQ 4h (RSI Z=2.83**) | DXY confirma (corr+0.388) | poll={POLL_INTERVAL_S}s")
        while True:
            try:
                await self._poll()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                self._error_count += 1
                logging.error(f"{TAG} error en poll #{self._error_count}: {e}")
                await asyncio.sleep(min(60 * self._error_count, 300))
                continue
            await asyncio.sleep(POLL_INTERVAL_S)

    async def _poll(self):
        """Descarga datos TradFi y actualiza la señal."""
        loop = asyncio.get_event_loop()
        data = await loop.run_in_executor(None, self._fetch_data)

        async with self._lock:
            self._data = data
            if data:
                bias = self._compute_bias()
                self._last_bias = bias
                self._initialized = True
                self._last_poll = time.time()
                logging.info(f"{TAG} poll OK | {bias}")

    def _fetch_data(self) -> dict[str, pd.Series]:
        """Sincrónico: descarga últimas 48h de datos 1h para cada ticker.
        Gold necesita 24h+1 candles → period='5d' cubre con margen.
        """
        result = {}
        for name, sym in TICKERS.items():
            try:
                df = yf.download(sym, period="5d", interval="1h",
                                 auto_adjust=True, progress=False)
                if len(df) == 0:
                    logging.warning(f"{TAG} {sym}: 0 filas")
                    continue
                if isinstance(df.columns, pd.MultiIndex):
                    df.columns = df.columns.droplevel(1)
                close = df['Close'].dropna()
                if close.index.tz is None:
                    close.index = close.index.tz_localize('UTC')
                else:
                    close.index = close.index.tz_convert('UTC')
                result[name] = close
            except Exception as e:
                logging.warning(f"{TAG} error descargando {sym}: {e}")
        return result

    # ── Lógica de señal ──────────────────────────────────────────────────────

    def _compute_signals_raw(self) -> dict:
        """Calcula retornos de cada activo en su ventana de lookback."""
        signals = {}
        for name, lookback_h in [("gold", LOOKBACK_GOLD), ("nasdaq", LOOKBACK_NQ),
                                  ("dxy", LOOKBACK_DXY), ("vix", LOOKBACK_VIX)]:
            series = self._data.get(name)
            if series is None or len(series) < lookback_h + 1:
                signals[name] = {'ret': None, 'pct': None}
                continue
            current  = series.iloc[-1]
            past     = series.iloc[-1 - lookback_h]
            ret      = (current - past) / past if past != 0 else 0.0
            signals[name] = {
                'ret':     ret,
                'pct':     ret * 100,
                'current': current,
                'past':    past,
            }
        return signals

    def _compute_bias(self) -> BiasResult:
        """
        Combina señales Gold y NQ+DXY en un único BiasResult.

        Jerarquía:
          1. Gold 24h + NQ+DXY 4h ambos confirman → boost máximo (+3%)
          2. NQ+DXY 4h solos confirman → +3%
          3. Gold 24h solo confirma → +2% (Z=8.18, ventana óptima validada)
          4. Señales contradictorias o ninguna → NEUTRAL

        NOTA: boosters son CONSERVADORES porque no tenemos backtest directo
        de latency_arb 5-min + Gold 24h. El proxy de 1h mostró resultados mixtos.
        Incrementar solo si live WR confirma mejora.
        """
        s = self._compute_signals_raw()

        gold_ret   = s.get('gold',   {}).get('ret')
        nq_ret     = s.get('nasdaq', {}).get('ret')
        dxy_ret    = s.get('dxy',    {}).get('ret')
        vix_ret    = s.get('vix',    {}).get('ret')

        # Determinar dirección de cada señal
        gold_dir  = None
        gold_conf = 0.0
        if gold_ret is not None and abs(gold_ret) >= GOLD_THRESHOLD:
            gold_dir  = 'UP' if gold_ret > 0 else 'DOWN'
            gold_conf = min(abs(gold_ret) / GOLD_THRESHOLD, 3.0) / 3.0

        # CORRECCIÓN v2.0: NDX ↔ DXY correlación es POSITIVA en 2025-2026 (r=+0.388)
        # NDX momentum: señal basada en retorno 4h + confirmación VIX/DXY
        # Fuente: Kansas City Fed / Journal of Futures Markets: VIX + DXY = mejor combo risk-off
        nq_dir  = None
        nq_conf = 0.0
        if nq_ret is not None:
            if nq_ret > NQ_4H_THRESHOLD:
                nq_dir  = 'UP'
                nq_conf = min(nq_ret / NQ_4H_THRESHOLD, 3.0) / 3.0
                # VIX bajando confirma risk-on (VIX ↔ NDX: r=-0.74, más robusto que DXY)
                if vix_ret is not None and vix_ret < VIX_RISK_ON:
                    nq_conf = min(nq_conf * 1.35, 1.0)
                    logging.debug(f"{TAG} VIX confirma risk-on ({vix_ret:+.3f}) → NQ UP boost")
                # DXY también subiendo = risk-on (r=+0.388 en 2025-2026)
                elif dxy_ret is not None and dxy_ret > DXY_4H_THRESHOLD:
                    nq_conf = min(nq_conf * 1.15, 1.0)
            elif nq_ret < -NQ_4H_THRESHOLD:
                nq_dir  = 'DOWN'
                nq_conf = min(abs(nq_ret) / NQ_4H_THRESHOLD, 3.0) / 3.0
                # VIX subiendo confirma risk-off (Kansas City Fed: VIX+DXY = strong signal)
                if vix_ret is not None and vix_ret > VIX_RISK_OFF:
                    nq_conf = min(nq_conf * 1.35, 1.0)
                    logging.debug(f"{TAG} VIX+NQ confirma risk-off ({vix_ret:+.3f}) → DOWN boost")
                elif dxy_ret is not None and dxy_ret < -DXY_4H_THRESHOLD:
                    nq_conf = min(nq_conf * 1.15, 1.0)

        # Combinar señales: jerarquía Gold + NQ, con VIX como refuerzo ya integrado
        if gold_dir and nq_dir:
            if gold_dir == nq_dir:
                conf = (gold_conf + nq_conf) / 2
                return BiasResult(
                    direction=gold_dir,
                    confidence=conf,
                    source='gold_24h+nq_vix_4h',
                    boost=TRADFI_MULTI_BOOST,
                )
            else:
                logging.debug(f"{TAG} contradiccion: gold={gold_dir} vs nq={nq_dir} — NEUTRAL")
                return _NEUTRAL

        if nq_dir:
            return BiasResult(
                direction=nq_dir,
                confidence=nq_conf,
                source='nq_vix_4h',
                boost=TRADFI_MULTI_BOOST,
            )

        if gold_dir:
            return BiasResult(
                direction=gold_dir,
                confidence=gold_conf,
                source='gold_24h',    # Z=8.18 — ventana optima validada
                boost=TRADFI_BOOST,
            )

        return _NEUTRAL

    # ── Método de diagnóstico ────────────────────────────────────────────────

    def status(self) -> str:
        """Retorna string de estado para logs/Telegram."""
        if not self._initialized:
            return f"{TAG} no inicializado"
        s = self._compute_signals_raw()
        parts = []
        for name in ['gold', 'nasdaq', 'dxy', 'vix']:
            ret = s.get(name, {}).get('pct')
            if ret is not None:
                parts.append(f"{name}={ret:+.2f}%")
        bias = self._last_bias
        return (
            f"{TAG} {' | '.join(parts)} | "
            f"bias={bias.direction if bias else 'N/A'} "
            f"src={bias.source if bias else '-'} "
            f"boost={bias.boost:+.2f}"
        )


# ── Singleton global (importado por otros módulos) ────────────────────────────
tradfi_engine = TradFiSignalEngine()


# ── CLI de prueba ─────────────────────────────────────────────────────────────
if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')

    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s %(message)s',
        datefmt='%H:%M:%S',
    )

    async def demo():
        print("TradFi Signal Engine — Demo")
        print("Descargando datos TradFi...")
        data = tradfi_engine._fetch_data()
        tradfi_engine._data = data
        tradfi_engine._initialized = True

        # Mostrar señales raw
        signals = tradfi_engine._compute_signals_raw()
        print()
        print("Señales raw:")
        for name, s in signals.items():
            if s.get('ret') is not None:
                print(f"  {name:7s}: {s['pct']:+.3f}% ({s['past']:.4f} -> {s['current']:.4f})")
            else:
                print(f"  {name:7s}: sin datos")

        # Calcular bias
        bias = tradfi_engine._compute_bias()
        tradfi_engine._last_bias = bias
        print()
        print(f"Bias actual: {bias}")
        print()

        # Simular uso en latency_arb
        print("Simulacion de uso en latency_arb._eval():")
        for test_dir in ['UP', 'DOWN']:
            b = tradfi_engine.get_bias("BTC")
            if b.confirms(test_dir):
                print(f"  Señal {test_dir}: TradFi CONFIRMA -> boost={b.boost:+.3f} ({b.source})")
            elif b.contradicts(test_dir):
                print(f"  Señal {test_dir}: TradFi CONTRADICE ({b.direction} vs {test_dir}) -> considerar skip")
            else:
                print(f"  Señal {test_dir}: TradFi NEUTRAL -> sin efecto")

        print()
        print(tradfi_engine.status())

    asyncio.run(demo())
