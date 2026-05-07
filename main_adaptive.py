"""
Adaptive Trading Bot - AI система для автоматичної торгівлі
Версія: 2.0
Дата: 2026-04-29
"""
import os
import time
from datetime import datetime, date
import telebot
import pandas as pd
from pybit.unified_trading import HTTP
from threading import Thread
import database
import market_analyzer
import adaptive_engine
import risk_manager

# =============================================================================
# КОНФІГУРАЦІЯ
# =============================================================================

API_KEY = os.getenv("API_KEY")
API_SECRET = os.getenv("API_SECRET")
TG_TOKEN = os.getenv("TELEGRAM_TOKEN")
TG_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")

bot = telebot.TeleBot(TG_TOKEN)
session = HTTP(testnet=False, demo=True, api_key=API_KEY, api_secret=API_SECRET)
database.init_db()

# Налаштування
SYMBOLS = ["ETHUSDT"]  # Стартова монета
CHECK_INTERVAL = 30  # Перевірка кожні 30 секунд

# Стан торгівлі
trading_state = {
    # symbol: {
    #   'position': None | {'direction': 'LONG'|'SHORT', 'entry_price': float, ...},
    #   'last_check': timestamp,
    #   'daily_trades': 0,
    #   'last_anomaly': None | timestamp
    # }
}

# Кеш
qty_step_cache = {}
price_dec_cache = {}

# Час останньої конвертації профіту
last_profit_conversion = None


# =============================================================================
# ДОПОМІЖНІ ФУНКЦІЇ BYBIT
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
        return 0.001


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


def get_klines(symbol: str, limit: int = 100) -> pd.DataFrame:
    """Отримує історичні дані"""
    kline = session.get_kline(category="linear", symbol=symbol, interval="15", limit=limit)
    df = pd.DataFrame(kline['result']['list'],
                      columns=['time', 'open', 'high', 'low', 'close', 'volume', 'turnover'])
    df[['open', 'high', 'low', 'close', 'volume']] = \
        df[['open', 'high', 'low', 'close', 'volume']].astype(float)
    return df.iloc[::-1].reset_index(drop=True)


def get_current_price(symbol: str) -> float:
    res = session.get_tickers(category="linear", symbol=symbol)
    return float(res['result']['list'][0]['lastPrice'])


def get_balance() -> float:
    """Отримує поточний баланс з Bybit"""
    try:
        res = session.get_wallet_balance(accountType="UNIFIED", coin="USDT")
        real_balance = float(res['result']['list'][0]['coin'][0]['walletBalance'])
        print(f"DEBUG: Balance from API = {real_balance}")
        return real_balance
    except Exception as e:
        print(f"get_balance error: {e}")
        return 0.0


def cancel_all_orders(symbol: str):
    try:
        session.cancel_all_orders(category="linear", symbol=symbol)
    except Exception as e:
        print(f"cancel_all_orders {symbol}: {e}")


def close_position(symbol: str):
    """Закриває всі позиції по символу"""
    try:
        res = session.get_positions(category="linear", symbol=symbol)
        for p in res['result']['list']:
            size = float(p.get('size') or 0)
            if size > 0:
                close_side = "Sell" if p['side'] == "Buy" else "Buy"
                session.place_order(
                    category="linear",
                    symbol=symbol,
                    side=close_side,
                    orderType="Market",
                    qty=str(size),
                    reduceOnly=True
                )
                print(f"Closed {p['side']} position: {size} @ {symbol}")
    except Exception as e:
        print(f"close_position error {symbol}: {e}")


# =============================================================================
# ТОРГОВА ЛОГІКА
# =============================================================================

