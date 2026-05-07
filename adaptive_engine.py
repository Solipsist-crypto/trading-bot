"""
Adaptive Engine - AI модуль вибору стратегії та генерації сигналів
"""
import pandas as pd
from typing import Dict, Optional
import market_analyzer
import risk_manager


# =============================================================================
# СТРАТЕГІЇ
# =============================================================================

class TradingStrategy:
    TREND_FOLLOWING = "TREND_FOLLOWING"
    BREAKOUT = "BREAKOUT"
    MEAN_REVERSION = "MEAN_REVERSION"
    NO_TRADE = "NO_TRADE"


# =============================================================================
# ВИБІР СТРАТЕГІЇ
# =============================================================================

def select_strategy(market_analysis: Dict) -> str:
    """
    Вибирає оптимальну стратегію на основі режиму ринку

    Args:
        market_analysis: Результат з market_analyzer.detect_market_regime()

    Returns:
        Назва стратегії
    """

    regime = market_analysis['regime']
    confidence = market_analysis['confidence']
    recommendation = market_analysis['recommendation']

    # CHAOS - не торгуємо
    if regime == market_analyzer.MarketRegime.CHAOS:
        return TradingStrategy.NO_TRADE

    # Низька впевненість - не торгуємо
    if confidence < 0.5:
        return TradingStrategy.NO_TRADE

    # STRONG_TREND - Trend Following
    if regime == market_analyzer.MarketRegime.STRONG_TREND:
        return TradingStrategy.TREND_FOLLOWING

    # WEAK_TREND - Breakout
    if regime == market_analyzer.MarketRegime.WEAK_TREND:
        return TradingStrategy.BREAKOUT

    # RANGE - Mean Reversion
    if regime == market_analyzer.MarketRegime.RANGE:
        return TradingStrategy.MEAN_REVERSION

    return TradingStrategy.NO_TRADE


# =============================================================================
# ГЕНЕРАЦІЯ СИГНАЛІВ
# =============================================================================

def generate_signal(
    df: pd.DataFrame,
    market_analysis: Dict,
    strategy: str,
    balance: float,
    win_rate: float,
    current_drawdown: float,
    peak_balance: float
) -> Optional[Dict]:
    """
    Генерує торговий сигнал

    Returns:
        {
            'action': 'LONG' | 'SHORT' | 'CLOSE' | None,
            'entry_price': float,
            'position_size': float,
            'leverage': int,
            'stop_loss': float,
            'take_profit': float,
            'strategy': str,
            'confidence': float,
            'reason': str
        }
        або None якщо немає сигналу
    """

    if strategy == TradingStrategy.NO_TRADE:
        return None

    indicators = market_analysis['indicators']
    confidence = market_analysis['confidence']
    regime = market_analysis['regime']

    # Генеруємо сигнал залежно від стратегії
    if strategy == TradingStrategy.TREND_FOLLOWING:
        signal = _trend_following_signal(indicators, confidence)
    elif strategy == TradingStrategy.BREAKOUT:
        signal = _breakout_signal(indicators, confidence)
    elif strategy == TradingStrategy.MEAN_REVERSION:
        signal = _mean_reversion_signal(indicators, confidence)
    else:
        return None

    if not signal:
        return None

    # Розраховуємо розмір позиції
    position_info = risk_manager.calculate_position_size(
        balance=balance,
        win_rate=win_rate,
        current_drawdown=current_drawdown,
        volatility=indicators['volatility'],
        confidence=confidence
    )

    # Розраховуємо стопи
    stops = risk_manager.calculate_stops(
        entry_price=indicators['price'],
        direction=signal['action'],
        volatility=indicators['volatility'],
        regime=regime
    )

    return {
        'action': signal['action'],
        'entry_price': indicators['price'],
        'position_size': position_info['position_size'],
        'leverage': position_info['leverage'],
        'stop_loss': stops['stop_loss'],
        'take_profit': stops['take_profit'],
        'trailing_stop': stops['trailing_stop'],
        'strategy': strategy,
        'confidence': confidence,
        'reason': signal['reason'],
        'risk_level': position_info['risk_level']
    }


# =============================================================================
# СТРАТЕГІЯ: TREND FOLLOWING
# =============================================================================

def _trend_following_signal(indicators: Dict, confidence: float) -> Optional[Dict]:
    """
    Сигнали для Trend Following стратегії

    Логіка:
    - LONG: EMA slope > 0, MACD > signal, RSI < 70
    - SHORT: EMA slope < 0, MACD < signal, RSI > 30
    """

    ema_slope = indicators['ema_slope']
    macd = indicators['macd']
    macd_signal = indicators['macd_signal']
    rsi = indicators['rsi']

    # LONG сигнал
    if ema_slope > 0.3 and macd > macd_signal and rsi < 70:
        return {
            'action': 'LONG',
            'reason': f"Тренд вгору: EMA slope {ema_slope:.2f}%, MACD бичачий, RSI {rsi:.0f}"
        }

    # SHORT сигнал
    if ema_slope < -0.3 and macd < macd_signal and rsi > 30:
        return {
            'action': 'SHORT',
            'reason': f"Тренд вниз: EMA slope {ema_slope:.2f}%, MACD ведмежий, RSI {rsi:.0f}"
        }

    return None


# =============================================================================
# СТРАТЕГІЯ: BREAKOUT
# =============================================================================

