"""
Constant Product Market Maker (x * y = k) model.

Implements the standard Uniswap V2 / SushiSwap AMM invariant
with fee accounting, impermanent loss calculation, and LP
position P&L tracking.
"""

import math
from dataclasses import dataclass, field
from typing import Optional, List, Tuple


@dataclass
class LPPosition:
    token0_amount: float
    token1_amount: float
    entry_price: float
    liquidity: float
    entry_timestamp: Optional[float] = None
    fees_earned_0: float = 0.0
    fees_earned_1: float = 0.0

    @property
    def entry_value_usd(self) -> float:
        return self.token0_amount * self.entry_price + self.token1_amount

    def current_value(self, current_price: float) -> float:
        k = self.token0_amount * self.token1_amount
        if k == 0:
            return 0
        new_token1 = math.sqrt(k * current_price)
        new_token0 = k / new_token1
        return new_token0 * current_price + new_token1

    def hodl_value(self, current_price: float) -> float:
        return self.token0_amount * current_price + self.token1_amount

    def impermanent_loss(self, current_price: float) -> float:
        pool_val = self.current_value(current_price)
        hodl_val = self.hodl_value(current_price)
        if hodl_val == 0:
            return 0
        return (pool_val - hodl_val) / hodl_val

    def total_pnl(self, current_price: float) -> float:
        return (
            self.current_value(current_price)
            + self.fees_earned_0 * current_price
            + self.fees_earned_1
            - self.entry_value_usd
        )


