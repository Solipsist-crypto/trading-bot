#!/bin/bash
# Перевірка статусу бота

if [ -f bot.pid ]; then
    PID=$(cat bot.pid)
    if ps -p $PID > /dev/null; then
        echo "✅ Bot is running (PID: $PID)"
        echo "📊 Memory usage:"
        ps -p $PID -o pid,vsz,rss,cmd
        echo ""
        echo "📋 Last 10 log lines:"
        tail -10 bot.log
    else
        echo "❌ Bot is not running (stale PID file)"
        rm bot.pid
    fi
else
    echo "❌ Bot is not running (no PID file)"
fi
