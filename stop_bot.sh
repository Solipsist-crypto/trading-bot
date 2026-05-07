#!/bin/bash
# Зупинка Adaptive Trading Bot

if [ -f bot.pid ]; then
    PID=$(cat bot.pid)
    echo "🛑 Stopping bot (PID: $PID)..."
    kill $PID
    rm bot.pid
    echo "✅ Bot stopped"
else
    echo "⚠️ bot.pid not found. Searching for process..."
    pkill -f "python3 main_adaptive.py"
    echo "✅ Process killed"
fi