def open_position(symbol: str, signal: dict):
    """Відкриває позицію на основі сигналу"""
    try:
        direction = signal['action']
        entry_price = signal['entry_price']
        position_size = signal['position_size']
        leverage = signal['leverage']

        # Встановлюємо плече (ігноруємо помилку якщо вже встановлено)
        try:
            session.set_leverage(
                category="linear",
                symbol=symbol,
                buyLeverage=str(leverage),
                sellLeverage=str(leverage)
            )
        except Exception as lev_err:
            # Ігноруємо помилку "leverage not modified" - плече вже встановлено
            if "110043" not in str(lev_err):
                print(f"Leverage error: {lev_err}")

        # Розраховуємо qty
        qty_step = get_qty_step(symbol)
        capital = position_size * leverage
        qty = capital / entry_price

        # Округлюємо qty
        if qty_step > 0:
            qty = int(qty / qty_step) * qty_step

        qty = round(qty, 4)

        if qty <= 0:
            print(f"qty too small: {qty}")
            return False

        # Відкриваємо позицію
        side = "Buy" if direction == "LONG" else "Sell"

        res = session.place_order(
            category="linear",
            symbol=symbol,
            side=side,
            orderType="Market",
            qty=str(qty)
        )

        if res['retCode'] == 0:
            # Зберігаємо стан позиції
            trading_state[symbol]['position'] = {
                'direction': direction,
                'entry_price': entry_price,
                'qty': qty,
                'leverage': leverage,
                'stop_loss': signal['stop_loss'],
                'take_profit': signal['take_profit'],
                'trailing_stop': signal['trailing_stop'],
                'strategy': signal['strategy'],
                'entry_time': datetime.now(),
                'highest_price': entry_price if direction == "LONG" else None,
                'lowest_price': entry_price if direction == "SHORT" else None
            }

            # Повідомлення в Telegram
            strategy_emoji = adaptive_engine.get_strategy_emoji(signal['strategy'])
            bot.send_message(TG_CHAT_ID,
                f"{strategy_emoji} *ВХІД {symbol}*\n\n"
                f"📍 Напрямок: {'Long 📈' if direction == 'LONG' else 'Short 📉'}\n"
                f"💰 Ціна входу: {entry_price}\n"
                f"📊 Розмір: ${position_size} × x{leverage}\n"
                f"🎯 Qty: {qty}\n"
                f"🛑 Stop: {signal['stop_loss']}\n"
                f"✅ Target: {signal['take_profit']}\n"
                f"🔧 Стратегія: {adaptive_engine.get_strategy_description(signal['strategy'])}\n"
                f"💡 Причина: {signal['reason']}\n"
                f"⚠️ Ризик: {signal['risk_level']}",
                parse_mode="Markdown")

            return True
        else:
            print(f"Order failed: {res}")
            return False

    except Exception as e:
        print(f"open_position error: {e}")
        bot.send_message(TG_CHAT_ID, f"❌ Помилка відкриття позиції: {e}")
        return False


def check_exit_conditions(symbol: str):
    """Перевіряє чи потрібно закривати позицію"""
    if symbol not in trading_state or not trading_state[symbol].get('position'):
        return

    position = trading_state[symbol]['position']
    current_price = get_current_price(symbol)

    # Отримуємо індикатори
    df = get_klines(symbol)
    market_analysis = market_analyzer.detect_market_regime(df)
    indicators = market_analysis['indicators']

    # Перевіряємо умови виходу
    exit_signal = adaptive_engine.check_exit_signal(position, current_price, indicators)

    if exit_signal:
        # Закриваємо позицію
        close_position(symbol)

        # Рахуємо PnL
        direction = position['direction']
        entry_price = position['entry_price']
        qty = position['qty']

        if direction == "LONG":
            pnl = (current_price - entry_price) * qty
        else:
            pnl = (entry_price - current_price) * qty

        # Логуємо в БД
        database.log_strategy_trade(
            strategy=position['strategy'],
            symbol=symbol,
            action=direction,
            entry_price=entry_price,
            exit_price=current_price,
            pnl=pnl
        )

        # Очищаємо стан
        trading_state[symbol]['position'] = None
        trading_state[symbol]['daily_trades'] += 1

        # Повідомлення
        pnl_emoji = "💚" if pnl > 0 else "🔴"
        bot.send_message(TG_CHAT_ID,
            f"{pnl_emoji} *ВИХІД {symbol}*\n\n"
            f"📍 Вхід: {entry_price}\n"
            f"📍 Вихід: {current_price}\n"
            f"💰 *PnL: {'+' if pnl >= 0 else ''}{pnl:.2f} USDT*\n"
            f"📊 Причина: {exit_signal['reason']}",
            parse_mode="Markdown")


# =============================================================================
# ГОЛОВНИЙ ТОРГОВИЙ ЦИКЛ
# =============================================================================

