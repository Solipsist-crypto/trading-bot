"""
Швидкий запуск Adaptive Trading Bot v2.0
"""
import sys
import os

print("="*60)
print("🚀 ADAPTIVE TRADING BOT v2.0")
print("="*60)
print()

# Перевірка модулів
print("📦 Перевірка модулів...")
modules_ok = True

try:
    import market_analyzer
    print("  ✅ market_analyzer.py")
except Exception as e:
    print(f"  ❌ market_analyzer.py: {e}")
    modules_ok = False

try:
    import adaptive_engine
    print("  ✅ adaptive_engine.py")
except Exception as e:
    print(f"  ❌ adaptive_engine.py: {e}")
    modules_ok = False

try:
    import risk_manager
    print("  ✅ risk_manager.py")
except Exception as e:
    print(f"  ❌ risk_manager.py: {e}")
    modules_ok = False

try:
    import database
    print("  ✅ database.py")
except Exception as e:
    print(f"  ❌ database.py: {e}")
    modules_ok = False

print()

if not modules_ok:
    print("❌ Є помилки в модулях! Виправ їх перед запуском.")
    sys.exit(1)

print("✅ Всі модулі OK!")
print()
print("="*60)
print("🎯 ЗАПУСК БОТА...")
print("="*60)
print()

# Запуск
try:
    import main_adaptive
except KeyboardInterrupt:
    print("\n\n⛔ Бот зупинено користувачем")
except Exception as e:
    print(f"\n\n❌ КРИТИЧНА ПОМИЛКА: {e}")
    import traceback
    traceback.print_exc()
