"""
StableSwap invariant model (Curve-style).

Implements the hybrid constant-sum/constant-product invariant
used by Curve Finance for correlated asset pools.
D = sum(x_i) when all assets equal, with amplification A
controlling the curve shape between CPMM and constant-sum.
"""

import math
from typing import List, Optional


class StableSwapPool:
    def __init__(
        self,
        balances: List[float],
        amp: int = 100,
        fee_bps: int = 4,
        token_names: Optional[List[str]] = None,
    ):
        self.balances = list(balances)
        self.amp = amp
        self.fee_bps = fee_bps
        self.n = len(balances)
        self.token_names = token_names or [f"token{i}" for i in range(self.n)]
        self._fee_accumulator = [0.0] * self.n

    @property
    def D(self) -> float:
        return self._compute_D(self.balances)

    @property
    def virtual_price(self) -> float:
        d = self.D
        total = sum(self.balances)
        if total == 0:
            return 0
        return d / total

    def get_dy(self, i: int, j: int, dx: float) -> float:
        if i == j or i >= self.n or j >= self.n:
            return 0
        if dx <= 0:
            return 0

        fee = dx * (self.fee_bps / 10000)
        dx_after_fee = dx - fee

        xp = list(self.balances)
        xp[i] += dx_after_fee

        y = self._get_y(j, xp)
        dy = self.balances[j] - y

        return max(0, dy)

    def exchange(self, i: int, j: int, dx: float) -> float:
        dy = self.get_dy(i, j, dx)
        if dy <= 0:
            return 0

        fee = dx * (self.fee_bps / 10000)
        self._fee_accumulator[i] += fee

        self.balances[i] += dx - fee
        self.balances[j] -= dy

        return dy

    def add_liquidity(self, amounts: List[float]) -> float:
        d0 = self.D

        for i, amt in enumerate(amounts):
            self.balances[i] += amt

        d1 = self.D
        return d1 - d0

    def _compute_D(self, xp: List[float]) -> float:
        s = sum(xp)
        if s == 0:
            return 0

        d = s
        ann = self.amp * self.n

        for _ in range(256):
            d_p = d
            for x in xp:
                if x == 0:
                    return 0
                d_p = d_p * d / (self.n * x)

            d_prev = d
            numerator = (ann * s + d_p * self.n) * d
            denominator = (ann - 1) * d + (self.n + 1) * d_p
            d = numerator / denominator

            if abs(d - d_prev) < 1e-10:
                return d

        return d

    def _get_y(self, j: int, xp: List[float]) -> float:
        d = self._compute_D(self.balances)
        ann = self.amp * self.n

        s = 0.0
        c = d
        for i in range(self.n):
            if i == j:
                continue
            x = xp[i]
            s += x
            c = c * d / (self.n * x)

        c = c * d / (self.n * ann)
        b = s + d / ann

        y = d
        for _ in range(256):
            y_prev = y
            y = (y * y + c) / (2 * y + b - d)
            if abs(y - y_prev) < 1e-10:
                return y

        return y

    def imbalance_ratio(self) -> float:
        if not self.balances:
            return 0
        avg = sum(self.balances) / len(self.balances)
        if avg == 0:
            return 0
        max_dev = max(abs(b - avg) for b in self.balances)
        return max_dev / avg

    def peg_prices(self) -> List[float]:
        prices = []
        for i in range(self.n):
            if i == 0:
                prices.append(1.0)
                continue
            dy = self.get_dy(0, i, 1.0)
            prices.append(dy)
        return prices

    def accumulated_fees(self) -> dict:
        return {
            self.token_names[i]: self._fee_accumulator[i]
            for i in range(self.n)
        }

    def pool_summary(self) -> dict:
        return {
            "balances": {
                self.token_names[i]: self.balances[i]
                for i in range(self.n)
            },
            "D": self.D,
            "virtual_price": self.virtual_price,
            "amplification": self.amp,
            "imbalance_ratio": round(self.imbalance_ratio(), 6),
            "peg_prices": self.peg_prices(),
        }