def trading_loop():
    global last_profit_conversion

    print("🚀 Adaptive Trading Bot запущено!")

    # Ініціалізація
    try:
        balance = get_balance()
        is_new = database.save_initial_balance(balance)
        if is_new:
            bot.send_message(TG_CHAT_ID,
                f"📌 *Adaptive Bot v2.0 запущено!*\n\n"
                f"💰 Баланс: ${balance:.2f}\n"
                f"💵 На угоду: $50 + плече\n"
                f"🎯 Монети: {', '.join(SYMBOLS)}\n"
                f"🤖 AI система активна",
                parse_mode="Markdown")
    except Exception as e:
        print(f"Init error: {e}")

    # Ініціалізація стану для кожного символу
    for symbol in SYMBOLS:
        trading_state[symbol] = {
            'position': None,
            'last_check': 0,
            'daily_trades': 0,
            'last_anomaly': None
        }

    while True:
        try:
            current_time = time.time()
            current_date = date.today()

            # Скидаємо лічильник угод щодня
            for symbol in SYMBOLS:
                if trading_state[symbol].get('last_trade_date') != current_date:
                    trading_state[symbol]['daily_trades'] = 0
                    trading_state[symbol]['last_trade_date'] = current_date

            # Автоконвертація о 12:00
            now = datetime.now()
            if now.hour == 12 and now.minute == 0:
                today = now.date()
                if last_profit_conversion != today:
                    bot.send_message(TG_CHAT_ID, "⏰ 12:00 — Конвертую прибуток...")
                    convert_profit_to_usdc()
                    last_profit_conversion = today

            # Обробка кожного символу
            for symbol in SYMBOLS:
                try:
                    # Отримуємо дані
                    df = get_klines(symbol)
                    current_price = get_current_price(symbol)
                    balance = get_balance()

                    # Аналіз ринку
                    market_analysis = market_analyzer.detect_market_regime(df)
                    regime = market_analysis['regime']
                    confidence = market_analysis['confidence']

                    # Логуємо режим (кожні 15 хв)
                    if current_time - trading_state[symbol]['last_check'] > 900:
                        database.log_market_regime(symbol, regime, confidence, market_analysis['indicators'])
                        trading_state[symbol]['last_check'] = current_time

                    # Перевірка аномалій
                    if trading_state[symbol].get('prev_price'):
                        anomaly = risk_manager.check_anomaly(
                            current_price,
                            trading_state[symbol]['prev_price'],
                            CHECK_INTERVAL
                        )
                        if anomaly['is_anomaly']:
                            trading_state[symbol]['last_anomaly'] = current_time
                            bot.send_message(TG_CHAT_ID,
                                f"⚠️ *АНОМАЛІЯ {symbol}*\n"
                                f"Зміна: {anomaly['change_pct']:.2f}%\n"
                                f"Cooldown: {anomaly['cooldown_minutes']} хв",
                                parse_mode="Markdown")

                    trading_state[symbol]['prev_price'] = current_price

                    # Якщо є відкрита позиція — перевіряємо вихід
                    if trading_state[symbol].get('position'):
                        check_exit_conditions(symbol)
                        continue

                    # Перевірка лімітів
                    peak_balance = database.get_peak_balance() or balance
                    current_drawdown = risk_manager.calculate_current_drawdown(balance, peak_balance)

                    limits_check = risk_manager.check_trading_limits(
                        current_drawdown=current_drawdown,
                        daily_trades_count=trading_state[symbol]['daily_trades'],
                        last_anomaly_time=trading_state[symbol].get('last_anomaly'),
                        current_time=current_time
                    )

                    if not limits_check['can_trade']:
                        print(f"[{symbol}] Cannot trade: {limits_check['reason']}")
                        continue

                    # Вибір стратегії
                    strategy = adaptive_engine.select_strategy(market_analysis)

                    if strategy == adaptive_engine.TradingStrategy.NO_TRADE:
                        continue

                    # Генерація сигналу
                    recent_trades = database.get_recent_trades_for_winrate(20)
                    win_rate = risk_manager.calculate_win_rate(recent_trades)

                    signal = adaptive_engine.generate_signal(
                        df=df,
                        market_analysis=market_analysis,
                        strategy=strategy,
                        balance=balance,
                        win_rate=win_rate,
                        current_drawdown=current_drawdown,
                        peak_balance=peak_balance
                    )

                    if signal:
                        # Відкриваємо позицію
                        open_position(symbol, signal)

                except Exception as e:
                    print(f"Error processing {symbol}: {e}")
                    bot.send_message(TG_CHAT_ID, f"⚠️ Помилка {symbol}: {e}")

            # Чекаємо перед наступною перевіркою
            time.sleep(CHECK_INTERVAL)

        except Exception as e:
            print(f"Main loop error: {e}")
            time.sleep(60)