def _breakout_signal(indicators: Dict, confidence: float) -> Optional[Dict]:
    """
    Сигнали для Breakout стратегії

    Логіка:
    - LONG: Ціна пробиває верхню BB, RSI > 50, об'єм високий
    - SHORT: Ціна пробиває нижню BB, RSI < 50, об'єм високий
    """

    price = indicators['price']
    rsi = indicators['rsi']
    volume_ratio = indicators['volume_ratio']
    ema_slope = indicators['ema_slope']

    # Потрібен підвищений об'єм для пробиття
    if volume_ratio < 1.2:
        return None

    # LONG сигнал
    if ema_slope > 0.2 and rsi > 50 and rsi < 65:
        return {
            'action': 'LONG',
            'reason': f"Пробиття вгору: об'єм x{volume_ratio:.1f}, RSI {rsi:.0f}"
        }

    # SHORT сигнал
    if ema_slope < -0.2 and rsi < 50 and rsi > 35:
        return {
            'action': 'SHORT',
            'reason': f"Пробиття вниз: об'єм x{volume_ratio:.1f}, RSI {rsi:.0f}"
        }

    return None


# =============================================================================
# СТРАТЕГІЯ: MEAN REVERSION
# =============================================================================

def _mean_reversion_signal(indicators: Dict, confidence: float) -> Optional[Dict]:
    """
    Сигнали для Mean Reversion стратегії

    Логіка:
    - LONG: RSI < 35 (перепроданість)
    - SHORT: RSI > 65 (перекупленість)
    """

    rsi = indicators['rsi']
    bb_width = indicators['bb_width']

    # У вузькому діапазоні Mean Reversion працює краще
    if bb_width > 5.0:
        return None

    # LONG сигнал
    if rsi < 35:
        return {
            'action': 'LONG',
            'reason': f"Перепроданість: RSI {rsi:.0f}"
        }

    # SHORT сигнал
    if rsi > 65:
        return {
            'action': 'SHORT',
            'reason': f"Перекупленість: RSI {rsi:.0f}"
        }

    return None


# =============================================================================
# ПЕРЕВІРКА ВИХОДУ З ПОЗИЦІЇ
# =============================================================================

def check_exit_signal(
    position: Dict,
    current_price: float,
    indicators: Dict
) -> Optional[Dict]:
    """
    Перевіряє чи потрібно закривати позицію

    Args:
        position: Поточна позиція
        current_price: Поточна ціна
        indicators: Поточні індикатори

    Returns:
        {'action': 'CLOSE', 'reason': str} або None
    """

    direction = position['direction']
    entry_price = position['entry_price']
    stop_loss = position['stop_loss']
    take_profit = position['take_profit']
    trailing_stop = position.get('trailing_stop', False)

    # Перевірка стоп-лоссу
    if direction == 'LONG' and current_price <= stop_loss:
        return {'action': 'CLOSE', 'reason': 'Стоп-лосс'}

    if direction == 'SHORT' and current_price >= stop_loss:
        return {'action': 'CLOSE', 'reason': 'Стоп-лосс'}

    # Перевірка тейк-профіту
    if direction == 'LONG' and current_price >= take_profit:
        return {'action': 'CLOSE', 'reason': 'Тейк-профіт'}

    if direction == 'SHORT' and current_price <= take_profit:
        return {'action': 'CLOSE', 'reason': 'Тейк-профіт'}

    # Trailing stop (якщо увімкнено)
    if trailing_stop:
        exit_signal = _check_trailing_stop(position, current_price)
        if exit_signal:
            return exit_signal

    # Зміна режиму ринку (опціонально)
    # Якщо ринок перейшов в CHAOS - закриваємо
    # Це можна додати пізніше

    return None


def _check_trailing_stop(position: Dict, current_price: float) -> Optional[Dict]:
    """Перевіряє trailing stop"""

    direction = position['direction']
    entry_price = position['entry_price']
    highest_price = position.get('highest_price', entry_price)
    lowest_price = position.get('lowest_price', entry_price)

    trailing_pct = 0.02  # 2%

    if direction == 'LONG':
        # Оновлюємо максимум
        if current_price > highest_price:
            position['highest_price'] = current_price
            highest_price = current_price

        # Перевіряємо відкат від максимуму
        if current_price <= highest_price * (1 - trailing_pct):
            return {'action': 'CLOSE', 'reason': 'Trailing stop'}

    else:  # SHORT
        # Оновлюємо мінімум
        if current_price < lowest_price:
            position['lowest_price'] = current_price
            lowest_price = current_price

        # Перевіряємо відкат від мінімуму
        if current_price >= lowest_price * (1 + trailing_pct):
            return {'action': 'CLOSE', 'reason': 'Trailing stop'}

    return None


# =============================================================================
# ДОПОМІЖНІ ФУНКЦІЇ
# =============================================================================

def get_strategy_emoji(strategy: str) -> str:
    """Емодзі для стратегії"""
    emojis = {
        TradingStrategy.TREND_FOLLOWING: "🚀",
        TradingStrategy.BREAKOUT: "💥",
        TradingStrategy.MEAN_REVERSION: "🔄",
        TradingStrategy.NO_TRADE: "⏸️"
    }
    return emojis.get(strategy, "❓")


def get_strategy_description(strategy: str) -> str:
    """Опис стратегії"""
    descriptions = {
        TradingStrategy.TREND_FOLLOWING: "Слідування за трендом",
        TradingStrategy.BREAKOUT: "Пробиття рівнів",
        TradingStrategy.MEAN_REVERSION: "Повернення до середнього",
        TradingStrategy.NO_TRADE: "Не торгуємо"
    }
    return descriptions.get(strategy, "Невідомо")
