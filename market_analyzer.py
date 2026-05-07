"""
Market Analyzer - Визначення режиму ринку та параметрів для торгівлі
"""
import pandas as pd
import numpy as np
from typing import Dict, Tuple


# =============================================================================
# РЕЖИМИ РИНКУ
# =============================================================================

class MarketRegime:
    STRONG_TREND = "STRONG_TREND"
    WEAK_TREND = "WEAK_TREND"
    RANGE = "RANGE"
    CHAOS = "CHAOS"


# =============================================================================
# ІНДИКАТОРИ
# =============================================================================

def calculate_adx(df: pd.DataFrame, period: int = 14) -> float:
    """Average Directional Index - сила тренду"""
    high = df['high']
    low = df['low']
    close = df['close']

    # True Range
    tr1 = high - low
    tr2 = abs(high - close.shift(1))
    tr3 = abs(low - close.shift(1))
    tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
    atr = tr.rolling(period).mean()

    # Directional Movement
    up_move = high - high.shift(1)
    down_move = low.shift(1) - low

    plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0)
    minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0)

    plus_di = 100 * pd.Series(plus_dm).rolling(period).mean() / atr
    minus_di = 100 * pd.Series(minus_dm).rolling(period).mean() / atr

    dx = 100 * abs(plus_di - minus_di) / (plus_di + minus_di)
    adx = dx.rolling(period).mean()

    return float(adx.iloc[-1]) if not adx.empty else 0


def calculate_rsi(df: pd.DataFrame, period: int = 14) -> float:
    """Relative Strength Index"""
    close = df['close']
    delta = close.diff()

    gain = delta.where(delta > 0, 0).rolling(period).mean()
    loss = -delta.where(delta < 0, 0).rolling(period).mean()

    rs = gain / loss
    rsi = 100 - (100 / (1 + rs))

    return float(rsi.iloc[-1]) if not rsi.empty else 50


def calculate_macd(df: pd.DataFrame, fast: int = 12, slow: int = 26, signal: int = 9) -> Tuple[float, float, float]:
    """MACD - Moving Average Convergence Divergence"""
    close = df['close']

    ema_fast = close.ewm(span=fast, adjust=False).mean()
    ema_slow = close.ewm(span=slow, adjust=False).mean()

    macd_line = ema_fast - ema_slow
    signal_line = macd_line.ewm(span=signal, adjust=False).mean()
    histogram = macd_line - signal_line

    return (
        float(macd_line.iloc[-1]),
        float(signal_line.iloc[-1]),
        float(histogram.iloc[-1])
    )


def calculate_bollinger_bands(df: pd.DataFrame, period: int = 20, std_dev: float = 2.0) -> Tuple[float, float, float]:
    """Bollinger Bands"""
    close = df['close']

    sma = close.rolling(period).mean()
    std = close.rolling(period).std()

    upper = sma + (std * std_dev)
    lower = sma - (std * std_dev)

    return (
        float(upper.iloc[-1]),
        float(sma.iloc[-1]),
        float(lower.iloc[-1])
    )


def calculate_atr(df: pd.DataFrame, period: int = 14) -> float:
    """Average True Range - волатильність"""
    high = df['high']
    low = df['low']
    close = df['close']

    tr1 = high - low
    tr2 = abs(high - close.shift(1))
    tr3 = abs(low - close.shift(1))

    tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
    atr = tr.rolling(period).mean()

    return float(atr.iloc[-1]) if not atr.empty else 0


def calculate_volume_ratio(df: pd.DataFrame, period: int = 20) -> float:
    """Відношення поточного об'єму до середнього"""
    volume = df['volume']
    avg_volume = volume.rolling(period).mean()

    current_volume = float(volume.iloc[-1])
    avg = float(avg_volume.iloc[-1])

    return current_volume / avg if avg > 0 else 1.0


def calculate_ema_slope(df: pd.DataFrame, period: int = 50) -> float:
    """Нахил EMA - напрямок тренду"""
    close = df['close']
    ema = close.ewm(span=period, adjust=False).mean()

    # Нахил за останні 5 свічок
    slope = (ema.iloc[-1] - ema.iloc[-6]) / ema.iloc[-6] * 100

    return float(slope)


# =============================================================================
# ВИЗНАЧЕННЯ РЕЖИМУ РИНКУ
# =============================================================================

