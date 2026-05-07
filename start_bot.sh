#!/bin/bash
# Автозапуск Adaptive Trading Bot

# Перехід в директорію проекту
cd "$(dirname "$0")"

# Завантаження змінних оточення
source key.sh

# Логування
LOG_FILE="bot.log"
echo "[$(date)] Starting Adaptive Trading Bot..." >> $LOG_FILE

# Запуск бота з nohup
nohup ./venv/bin/python3 main_adaptive.py >> $LOG_FILE 2>&1 &

# Зберігаємо PID
echo $! > bot.pid

echo "[$(date)] Bot started with PID: $(cat bot.pid)" >> $LOG_FILE
echo "✅ Bot started! PID: $(cat bot.pid)"
echo "📋 Logs: tail -f $LOG_FILE"
