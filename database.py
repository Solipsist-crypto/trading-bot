import sqlite3
from datetime import datetime, date

DB_PATH = "trading_stats.db"


def init_db():
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS grid_fills (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT,
                side TEXT,
                price REAL,
                qty REAL,
                profit REAL,
                timestamp TEXT
            )
        """)
        # Таблиця для зберігання початкового балансу
        conn.execute("""
            CREATE TABLE IF NOT EXISTS balance_snapshot (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                balance REAL,
                timestamp TEXT
            )
        """)
        # Таблиця для відкритих позицій (buy ордери що чекають на sell)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS open_positions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT,
                buy_price REAL,
                qty REAL,
                timestamp TEXT
            )
        """)
        # Таблиця для закритих угод з реальним PnL
        conn.execute("""
            CREATE TABLE IF NOT EXISTS closed_trades (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT,
                buy_price REAL,
                sell_price REAL,
                qty REAL,
                pnl REAL,
                timestamp TEXT
            )
        """)
        # Таблиця для депозитів/виводів
        conn.execute("""
            CREATE TABLE IF NOT EXISTS balance_adjustments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                amount REAL,
                type TEXT,
                note TEXT,
                timestamp TEXT
            )
        """)
        # Таблиця для історії режимів ринку
        conn.execute("""
            CREATE TABLE IF NOT EXISTS market_regimes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT,
                regime TEXT,
                confidence REAL,
                adx REAL,
                rsi REAL,
                volatility REAL,
                timestamp TEXT
            )
        """)
        # Таблиця для статистики стратегій
        conn.execute("""
            CREATE TABLE IF NOT EXISTS strategy_performance (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                strategy TEXT,
                symbol TEXT,
                action TEXT,
                entry_price REAL,
                exit_price REAL,
                pnl REAL,
                win INTEGER,
                timestamp TEXT
            )
        """)
        # Таблиця для адаптивних параметрів
        conn.execute("""
            CREATE TABLE IF NOT EXISTS adaptive_params (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                param_name TEXT,
                param_value REAL,
                reason TEXT,
                timestamp TEXT
            )
        """)
        conn.commit()


def save_initial_balance(balance: float):
    """Зберігає початковий баланс якщо ще не збережений"""
    with sqlite3.connect(DB_PATH) as conn:
        exists = conn.execute("SELECT COUNT(*) FROM balance_snapshot").fetchone()[0]
        if exists == 0:
            conn.execute(
                "INSERT INTO balance_snapshot (balance, timestamp) VALUES (?,?)",
                (balance, datetime.utcnow().isoformat())
            )
            conn.commit()
            return True  # Збережено вперше
        return False  # Вже був


def get_initial_balance() -> float:
    """Повертає початковий баланс"""
    with sqlite3.connect(DB_PATH) as conn:
        row = conn.execute(
            "SELECT balance, timestamp FROM balance_snapshot ORDER BY id ASC LIMIT 1"
        ).fetchone()
        return (float(row[0]), row[1]) if row else (None, None)


def reset_initial_balance(balance: float):
    """Скидає початковий баланс (для ручного оновлення)"""
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("DELETE FROM balance_snapshot")
        conn.execute(
            "INSERT INTO balance_snapshot (balance, timestamp) VALUES (?,?)",
            (balance, datetime.utcnow().isoformat())
        )
        conn.commit()


def log_grid_fill(symbol: str, side: str, price: float, qty: float, profit: float):
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            "INSERT INTO grid_fills (symbol, side, price, qty, profit, timestamp) VALUES (?,?,?,?,?,?)",
            (symbol, side, price, qty, profit, datetime.utcnow().isoformat())
        )
        conn.commit()


def get_grid_stats():
    with sqlite3.connect(DB_PATH) as conn:
        return conn.execute("""
            SELECT symbol, SUM(profit), COUNT(*)
            FROM grid_fills
            GROUP BY symbol
            ORDER BY SUM(profit) DESC
        """).fetchall()