def detect_market_regime(df: pd.DataFrame) -> Dict:
    """
    Визначає режим ринку на основі множини індикаторів

    Returns:
        {
            'regime': MarketRegime,
            'confidence': float (0-1),
            'indicators': dict,
            'recommendation': str
        }
    """

    # Рахуємо всі індикатори
    adx = calculate_adx(df)
    rsi = calculate_rsi(df)
    macd, macd_signal, macd_hist = calculate_macd(df)
    bb_upper, bb_middle, bb_lower = calculate_bollinger_bands(df)
    atr = calculate_atr(df)
    volume_ratio = calculate_volume_ratio(df)
    ema_slope = calculate_ema_slope(df)

    current_price = float(df['close'].iloc[-1])

    # Волатильність (нормалізована)
    volatility = (atr / current_price) * 100

    # BB Width (ширина смуг)
    bb_width = ((bb_upper - bb_lower) / bb_middle) * 100

    indicators = {
        'adx': adx,
        'rsi': rsi,
        'macd': macd,
        'macd_signal': macd_signal,
        'macd_hist': macd_hist,
        'atr': atr,
        'volatility': volatility,
        'volume_ratio': volume_ratio,
        'ema_slope': ema_slope,
        'bb_width': bb_width,
        'price': current_price
    }

    # Визначаємо режим
    regime, confidence = _classify_regime(indicators)
    recommendation = _get_recommendation(regime, indicators)

    return {
        'regime': regime,
        'confidence': confidence,
        'indicators': indicators,
        'recommendation': recommendation
    }


def _classify_regime(ind: Dict) -> Tuple[str, float]:
    """Класифікує режим ринку"""

    adx = ind['adx']
    volatility = ind['volatility']
    volume_ratio = ind['volume_ratio']
    ema_slope = abs(ind['ema_slope'])

    # CHAOS - аномальні умови
    if volume_ratio > 3.0 or volatility > 5.0:
        return MarketRegime.CHAOS, 0.9

    # STRONG_TREND - сильний тренд
    if adx > 25 and ema_slope > 0.5:
        confidence = min(0.95, (adx / 40) + (ema_slope / 2))
        return MarketRegime.STRONG_TREND, confidence

    # WEAK_TREND - слабкий тренд
    if 15 < adx <= 25 and ema_slope > 0.2:
        confidence = 0.6 + (adx / 50)
        return MarketRegime.WEAK_TREND, confidence

    # RANGE - флет
    if adx <= 15 and ema_slope < 0.2:
        confidence = 0.7 + (0.3 * (1 - adx / 15))
        return MarketRegime.RANGE, confidence

    # За замовчуванням - RANGE з низькою впевненістю
    return MarketRegime.RANGE, 0.5


def _get_recommendation(regime: str, ind: Dict) -> str:
    """Генерує рекомендацію для режиму"""

    rsi = ind['rsi']
    macd_hist = ind['macd_hist']
    ema_slope = ind['ema_slope']

    if regime == MarketRegime.STRONG_TREND:
        if ema_slope > 0 and macd_hist > 0:
            return "LONG" if rsi < 70 else "WAIT"
        elif ema_slope < 0 and macd_hist < 0:
            return "SHORT" if rsi > 30 else "WAIT"
        return "WAIT"

    elif regime == MarketRegime.WEAK_TREND:
        if ema_slope > 0 and rsi < 60:
            return "LONG_CAUTIOUS"
        elif ema_slope < 0 and rsi > 40:
            return "SHORT_CAUTIOUS"
        return "WAIT"

    elif regime == MarketRegime.RANGE:
        if rsi < 35:
            return "LONG_RANGE"
        elif rsi > 65:
            return "SHORT_RANGE"
        return "WAIT"

    else:  # CHAOS
        return "NO_TRADE"


# =============================================================================
# ДОПОМІЖНІ ФУНКЦІЇ
# =============================================================================

def get_regime_emoji(regime: str) -> str:
    """Емодзі для режиму"""
    emojis = {
        MarketRegime.STRONG_TREND: "🚀",
        MarketRegime.WEAK_TREND: "📈",
        MarketRegime.RANGE: "📊",
        MarketRegime.CHAOS: "⚠️"
    }
    return emojis.get(regime, "❓")


def get_regime_description(regime: str) -> str:
    """Опис режиму"""
    descriptions = {
        MarketRegime.STRONG_TREND: "Сильний тренд",
        MarketRegime.WEAK_TREND: "Слабкий тренд",
        MarketRegime.RANGE: "Флет (бічний рух)",
        MarketRegime.CHAOS: "Хаос (аномалії)"
    }
    return descriptions.get(regime, "Невідомо")
