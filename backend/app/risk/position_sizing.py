from dataclasses import dataclass

from app.core.models import SignalSide


@dataclass
class RiskParams:
    atr_multiplier_sl: float = 1.5
    atr_multiplier_tp: float = 3.0  # R:R 1:2 по умолчанию


def calc_stop_and_target(
    entry: float, atr_value: float, side: SignalSide, params: RiskParams | None = None
) -> tuple[float, float]:
    """Возвращает (stop_loss, take_profit) на основе ATR на момент сигнала.

    Это информационные уровни для сигнала (v1 без реального исполнения ордеров) —
    когда дойдёт очередь до авто-торговли, этот же модуль будет использоваться
    для реального выставления SL/TP ордеров.
    """
    p = params or RiskParams()
    sl_dist = atr_value * p.atr_multiplier_sl
    tp_dist = atr_value * p.atr_multiplier_tp

    if side == SignalSide.LONG:
        return entry - sl_dist, entry + tp_dist
    return entry + sl_dist, entry - tp_dist