def get_daily_pnl():
    today = date.today().isoformat()
    with sqlite3.connect(DB_PATH) as conn:
        row = conn.execute(
            "SELECT SUM(profit) FROM grid_fills WHERE timestamp LIKE ?",
            (f"{today}%",)
        ).fetchone()
        return float(row[0] or 0)


def get_daily_realized_pnl():
    """Повертає реалізований PnL за сьогодні"""
    today = date.today().isoformat()
    with sqlite3.connect(DB_PATH) as conn:
        row = conn.execute(
            "SELECT SUM(pnl) FROM closed_trades WHERE timestamp LIKE ?",
            (f"{today}%",)
        ).fetchone()
        return float(row[0] or 0)


def add_open_position(symbol: str, buy_price: float, qty: float):
    """Додає відкриту позицію після виконання Buy ордера"""
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            "INSERT INTO open_positions (symbol, buy_price, qty, timestamp) VALUES (?,?,?,?)",
            (symbol, buy_price, qty, datetime.utcnow().isoformat())
        )
        conn.commit()


def close_position(symbol: str, sell_price: float, qty: float) -> float:
    """Закриває найстарішу відкриту позицію і рахує реальний PnL"""
    with sqlite3.connect(DB_PATH) as conn:
        # Знаходимо найстарішу відкриту позицію
        row = conn.execute(
            "SELECT id, buy_price FROM open_positions WHERE symbol=? ORDER BY id ASC LIMIT 1",
            (symbol,)
        ).fetchone()

        if not row:
            return 0.0  # Немає відкритих позицій

        pos_id, buy_price = row

        # Рахуємо реальний PnL (без комісій для простоти, можна додати пізніше)
        pnl = (sell_price - buy_price) * qty

        # Видаляємо позицію з open_positions
        conn.execute("DELETE FROM open_positions WHERE id=?", (pos_id,))

        # Додаємо в closed_trades
        conn.execute(
            "INSERT INTO closed_trades (symbol, buy_price, sell_price, qty, pnl, timestamp) VALUES (?,?,?,?,?,?)",
            (symbol, buy_price, sell_price, qty, pnl, datetime.utcnow().isoformat())
        )

        conn.commit()
        return pnl


def get_total_realized_pnl() -> float:
    """Повертає загальний реалізований прибуток з закритих угод"""
    with sqlite3.connect(DB_PATH) as conn:
        row = conn.execute("SELECT SUM(pnl) FROM closed_trades").fetchone()
        return float(row[0] or 0)


def add_balance_adjustment(amount: float, adj_type: str, note: str = ""):
    """Логує депозит або вивід коштів"""
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            "INSERT INTO balance_adjustments (amount, type, note, timestamp) VALUES (?,?,?,?)",
            (amount, adj_type, note, datetime.utcnow().isoformat())
        )
        conn.commit()


def get_balance_adjustments_sum() -> float:
    """Повертає суму всіх депозитів мінус виводи"""
    with sqlite3.connect(DB_PATH) as conn:
        deposits = conn.execute(
            "SELECT SUM(amount) FROM balance_adjustments WHERE type='deposit'"
        ).fetchone()[0] or 0

        withdrawals = conn.execute(
            "SELECT SUM(amount) FROM balance_adjustments WHERE type='withdrawal'"
        ).fetchone()[0] or 0

        return float(deposits - withdrawals)


def get_recent_adjustments(limit: int = 10):
    """Повертає останні депозити/виводи"""
    with sqlite3.connect(DB_PATH) as conn:
        return conn.execute(
            "SELECT amount, type, note, timestamp FROM balance_adjustments ORDER BY id DESC LIMIT ?",
            (limit,)
        ).fetchall()


# =============================================================================
# НОВІ ФУНКЦІЇ ДЛЯ ADAPTIVE SYSTEM
# =============================================================================

def log_market_regime(symbol: str, regime: str, confidence: float, indicators: dict):
    """Зберігає історію режимів ринку"""
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            "INSERT INTO market_regimes (symbol, regime, confidence, adx, rsi, volatility, timestamp) VALUES (?,?,?,?,?,?,?)",
            (symbol, regime, confidence, indicators.get('adx', 0), indicators.get('rsi', 0),
             indicators.get('volatility', 0), datetime.utcnow().isoformat())
        )
        conn.commit()


