"""Реестр стратегий: одно место, где перечислены все стратегии и их настраиваемые параметры.

Используется скринером (живой скан), графиком (отметки сигналов) и бэктестом,
чтобы во всех трёх местах работал один и тот же код стратегии.
"""
from dataclasses import dataclass, field
from typing import Any

from app.strategy.base import Strategy
from app.strategy.ema_crossover import EmaCrossoverStrategy
from app.strategy.fakeout_ema import FakeoutEmaStrategy
from app.strategy.fakeout_ema_v2 import FakeoutEmaV2Strategy


@dataclass
class ParamSpec:
    name: str
    label: str
    default: float
    step: float = 1.0


@dataclass
class StrategyInfo:
    name: str
    title: str
    description: str
    cls: type
    params: list[ParamSpec] = field(default_factory=list)
    # EMA, которые имеет смысл рисовать на графике для этой стратегии
    chart_emas: list[str] = field(default_factory=list)


STRATEGIES: dict[str, StrategyInfo] = {
    "fakeout_ema": StrategyInfo(
        name="fakeout_ema",
        title="Ложный пробой EMA (v1, как в старом боте)",
        description="Лонг, когда тень проколола EMA100, а свеча закрылась выше неё в восходящем тренде. "
                    "Тейк фиксированный +1,2%, стоп под тенью.",
        cls=FakeoutEmaStrategy,
        params=[
            ParamSpec("fast_period", "Быстрая EMA", 21),
            ParamSpec("slow_period", "Медленная EMA", 100),
            ParamSpec("wick_threshold", "Прокол EMA (множитель)", 0.998, 0.001),
            ParamSpec("take_profit_pct", "Тейк (множитель)", 1.012, 0.001),
            ParamSpec("stop_loss_buffer", "Отступ стопа (множитель)", 0.998, 0.001),
        ],
        chart_emas=["fast_period", "slow_period"],
    ),
    "fakeout_ema_v2": StrategyInfo(
        name="fakeout_ema_v2",
        title="Ложный пробой EMA v2 (тейк от стопа, фильтры)",
        description="То же, что v1, но тейк = стоп × R:R, сигналы с длинной или слишком короткой тенью "
                    "пропускаются, медленная EMA должна расти.",
        cls=FakeoutEmaV2Strategy,
        params=[
            ParamSpec("fast_period", "Быстрая EMA", 21),
            ParamSpec("slow_period", "Медленная EMA", 100),
            ParamSpec("wick_threshold", "Прокол EMA (множитель)", 0.998, 0.001),
            ParamSpec("stop_loss_buffer", "Отступ стопа (множитель)", 0.998, 0.001),
            ParamSpec("rr", "R:R (тейк / стоп)", 2.0, 0.1),
            ParamSpec("max_stop_pct", "Макс. стоп, %", 2.0, 0.1),
            ParamSpec("min_stop_pct", "Мин. стоп, %", 0.3, 0.05),
            ParamSpec("slope_bars", "Наклон EMA за N свечей", 10),
        ],
        chart_emas=["fast_period", "slow_period"],
    ),
    "ema_crossover": StrategyInfo(
        name="ema_crossover",
        title="Пересечение EMA + ADX",
        description="Лонг/шорт при пересечении быстрой и медленной EMA, если ADX выше порога. "
                    "Стоп 1,5 ATR, тейк 3 ATR.",
        cls=EmaCrossoverStrategy,
        params=[
            ParamSpec("fast", "Быстрая EMA", 9),
            ParamSpec("slow", "Медленная EMA", 21),
            ParamSpec("min_adx", "Мин. ADX", 20.0, 1),
        ],
        chart_emas=["fast", "slow"],
    ),
}


def _coerce(spec: ParamSpec, value: Any) -> Any:
    if isinstance(spec.default, int) and not isinstance(spec.default, bool):
        return int(round(float(value)))
    return float(value)


def build_strategy(name: str, params: dict | None = None) -> Strategy:
    if name not in STRATEGIES:
        raise ValueError(f"Неизвестная стратегия: {name}")
    info = STRATEGIES[name]
    kwargs = {}
    params = params or {}
    for spec in info.params:
        if spec.name in params and params[spec.name] is not None:
            kwargs[spec.name] = _coerce(spec, params[spec.name])
    return info.cls(**kwargs)


def resolved_params(name: str, params: dict | None = None) -> dict:
    """Параметры стратегии со значениями по умолчанию для незаданных."""
    info = STRATEGIES[name]
    params = params or {}
    out = {}
    for spec in info.params:
        value = params.get(spec.name)
        out[spec.name] = _coerce(spec, value if value is not None else spec.default)
    return out


def describe_strategies() -> list[dict]:
    return [
        {
            "name": s.name,
            "title": s.title,
            "description": s.description,
            "params": [
                {"name": p.name, "label": p.label, "default": p.default, "step": p.step}
                for p in s.params
            ],
            "chart_emas": s.chart_emas,
        }
        for s in STRATEGIES.values()
    ]
