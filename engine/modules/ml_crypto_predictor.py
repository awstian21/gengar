"""
MLCryptoPredictor — lightweight logistic regression predictor for Polymarket crypto binary markets.

Features:
  - price_ratio: current_crypto_price / market_target_price
  - days_to_expiry: float
  - ask_price: current market ask (market consensus proxy)
  - rsi_14: RSI of underlying asset (BTC or ETH)
  - bb_position: where price sits in BB band (0=lower, 0.5=mid, 1=upper)
  - vol_ratio: current volume / 20-period MA
  - market_volume: total USD volume in Polymarket market (liquidity proxy)

Target: will market resolve YES? (1=YES, 0=NO)

Model: LogisticRegression with C=0.1 (regularised)
Trained on: parquet sample + journal outcomes
Retrained: every 24h or when journal grows by 5 new resolved trades
"""

import asyncio
import json
import logging
import os
import pickle
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

# Parquet directories to search — real schema has maker_amount/taker_amount, not 'price'/'outcome'
PARQUET_DIRS: list[Path] = [
    Path("D:/claude/polybot/research"),   # btc_trades_batch_*.parquet + btc_updown_raw_trades.parquet
    Path("D:/claude/polybot/data"),
    Path("C:/Users/W10/polybot_data"),
    Path("D:/claude/polymarket-trades"),  # legacy path (kept as fallback)
]
JOURNAL_PATH    = Path("logs/journal.jsonl")
MODEL_PATH      = Path("D:/claude/polybot/models/crypto_lr.pkl")
RETRAIN_INTERVAL_S = 86400          # 24h
JOURNAL_DELTA_RETRAIN = 5           # retrain when 5 new resolved trades accumulate
MIN_SAMPLES_TO_TRAIN = 10
PARQUET_MAX_ROWS = 80_000           # cap per batch to avoid OOM

try:
    import numpy as np
    from sklearn.linear_model import LogisticRegression
    from sklearn.preprocessing import StandardScaler
    from sklearn.metrics import accuracy_score, precision_score, recall_score
    _SKLEARN_OK = True
except ImportError:
    _SKLEARN_OK = False
    logging.warning("[ML_CRYPTO] scikit-learn not installed — predictor disabled. Run: pip install scikit-learn numpy")


FEATURE_COLS = [
    "price_ratio",
    "days_to_expiry",
    "ask_price",
    "rsi_14",
    "bb_position",
    "vol_ratio",
    "market_volume",
]