def log_strategy_trade(strategy: str, symbol: str, action: str, entry_price: float,
                       exit_price: float, pnl: float):
    """Зберігає результат угоди по стратегії"""
    win = 1 if pnl > 0 else 0
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            "INSERT INTO strategy_performance (strategy, symbol, action, entry_price, exit_price, pnl, win, timestamp) VALUES (?,?,?,?,?,?,?,?)",
            (strategy, symbol, action, entry_price, exit_price, pnl, win, datetime.utcnow().isoformat())
        )
        conn.commit()


def get_strategy_stats(strategy: str = None, limit: int = 100):
    """Повертає статистику по стратегії"""
    with sqlite3.connect(DB_PATH) as conn:
        if strategy:
            rows = conn.execute(
                "SELECT * FROM strategy_performance WHERE strategy=? ORDER BY id DESC LIMIT ?",
                (strategy, limit)
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM strategy_performance ORDER BY id DESC LIMIT ?",
                (limit,)
            ).fetchall()

        if not rows:
            return None

        # Рахуємо статистику
        total = len(rows)
        wins = sum(1 for r in rows if r[7] == 1)  # win column
        total_pnl = sum(r[6] for r in rows)  # pnl column

        return {
            'total_trades': total,
            'wins': wins,
            'losses': total - wins,
            'win_rate': wins / total if total > 0 else 0,
            'total_pnl': total_pnl,
            'avg_pnl': total_pnl / total if total > 0 else 0
        }


def get_recent_trades_for_winrate(limit: int = 20):
    """Повертає останні угоди для розрахунку win rate"""
    with sqlite3.connect(DB_PATH) as conn:
        rows = conn.execute(
            "SELECT pnl FROM strategy_performance ORDER BY id DESC LIMIT ?",
            (limit,)
        ).fetchall()

        return [{'pnl': r[0]} for r in rows]


def get_peak_balance():
    """Повертає максимальний баланс"""
    with sqlite3.connect(DB_PATH) as conn:
        # Шукаємо в closed_trades
        row = conn.execute(
            "SELECT MAX(pnl) FROM closed_trades"
        ).fetchone()

        init_bal, _ = get_initial_balance()
        if init_bal is None:
            return 0

        max_pnl = row[0] if row and row[0] else 0

        return init_bal + max_pnl


def save_adaptive_param(param_name: str, param_value: float, reason: str):
    """Зберігає адаптивний параметр"""
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            "INSERT INTO adaptive_params (param_name, param_value, reason, timestamp) VALUES (?,?,?,?)",
            (param_name, param_value, reason, datetime.utcnow().isoformat())
        )
        conn.commit()


def get_adaptive_param(param_name: str) -> float:
    """Отримує останнє значення адаптивного параметра"""
    with sqlite3.connect(DB_PATH) as conn:
        row = conn.execute(
            "SELECT param_value FROM adaptive_params WHERE param_name=? ORDER BY id DESC LIMIT 1",
            (param_name,)
        ).fetchone()

        return float(row[0]) if row else None


def clear_db():
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("DELETE FROM grid_fills")
        conn.execute("DELETE FROM balance_snapshot")
        conn.execute("DELETE FROM open_positions")
        conn.execute("DELETE FROM closed_trades")
        conn.execute("DELETE FROM balance_adjustments")
        conn.execute("DELETE FROM market_regimes")
        conn.execute("DELETE FROM strategy_performance")
        conn.execute("DELETE FROM adaptive_params")
        conn.commit()
    return True


def migrate_to_real():
    """
    Міграція з Demo на Real:
    - Зберігає всю історію угод і AI навчання
    - Скидає тільки баланси та депозити/виводи
    """
    with sqlite3.connect(DB_PATH) as conn:
        # Скидаємо баланси
        conn.execute("DELETE FROM balance_snapshot")
        conn.execute("DELETE FROM balance_adjustments")

        # Зберігаємо історію угод, стратегій, режимів ринку
        # (strategy_performance, market_regimes, adaptive_params залишаються)

        conn.commit()
    return True