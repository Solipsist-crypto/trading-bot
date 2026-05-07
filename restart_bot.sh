#!/bin/bash
# Перезапуск бота

echo "🔄 Restarting bot..."
./stop_bot.sh
sleep 2
./start_bot.sh