class MLCryptoPredictor:
    """
    Lightweight ML predictor for Polymarket crypto binary markets.
    Safe to import even if sklearn is missing — all methods return fallback 0.5.
    """

    def __init__(self):
        self._model: Optional[object]   = None   # LogisticRegression
        self._scaler: Optional[object]  = None   # StandardScaler
        self._last_train_ts: float      = 0.0
        self._journal_count_at_train: int = 0
        self._ready: bool               = False

        if not _SKLEARN_OK:
            logging.warning("[ML_CRYPTO] Disabled — sklearn missing")

    # ── Public API ────────────────────────────────────────────────────────────

    def predict_yes_probability(self, features: dict) -> float:
        """
        Return P(YES) for a market given feature dict.
        Keys: price_ratio, days_to_expiry, ask_price, rsi_14,
              bb_position, vol_ratio, market_volume
        Returns 0.5 if model not ready or sklearn missing.
        """
        if not _SKLEARN_OK or not self._ready:
            return 0.5
        try:
            row = [features.get(col, 0.0) for col in FEATURE_COLS]
            x = self._scaler.transform([row])
            prob = self._model.predict_proba(x)[0][1]   # P(class=1=YES)
            return float(prob)
        except Exception as e:
            logging.debug(f"[ML_CRYPTO] predict error: {e}")
            return 0.5

    async def run(self) -> None:
        """
        Main lifecycle loop.
        - On startup: load existing model or train fresh.
        - Every 24h or every 5 new journal entries: retrain.
        """
        if not _SKLEARN_OK:
            logging.info("[ML_CRYPTO] Disabled — waiting indefinitely")
            while True:
                await asyncio.sleep(3600)

        # Try to load persisted model
        if self._try_load_model():
            logging.info("[ML_CRYPTO] Loaded persisted model from disk")
        else:
            logging.info("[ML_CRYPTO] No persisted model — training fresh")
            await asyncio.get_event_loop().run_in_executor(None, self._train_model)

        while True:
            await asyncio.sleep(300)   # check every 5 min
            try:
                self._maybe_retrain()
            except Exception as e:
                logging.error(f"[ML_CRYPTO] retrain check error: {e}", exc_info=True)

    # ── Training pipeline ─────────────────────────────────────────────────────

    def _maybe_retrain(self) -> None:
        now = time.time()
        journal_count = self._count_resolved_journal()
        age_ok   = (now - self._last_train_ts) >= RETRAIN_INTERVAL_S
        delta_ok = (journal_count - self._journal_count_at_train) >= JOURNAL_DELTA_RETRAIN
        if age_ok or delta_ok:
            reason = f"{'age' if age_ok else 'journal+{JOURNAL_DELTA_RETRAIN}'}"
            logging.info(f"[ML_CRYPTO] Retraining — {reason}")
            self._train_model()

    def _train_model(self) -> None:
        """Build features, train LR, save to disk."""
        if not _SKLEARN_OK:
            return
        X, y = self._build_training_data()
        if len(X) < MIN_SAMPLES_TO_TRAIN:
            logging.warning(
                f"[ML_CRYPTO] Only {len(X)} samples — need {MIN_SAMPLES_TO_TRAIN}. "
                "Skipping training, using edge calculation only."
            )
            return

        scaler = StandardScaler()
        X_scaled = scaler.fit_transform(X)

        model = LogisticRegression(C=0.1, max_iter=500, random_state=42)
        model.fit(X_scaled, y)

        y_pred = model.predict(X_scaled)
        acc  = accuracy_score(y, y_pred)
        prec = precision_score(y, y_pred, zero_division=0)
        rec  = recall_score(y, y_pred, zero_division=0)
        logging.info(
            f"[ML_CRYPTO] Model trained on {len(X)} samples | "
            f"acc={acc:.3f} prec={prec:.3f} rec={rec:.3f}"
        )

        self._model  = model
        self._scaler = scaler
        self._ready  = True
        self._last_train_ts = time.time()
        self._journal_count_at_train = self._count_resolved_journal()

        # Persist
        try:
            MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
            with open(MODEL_PATH, "wb") as f:
                pickle.dump({"model": model, "scaler": scaler, "ts": time.time()}, f)
            logging.info(f"[ML_CRYPTO] Model saved to {MODEL_PATH}")
        except Exception as e:
            logging.warning(f"[ML_CRYPTO] Could not save model: {e}")

    def _build_training_data(self):
        """
        Assemble (X, y) from two sources:
          1. Parquet sample (if available)
          2. journal.jsonl resolved trades (our live outcomes)
        """
        if not _SKLEARN_OK:
            return [], []

        rows_X = []
        rows_y = []

        # ── Source 1: parquet (real Polymarket CTF fill schema) ──────────────
        # Schema: block_number, transaction_hash, maker_asset_id, taker_asset_id,
        #         maker_amount, taker_amount (micro-USDC / micro-shares),
        #         fee, timestamp (NULL), _fetched_at, _contract
        #
        # Price derivation:
        #   if maker_asset_id == "0"  → maker is paying USDC, receiving shares
        #     price_per_share = maker_amount / taker_amount
        #   if taker_asset_id == "0"  → taker is paying USDC, receiving shares
        #     price_per_share = taker_amount / maker_amount
        #
        # Label generation (no resolution data in parquet):
        #   price > 0.72  → label = 1 (strong favorite → likely resolved YES)
        #   price < 0.28  → label = 0 (strong underdog  → likely resolved NO)
        #   0.28-0.72     → skip (ambiguous)
        try:
            import pandas as pd
            parquet_files: list[Path] = []
            for pdir in PARQUET_DIRS:
                if pdir.exists():
                    parquet_files.extend(sorted(pdir.glob("*.parquet")))
                    # Also search one level down for data subdirs
                    for subdir in pdir.iterdir():
                        if subdir.is_dir():
                            parquet_files.extend(sorted(subdir.glob("*.parquet")))

            # Filter out venv/test parquets
            parquet_files = [
                p for p in parquet_files
                if "venv" not in str(p) and "test" not in p.name.lower()
            ]

            parquet_rows_added = 0
            for pfile in parquet_files[:10]:  # cap at 10 files to avoid OOM
                try:
                    df = pd.read_parquet(pfile, columns=[
                        "maker_asset_id", "taker_asset_id",
                        "maker_amount", "taker_amount",
                        "_fetched_at",
                    ])
                    if len(df) == 0:
                        continue
                    if len(df) > PARQUET_MAX_ROWS:
                        df = df.sample(PARQUET_MAX_ROWS, random_state=42)

                    # Derive fill price per trade
                    df["maker_asset_id"] = df["maker_asset_id"].astype(str).str.strip()
                    df["taker_asset_id"] = df["taker_asset_id"].astype(str).str.strip()
                    df["maker_amount"]   = pd.to_numeric(df["maker_amount"], errors="coerce").fillna(0)
                    df["taker_amount"]   = pd.to_numeric(df["taker_amount"], errors="coerce").fillna(0)

                    # maker pays USDC (asset_id="0") → price = maker_amount / taker_amount
                    mask_maker_usdc = df["maker_asset_id"] == "0"
                    # taker pays USDC (asset_id="0") → price = taker_amount / maker_amount
                    mask_taker_usdc = df["taker_asset_id"] == "0"

                    price = pd.Series(float("nan"), index=df.index)
                    denom = df["taker_amount"].where(mask_maker_usdc, df["maker_amount"])
                    numer = df["maker_amount"].where(mask_maker_usdc, df["taker_amount"])
                    valid = denom > 0
                    price[valid] = numer[valid] / denom[valid]

                    df["fill_price"] = price
                    df = df[df["fill_price"].between(0.01, 0.99)].copy()

                    # Label from price extremes (calibrated from parquet 100M backtest)
                    df_yes = df[df["fill_price"] > 0.72].copy()
                    df_no  = df[df["fill_price"] < 0.28].copy()

                    # Volume proxy: count of trades for same taker_asset_id
                    tok_counts = df.groupby("taker_asset_id").size().to_dict()

                    for subset, label in [(df_yes, 1), (df_no, 0)]:
                        for _, row in subset.iterrows():
                            fp = float(row["fill_price"])
                            vol = float(tok_counts.get(row["taker_asset_id"], 1))
                            rows_X.append([
                                fp,     # price_ratio proxy (fill price ≈ P(YES) from market)
                                1.0,    # days_to_expiry: unknown, use neutral
                                fp,     # ask_price same as fill
                                50.0,   # rsi_14 neutral
                                fp,     # bb_position proxy (high price = near upper band)
                                1.0,    # vol_ratio neutral
                                min(vol, 10_000.0),  # market_volume proxy (capped)
                            ])
                            rows_y.append(label)
                            parquet_rows_added += 1

                    logging.info(
                        f"[ML_CRYPTO] Parquet {pfile.name}: "
                        f"+{parquet_rows_added} samples (yes={len(df_yes)} no={len(df_no)})"
                    )
                except Exception as e:
                    logging.debug(f"[ML_CRYPTO] Skip {pfile.name}: {e}")
                    continue

            if parquet_rows_added > 0:
                logging.info(f"[ML_CRYPTO] Parquet total: {parquet_rows_added} samples from {len(parquet_files)} files")
            else:
                logging.info("[ML_CRYPTO] No parquet samples found — training on journal only")

        except ImportError:
            logging.warning("[ML_CRYPTO] pandas not installed — skipping parquet source")
        except Exception as e:
            logging.warning(f"[ML_CRYPTO] Parquet load error: {e} — using journal only")

        # ── Source 2: journal.jsonl ───────────────────────────────────────────
        try:
            journal_path = JOURNAL_PATH
            if not journal_path.is_absolute():
                # Resolve relative to polybot root
                journal_path = Path(__file__).parent.parent.parent / JOURNAL_PATH
            if journal_path.exists():
                with open(journal_path, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            entry = json.loads(line)
                        except Exception:
                            continue
                        # Only use resolved trades
                        if "won" not in entry:
                            continue
                        label = 1 if entry["won"] else 0
                        ep    = float(entry.get("entry_price", 0.5))
                        # price_ratio: for weekly crypto, entry_price IS the market ask
                        # p_win_estimated gives our pre-trade probability estimate
                        p_est = float(entry.get("p_win_estimated", ep))
                        rows_X.append([
                            p_est,         # price_ratio proxy (our probability estimate)
                            1.0,           # days_to_expiry (not stored in journal, neutral)
                            ep,            # ask_price at entry
                            50.0,          # rsi_14 neutral
                            ep,            # bb_position: high entry ≈ near upper band
                            1.0,           # vol_ratio neutral
                            float(entry.get("size_usdc", 2.0)) * 100.0,
                        ])
                        rows_y.append(label)
                logging.info(f"[ML_CRYPTO] Journal: {len(rows_y)} resolved trades")
        except Exception as e:
            logging.warning(f"[ML_CRYPTO] Journal load error: {e}")

        if not rows_X:
            return [], []

        import numpy as np
        return np.array(rows_X, dtype=float), np.array(rows_y, dtype=int)

    # ── Persistence ───────────────────────────────────────────────────────────

    def _try_load_model(self) -> bool:
        if not _SKLEARN_OK or not MODEL_PATH.exists():
            return False
        try:
            with open(MODEL_PATH, "rb") as f:
                data = pickle.load(f)
            self._model  = data["model"]
            self._scaler = data["scaler"]
            self._last_train_ts = data.get("ts", 0.0)
            self._ready  = True
            return True
        except Exception as e:
            logging.warning(f"[ML_CRYPTO] Could not load persisted model: {e}")
            return False

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _count_resolved_journal(self) -> int:
        """Count resolved entries in journal.jsonl."""
        count = 0
        try:
            jp = JOURNAL_PATH
            if not jp.is_absolute():
                jp = Path(__file__).parent.parent.parent / jp
            if jp.exists():
                with open(jp, "r", encoding="utf-8") as f:
                    for line in f:
                        if '"won"' in line:
                            count += 1
        except Exception:
            pass
        return count


# ── Module-level singleton ────────────────────────────────────────────────────

_predictor: Optional[MLCryptoPredictor] = None


def get_predictor() -> MLCryptoPredictor:
    global _predictor
    if _predictor is None:
        _predictor = MLCryptoPredictor()
    return _predictor
