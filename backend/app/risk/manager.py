import logging

import redis.asyncio as redis

logger = logging.getLogger(__name__)


class RiskManager:
    def __init__(
        self,
        redis_client: redis.Redis,
        max_signals_per_symbol_per_hour: int = 3,
        circuit_breaker_key: str = "risk:circuit_breaker",
    ):
        self._redis = redis_client
        self._max_per_hour = max_signals_per_symbol_per_hour
        self._circuit_breaker_key = circuit_breaker_key

    async def is_circuit_open(self) -> bool:
        value = await self._redis.get(self._circuit_breaker_key)
        return value == "1"

    async def check(self, symbol: str) -> bool:
        if await self.is_circuit_open():
            logger.warning("Circuit breaker ??????? - ?????? ?? %s ????????????", symbol)
            return False

        counter_key = f"risk:rate:{symbol}"
        count = await self._redis.incr(counter_key)
        if count == 1:
            await self._redis.expire(counter_key, 3600)

        if count > self._max_per_hour:
            logger.warning("???????? ????? ???????? ?? %s: %s > %s ?? ???", symbol, count, self._max_per_hour)
            return False

        return True