def convert_profit_to_usdc():
    """Конвертує чистий прибуток в USDC"""
    try:
        current_balance = get_balance()
        init_bal, _ = database.get_initial_balance()

        if init_bal is None:
            return False

        adjustments = database.get_balance_adjustments_sum()
        adjusted_initial = init_bal + adjustments
        net_profit = current_balance - adjusted_initial

        if net_profit > 5:
            session.place_order(
                category="spot",
                symbol="USDCUSDT",
                side="Buy",
                orderType="Market",
                qty=str(round(net_profit, 2))
            )

            bot.send_message(TG_CHAT_ID,
                f"💰 *Автоконвертація о 12:00*\n\n"
                f"📌 Початковий: ${adjusted_initial:.2f}\n"
                f"💵 Поточний: ${current_balance:.2f}\n"
                f"✅ Прибуток: +${net_profit:.2f}\n\n"
                f"🔒 Переведено в USDC\n"
                f"💰 Залишок: ${adjusted_initial:.2f}",
                parse_mode="Markdown")
            return True
    except Exception as e:
        print(f"convert error: {e}")
    return False


# =============================================================================
# TELEGRAM КОМАНДИ
# =============================================================================

def get_main_keyboard():
    markup = telebot.types.ReplyKeyboardMarkup(resize_keyboard=True)
    markup.add("💰 Баланс", "💹 Чистий прибуток")
    markup.add("🤖 Режим ринку", "📊 Статистика AI")
    markup.add("📈 Win Rate", "⚙️ Поточна позиція")
    markup.add("💵 Депозит", "💸 Вивід")
    markup.add("⚠️ PANIC SELL", "🗑️ Очистити БД")
    markup.add("🔄 Demo → Real")
    return markup


@bot.message_handler(commands=['start', 'migrate_to_real'])
def send_welcome(message):
    if message.text == '/migrate_to_real':
        bot.send_message(TG_CHAT_ID,
            "🔄 *Міграція Demo → Real*\n\n"
            "⚠️ Це видалить:\n"
            "❌ Баланси\n"
            "❌ Депозити/виводи\n\n"
            "✅ Збережеться:\n"
            "✅ Історія угод\n"
            "✅ AI навчання\n"
            "✅ Статистика стратегій\n\n"
            "Підтверди: /confirm_migrate",
            parse_mode="Markdown")
    else:
        bot.send_message(TG_CHAT_ID,
            "🤖 *Adaptive Trading Bot v2.0*\n\n"
            "AI система з адаптивними стратегіями активна!",
            reply_markup=get_main_keyboard(),
            parse_mode="Markdown")


