import os
import time
from datetime import datetime, time as dt_time
import telebot
import pandas as pd
from pybit.unified_trading import HTTP
from threading import Thread
import strategy
import database
import market_analyzer
import adaptive_engine
import risk_manager

# --- CONFIG ---
API_KEY = os.getenv("API_KEY")
API_SECRET = os.getenv("API_SECRET")
TG_TOKEN = os.getenv("TELEGRAM_TOKEN")
TG_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")

bot = telebot.TeleBot(TG_TOKEN)
session = HTTP(testnet=False, demo=True, api_key=API_KEY, api_secret=API_SECRET)
database.init_db()

# Стан торгівлі: { symbol: { position, strategy, entry_time, ... } }
trading_state = {}

# Кеш
qty_step_cache = {}
price_dec_cache = {}

# Час останньої конвертації профіту
last_profit_conversion = None

# Лічильник угод за день
daily_trades_count = 0
last_trade_date = None


# =============================================================================
# ДОПОМІЖНІ ФУНКЦІЇ
# =============================================================================

def get_qty_step(symbol: str) -> float:
    if symbol in qty_step_cache:
        return qty_step_cache[symbol]
    try:
        info = session.get_instruments_info(category="linear", symbol=symbol)
        step = float(info['result']['list'][0]['lotSizeFilter']['qtyStep'])
        qty_step_cache[symbol] = step
        return step
    except Exception as e:
        print(f"qty_step error {symbol}: {e}")
        return None


def get_price_precision(symbol: str) -> int:
    if symbol in price_dec_cache:
        return price_dec_cache[symbol]
    try:
        info = session.get_instruments_info(category="linear", symbol=symbol)
        tick = info['result']['list'][0]['priceFilter']['tickSize']
        tick_str = f"{float(tick):.10f}".rstrip('0')
        dec = len(tick_str.split('.')[-1]) if '.' in tick_str else 0
        price_dec_cache[symbol] = dec
        return dec
    except:
        return 2


def get_klines(symbol: str, limit: int = 50) -> pd.DataFrame:
    kline = session.get_kline(category="linear", symbol=symbol, interval="15", limit=limit)
    df = pd.DataFrame(kline['result']['list'],
                      columns=['time', 'open', 'high', 'low', 'close', 'volume', 'turnover'])
    df[['open', 'high', 'low', 'close', 'volume']] = \
        df[['open', 'high', 'low', 'close', 'volume']].astype(float)
    return df.iloc[::-1].reset_index(drop=True)


def get_current_price(symbol: str) -> float:
    res = session.get_tickers(category="linear", symbol=symbol)
    return float(res['result']['list'][0]['lastPrice'])


def set_leverage(symbol: str):
    try:
        session.set_leverage(category="linear", symbol=symbol,
                             buyLeverage=str(strategy.LEVERAGE),
                             sellLeverage=str(strategy.LEVERAGE))
    except:
        pass


def cancel_all_orders(symbol: str):
    try:
        session.cancel_all_orders(category="linear", symbol=symbol)
    except Exception as e:
        print(f"cancel_all_orders {symbol}: {e}")


def close_all_positions(symbol: str):
    try:
        res = session.get_positions(category="linear", symbol=symbol)
        for p in res['result']['list']:
            size = float(p.get('size') or 0)
            if size > 0:
                close_side = "Sell" if p['side'] == "Buy" else "Buy"
                session.place_order(category="linear", symbol=symbol,
                                    side=close_side, orderType="Market",
                                    qty=str(size), reduceOnly=True)
    except Exception as e:
        print(f"close_all_positions {symbol}: {e}")


def convert_profit_to_usdc():
    """Конвертує чистий прибуток в USDC для захисту"""
    try:
        # Отримуємо поточний баланс
        res = session.get_wallet_balance(accountType="UNIFIED", coin="USDT")
        current_balance = float(res['result']['list'][0]['coin'][0]['walletBalance'])

        # Отримуємо початковий баланс
        init_bal, init_time = database.get_initial_balance()
        if init_bal is None:
            print("Початковий баланс не зафіксований")
            return False

        # Враховуємо депозити/виводи
        adjustments = database.get_balance_adjustments_sum()
        adjusted_initial = init_bal + adjustments

        # Чистий прибуток = поточний баланс - (початковий + депозити - виводи)
        net_profit = current_balance - adjusted_initial

        if net_profit > 5:  # Конвертуємо тільки якщо прибуток > $5
            # Конвертація USDT → USDC через спот
            try:
                # Купуємо USDC за USDT
                session.place_order(
                    category="spot",
                    symbol="USDCUSDT",
                    side="Buy",
                    orderType="Market",
                    qty=str(round(net_profit, 2))
                )

                bot.send_message(TG_CHAT_ID,
                    f"💰 *Автоконвертація профіту о 12:00*\n\n"
                    f"📌 Початковий баланс: ${adjusted_initial:.2f}\n"
                    f"💵 Поточний баланс: ${current_balance:.2f}\n"
                    f"✅ Чистий прибуток: +${net_profit:.2f}\n\n"
                    f"🔒 Переведено ${net_profit:.2f} USDT → USDC\n"
                    f"💰 Залишок для торгівлі: ${adjusted_initial:.2f}",
                    parse_mode="Markdown")

                return True
            except Exception as e:
                bot.send_message(TG_CHAT_ID, f"⚠️ Помилка конвертації: {e}")
                return False
        else:
            print(f"Чистий прибуток ${net_profit:.2f} < $5, конвертація не потрібна")
            return False

    except Exception as e:
        print(f"Помилка перевірки балансу для конвертації: {e}")
        return False


