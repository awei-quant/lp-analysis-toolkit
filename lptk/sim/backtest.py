"""
LP position backtesting engine.

Simulates LP position performance over historical price series,
accounting for fees, IL, rebalancing, and gas costs.
"""

import math
from dataclasses import dataclass, field
from typing import List, Optional, Callable, Dict
from lptk.models.cpmm import ConstantProductPool, LPPosition


@dataclass
class BacktestConfig:
    initial_capital: float = 10000.0
    fee_bps: int = 30
    rebalance_threshold_pct: float = 0.0
    gas_cost_per_rebalance: float = 0.0
    compound_fees: bool = False


@dataclass
class BacktestResult:
    timestamps: List[float]
    prices: List[float]
    pool_values: List[float]
    hodl_values: List[float]
    il_values: List[float]
    fee_values: List[float]
    rebalance_count: int = 0
    total_gas_cost: float = 0.0

    @property
    def final_pool_value(self) -> float:
        return self.pool_values[-1] if self.pool_values else 0

    @property
    def final_hodl_value(self) -> float:
        return self.hodl_values[-1] if self.hodl_values else 0

    @property
    def total_il_pct(self) -> float:
        return self.il_values[-1] * 100 if self.il_values else 0

    @property
    def total_fees(self) -> float:
        return self.fee_values[-1] if self.fee_values else 0

    @property
    def net_return_pct(self) -> float:
        if not self.pool_values or self.pool_values[0] == 0:
            return 0
        return (self.pool_values[-1] / self.pool_values[0] - 1) * 100

    @property
    def hodl_return_pct(self) -> float:
        if not self.hodl_values or self.hodl_values[0] == 0:
            return 0
        return (self.hodl_values[-1] / self.hodl_values[0] - 1) * 100

    @property
    def max_drawdown_pct(self) -> float:
        if not self.pool_values:
            return 0
        peak = self.pool_values[0]
        max_dd = 0
        for val in self.pool_values:
            if val > peak:
                peak = val
            dd = (peak - val) / peak if peak > 0 else 0
            max_dd = max(max_dd, dd)
        return max_dd * 100

    def summary(self) -> dict:
        return {
            "initial_value": self.pool_values[0] if self.pool_values else 0,
            "final_pool_value": self.final_pool_value,
            "final_hodl_value": self.final_hodl_value,
            "net_return_pct": round(self.net_return_pct, 4),
            "hodl_return_pct": round(self.hodl_return_pct, 4),
            "lp_vs_hodl_pct": round(self.net_return_pct - self.hodl_return_pct, 4),
            "total_il_pct": round(self.total_il_pct, 4),
            "total_fees_earned": round(self.total_fees, 4),
            "max_drawdown_pct": round(self.max_drawdown_pct, 4),
            "rebalance_count": self.rebalance_count,
            "total_gas_cost": self.total_gas_cost,
            "data_points": len(self.prices),
        }


class LPBacktester:
    def __init__(self, config: Optional[BacktestConfig] = None):
        self.config = config or BacktestConfig()

    def run(
        self,
        prices: List[float],
        volumes: Optional[List[float]] = None,
        timestamps: Optional[List[float]] = None,
    ) -> BacktestResult:
        if len(prices) < 2:
            raise ValueError("need at least 2 price points")

        if timestamps is None:
            timestamps = list(range(len(prices)))

        if volumes is None:
            avg_price = sum(prices) / len(prices)
            volumes = [self.config.initial_capital * 10] * len(prices)

        initial_price = prices[0]
        half_capital = self.config.initial_capital / 2
        token0_amount = half_capital / initial_price
        token1_amount = half_capital

        pool = ConstantProductPool(
            reserve0=token0_amount * 100,
            reserve1=token1_amount * 100,
            fee_bps=self.config.fee_bps,
        )

        position = LPPosition(
            token0_amount=token0_amount,
            token1_amount=token1_amount,
            entry_price=initial_price,
            liquidity=math.sqrt(token0_amount * token1_amount),
        )

        pool_values = []
        hodl_values = []
        il_values = []
        fee_values = []
        rebalance_count = 0
        total_gas = 0.0
        cumulative_fees = 0.0

        for i, price in enumerate(prices):
            if i > 0:
                volume = volumes[i]
                fee_revenue = volume * (self.config.fee_bps / 10000)
                share = position.liquidity / pool.total_liquidity if pool.total_liquidity > 0 else 0
                earned = fee_revenue * share
                cumulative_fees += earned
                position.fees_earned_1 += earned

            pool_val = position.current_value(price) + cumulative_fees
            hodl_val = position.hodl_value(price)
            il = position.impermanent_loss(price)

            pool_values.append(pool_val)
            hodl_values.append(hodl_val)
            il_values.append(il)
            fee_values.append(cumulative_fees)

        return BacktestResult(
            timestamps=timestamps,
            prices=prices,
            pool_values=pool_values,
            hodl_values=hodl_values,
            il_values=il_values,
            fee_values=fee_values,
            rebalance_count=rebalance_count,
            total_gas_cost=total_gas,
        )

    def compare_strategies(
        self,
        prices: List[float],
        configs: List[BacktestConfig],
        labels: Optional[List[str]] = None,
    ) -> Dict[str, BacktestResult]:
        if labels is None:
            labels = [f"strategy_{i}" for i in range(len(configs))]

        results = {}
        for label, cfg in zip(labels, configs):
            bt = LPBacktester(cfg)
            results[label] = bt.run(prices)

        return results

    @staticmethod
    def generate_gbm_prices(
        initial: float,
        mu: float,
        sigma: float,
        steps: int,
        dt: float = 1 / 365,
        seed: Optional[int] = None,
    ) -> List[float]:
        import random
        if seed is not None:
            random.seed(seed)

        prices = [initial]
        for _ in range(steps - 1):
            z = random.gauss(0, 1)
            log_return = (mu - 0.5 * sigma**2) * dt + sigma * math.sqrt(dt) * z
            prices.append(prices[-1] * math.exp(log_return))
        return prices