class ConstantProductPool:
    def __init__(
        self,
        reserve0: float,
        reserve1: float,
        fee_bps: int = 30,
        token0_name: str = "token0",
        token1_name: str = "token1",
    ):
        self.reserve0 = reserve0
        self.reserve1 = reserve1
        self.fee_bps = fee_bps
        self.token0_name = token0_name
        self.token1_name = token1_name
        self._fee_factor = 1 - fee_bps / 10000
        self._trade_history: List[dict] = []
        self._fee_accumulator0 = 0.0
        self._fee_accumulator1 = 0.0

    @property
    def k(self) -> float:
        return self.reserve0 * self.reserve1

    @property
    def price(self) -> float:
        if self.reserve0 == 0:
            return 0
        return self.reserve1 / self.reserve0

    @property
    def total_liquidity(self) -> float:
        return math.sqrt(self.k)

    @property
    def tvl(self) -> float:
        return self.reserve0 * self.price + self.reserve1

    def swap_0_to_1(self, amount_in: float) -> float:
        if amount_in <= 0 or self.reserve0 == 0 or self.reserve1 == 0:
            return 0

        fee = amount_in * (self.fee_bps / 10000)
        amount_in_after_fee = amount_in - fee
        self._fee_accumulator0 += fee

        new_reserve0 = self.reserve0 + amount_in_after_fee
        new_reserve1 = self.k / new_reserve0
        amount_out = self.reserve1 - new_reserve1

        self.reserve0 = new_reserve0
        self.reserve1 = new_reserve1

        self._trade_history.append({
            "direction": "0_to_1",
            "amount_in": amount_in,
            "amount_out": amount_out,
            "fee": fee,
            "price_before": (self.reserve1 + amount_out) / (self.reserve0 - amount_in_after_fee),
            "price_after": self.price,
        })

        return amount_out

    def swap_1_to_0(self, amount_in: float) -> float:
        if amount_in <= 0 or self.reserve0 == 0 or self.reserve1 == 0:
            return 0

        fee = amount_in * (self.fee_bps / 10000)
        amount_in_after_fee = amount_in - fee
        self._fee_accumulator1 += fee

        new_reserve1 = self.reserve1 + amount_in_after_fee
        new_reserve0 = self.k / new_reserve1
        amount_out = self.reserve0 - new_reserve0

        self.reserve0 = new_reserve0
        self.reserve1 = new_reserve1

        self._trade_history.append({
            "direction": "1_to_0",
            "amount_in": amount_in,
            "amount_out": amount_out,
            "fee": fee,
            "price_before": (self.reserve1 - amount_in_after_fee) / (self.reserve0 + amount_out),
            "price_after": self.price,
        })

        return amount_out

    def add_liquidity(self, amount0: float, amount1: float) -> LPPosition:
        if self.reserve0 == 0 or self.reserve1 == 0:
            self.reserve0 = amount0
            self.reserve1 = amount1
            return LPPosition(
                token0_amount=amount0,
                token1_amount=amount1,
                entry_price=self.price,
                liquidity=math.sqrt(amount0 * amount1),
            )

        ratio = self.reserve1 / self.reserve0
        optimal1 = amount0 * ratio
        if optimal1 > amount1:
            actual0 = amount1 / ratio
            actual1 = amount1
        else:
            actual0 = amount0
            actual1 = optimal1

        share = actual0 / self.reserve0

        self.reserve0 += actual0
        self.reserve1 += actual1

        return LPPosition(
            token0_amount=actual0,
            token1_amount=actual1,
            entry_price=self.price,
            liquidity=self.total_liquidity * share,
        )

    def remove_liquidity(self, share: float) -> Tuple[float, float]:
        if share <= 0 or share > 1:
            return 0, 0

        amount0 = self.reserve0 * share
        amount1 = self.reserve1 * share
        fee0 = self._fee_accumulator0 * share
        fee1 = self._fee_accumulator1 * share

        self.reserve0 -= amount0
        self.reserve1 -= amount1
        self._fee_accumulator0 -= fee0
        self._fee_accumulator1 -= fee1

        return amount0 + fee0, amount1 + fee1

    def price_impact(self, amount_in: float, direction: str = "0_to_1") -> float:
        if direction == "0_to_1":
            spot = self.price
            out = self.swap_0_to_1(amount_in)
            effective = amount_in / out if out > 0 else float("inf")
            # undo the swap
            self.swap_1_to_0(out)
            return (effective - spot) / spot if spot > 0 else 0
        else:
            spot = 1 / self.price if self.price > 0 else 0
            out = self.swap_1_to_0(amount_in)
            effective = amount_in / out if out > 0 else float("inf")
            self.swap_0_to_1(out)
            return (effective - spot) / spot if spot > 0 else 0

    def get_amount_out(self, amount_in: float, direction: str = "0_to_1") -> float:
        fee = amount_in * (self.fee_bps / 10000)
        amount_after_fee = amount_in - fee

        if direction == "0_to_1":
            new_r0 = self.reserve0 + amount_after_fee
            new_r1 = self.k / new_r0
            return self.reserve1 - new_r1
        else:
            new_r1 = self.reserve1 + amount_after_fee
            new_r0 = self.k / new_r1
            return self.reserve0 - new_r0

    @staticmethod
    def il_from_price_ratio(price_ratio: float) -> float:
        if price_ratio <= 0:
            return -1.0
        return 2 * math.sqrt(price_ratio) / (1 + price_ratio) - 1

    @staticmethod
    def il_table(ratios: Optional[List[float]] = None) -> List[dict]:
        if ratios is None:
            ratios = [0.5, 0.75, 0.9, 0.95, 1.0, 1.05, 1.1, 1.25, 1.5, 2.0, 3.0, 5.0]
        return [
            {
                "price_ratio": r,
                "il_pct": round(ConstantProductPool.il_from_price_ratio(r) * 100, 4),
            }
            for r in ratios
        ]

    def accumulated_fees(self) -> dict:
        return {
            self.token0_name: self._fee_accumulator0,
            self.token1_name: self._fee_accumulator1,
        }

    def trade_count(self) -> int:
        return len(self._trade_history)

    def recent_trades(self, n: int = 10) -> List[dict]:
        return self._trade_history[-n:]
