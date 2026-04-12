"""
data_loader.py — Parquet loading, domain routing, feature extraction.

Domain classification note: raw parquet has no market titles, only token IDs.
We derive domain from price patterns:
  CRYPTO: binary outcome prices cluster near 0 or 1; asset_id "0" = USDC collateral
  SPORTS: same structure, but we distinguish via known CRYPTO asset_id patterns
          from btc_updown_raw_trades / batch files (all are CRYPTO).
  In practice, domain is declared by the agent and we route accordingly.
"""
import sys
sys.stdout.reconfigure(encoding="utf-8")

from pathlib import Path
from typing import Optional
import numpy as np

# Polars preferred, pandas fallback
try:
    import polars as pl
    _BACKEND = "polars"
except ImportError:
    import pandas as pd
    _BACKEND = "pandas"

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
MICRO_USDC: float = 1_000_000.0  # 1 USDC = 1e6 micro

# Known CRYPTO asset-id substrings (long token IDs from BTC up/down markets).
# We mark maker_asset_id == "0" as USDC side (the cash leg).
_CRYPTO_ASSET_IDS: frozenset[str] = frozenset()  # populated at load time from data

# Domain regex / heuristic weights
# CRYPTO: one leg is USDC (id="0"), price in (0.01, 0.99) — binary prediction market
# SPORTS: same structure; we separate by asset_id prefix patterns if available.
# Since all bundled parquets are BTC markets, we label them CRYPTO by default and
# expose a `force_domain` override for sports files.

# ---------------------------------------------------------------------------
# Low-level helpers
# ---------------------------------------------------------------------------

def _to_pandas(df):
    """Normalise to pandas DataFrame regardless of backend."""
    if _BACKEND == "polars":
        return df.to_pandas()
    return df


def _read_parquet(path: Path):
    if _BACKEND == "polars":
        return pl.read_parquet(path)
    import pandas as pd
    return pd.read_parquet(path)


def _concat(frames: list):
    if not frames:
        raise ValueError("No parquet files found in provided directories.")
    if _BACKEND == "polars":
        return pl.concat(frames)
    import pandas as pd
    return pd.concat(frames, ignore_index=True)


# ---------------------------------------------------------------------------
# ParquetDataLoader
# ---------------------------------------------------------------------------

class ParquetDataLoader:
    """
    Load raw Polymarket fill data from parquet files, derive logical trades,
    classify domain (CRYPTO / SPORTS), and extract feature matrices.
    """

    DATA_DIRS_DEFAULT: list[Path] = [
        Path(r"D:\claude\polybot\data"),
        Path(r"D:\claude\polybot\research"),   # where btc_*.parquet actually live
        Path(r"C:\Users\W10\polybot_data"),
    ]

    def __init__(
        self,
        data_dirs: Optional[list[Path]] = None,
        force_domain: Optional[str] = None,
    ) -> None:
        self.data_dirs: list[Path] = data_dirs or self.DATA_DIRS_DEFAULT
        self.force_domain: Optional[str] = force_domain  # override classification

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def load_all(self, limit: Optional[int] = None):
        """Load and concatenate all parquet files found in data_dirs."""
        frames = []
        for d in self.data_dirs:
            d = Path(d)
            if not d.exists():
                continue
            for f in sorted(d.glob("*.parquet")):
                frames.append(_read_parquet(f))

        df = _concat(frames)

        if limit is not None:
            if _BACKEND == "polars":
                df = df.head(limit)
            else:
                df = df.iloc[:limit].copy()

        return df

    def derive_trades(self, df) -> "pd.DataFrame":
        """
        Convert raw fills to logical trades.

        Each fill row has two legs: one is USDC (asset_id == "0"), the other
        is the outcome token.  We reconstruct:
            price      = usdc_amount / token_amount  (in [0,1])
            size_usdc  = usdc_amount / MICRO_USDC    (in dollars)
            side       = +1 if maker sold outcome (taker bought), -1 otherwise
        Returns a pandas DataFrame.
        """
        import pandas as pd

        pdf: pd.DataFrame = _to_pandas(df).copy()

        # Identify which leg is USDC
        maker_is_usdc: np.ndarray = pdf["maker_asset_id"].astype(str) == "0"
        taker_is_usdc: np.ndarray = pdf["taker_asset_id"].astype(str) == "0"

        usdc_amt = np.where(
            maker_is_usdc,
            pdf["maker_amount"].astype(float),
            np.where(taker_is_usdc, pdf["taker_amount"].astype(float), np.nan),
        )
        token_amt = np.where(
            maker_is_usdc,
            pdf["taker_amount"].astype(float),
            np.where(taker_is_usdc, pdf["maker_amount"].astype(float), np.nan),
        )

        # Drop rows where neither leg is USDC (exotic swaps) or token_amt == 0
        valid: np.ndarray = (~np.isnan(usdc_amt)) & (token_amt > 0)

        price = np.full(len(pdf), np.nan)
        price[valid] = usdc_amt[valid] / token_amt[valid]

        size_usdc = usdc_amt / MICRO_USDC

        # side: +1 = buying outcome (taker is USDC payer → buying YES)
        #        -1 = selling outcome
        side = np.where(taker_is_usdc, 1.0, -1.0)

        # outcome token asset_id
        outcome_id = np.where(
            maker_is_usdc,
            pdf["taker_asset_id"].astype(str),
            pdf["maker_asset_id"].astype(str),
        )

        trades = pd.DataFrame(
            {
                "block_number": pdf["block_number"].values,
                "tx_hash": pdf["transaction_hash"].values,
                "outcome_asset_id": outcome_id,
                "price": price,
                "size_usdc": size_usdc,
                "side": side,
                "_fetched_at": pdf["_fetched_at"].values,
                "_contract": pdf["_contract"].values,
            }
        )

        # Clip price to (0,1) — anything outside is a data artefact
        trades = trades[valid & (trades["price"] > 0.0) & (trades["price"] < 1.0)].copy()
        trades = trades.sort_values("block_number").reset_index(drop=True)
        return trades

    def classify_domain(self, trades: "pd.DataFrame") -> "pd.DataFrame":
        """
        Add 'domain' column: "CRYPTO" | "SPORTS" | "UNKNOWN".

        Heuristic: the bundled parquets are all BTC up/down markets → CRYPTO.
        A future sports dataset would have different asset_id namespaces.
        With `force_domain` set, all rows get that label (useful for
        domain-specific parquet directories).
        """
        import pandas as pd

        df = trades.copy()

        if self.force_domain is not None:
            df["domain"] = self.force_domain
            return df

        # --- heuristic classification ---
        # Known BTC outcome token IDs start with large integers (63-digit).
        # If every outcome_id is a very long integer string → CRYPTO.
        # If shorter or contains alpha → could be SPORTS (placeholder for future).
        id_len: np.ndarray = df["outcome_asset_id"].str.len().values

        is_crypto: np.ndarray = id_len > 50  # BTC token IDs are 77-char decimals
        is_sports: np.ndarray = (id_len <= 50) & (id_len > 0)

        domain = np.where(is_crypto, "CRYPTO", np.where(is_sports, "SPORTS", "UNKNOWN"))
        df["domain"] = domain
        return df

    def split_by_domain(self, df: "pd.DataFrame") -> dict[str, "pd.DataFrame"]:
        """Return {domain: sub-DataFrame} mapping."""
        domains = df["domain"].unique()
        return {d: df[df["domain"] == d].reset_index(drop=True) for d in domains}

    def extract_features(self, df: "pd.DataFrame", domain: str) -> np.ndarray:
        """
        Return feature matrix X of shape (n_trades, n_features).

        CRYPTO features (6): price, log_return, realized_vol, rolling_mean,
                              rolling_std, z_score
        SPORTS features (5): price, time_to_resolution_proxy, size_usdc,
                              side, price_momentum
        """
        price: np.ndarray = df["price"].values.astype(np.float64)
        n = len(price)

        if domain == "CRYPTO":
            return _crypto_features(price, df)
        elif domain == "SPORTS":
            return _sports_features(price, df)
        else:
            raise ValueError(f"Unknown domain: {domain!r}")


