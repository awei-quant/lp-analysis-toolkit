"""
Concentrated liquidity model (Uniswap V3 style).

Implements tick-based concentrated positions with range tracking,
in-range/out-of-range fee accrual, and position management.
"""

import math
from dataclasses import dataclass, field
from typing import Optional, List, Tuple


@dataclass
class TickRange:
    lower: int
    upper: int

    @property
    def width(self) -> int:
        return self.upper - self.lower

    def contains_tick(self, tick: int) -> bool:
        return self.lower <= tick < self.upper

    def lower_price(self) -> float:
        return 1.0001 ** self.lower

    def upper_price(self) -> float:
        return 1.0001 ** self.upper

    def price_range(self) -> Tuple[float, float]:
        return self.lower_price(), self.upper_price()


@dataclass
class ConcentratedPosition:
    tick_range: TickRange
    liquidity: float
    token0_amount: float
    token1_amount: float
    entry_price: float
    fees_earned_0: float = 0.0
    fees_earned_1: float = 0.0
    in_range: bool = True

    @property
    def entry_value(self) -> float:
        return self.token0_amount * self.entry_price + self.token1_amount

    def current_amounts(self, current_tick: int) -> Tuple[float, float]:
        pa = self.tick_range.lower_price()
        pb = self.tick_range.upper_price()
        current_price = 1.0001 ** current_tick

        if current_tick < self.tick_range.lower:
            # all in token0
            sqrt_pa = math.sqrt(pa)
            sqrt_pb = math.sqrt(pb)
            amount0 = self.liquidity * (sqrt_pb - sqrt_pa) / (sqrt_pa * sqrt_pb)
            return amount0, 0.0

        elif current_tick >= self.tick_range.upper:
            # all in token1
            sqrt_pa = math.sqrt(pa)
            sqrt_pb = math.sqrt(pb)
            amount1 = self.liquidity * (sqrt_pb - sqrt_pa)
            return 0.0, amount1

        else:
            # in range
            sqrt_price = math.sqrt(current_price)
            sqrt_pa = math.sqrt(pa)
            sqrt_pb = math.sqrt(pb)
            amount0 = self.liquidity * (sqrt_pb - sqrt_price) / (sqrt_price * sqrt_pb)
            amount1 = self.liquidity * (sqrt_price - sqrt_pa)
            return amount0, amount1

    def current_value(self, current_tick: int) -> float:
        a0, a1 = self.current_amounts(current_tick)
        price = 1.0001 ** current_tick
        return a0 * price + a1

    def impermanent_loss(self, current_tick: int) -> float:
        pool_val = self.current_value(current_tick) + self.fees_earned_0 * (1.0001 ** current_tick) + self.fees_earned_1
        hodl_val = self.token0_amount * (1.0001 ** current_tick) + self.token1_amount
        if hodl_val == 0:
            return 0
        return (pool_val - hodl_val) / hodl_val

    def capital_efficiency(self, full_range_liquidity: float) -> float:
        if full_range_liquidity == 0:
            return 0
        return self.liquidity / full_range_liquidity


