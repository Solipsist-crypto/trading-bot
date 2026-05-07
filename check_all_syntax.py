"""
Перевірка синтаксису всіх нових файлів
"""

print("Перевірка синтаксису...")

try:
    print("\n1. Перевірка market_analyzer.py...")
    import market_analyzer
    print("✅ market_analyzer.py - OK")
except Exception as e:
    print(f"❌ market_analyzer.py - ПОМИЛКА: {e}")

try:
    print("\n2. Перевірка adaptive_engine.py...")
    import adaptive_engine
    print("✅ adaptive_engine.py - OK")
except Exception as e:
    print(f"❌ adaptive_engine.py - ПОМИЛКА: {e}")

try:
    print("\n3. Перевірка risk_manager.py...")
    import risk_manager
    print("✅ risk_manager.py - OK")
except Exception as e:
    print(f"❌ risk_manager.py - ПОМИЛКА: {e}")

try:
    print("\n4. Перевірка main_adaptive.py...")
    import main_adaptive
    print("✅ main_adaptive.py - OK")
except Exception as e:
    print(f"❌ main_adaptive.py - ПОМИЛКА: {e}")

print("\n" + "="*50)
print("Перевірка завершена!")
print("="*50)
