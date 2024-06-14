"""
On-chain pool data fetcher.

Retrieves pool reserves, tick data, and fee tier information
from Uniswap V2/V3 pools via JSON-RPC calls.
"""

import json
import logging
import urllib.request
from typing import Optional, Dict, List, Tuple

logger = logging.getLogger(__name__)

V3_FACTORY = "0x1F98431c8aD98523631AE4a59f267346ea31F984"
V2_FACTORY = "0x5C69bEe701ef814a2B6a3EDD4B1652CB9cc5aA6f"

SLOT0_SIG = "0x3850c7bd"
LIQUIDITY_SIG = "0x1a686502"
GET_RESERVES_SIG = "0x0902f1ac"
GET_POOL_SIG = "0x1698ee82"
GET_PAIR_SIG = "0xe6a43905"

WETH = "0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2"

TOKEN_REGISTRY = {
    "ETH": {"address": WETH, "decimals": 18},
    "USDC": {"address": "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48", "decimals": 6},
    "USDT": {"address": "0xdAC17F958D2ee523a2206206994597C13D831ec7", "decimals": 6},
    "DAI": {"address": "0x6B175474E89094C44Da98b954EedeAC495271d0F", "decimals": 18},
    "WBTC": {"address": "0x2260FAC5E5542a773Aa44fBCfeDf7C193bc2C599", "decimals": 8},
}


class PoolFetcher:
    def __init__(self, rpc_url: str):
        self.rpc_url = rpc_url

    def _rpc_call(self, method: str, params: list):
        payload = {
            "jsonrpc": "2.0",
            "method": method,
            "params": params,
            "id": 1,
        }
        req = urllib.request.Request(
            self.rpc_url,
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            result = json.loads(resp.read())
        if "error" in result:
            raise RuntimeError(f"RPC error: {result['error']}")
        return result.get("result")

    def _eth_call(self, to: str, data: str) -> str:
        return self._rpc_call("eth_call", [{"to": to, "data": data}, "latest"])

    def get_v2_reserves(self, pair_address: str) -> Optional[Dict]:
        try:
            result = self._eth_call(pair_address, GET_RESERVES_SIG)
            clean = result.replace("0x", "")
            if len(clean) < 192:
                return None
            r0 = int(clean[0:64], 16)
            r1 = int(clean[64:128], 16)
            ts = int(clean[128:192], 16)
            return {"reserve0": r0, "reserve1": r1, "timestamp": ts}
        except Exception as e:
            logger.error(f"get_v2_reserves failed: {e}")
            return None

    def get_v3_slot0(self, pool_address: str) -> Optional[Dict]:
        try:
            result = self._eth_call(pool_address, SLOT0_SIG)
            clean = result.replace("0x", "")
            if len(clean) < 128:
                return None
            sqrt_price = int(clean[0:64], 16)
            tick = int(clean[64:128], 16)
            if tick >= (1 << 255):
                tick -= 1 << 256
            return {"sqrtPriceX96": sqrt_price, "tick": tick}
        except Exception as e:
            logger.error(f"get_v3_slot0 failed: {e}")
            return None

    def get_v3_liquidity(self, pool_address: str) -> Optional[int]:
        try:
            result = self._eth_call(pool_address, LIQUIDITY_SIG)
            return int(result.replace("0x", ""), 16)
        except Exception as e:
            logger.error(f"get_v3_liquidity failed: {e}")
            return None

    def find_v3_pool(self, token_a: str, token_b: str, fee: int) -> Optional[str]:
        addr_a = TOKEN_REGISTRY.get(token_a, {}).get("address", token_a)
        addr_b = TOKEN_REGISTRY.get(token_b, {}).get("address", token_b)

        calldata = (
            GET_POOL_SIG
            + addr_a.lower().replace("0x", "").zfill(64)
            + addr_b.lower().replace("0x", "").zfill(64)
            + hex(fee)[2:].zfill(64)
        )
        try:
            result = self._eth_call(V3_FACTORY, calldata)
            addr = "0x" + result[-40:]
            if addr == "0x" + "0" * 40:
                return None
            return addr
        except Exception as e:
            logger.error(f"find_v3_pool failed: {e}")
            return None

    def find_v2_pair(self, token_a: str, token_b: str) -> Optional[str]:
        addr_a = TOKEN_REGISTRY.get(token_a, {}).get("address", token_a)
        addr_b = TOKEN_REGISTRY.get(token_b, {}).get("address", token_b)

        calldata = (
            GET_PAIR_SIG
            + addr_a.lower().replace("0x", "").zfill(64)
            + addr_b.lower().replace("0x", "").zfill(64)
        )
        try:
            result = self._eth_call(V2_FACTORY, calldata)
            addr = "0x" + result[-40:]
            if addr == "0x" + "0" * 40:
                return None
            return addr
        except Exception as e:
            logger.error(f"find_v2_pair failed: {e}")
            return None

    def get_pool_snapshot(self, token_a: str, token_b: str, fee: int = 3000) -> Optional[Dict]:
        pool = self.find_v3_pool(token_a, token_b, fee)
        if not pool:
            return None

        slot0 = self.get_v3_slot0(pool)
        liq = self.get_v3_liquidity(pool)

        if not slot0:
            return None

        Q96 = 2**96
        sqrt_price = slot0["sqrtPriceX96"]
        price = (sqrt_price / Q96) ** 2

        dec_a = TOKEN_REGISTRY.get(token_a, {}).get("decimals", 18)
        dec_b = TOKEN_REGISTRY.get(token_b, {}).get("decimals", 18)
        adj_price = price * (10 ** (dec_a - dec_b))

        return {
            "pool": pool,
            "pair": f"{token_a}/{token_b}",
            "fee": fee,
            "tick": slot0["tick"],
            "sqrtPriceX96": sqrt_price,
            "price": adj_price,
            "liquidity": liq,
        }