@bot.message_handler(func=lambda message: True)
def handle_messages(message):
    if message.text == "/confirm_migrate":
        try:
            database.migrate_to_real()
            bot.send_message(TG_CHAT_ID,
                "✅ *Міграція завершена!*\n\n"
                "Тепер:\n"
                "1. Зміни в коді: demo=False\n"
                "2. Онови API ключі на Real\n"
                "3. Перезапусти бота\n\n"
                "AI навчання збережено! 🎯",
                parse_mode="Markdown")
        except Exception as e:
            bot.send_message(TG_CHAT_ID, f"❌ Помилка міграції: {e}")

    elif message.text == "💰 Баланс":
        try:
            balance = get_balance()
            bot.send_message(TG_CHAT_ID,
                f"💵 *Баланс:* ${balance:.2f}",
                parse_mode="Markdown")
        except:
            bot.send_message(TG_CHAT_ID, "Помилка балансу")

    elif message.text == "💹 Чистий прибуток":
        try:
            balance = get_balance()
            init_bal, init_time = database.get_initial_balance()
            if init_bal is None:
                bot.send_message(TG_CHAT_ID, "⚠️ Початковий баланс не зафіксований")
                return

            adjustments = database.get_balance_adjustments_sum()
            adjusted_initial = init_bal + adjustments
            net_profit = balance - adjusted_initial
            net_pct = (net_profit / adjusted_initial * 100) if adjusted_initial > 0 else 0
            emoji = "🟢" if net_profit >= 0 else "🔴"

            realized_pnl = database.get_total_realized_pnl()

            bot.send_message(TG_CHAT_ID,
                f"💹 *Чистий прибуток*\n\n"
                f"📌 Старт: ${init_bal:.2f}\n"
                f"💵 Зараз: ${balance:.2f}\n"
                f"✅ Реалізовано: {'+' if realized_pnl >= 0 else ''}{realized_pnl:.2f}\n\n"
                f"{emoji} *Чистий: {'+' if net_profit >= 0 else ''}{net_profit:.2f} "
                f"({'+' if net_pct >= 0 else ''}{net_pct:.1f}%)*",
                parse_mode="Markdown")
        except Exception as e:
            bot.send_message(TG_CHAT_ID, f"Помилка: {e}")

    elif message.text == "🤖 Режим ринку":
        try:
            for symbol in SYMBOLS:
                df = get_klines(symbol)
                analysis = market_analyzer.detect_market_regime(df)

                regime_emoji = market_analyzer.get_regime_emoji(analysis['regime'])
                regime_desc = market_analyzer.get_regime_description(analysis['regime'])

                ind = analysis['indicators']

                # Екрануємо спеціальні символи для Markdown
                recommendation = str(analysis['recommendation']).replace('_', '\\_').replace('*', '\\*')

                bot.send_message(TG_CHAT_ID,
                    f"{regime_emoji} *{symbol} - Аналіз ринку*\n\n"
                    f"📊 Режим: {regime_desc}\n"
                    f"🎯 Впевненість: {analysis['confidence']*100:.0f}%\n"
                    f"💡 Рекомендація: {recommendation}\n\n"
                    f"📈 ADX: {ind['adx']:.1f}\n"
                    f"📊 RSI: {ind['rsi']:.1f}\n"
                    f"📉 Волатильність: {ind['volatility']:.2f}%\n"
                    f"📊 Об'єм: x{ind['volume_ratio']:.1f}",
                    parse_mode="Markdown")
        except Exception as e:
            bot.send_message(TG_CHAT_ID, f"Помилка: {e}")

    elif message.text == "📊 Статистика AI":
        try:
            stats = database.get_strategy_stats(limit=50)
            if not stats:
                bot.send_message(TG_CHAT_ID, "📊 Поки немає даних")
                return

            bot.send_message(TG_CHAT_ID,
                f"📊 *Статистика AI (останні 50 угод)*\n\n"
                f"📈 Всього угод: {stats['total_trades']}\n"
                f"✅ Прибуткових: {stats['wins']}\n"
                f"❌ Збиткових: {stats['losses']}\n"
                f"🎯 Win Rate: {stats['win_rate']*100:.1f}%\n"
                f"💰 Загальний PnL: {'+' if stats['total_pnl'] >= 0 else ''}{stats['total_pnl']:.2f}\n"
                f"📊 Середній PnL: {'+' if stats['avg_pnl'] >= 0 else ''}{stats['avg_pnl']:.2f}",
                parse_mode="Markdown")
        except Exception as e:
            bot.send_message(TG_CHAT_ID, f"Помилка: {e}")

    elif message.text == "📈 Win Rate":
        try:
            recent = database.get_recent_trades_for_winrate(20)
            win_rate = risk_manager.calculate_win_rate(recent)

            emoji = "🟢" if win_rate >= 0.5 else "🔴"

            bot.send_message(TG_CHAT_ID,
                f"{emoji} *Win Rate (останні 20 угод)*\n\n"
                f"🎯 {win_rate*100:.1f}%\n\n"
                f"{'✅ Вище 50% - добре!' if win_rate >= 0.5 else '⚠️ Нижче 50% - обережно'}",
                parse_mode="Markdown")
        except Exception as e:
            bot.send_message(TG_CHAT_ID, f"Помилка: {e}")

    elif message.text == "⚙️ Поточна позиція":
        has_positions = False
        for symbol in SYMBOLS:
            if trading_state.get(symbol, {}).get('position'):
                pos = trading_state[symbol]['position']
                current_price = get_current_price(symbol)

                # Рахуємо unrealized PnL
                if pos['direction'] == "LONG":
                    unrealized = (current_price - pos['entry_price']) * pos['qty']
                else:
                    unrealized = (pos['entry_price'] - current_price) * pos['qty']

                pnl_emoji = "💚" if unrealized > 0 else "🔴"

                bot.send_message(TG_CHAT_ID,
                    f"⚙️ *Позиція {symbol}*\n\n"
                    f"📍 Напрямок: {pos['direction']}\n"
                    f"💰 Вхід: {pos['entry_price']}\n"
                    f"💵 Зараз: {current_price}\n"
                    f"{pnl_emoji} Unrealized: {'+' if unrealized >= 0 else ''}{unrealized:.2f}\n"
                    f"🛑 Stop: {pos['stop_loss']}\n"
                    f"✅ Target: {pos['take_profit']}\n"
                    f"🔧 Стратегія: {adaptive_engine.get_strategy_description(pos['strategy'])}",
                    parse_mode="Markdown")
                has_positions = True

        if not has_positions:
            bot.send_message(TG_CHAT_ID, "📭 Немає відкритих позицій")

    elif message.text == "💵 Депозит":
        bot.send_message(TG_CHAT_ID,
            "💵 *Реєстрація депозиту*\n\n"
            "Відправ: депозит 100",
            parse_mode="Markdown")

    elif message.text == "💸 Вивід":
        bot.send_message(TG_CHAT_ID,
            "💸 *Реєстрація виводу*\n\n"
            "Відправ: вивід 50",
            parse_mode="Markdown")

    elif message.text.lower().startswith("депозит "):
        try:
            amount = float(message.text.lower().replace("депозит ", "").strip())
            database.add_balance_adjustment(amount, "deposit", "Депозит")
            bot.send_message(TG_CHAT_ID,
                f"✅ Депозит +${amount:.2f} зареєстровано",
                parse_mode="Markdown")
        except:
            bot.send_message(TG_CHAT_ID, "❌ Невірний формат")

    elif message.text.lower().startswith("вивід "):
        try:
            amount = float(message.text.lower().replace("вивід ", "").strip())
            database.add_balance_adjustment(amount, "withdrawal", "Вивід")
            bot.send_message(TG_CHAT_ID,
                f"✅ Вивід -${amount:.2f} зареєстровано",
                parse_mode="Markdown")
        except:
            bot.send_message(TG_CHAT_ID, "❌ Невірний формат")

    elif message.text == "⚠️ PANIC SELL":
        bot.send_message(TG_CHAT_ID, "🛑 Закриваю все...")
        for symbol in SYMBOLS:
            try:
                cancel_all_orders(symbol)
                close_position(symbol)
                if symbol in trading_state:
                    trading_state[symbol]['position'] = None
            except Exception as e:
                bot.send_message(TG_CHAT_ID, f"Помилка {symbol}: {e}")
        bot.send_message(TG_CHAT_ID, "🛑 ВСЕ ЗАКРИТО")

    elif message.text == "🗑️ Очистити БД":
        try:
            database.clear_db()
            bot.send_message(TG_CHAT_ID, "🗑️ База даних очищена!")
        except Exception as e:
            bot.send_message(TG_CHAT_ID, f"Помилка: {e}")

    elif message.text == "🔄 Demo → Real":
        bot.send_message(TG_CHAT_ID,
            "🔄 *Міграція Demo → Real*\n\n"
            "⚠️ Це видалить:\n"
            "❌ Баланси\n"
            "❌ Депозити/виводи\n\n"
            "✅ Збережеться:\n"
            "✅ Історія угод\n"
            "✅ AI навчання\n"
            "✅ Статистика стратегій\n\n"
            "Підтверди: /confirm_migrate",
            parse_mode="Markdown")


