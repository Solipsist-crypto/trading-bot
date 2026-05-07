"""
Risk Manager - Динамічний ризик-менеджмент
"""
import math
from typing import Dict, Optional


# =============================================================================
# НАЛАШТУВАННЯ
# =============================================================================

BASE_POSITION_SIZE = 50.0           # Базовий розмір позиції в $
MAX_POSITION_SIZE = 80.0            # Максимальний розмір позиції
MIN_POSITION_SIZE = 20.0            # Мінімальний розмір позиції
MAX_LEVERAGE = 10                   # Максимальне плече
MAX_DRAWDOWN = 0.15                 # Максимальна просадка 15%
MAX_DAILY_TRADES = 10               # Максимум угод на день
ANOMALY_THRESHOLD = 0.05            # 5% зміна за 1 хвилину = аномалія


# =============================================================================
# РОЗРАХУНОК РОЗМІРУ ПОЗИЦІЇ
# =============================================================================

def calculate_position_size(
    balance: float,
    win_rate: float,
    current_drawdown: float,
    volatility: float,
    confidence: float
) -> Dict:
    """
    Динамічний розрахунок розміру позиції

    Args:
        balance: Поточний баланс
        win_rate: Win rate останніх угод (0-1)
        current_drawdown: Поточна просадка (0-1)
        volatility: Волатильність ринку (%)
        confidence: Впевненість в сигналі (0-1)

    Returns:
        {
            'position_size': float,
            'leverage': int,
            'risk_level': str,
            'reason': str
        }
    """

    # Базовий розмір
    position = BASE_POSITION_SIZE

    # Коригування на win rate
    if win_rate > 0:
        win_rate_factor = win_rate / 0.5  # 50% = нейтраль
        position *= win_rate_factor
    else:
        position *= 0.5  # Якщо немає історії - обережно

    # Коригування на просадку
    if current_drawdown > 0:
        drawdown_factor = 1 - current_drawdown
        position *= drawdown_factor

    # Коригування на волатильність
    if volatility > 2.0:
        volatility_factor = 2.0 / volatility
        position *= volatility_factor

    # Коригування на впевненість
    position *= confidence

    # Обмеження
    position = max(MIN_POSITION_SIZE, min(MAX_POSITION_SIZE, position))

    # Розрахунок плеча
    leverage = _calculate_leverage(volatility, confidence)

    # Рівень ризику
    risk_level = _assess_risk_level(position, leverage, current_drawdown)

    # Причина
    reason = _generate_reason(win_rate, current_drawdown, volatility, confidence)

    return {
        'position_size': round(position, 2),
        'leverage': leverage,
        'risk_level': risk_level,
        'reason': reason
    }


def _calculate_leverage(volatility: float, confidence: float) -> int:
    """Розраховує оптимальне плече"""

    # Базове плече
    leverage = MAX_LEVERAGE

    # Зменшуємо при високій волатильності
    if volatility > 3.0:
        leverage = 2
    elif volatility > 4.0:
        leverage = 1

    # Зменшуємо при низькій впевненості
    if confidence < 0.6:
        leverage = min(leverage, 2)

    return max(1, leverage)


def _assess_risk_level(position: float, leverage: int, drawdown: float) -> str:
    """Оцінює рівень ризику"""

    risk_score = (position / BASE_POSITION_SIZE) * leverage * (1 + drawdown)

    if risk_score < 1.5:
        return "LOW"
    elif risk_score < 2.5:
        return "MEDIUM"
    else:
        return "HIGH"


def _generate_reason(win_rate: float, drawdown: float, volatility: float, confidence: float) -> str:
    """Генерує пояснення розміру позиції"""

    reasons = []

    if win_rate > 0.6:
        reasons.append("високий win rate")
    elif win_rate < 0.4:
        reasons.append("низький win rate")

    if drawdown > 0.05:
        reasons.append(f"просадка {drawdown*100:.1f}%")

    if volatility > 3.0:
        reasons.append("висока волатильність")

    if confidence < 0.6:
        reasons.append("низька впевненість")

    if not reasons:
        return "стандартні умови"

    return ", ".join(reasons)


# =============================================================================
# ЗАХИСТ ВІД АНОМАЛІЙ
# =============================================================================