class ConcentratedPool:
    def __init__(
        self,
        current_tick: int = 0,
        fee_bps: int = 30,
        tick_spacing: int = 60,
    ):
        self.current_tick = current_tick
        self.fee_bps = fee_bps
        self.tick_spacing = tick_spacing
        self._positions: List[ConcentratedPosition] = []
        self._global_fee0: float = 0.0
        self._global_fee1: float = 0.0
        self._volume_history: List[dict] = []

    @property
    def current_price(self) -> float:
        return 1.0001 ** self.current_tick

    @property
    def active_liquidity(self) -> float:
        total = 0.0
        for pos in self._positions:
            if pos.tick_range.contains_tick(self.current_tick):
                total += pos.liquidity
        return total

    @property
    def position_count(self) -> int:
        return len(self._positions)

    def add_position(
        self,
        lower_tick: int,
        upper_tick: int,
        liquidity: float,
    ) -> ConcentratedPosition:
        lower_tick = self._align_tick(lower_tick)
        upper_tick = self._align_tick(upper_tick)

        if lower_tick >= upper_tick:
            raise ValueError("lower_tick must be less than upper_tick")

        tick_range = TickRange(lower_tick, upper_tick)
        a0, a1 = self._compute_amounts(tick_range, liquidity)

        pos = ConcentratedPosition(
            tick_range=tick_range,
            liquidity=liquidity,
            token0_amount=a0,
            token1_amount=a1,
            entry_price=self.current_price,
            in_range=tick_range.contains_tick(self.current_tick),
        )
        self._positions.append(pos)
        return pos

    def simulate_swap(self, amount_in: float, zero_for_one: bool) -> float:
        fee = amount_in * (self.fee_bps / 10000)
        amount_after_fee = amount_in - fee

        active_liq = self.active_liquidity
        if active_liq == 0:
            return 0

        sqrt_price = math.sqrt(self.current_price)

        if zero_for_one:
            # token0 in, token1 out
            new_sqrt = sqrt_price * active_liq / (active_liq + amount_after_fee * sqrt_price)
            amount_out = active_liq * (sqrt_price - new_sqrt)
            new_price = new_sqrt ** 2
        else:
            # token1 in, token0 out
            new_sqrt = sqrt_price + amount_after_fee / active_liq
            amount_out = active_liq * (1/sqrt_price - 1/new_sqrt)
            new_price = new_sqrt ** 2

        new_tick = int(math.log(new_price) / math.log(1.0001))

        if zero_for_one:
            self._global_fee0 += fee
            self._distribute_fees(fee, 0)
        else:
            self._global_fee1 += fee
            self._distribute_fees(fee, 1)

        self.current_tick = new_tick

        for pos in self._positions:
            pos.in_range = pos.tick_range.contains_tick(self.current_tick)

        self._volume_history.append({
            "direction": "0_to_1" if zero_for_one else "1_to_0",
            "amount_in": amount_in,
            "amount_out": amount_out,
            "fee": fee,
            "tick_before": int(math.log(sqrt_price**2) / math.log(1.0001)),
            "tick_after": new_tick,
        })

        return amount_out

    def _distribute_fees(self, fee: float, token_idx: int) -> None:
        active_positions = [
            p for p in self._positions
            if p.tick_range.contains_tick(self.current_tick) and p.liquidity > 0
        ]
        total_liq = sum(p.liquidity for p in active_positions)
        if total_liq == 0:
            return

        for pos in active_positions:
            share = pos.liquidity / total_liq
            if token_idx == 0:
                pos.fees_earned_0 += fee * share
            else:
                pos.fees_earned_1 += fee * share

    def _compute_amounts(self, tick_range: TickRange, liquidity: float) -> Tuple[float, float]:
        pa = tick_range.lower_price()
        pb = tick_range.upper_price()
        current = self.current_price

        sqrt_pa = math.sqrt(pa)
        sqrt_pb = math.sqrt(pb)
        sqrt_current = math.sqrt(current)

        if self.current_tick < tick_range.lower:
            a0 = liquidity * (sqrt_pb - sqrt_pa) / (sqrt_pa * sqrt_pb)
            return a0, 0.0
        elif self.current_tick >= tick_range.upper:
            a1 = liquidity * (sqrt_pb - sqrt_pa)
            return 0.0, a1
        else:
            a0 = liquidity * (sqrt_pb - sqrt_current) / (sqrt_current * sqrt_pb)
            a1 = liquidity * (sqrt_current - sqrt_pa)
            return a0, a1

    def _align_tick(self, tick: int) -> int:
        return (tick // self.tick_spacing) * self.tick_spacing

    def liquidity_distribution(self, tick_from: int, tick_to: int, step: int = 1) -> List[dict]:
        result = []
        for tick in range(tick_from, tick_to, step * self.tick_spacing):
            liq = sum(
                p.liquidity for p in self._positions
                if p.tick_range.contains_tick(tick)
            )
            result.append({"tick": tick, "price": 1.0001 ** tick, "liquidity": liq})
        return result

    def in_range_positions(self) -> List[ConcentratedPosition]:
        return [p for p in self._positions if p.in_range]

    def out_of_range_positions(self) -> List[ConcentratedPosition]:
        return [p for p in self._positions if not p.in_range]

    def total_fees_earned(self) -> dict:
        return {
            "token0": sum(p.fees_earned_0 for p in self._positions),
            "token1": sum(p.fees_earned_1 for p in self._positions),
        }

    def volume_summary(self) -> dict:
        if not self._volume_history:
            return {"trades": 0, "volume_0": 0, "volume_1": 0}

        vol_0 = sum(t["amount_in"] for t in self._volume_history if t["direction"] == "0_to_1")
        vol_1 = sum(t["amount_in"] for t in self._volume_history if t["direction"] == "1_to_0")
        return {
            "trades": len(self._volume_history),
            "volume_0": vol_0,
            "volume_1": vol_1,
        }