# =============================================================================
# ЗАПУСК
# =============================================================================

def start_bot_with_retry():
    """Запуск Telegram бота з автоматичним перезапуском при помилках"""
    retry_count = 0
    max_retries = 5

    while True:
        try:
            print(f"[{datetime.now()}] Запуск Telegram бота...")
            bot.remove_webhook()
            bot.polling(none_stop=True, timeout=60, long_polling_timeout=60)
        except Exception as e:
            error_msg = str(e)
            print(f"[{datetime.now()}] Telegram помилка: {error_msg}")

            # Timeout - просто перезапускаємо без лічильника
            if "timed out" in error_msg.lower() or "timeout" in error_msg.lower():
                print(f"[{datetime.now()}] Timeout detected, перезапуск через 10с...")
                time.sleep(10)
                continue

            # Інші помилки - експоненційна затримка
            retry_count += 1
            if retry_count >= max_retries:
                print(f"[{datetime.now()}] Критична помилка після {max_retries} спроб")
                raise

            delay = 10 * (2 ** (retry_count - 1))
            print(f"[{datetime.now()}] Перезапуск через {delay}с (спроба {retry_count}/{max_retries})...")
            time.sleep(delay)


if __name__ == "__main__":
    try:
        # Запускаємо торговий цикл
        Thread(target=trading_loop, daemon=True).start()
        print("✅ Trading loop started!")

        # Запускаємо Telegram бота з автоперезапуском
        start_bot_with_retry()

    except KeyboardInterrupt:
        print(f"\n[{datetime.now()}] Зупинка бота користувачем...")
    except Exception as e:
        print(f"[{datetime.now()}] Критична помилка: {e}")
        time.sleep(10)