def check_anomaly(current_price: float, prev_price: float, time_diff_seconds: int) -> Dict:
    """
    Перевіряє чи є аномалія (різка зміна ціни)

    Returns:
        {
            'is_anomaly': bool,
            'change_pct': float,
            'cooldown_minutes': int
        }
    """

    if prev_price == 0 or time_diff_seconds == 0:
        return {'is_anomaly': False, 'change_pct': 0, 'cooldown_minutes': 0}

    change_pct = abs(current_price - prev_price) / prev_price

    # Нормалізуємо до 1 хвилини
    change_per_minute = change_pct * (60 / time_diff_seconds)

    is_anomaly = change_per_minute > ANOMALY_THRESHOLD

    cooldown = 30 if is_anomaly else 0  # 30 хвилин cooldown

    return {
        'is_anomaly': is_anomaly,
        'change_pct': change_pct * 100,
        'cooldown_minutes': cooldown
    }


# =============================================================================
# ПЕРЕВІРКА ЛІМІТІВ
# =============================================================================

def check_trading_limits(
    current_drawdown: float,
    daily_trades_count: int,
    last_anomaly_time: Optional[int] = None,
    current_time: Optional[int] = None
) -> Dict:
    """
    Перевіряє чи можна торгувати

    Returns:
        {
            'can_trade': bool,
            'reason': str
        }
    """

    # Перевірка максимальної просадки
    if current_drawdown >= MAX_DRAWDOWN:
        return {
            'can_trade': False,
            'reason': f"Досягнуто максимальну просадку {MAX_DRAWDOWN*100:.0f}%"
        }

    # Перевірка денного ліміту угод
    if daily_trades_count >= MAX_DAILY_TRADES:
        return {
            'can_trade': False,
            'reason': f"Досягнуто денний ліміт {MAX_DAILY_TRADES} угод"
        }

    # Перевірка cooldown після аномалії
    if last_anomaly_time and current_time:
        time_since_anomaly = (current_time - last_anomaly_time) / 60  # хвилини
        if time_since_anomaly < 30:
            return {
                'can_trade': False,
                'reason': f"Cooldown після аномалії ({30 - int(time_since_anomaly)} хв)"
            }

    return {
        'can_trade': True,
        'reason': "Всі перевірки пройдено"
    }


# =============================================================================
# РОЗРАХУНОК СТОПІВ
# =============================================================================

def calculate_stops(
    entry_price: float,
    direction: str,
    volatility: float,
    regime: str
) -> Dict:
    """
    Розраховує стоп-лосс і тейк-профіт

    Args:
        entry_price: Ціна входу
        direction: 'LONG' або 'SHORT'
        volatility: Волатильність (%)
        regime: Режим ринку

    Returns:
        {
            'stop_loss': float,
            'take_profit': float,
            'trailing_stop': bool,
            'risk_reward': float
        }
    """

    # Базові значення залежно від режиму
    if regime == "STRONG_TREND":
        stop_pct = 0.015  # 1.5%
        tp_pct = 0.03     # 3%
        trailing = True
    elif regime == "WEAK_TREND":
        stop_pct = 0.012  # 1.2%
        tp_pct = 0.02     # 2%
        trailing = True
    else:  # RANGE
        stop_pct = 0.008  # 0.8%
        tp_pct = 0.01     # 1%
        trailing = False

    # Коригування на волатильність
    if volatility > 2.0:
        stop_pct *= (volatility / 2.0)
        tp_pct *= (volatility / 2.0)

    # Розрахунок цін
    if direction == "LONG":
        stop_loss = entry_price * (1 - stop_pct)
        take_profit = entry_price * (1 + tp_pct)
    else:  # SHORT
        stop_loss = entry_price * (1 + stop_pct)
        take_profit = entry_price * (1 - tp_pct)

    risk_reward = tp_pct / stop_pct

    return {
        'stop_loss': round(stop_loss, 4),
        'take_profit': round(take_profit, 4),
        'trailing_stop': trailing,
        'risk_reward': round(risk_reward, 2)
    }


# =============================================================================
# СТАТИСТИКА
# =============================================================================

def calculate_win_rate(trades: list) -> float:
    """Розраховує win rate з останніх угод"""

    if not trades:
        return 0.5  # Нейтральний win rate

    winning_trades = sum(1 for t in trades if t.get('pnl', 0) > 0)
    total_trades = len(trades)

    return winning_trades / total_trades if total_trades > 0 else 0.5


def calculate_current_drawdown(current_balance: float, peak_balance: float) -> float:
    """Розраховує поточну просадку"""

    if peak_balance == 0:
        return 0.0

    drawdown = (peak_balance - current_balance) / peak_balance

    return max(0.0, drawdown)
