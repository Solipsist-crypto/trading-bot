#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Тест синтаксису main.py"""

import sys
import py_compile

try:
    py_compile.compile('main.py', doraise=True)
    print("✅ main.py - синтаксис OK")
except SyntaxError as e:
    print(f"❌ Синтаксична помилка в main.py:")
    print(f"   Рядок {e.lineno}: {e.msg}")
    if e.text:
        print(f"   Код: {e.text.strip()}")
    sys.exit(1)

try:
    py_compile.compile('strategy.py', doraise=True)
    print("✅ strategy.py - синтаксис OK")
except SyntaxError as e:
    print(f"❌ Синтаксична помилка в strategy.py:")
    print(f"   Рядок {e.lineno}: {e.msg}")
    if e.text:
        print(f"   Код: {e.text.strip()}")
    sys.exit(1)

try:
    py_compile.compile('database.py', doraise=True)
    print("✅ database.py - синтаксис OK")
except SyntaxError as e:
    print(f"❌ Синтаксична помилка в database.py:")
    print(f"   Рядок {e.lineno}: {e.msg}")
    if e.text:
        print(f"   Код: {e.text.strip()}")
    sys.exit(1)

print("\n🎉 Всі файли без синтаксичних помилок!")