# ---------------------------------------------------------------------------
# Feature extractors (pure, vectorised)
# ---------------------------------------------------------------------------

def _safe_log_return(price: np.ndarray) -> np.ndarray:
    """Log returns with NaN for first element."""
    lr = np.empty_like(price)
    lr[0] = 0.0
    lr[1:] = np.log(price[1:] / np.maximum(price[:-1], 1e-12))
    return lr


def _rolling_stats(x: np.ndarray, window: int = 20) -> tuple[np.ndarray, np.ndarray]:
    """Vectorised rolling mean and std (causal, no lookahead)."""
    n = len(x)
    mean = np.empty(n)
    std = np.empty(n)
    for i in range(n):
        w = x[max(0, i - window + 1): i + 1]
        mean[i] = w.mean()
        std[i] = w.std() if len(w) > 1 else 1e-8
    std = np.where(std < 1e-8, 1e-8, std)
    return mean, std


def _crypto_features(price: np.ndarray, df: "pd.DataFrame") -> np.ndarray:
    """
    CRYPTO feature matrix, shape (n, 6):
      0: price
      1: log_return
      2: realized_vol   (rolling 20-bar std of log returns)
      3: rolling_mean   (rolling 20-bar mean of price)
      4: rolling_std    (rolling 20-bar std of price)
      5: z_score        = (price - rolling_mean) / rolling_std
    """
    window = 20
    log_ret = _safe_log_return(price)
    _, rv = _rolling_stats(log_ret, window)       # realized vol ≈ rolling std of log ret
    rmean, rstd = _rolling_stats(price, window)
    z = (price - rmean) / rstd

    return np.column_stack([price, log_ret, rv, rmean, rstd, z])


def _sports_features(price: np.ndarray, df: "pd.DataFrame") -> np.ndarray:
    """
    SPORTS feature matrix, shape (n, 5):
      0: price
      1: time_proxy    (normalised block_number delta — proxy for time-to-resolution)
      2: size_usdc
      3: side          (+1 / -1)
      4: price_momentum (5-bar EWM of log_return)
    """
    block = df["block_number"].values.astype(np.float64)
    block_norm = (block - block.min()) / (block.max() - block.min() + 1e-12)

    size = df["size_usdc"].values.astype(np.float64)
    side = df["side"].values.astype(np.float64)

    log_ret = _safe_log_return(price)
    # EWM momentum (span=5) via recursive formula
    alpha = 2.0 / (5 + 1)
    mom = np.empty_like(log_ret)
    mom[0] = log_ret[0]
    for i in range(1, len(log_ret)):
        mom[i] = alpha * log_ret[i] + (1 - alpha) * mom[i - 1]

    return np.column_stack([price, block_norm, size, side, mom])