# =============================================================================
# ТРЕНДОВА ТОРГІВЛЯ
# =============================================================================

def open_trend_position(symbol: str, direction: str, price: float):
    """Відкриває трендову позицію з trailing stop"""
    try:
        qty_step = get_qty_step(symbol)
        # 25% від бюджету на трендову позицію
        trend_budget = strategy.BUDGET_PER_SYMBOL * strategy.TREND_BUDGET_PERCENT
        qty = strategy.calculate_qty(price, trend_budget, 1, strategy.LEVERAGE, qty_step)

        if qty <= 0:
            return None

        side = "Buy" if direction == "TREND_UP" else "Sell"

        res = session.place_order(
            category="linear",
            symbol=symbol,
            side=side,
            orderType="Market",
            qty=str(qty)
        )

        if res['retCode'] == 0:
            return {
                'direction': direction,
                'entry_price': price,
                'qty': qty,
                'side': side,
                'highest_price': price if direction == "TREND_UP" else None,
                'lowest_price': price if direction == "TREND_DOWN" else None,
                'trailing_stop': None
            }
        return None

    except Exception as e:
        print(f"open_trend_position error {symbol}: {e}")
        return None


def update_trailing_stop(symbol: str, current_price: float, trend_pos: dict) -> bool:
    """Оновлює trailing stop і перевіряє чи потрібно закривати позицію

    Returns:
        True якщо позицію потрібно закрити, False якщо продовжуємо тримати
    """
    try:
        direction = trend_pos['direction']

        if direction == "TREND_UP":
            # Оновлюємо максимум
            if current_price > trend_pos['highest_price']:
                trend_pos['highest_price'] = current_price
                # Trailing stop = максимум - 2%
                trend_pos['trailing_stop'] = current_price * (1 - strategy.TRAILING_STOP_PERCENT)

            # Перевіряємо чи ціна пробила trailing stop
            if trend_pos['trailing_stop'] and current_price <= trend_pos['trailing_stop']:
                return True  # Закриваємо позицію

        elif direction == "TREND_DOWN":
            # Оновлюємо мінімум
            if current_price < trend_pos['lowest_price']:
                trend_pos['lowest_price'] = current_price
                # Trailing stop = мінімум + 2%
                trend_pos['trailing_stop'] = current_price * (1 + strategy.TRAILING_STOP_PERCENT)

            # Перевіряємо чи ціна пробила trailing stop
            if trend_pos['trailing_stop'] and current_price >= trend_pos['trailing_stop']:
                return True  # Закриваємо позицію

        return False

    except Exception as e:
        print(f"update_trailing_stop error: {e}")
        return False


def close_trend_position(symbol: str, trend_pos: dict, current_price: float):
    """Закриває трендову позицію"""
    try:
        side = "Sell" if trend_pos['side'] == "Buy" else "Buy"

        res = session.place_order(
            category="linear",
            symbol=symbol,
            side=side,
            orderType="Market",
            qty=str(trend_pos['qty']),
            reduceOnly=True
        )

        if res['retCode'] == 0:
            # Рахуємо PnL
            if trend_pos['direction'] == "TREND_UP":
                pnl = (current_price - trend_pos['entry_price']) * trend_pos['qty']
            else:
                pnl = (trend_pos['entry_price'] - current_price) * trend_pos['qty']

            # Логуємо в БД
            database.log_grid_fill(
                symbol, side, current_price,
                trend_pos['qty'], pnl
            )

            pnl_emoji = "💚" if pnl > 0 else "🔴"
            bot.send_message(TG_CHAT_ID,
                f"🎯 *ТРЕНДОВА ПОЗИЦІЯ ЗАКРИТА {symbol}*\n\n"
                f"📍 Вхід: {trend_pos['entry_price']}\n"
                f"📍 Вихід: {current_price}\n"
                f"{pnl_emoji} *PnL: {'+' if pnl >= 0 else ''}{pnl:.4f} USDT*\n"
                f"📊 Trailing stop спрацював",
                parse_mode="Markdown")

            return True

    except Exception as e:
        print(f"close_trend_position error {symbol}: {e}")
        return False


# =============================================================================
# ЛОГІКА СІТКИ
# =============================================================================

