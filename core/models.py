from dataclasses import dataclass, field
from typing import Optional
import time

@dataclass
class PriceTick:
    price:     float
    timestamp: float

@dataclass
class ArbSignal:
    asset:           str
    direction:       str
    cex_price:       float
    cex_move_pct:    float
    poly_price:      float
    poly_spread:     float
    lag_seconds:     float
    ev_net:          float
    token_id:        str
    side:            str
    kelly_size_usdc: float
    strategy:        str = "LATENCY_ARB"
    timestamp:       float = field(default_factory=time.time)

@dataclass
class TradeEvent:
    token_id:    str
    asset:       str
    direction:   str
    size_usdc:   float
    entry_price: float
    ev_net:      float
    strategy:    str
    order_id:    str   = ""
    pnl_usdc:    float = 0.0
    duration_s:  float = 0.0

@dataclass
class KillSwitchState:
    triggered:    bool           = False
    reason:       str            = ""
    triggered_at: Optional[float] = None
