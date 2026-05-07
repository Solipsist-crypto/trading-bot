import pandas as pd
import numpy as np
import math

# =============================================================================
# НАЛАШТУВАННЯ ГРІД СТРАТЕГІЇ
# =============================================================================

# --- Монети ---
SYMBOLS = ["ETHUSDT"]  # Стартова монета
AVAILABLE_SYMBOLS = [
    "ETHUSDT", "BTCUSDT", "SOLUSDT", "BNBUSDT", "ADAUSDT",
    "DOGEUSDT", "MATICUSDT", "DOTUSDT", "AVAXUSDT", "LINKUSDT"
]  # Доступні для підключення (до 10 монет)

# --- Капітал ---
BUDGET_PER_SYMBOL = 120  # Фіксовано $120 на кожну монету
GRID_BUDGET_PERCENT = 0.75  # 75% ($90) на грід
TREND_BUDGET_PERCENT = 0.25  # 25% ($30) на тренд

# --- Плече ---
LEVERAGE = 12                        # x12 — баланс між ефективністю і ризиком

# --- Сітка ---
GRID_LEVELS = 4                     # Рівнів з кожного боку (менше рівнів = більше qty на рівень)
ATR_PERIOD = 14                     # Період ATR
ATR_MULTIPLIER = 0.3                # Крок = ATR * множник (більший крок = рідші але надійніші спрацювання)
GRID_RANGE_ATR = 5.0                # Діапазон сітки = ATR * це (ширша сітка = менше перебудов)

# --- Захист ---
STOP_LOSS_ATR = 6.0                 # Стоп якщо ціна виходить за ATR*6 (м'якіший контроль)
REBUILD_ATR_CHANGE = 0.5            # Перебудова якщо ATR змінився на 50%+ (менше перебудов)
MAX_DAILY_LOSS = None               # Вимкнено (було 30.0)
SOFT_STOP_LOSS_ATR = 4.0            # М'яке попередження при виході за ATR*4

# --- Trend Filter ---
EMA_SHORT = 50                      # Коротка EMA для визначення тренду
EMA_LONG = 200                      # Довга EMA для визначення тренду
TREND_THRESHOLD = 0.05              # 5% відхилення від EMA200 = сильний тренд

# --- Trend Trading ---
TRAILING_STOP_PERCENT = 0.02        # 2% trailing stop для трендової торгівлі


# =============================================================================
# EMA РОЗРАХУНОК
# =============================================================================

def calculate_ema(df: pd.DataFrame, period: int) -> float:
    """Exponential Moving Average"""
    close = df['close']
    ema = close.ewm(span=period, adjust=False).mean()
    return float(ema.iloc[-1])


def detect_market_mode(df: pd.DataFrame, current_price: float) -> str:
    """
    Визначає режим ринку на основі EMA.

    Повертає:
      'FLAT' — ціна між EMA50 і EMA200, грід працює повністю
      'TREND_UP' — сильний тренд вгору, обережна торгівля
      'TREND_DOWN' — сильний тренд вниз, обережна торгівля або пауза
    """
    ema50 = calculate_ema(df, EMA_SHORT)
    ema200 = calculate_ema(df, EMA_LONG)

    # Відхилення від EMA200
    deviation = (current_price - ema200) / ema200

    # Сильний тренд вгору
    if deviation > TREND_THRESHOLD and ema50 > ema200:
        return 'TREND_UP'

    # Сильний тренд вниз
    if deviation < -TREND_THRESHOLD and ema50 < ema200:
        return 'TREND_DOWN'

    # Флет (бічний рух)
    return 'FLAT'


# =============================================================================
# ATR
# =============================================================================

def calculate_atr(df: pd.DataFrame, period: int = ATR_PERIOD) -> float:
    """Average True Range"""
    high = df['high']
    low = df['low']
    close = df['close']
    tr1 = high - low
    tr2 = (high - close.shift(1)).abs()
    tr3 = (low - close.shift(1)).abs()
    tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
    return float(tr.rolling(period).mean().iloc[-1])


# =============================================================================
# ПОБУДОВА СІТКИ
# =============================================================================

def build_grid(current_price: float, atr: float) -> dict:
    """
    Будує сітку ордерів навколо поточної ціни на основі ATR.

    Повертає:
      buy_levels   — список цін buy ордерів (нижче ціни)
      sell_levels  — список цін sell ордерів (вище ціни)
      grid_step    — крок між рівнями
      upper_bound  — верхня межа діапазону
      lower_bound  — нижня межа діапазону
      stop_loss    — ціна примусового виходу
      soft_stop    — ціна попередження
    """
    grid_step = atr * ATR_MULTIPLIER
    # Мінімальний крок — 0.1% від ціни (захист від мікрокроків)
    min_step = current_price * 0.001
    grid_step = round(max(grid_step, min_step), 6)

    buy_levels = [round(current_price - grid_step * i, 4) for i in range(1, GRID_LEVELS + 1)]
    buy_levels = [l for l in buy_levels if l > 0]

    sell_levels = [round(current_price + grid_step * i, 4) for i in range(1, GRID_LEVELS + 1)]

    half_range = atr * GRID_RANGE_ATR / 2
    upper_bound = round(current_price + half_range, 4)
    lower_bound = round(max(current_price - half_range, 0.0001), 4)
    stop_loss = round(max(current_price - atr * STOP_LOSS_ATR, 0.0001), 4)
    soft_stop = round(max(current_price - atr * SOFT_STOP_LOSS_ATR, 0.0001), 4)

    return {
        "buy_levels": buy_levels,
        "sell_levels": sell_levels,
        "grid_step": grid_step,
        "upper_bound": upper_bound,
        "lower_bound": lower_bound,
        "stop_loss": stop_loss,
        "soft_stop": soft_stop,
        "center_price": current_price,
        "atr": atr,
    }


def should_rebuild_grid(current_price: float, grid: dict, new_atr: float) -> bool:
    """Перебудовуємо сітку якщо ціна вийшла за діапазон або ATR різко змінився"""
    price_out = not (grid['lower_bound'] <= current_price <= grid['upper_bound'])
    atr_changed = abs(new_atr - grid['atr']) / grid['atr'] > REBUILD_ATR_CHANGE
    return price_out or atr_changed


# =============================================================================
# РОЗРАХУНОК QTY
# =============================================================================

def calculate_qty(price: float, budget_usd: float = BUDGET_PER_SYMBOL,
                  grid_levels: int = GRID_LEVELS, leverage: int = LEVERAGE,
                  qty_step: float = None) -> float:
    """Qty на кожен рівень — бюджет рівномірно між усіма buy-рівнями"""
    capital_per_level = (budget_usd * leverage) / grid_levels
    qty = capital_per_level / price

    if qty_step and qty_step > 0:
        qty = math.floor(qty / qty_step) * qty_step
        step_str = f"{qty_step:.10f}".rstrip('0')
        decimals = len(step_str.split('.')[-1]) if '.' in step_str else 0
        return round(qty, decimals)

    if price > 1000:
        return round(qty, 3)
    if price > 50:
        return round(qty, 2)
    return round(qty, 1)


def get_profit_per_grid(grid_step: float, qty: float) -> float:
    """Орієнтовний прибуток з одного спрацювання buy→sell"""
    return round(grid_step * qty, 4)