def place_grid_orders(symbol: str, grid: dict, qty: float, price_dec: int) -> dict:
    """
    Розставляє лімітні ордери по всіх рівнях.
    Повертає dict: { orderId: {side, price} }
    """
    orders = {}

    for level in grid['buy_levels']:
        try:
            level_r = round(level, price_dec)
            res = session.place_order(
                category="linear", symbol=symbol,
                side="Buy", orderType="Limit",
                qty=str(qty), price=str(level_r),
                timeInForce="GTC"
            )
            oid = res['result'].get('orderId')
            if oid:
                orders[oid] = {'side': 'Buy', 'price': level_r}
        except Exception as e:
            print(f"Grid Buy error {symbol} @ {level}: {e}")

    for level in grid['sell_levels']:
        try:
            level_r = round(level, price_dec)
            res = session.place_order(
                category="linear", symbol=symbol,
                side="Sell", orderType="Limit",
                qty=str(qty), price=str(level_r),
                timeInForce="GTC",
                reduceOnly=True
            )
            oid = res['result'].get('orderId')
            if oid:
                orders[oid] = {'side': 'Sell', 'price': level_r}
        except Exception as e:
            print(f"Grid Sell error {symbol} @ {level}: {e}")

    return orders


def init_grid(symbol: str, force_close: bool = False):
    """Ініціалізація або перебудова сітки

    Args:
        force_close: Якщо True, закриває всі позиції (для стоп-лоссу або PANIC).
                     Якщо False, зберігає позиції і просто перебудовує ордери.
    """
    print(f"[{symbol}] Ініціалізую сітку...")
    bot.send_message(TG_CHAT_ID, f"⏳ Будую сітку *{symbol}*...", parse_mode="Markdown")

    cancel_all_orders(symbol)

    # Закриваємо позиції тільки якщо це примусове закриття (стоп-лосс)
    if force_close:
        close_all_positions(symbol)

    time.sleep(2)

    set_leverage(symbol)

    df = get_klines(symbol)
    price = get_current_price(symbol)
    atr = strategy.calculate_atr(df)
    grid = strategy.build_grid(price, atr)

    qty_step = get_qty_step(symbol)
    price_dec = get_price_precision(symbol)

    # Використовуємо 75% бюджету для гріда
    grid_budget = strategy.BUDGET_PER_SYMBOL * strategy.GRID_BUDGET_PERCENT
    qty = strategy.calculate_qty(price, grid_budget,
                                  strategy.GRID_LEVELS, strategy.LEVERAGE, qty_step)

    if qty <= 0:
        msg = f"❌ *{symbol}* — qty=0. Бюджет занадто малий для цієї монети."
        bot.send_message(TG_CHAT_ID, msg, parse_mode="Markdown")
        print(f"[{symbol}] qty=0, пропускаємо")
        return

    orders = place_grid_orders(symbol, grid, qty, price_dec)

    if not orders:
        bot.send_message(TG_CHAT_ID, f"❌ *{symbol}* — жоден ордер не виставився!", parse_mode="Markdown")
        return

    profit_per_step = strategy.get_profit_per_grid(grid['grid_step'], qty)

    # Визначаємо режим ринку
    market_mode = strategy.detect_market_mode(df, price)

    grid_state[symbol] = {
        'grid': grid,
        'qty': qty,
        'orders': orders,           # dict {orderId: {side, price}}
        'price_decimals': price_dec,
        'active': True,
        'created_at': datetime.now(),
        'profit_per_step': profit_per_step,
        'known_filled': set(),      # множина вже оброблених filled orderId
        'market_mode': market_mode, # FLAT, TREND_UP, TREND_DOWN
        'trend_position': None,     # Трендова позиція (якщо є)
    }

    mode_emoji = {"FLAT": "📊", "TREND_UP": "📈", "TREND_DOWN": "📉"}
    mode_text = {"FLAT": "Флет (повна торгівля)", "TREND_UP": "Тренд вгору (обережно)", "TREND_DOWN": "Тренд вниз (обережно)"}

    msg = (f"✅ *СІТКА {symbol} запущена*\n"
           f"💰 Бюджет: ${strategy.BUDGET_PER_SYMBOL}\n"
           f"📊 Грід: ${grid_budget:.0f} (75%) × x{strategy.LEVERAGE}\n"
           f"🎯 Тренд: ${strategy.BUDGET_PER_SYMBOL * strategy.TREND_BUDGET_PERCENT:.0f} (25%) × x{strategy.LEVERAGE}\n"
           f"📋 Ордерів: {len(orders)} ({strategy.GRID_LEVELS} buy + {strategy.GRID_LEVELS} sell)\n"
           f"📏 Крок: ${grid['grid_step']:.4f}\n"
           f"💵 Профіт/крок: ~${profit_per_step:.4f}\n"
           f"📍 Ціна входу: {price}\n"
           f"🔼 Діапазон: {grid['lower_bound']} — {grid['upper_bound']}\n"
           f"🛑 Стоп: {grid['stop_loss']}\n"
           f"{mode_emoji[market_mode]} Режим: {mode_text[market_mode]}")
    bot.send_message(TG_CHAT_ID, msg, parse_mode="Markdown")
    print(f"[{symbol}] Сітка запущена. {len(orders)} ордерів. ATR={atr:.4f}, Mode={market_mode}")


# =============================================================================
# ТОРГОВИЙ ЦИКЛ
# =============================================================================

def trading_loop():
    global last_profit_conversion

    # Зберігаємо початковий баланс при першому запуску
    try:
        res = session.get_wallet_balance(accountType="UNIFIED", coin="USDT")
        start_balance = float(res['result']['list'][0]['coin'][0]['walletBalance'])
        is_new = database.save_initial_balance(start_balance)
        if is_new:
            bot.send_message(TG_CHAT_ID,
                f"📌 *Початковий баланс зафіксовано:* ${start_balance:.4f}\n"
                f"Чистий прибуток рахується від цієї точки.",
                parse_mode="Markdown")
    except Exception as e:
        print(f"Помилка збереження балансу: {e}")

    for symbol in strategy.SYMBOLS:
        try:
            init_grid(symbol)
            time.sleep(3)
        except Exception as e:
            err = f"❌ Помилка ініціалізації {symbol}: {e}"
            print(err)
            bot.send_message(TG_CHAT_ID, err)

    while True:
        try:
            # Перевірка часу для конвертації профіту (щодня о 12:00)
            now = datetime.now()
            if now.hour == 12 and now.minute == 0:
                today = now.date()
                if last_profit_conversion != today:
                    bot.send_message(TG_CHAT_ID, "⏰ 12:00 — Перевіряю прибуток для конвертації...")
                    convert_profit_to_usdc()
                    last_profit_conversion = today

            for symbol in strategy.SYMBOLS:
                if symbol not in grid_state or not grid_state[symbol]['active']:
                    continue

                state = grid_state[symbol]
                grid = state['grid']

                try:
                    price = get_current_price(symbol)

                    # --- М'ЯКИЙ СТОП-ЛОСС (ПОПЕРЕДЖЕННЯ) ---
                    if price <= grid.get('soft_stop', 0):
                        bot.send_message(TG_CHAT_ID,
                            f"⚠️ *ПОПЕРЕДЖЕННЯ {symbol}*\n\n"
                            f"Ціна {price} наближається до стоп-лоссу!\n"
                            f"М'який стоп: {grid.get('soft_stop', 0)}\n"
                            f"Жорсткий стоп: {grid['stop_loss']}\n\n"
                            f"Рекомендую перевірити позиції.",
                            parse_mode="Markdown")

                    # --- СТОП-ЛОСС ---
                    if price <= grid['stop_loss']:
                        bot.send_message(TG_CHAT_ID,
                            f"🛑 *СТОП {symbol}*\n"
                            f"Ціна {price} < стоп {grid['stop_loss']}\n"
                            f"Закриваю позиції та перебудовую сітку...",
                            parse_mode="Markdown")
                        init_grid(symbol, force_close=True)
                        continue

                    # --- ПЕРЕБУДОВА ПРИ ВИХОДІ З ДІАПАЗОНУ ---
                    df = get_klines(symbol)
                    new_atr = strategy.calculate_atr(df)

                    # Оновлюємо режим ринку
                    new_market_mode = strategy.detect_market_mode(df, price)
                    old_market_mode = state.get('market_mode', 'FLAT')

                    # Повідомляємо про зміну режиму
                    if new_market_mode != old_market_mode:
                        mode_emoji = {"FLAT": "📊", "TREND_UP": "📈", "TREND_DOWN": "📉"}
                        mode_text = {
                            "FLAT": "Флет — грід працює повністю",
                            "TREND_UP": "Тренд вгору — відкриваю Long",
                            "TREND_DOWN": "Тренд вниз — відкриваю Short"
                        }
                        bot.send_message(TG_CHAT_ID,
                            f"{mode_emoji[new_market_mode]} *ЗМІНА РЕЖИМУ {symbol}*\n\n"
                            f"Було: {mode_text[old_market_mode]}\n"
                            f"Стало: {mode_text[new_market_mode]}",
                            parse_mode="Markdown")
                        state['market_mode'] = new_market_mode

                        # --- ТРЕНДОВА ТОРГІВЛЯ ---
                        # Закриваємо стару трендову позицію якщо є
                        if state.get('trend_position'):
                            close_trend_position(symbol, state['trend_position'], price)
                            state['trend_position'] = None

                        # Відкриваємо нову трендову позицію
                        if new_market_mode in ['TREND_UP', 'TREND_DOWN']:
                            trend_pos = open_trend_position(symbol, new_market_mode, price)
                            if trend_pos:
                                state['trend_position'] = trend_pos
                                direction_text = "Long 📈" if new_market_mode == "TREND_UP" else "Short 📉"
                                bot.send_message(TG_CHAT_ID,
                                    f"🎯 *ТРЕНДОВА ПОЗИЦІЯ {symbol}*\n\n"
                                    f"📍 Напрямок: {direction_text}\n"
                                    f"💰 Вхід: {price}\n"
                                    f"📊 Qty: {trend_pos['qty']}\n"
                                    f"🛡️ Trailing stop: 2%",
                                    parse_mode="Markdown")

                    # --- ОНОВЛЕННЯ TRAILING STOP ---
                    if state.get('trend_position'):
                        should_close = update_trailing_stop(symbol, price, state['trend_position'])
                        if should_close:
                            close_trend_position(symbol, state['trend_position'], price)
                            state['trend_position'] = None

                    # Перебудова при виході з діапазону
                    if strategy.should_rebuild_grid(price, grid, new_atr):
                        bot.send_message(TG_CHAT_ID,
                            f"🔄 *ПЕРЕБУДОВА {symbol}*\n"
                            f"Ціна {price} вийшла за діапазон "
                            f"{grid['lower_bound']}–{grid['upper_bound']}\n"
                            f"Перебудовую ордери (позиції зберігаються)...",
                            parse_mode="Markdown")
                        init_grid(symbol, force_close=False)
                        continue

                    # --- ГРІД ТОРГІВЛЯ ТІЛЬКИ У ФЛЕТІ ---
                    if new_market_mode != 'FLAT':
                        # У тренді грід не торгує, тільки трендова позиція
                        time.sleep(1)
                        continue

                    # --- ПЕРЕВІРКА ВИКОНАНИХ ОРДЕРІВ ---
                    # Отримуємо відкриті ордери з біржі (не історію!)
                    try:
                        open_res = session.get_open_orders(
                            category="linear", symbol=symbol, limit=50
                        )['result']['list']
                        open_ids = {o['orderId'] for o in open_res}
                    except Exception as e:
                        print(f"get_open_orders error {symbol}: {e}")
                        time.sleep(1)
                        continue

                    # Знаходимо наші ордери яких більше немає серед відкритих
                    # і які ще не були оброблені
                    newly_filled = {}
                    for oid, odata in list(state['orders'].items()):
                        if oid not in open_ids and oid not in state['known_filled']:
                            newly_filled[oid] = odata

                    for oid, odata in newly_filled.items():
                        state['known_filled'].add(oid)
                        del state['orders'][oid]

                        filled_side = odata['side']
                        filled_price = odata['price']

                        # Логуємо
                        database.log_grid_fill(
                            symbol, filled_side, filled_price,
                            state['qty'], state['profit_per_step']
                        )

                        # Рахуємо реальний PnL
                        real_pnl = 0.0
                        if filled_side == 'Buy':
                            # Відкриваємо позицію
                            database.add_open_position(symbol, filled_price, state['qty'])
                        else:
                            # Закриваємо позицію і рахуємо прибуток
                            real_pnl = database.close_position(symbol, filled_price, state['qty'])

                        # Отримуємо поточний баланс
                        try:
                            res = session.get_wallet_balance(accountType="UNIFIED", coin="USDT")
                            current_balance = float(res['result']['list'][0]['coin'][0]['walletBalance'])
                        except:
                            current_balance = 0

                        # Ставимо зворотній ордер
                        try:
                            price_dec = state['price_decimals']
                            current_mode = state.get('market_mode', 'FLAT')

                            if filled_side == 'Buy':
                                new_price = round(filled_price + grid['grid_step'], price_dec)
                                new_side = 'Sell'
                            else:
                                new_price = round(filled_price - grid['grid_step'], price_dec)
                                new_side = 'Buy'

                            if new_price <= 0:
                                continue

                            # Фільтр тренду: не ставимо Buy в тренді вниз
                            if new_side == 'Buy' and current_mode == 'TREND_DOWN':
                                bot.send_message(TG_CHAT_ID,
                                    f"⚠️ *{symbol}* Sell @ {filled_price}\n"
                                    f"📉 Тренд вниз — Buy ордер не ставлю\n"
                                    f"Чекаю зміни режиму...",
                                    parse_mode="Markdown")
                                continue

                            res = session.place_order(
                                category="linear", symbol=symbol,
                                side=new_side, orderType="Limit",
                                qty=str(state['qty']), price=str(new_price),
                                timeInForce="GTC",
                                reduceOnly=(new_side == "Sell")
                            )
                            new_oid = res['result'].get('orderId')
                            if new_oid:
                                state['orders'][new_oid] = {'side': new_side, 'price': new_price}

                            # Повідомлення з реальним PnL для Sell ордерів
                            if filled_side == 'Sell' and real_pnl != 0:
                                pnl_emoji = "💚" if real_pnl > 0 else "🔴"
                                bot.send_message(TG_CHAT_ID,
                                    f"✅ *{symbol}* {filled_side} @ {filled_price}\n"
                                    f"{pnl_emoji} *Реальний PnL: {'+' if real_pnl >= 0 else ''}{real_pnl:.4f} USDT*\n"
                                    f"💰 Баланс: ${current_balance:.2f}\n"
                                    f"↩️ Новий {new_side} @ {new_price}",
                                    parse_mode="Markdown")
                            else:
                                bot.send_message(TG_CHAT_ID,
                                    f"✅ *{symbol}* {filled_side} @ {filled_price}\n"
                                    f"💵 Очікуваний профіт: ~${state['profit_per_step']:.4f}\n"
                                    f"↩️ Новий {new_side} @ {new_price}",
                                    parse_mode="Markdown")

                        except Exception as e:
                            print(f"Replace order error {symbol}: {e}")
                            bot.send_message(TG_CHAT_ID,
                                f"⚠️ {symbol}: помилка при заміні ордера: {e}")

                except Exception as e:
                    err = f"⚠️ Помилка циклу {symbol}: {e}"
                    print(err)
                    bot.send_message(TG_CHAT_ID, err)

                time.sleep(1)

        except Exception as e:
            print(f"Main loop error: {e}")

        time.sleep(30)


# =============================================================================
# TELEGRAM КОМАНДИ
# =============================================================================

def get_main_keyboard():
    markup = telebot.types.ReplyKeyboardMarkup(resize_keyboard=True)
    markup.add("💰 Баланс", "💹 Чистий прибуток")
    markup.add("📊 Стан сіток", "📈 Статистика")
    markup.add("📅 Денний звіт", "🔄 Перебудувати сітки")
    markup.add("➕ Додати монету", "➖ Видалити монету")
    markup.add("⚠️ PANIC SELL", "💸 Конвертувати прибуток")
    markup.add("💵 Депозит", "💸 Вивід")
    markup.add("🗑️ Очистити БД", "📤 Експорт бази")
    return markup


@bot.message_handler(commands=['start'])
def send_welcome(message):
    bot.send_message(TG_CHAT_ID, "🔲 Грід бот активований.", reply_markup=get_main_keyboard())


@bot.message_handler(func=lambda message: True)
def handle_messages(message):
    if message.text == "💰 Баланс":
        try:
            res = session.get_wallet_balance(accountType="UNIFIED", coin="USDT")
            data = res['result']['list'][0]['coin'][0]
            bot.send_message(TG_CHAT_ID,
                f"💵 *Wallet:* {data['walletBalance']}\n"
                f"📉 *Equity:* {data['equity']}",
                parse_mode="Markdown")
        except:
            bot.send_message(TG_CHAT_ID, "Помилка балансу")

    elif message.text == "💹 Чистий прибуток":
        try:
            res = session.get_wallet_balance(accountType="UNIFIED", coin="USDT")
            current = float(res['result']['list'][0]['coin'][0]['walletBalance'])
            equity = float(res['result']['list'][0]['coin'][0]['equity'])
            init_bal, init_time = database.get_initial_balance()
            if init_bal is None:
                bot.send_message(TG_CHAT_ID, "⚠️ Початковий баланс не зафіксований. Перезапусти бота.")
                return

            # Враховуємо депозити/виводи
            adjustments = database.get_balance_adjustments_sum()
            adjusted_initial = init_bal + adjustments

            # Реалізований прибуток з закритих угод
            realized_pnl = database.get_total_realized_pnl()

            # Чистий прибуток = поточний баланс - (початковий + депозити - виводи)
            net_profit = current - adjusted_initial
            net_pct = (net_profit / adjusted_initial * 100) if adjusted_initial > 0 else 0
            emoji = "🟢" if net_profit >= 0 else "🔴"

            msg = f"💹 *Чистий прибуток*\n\n"
            msg += f"📌 Старт: ${init_bal:.4f}\n"
            msg += f"   ({init_time[:16].replace('T', ' ')} UTC)\n\n"

            if adjustments != 0:
                msg += f"💸 Депозити/Виводи: {'+' if adjustments >= 0 else ''}{adjustments:.2f} USDT\n"
                msg += f"📊 Скоригований старт: ${adjusted_initial:.2f}\n\n"

            msg += f"💵 Зараз: ${current:.4f}\n"
            msg += f"📊 Equity: ${equity:.4f}\n"
            msg += f"✅ Реалізовано: {'+' if realized_pnl >= 0 else ''}{realized_pnl:.4f} USDT\n\n"
            msg += f"{emoji} *Чистий: {'+' if net_profit >= 0 else ''}{net_profit:.4f} USDT "
            msg += f"({'+' if net_pct >= 0 else ''}{net_pct:.2f}%)*"

            bot.send_message(TG_CHAT_ID, msg, parse_mode="Markdown")
        except Exception as e:
            bot.send_message(TG_CHAT_ID, f"Помилка: {e}")

    elif message.text == "📊 Стан сіток":
        if not grid_state:
            bot.send_message(TG_CHAT_ID, "📭 Сітки не запущені")
            return
        for symbol, state in grid_state.items():
            if not state['active']:
                continue
            grid = state['grid']
            try:
                price = get_current_price(symbol)
                mode = state.get('market_mode', 'FLAT')
                mode_emoji = {"FLAT": "📊", "TREND_UP": "📈", "TREND_DOWN": "📉"}
                mode_text = {"FLAT": "Флет", "TREND_UP": "Тренд вгору", "TREND_DOWN": "Тренд вниз"}

                msg = (f"🔲 *{symbol}*\n"
                       f"💲 Ціна: {price}\n"
                       f"📏 Діапазон: {grid['lower_bound']} — {grid['upper_bound']}\n"
                       f"🔢 Активних ордерів: {len(state['orders'])}\n"
                       f"🎯 Профіт/крок: ~${state['profit_per_step']:.4f}\n"
                       f"🛑 Стоп: {grid['stop_loss']}\n"
                       f"{mode_emoji[mode]} Режим: {mode_text[mode]}")
                bot.send_message(TG_CHAT_ID, msg, parse_mode="Markdown")
            except Exception as e:
                bot.send_message(TG_CHAT_ID, f"Помилка стану {symbol}: {e}")

    elif message.text == "📈 Статистика":
        stats = database.get_grid_stats()
        if not stats:
            bot.send_message(TG_CHAT_ID, "📊 Поки немає даних")
            return
        msg = "📈 *Статистика по монетах:*\n"
        for r in stats:
            msg += f"• {r[0]}: {r[1]:.4f} USDT ({r[2]} угод)\n"
        bot.send_message(TG_CHAT_ID, msg, parse_mode="Markdown")

    elif message.text == "📅 Денний звіт":
        daily_pnl = database.get_daily_realized_pnl()
        daily_emoji = "🟢" if daily_pnl >= 0 else "🔴"
        bot.send_message(TG_CHAT_ID,
            f"📅 *Денний звіт*\n\n"
            f"{daily_emoji} Реалізований PnL: {'+' if daily_pnl >= 0 else ''}{daily_pnl:.4f} USDT",
            parse_mode="Markdown")

    elif message.text == "🔄 Перебудувати сітки":
        bot.send_message(TG_CHAT_ID, "🔄 Перебудовую всі сітки...")
        for symbol in strategy.SYMBOLS:
            try:
                init_grid(symbol)
                time.sleep(2)
            except Exception as e:
                bot.send_message(TG_CHAT_ID, f"Помилка {symbol}: {e}")

    elif message.text == "⚠️ PANIC SELL":
        bot.send_message(TG_CHAT_ID, "🛑 Закриваю все...")
        for symbol in strategy.SYMBOLS:
            try:
                cancel_all_orders(symbol)
                close_all_positions(symbol)
                if symbol in grid_state:
                    grid_state[symbol]['active'] = False
            except Exception as e:
                bot.send_message(TG_CHAT_ID, f"Помилка {symbol}: {e}")
        bot.send_message(TG_CHAT_ID, "🛑 ВСЕ ЗАКРИТО. Сітки зупинені.")

    elif message.text == "🗑️ Очистити БД":
        try:
            database.clear_db()
            bot.send_message(TG_CHAT_ID,
                "🗑️ *База даних очищена!*\n\n"
                "Всі дані видалено:\n"
                "• Історія угод\n"
                "• Початковий баланс\n\n"
                "При наступному запуску бот зафіксує новий початковий баланс.",
                parse_mode="Markdown")
        except Exception as e:
            bot.send_message(TG_CHAT_ID, f"Помилка очищення БД: {e}")

    elif message.text == "➕ Додати монету":
        active_symbols = [s for s in strategy.SYMBOLS if s in grid_state and grid_state[s]['active']]
        available = [s for s in strategy.AVAILABLE_SYMBOLS if s not in active_symbols]

        if len(active_symbols) >= 10:
            bot.send_message(TG_CHAT_ID, "⚠️ Максимум 10 монет вже активні!")
            return

        if not available:
            bot.send_message(TG_CHAT_ID, "ℹ️ Всі доступні монети вже торгуються")
            return

        msg = "➕ *Доступні монети для підключення:*\n\n"
        for i, sym in enumerate(available[:10], 1):
            msg += f"{i}. {sym}\n"
        msg += "\nВідправ номер монети (1-10)"
        bot.send_message(TG_CHAT_ID, msg, parse_mode="Markdown")

    elif message.text == "➖ Видалити монету":
        active_symbols = [s for s in strategy.SYMBOLS if s in grid_state and grid_state[s]['active']]

        if not active_symbols:
            bot.send_message(TG_CHAT_ID, "ℹ️ Немає активних монет")
            return

        msg = "➖ *Активні монети:*\n\n"
        for i, sym in enumerate(active_symbols, 1):
            msg += f"{i}. {sym}\n"
        msg += "\nВідправ номер монети для видалення (1-10)"
        bot.send_message(TG_CHAT_ID, msg, parse_mode="Markdown")

    elif message.text.isdigit():
        # Обробка вибору монети
        num = int(message.text)
        active_symbols = [s for s in strategy.SYMBOLS if s in grid_state and grid_state[s]['active']]
        available = [s for s in strategy.AVAILABLE_SYMBOLS if s not in active_symbols]

        # Спроба додати монету
        if 1 <= num <= len(available):
            symbol = available[num - 1]
            try:
                # Перевірка балансу
                res = session.get_wallet_balance(accountType="UNIFIED", coin="USDT")
                balance = float(res['result']['list'][0]['coin'][0]['walletBalance'])

                if balance < 120:
                    bot.send_message(TG_CHAT_ID,
                        f"⚠️ Недостатньо коштів!\n"
                        f"Потрібно: $120\n"
                        f"Доступно: ${balance:.2f}")
                    return

                bot.send_message(TG_CHAT_ID, f"⏳ Підключаю {symbol}...")

                if symbol not in strategy.SYMBOLS:
                    strategy.SYMBOLS.append(symbol)

                init_grid(symbol)
                bot.send_message(TG_CHAT_ID, f"✅ {symbol} успішно підключено!")

            except Exception as e:
                bot.send_message(TG_CHAT_ID, f"❌ Помилка підключення {symbol}: {e}")

        # Спроба видалити монету
        elif 1 <= num <= len(active_symbols):
            symbol = active_symbols[num - 1]
            try:
                bot.send_message(TG_CHAT_ID, f"⏳ Відключаю {symbol}...")
                cancel_all_orders(symbol)
                close_all_positions(symbol)

                if symbol in grid_state:
                    grid_state[symbol]['active'] = False

                if symbol in strategy.SYMBOLS:
                    strategy.SYMBOLS.remove(symbol)

                bot.send_message(TG_CHAT_ID, f"✅ {symbol} відключено!")

            except Exception as e:
                bot.send_message(TG_CHAT_ID, f"❌ Помилка відключення {symbol}: {e}")

    elif message.text == "💸 Конвертувати прибуток":
        bot.send_message(TG_CHAT_ID, "💸 Конвертую прибуток в USDC...")
        if convert_profit_to_usdc():
            bot.send_message(TG_CHAT_ID, "✅ Готово!")
        else:
            bot.send_message(TG_CHAT_ID, "ℹ️ Недостатньо прибутку для конвертації (мін. $5)")

    elif message.text == "💵 Депозит":
        bot.send_message(TG_CHAT_ID,
            "💵 *Реєстрація депозиту*\n\n"
            "Відправ суму депозиту у форматі:\n"
            "депозит 100\n\n"
            "Це оновить базовий баланс для правильного розрахунку прибутку.",
            parse_mode="Markdown")

    elif message.text == "💸 Вивід":
        bot.send_message(TG_CHAT_ID,
            "💸 *Реєстрація виводу*\n\n"
            "Відправ суму виводу у форматі:\n"
            "вивід 50\n\n"
            "Це оновить базовий баланс для правильного розрахунку прибутку.",
            parse_mode="Markdown")

    elif message.text.lower().startswith("депозит "):
        try:
            amount = float(message.text.lower().replace("депозит ", "").strip())
            database.add_balance_adjustment(amount, "deposit", f"Депозит через Telegram")
            bot.send_message(TG_CHAT_ID,
                f"✅ *Депозит зареєстровано*\n\n"
                f"💵 Сума: +${amount:.2f}\n"
                f"🕐 Час: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n"
                f"Чистий прибуток тепер рахується з урахуванням цього депозиту.",
                parse_mode="Markdown")
        except ValueError:
            bot.send_message(TG_CHAT_ID, "❌ Невірний формат. Використай: депозит 100")

    elif message.text.lower().startswith("вивід "):
        try:
            amount = float(message.text.lower().replace("вивід ", "").strip())
            database.add_balance_adjustment(amount, "withdrawal", f"Вивід через Telegram")
            bot.send_message(TG_CHAT_ID,
                f"✅ *Вивід зареєстровано*\n\n"
                f"💸 Сума: -${amount:.2f}\n"
                f"🕐 Час: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n"
                f"Чистий прибуток тепер рахується з урахуванням цього виводу.",
                parse_mode="Markdown")
        except ValueError:
            bot.send_message(TG_CHAT_ID, "❌ Невірний формат. Використай: вивід 50")

    elif message.text == "📤 Експорт бази":
        try:
            with open('trading_stats.db', 'rb') as f:
                bot.send_document(TG_CHAT_ID, f, caption="📂 База даних")
        except:
            bot.send_message(TG_CHAT_ID, "Помилка при експорті")


# =============================================================================
# ЗАПУСК
# =============================================================================

if __name__ == "__main__":
    try:
        bot.remove_webhook()
        Thread(target=trading_loop, daemon=True).start()
        bot.polling(none_stop=True)
    except Exception as e:
        print(f"Критична помилка: {e}")
        time.sleep(10)