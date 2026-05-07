# Інструкція по встановленню автозапуску бота

## Варіант 1: Systemd Service (рекомендовано для Linux)

### 1. Відредагуй файл `adaptive-bot.service`:
```bash
nano adaptive-bot.service
```

Заміни:
- `YOUR_USERNAME` → твій username на сервері
- `/path/to/your/project` → повний шлях до проекту (наприклад `/home/user/trading-bot`)

### 2. Скопіюй service файл:
```bash
sudo cp adaptive-bot.service /etc/systemd/system/
```

### 3. Перезавантаж systemd:
```bash
sudo systemctl daemon-reload
```

### 4. Увімкни автозапуск:
```bash
sudo systemctl enable adaptive-bot
```

### 5. Запусти бота:
```bash
sudo systemctl start adaptive-bot
```

### 6. Перевір статус:
```bash
sudo systemctl status adaptive-bot
```

### Корисні команди:
```bash
# Зупинити бота
sudo systemctl stop adaptive-bot

# Перезапустити бота
sudo systemctl restart adaptive-bot

# Подивитись логи
sudo journalctl -u adaptive-bot -f

# Вимкнути автозапуск
sudo systemctl disable adaptive-bot
```

---

## Варіант 2: Crontab (простіший)

### 1. Відкрий crontab:
```bash
crontab -e
```

### 2. Додай рядок (заміни шлях на свій):
```bash
@reboot cd /path/to/your/project && ./start_bot.sh
```

### 3. Збережи і вийди (Ctrl+X, Y, Enter)

---

## Варіант 3: Ручний запуск (поточний метод)

```bash
# Запуск
source key.sh && nohup ./venv/bin/python3 main_adaptive.py &

# Або використовуй скрипти:
./start_bot.sh    # Запуск
./stop_bot.sh     # Зупинка
./restart_bot.sh  # Перезапуск
./status_bot.sh   # Статус
```

---

## Що виправлено:

✅ **Telegram timeout** - бот автоматично перезапускається при втраті з'єднання
✅ **Плече змінено** - з 12x на 10x (в strategy.py)
✅ **Скрипти управління** - start/stop/restart/status
✅ **Логування** - всі помилки пишуться в bot.log

---

## Перевірка після встановлення:

1. Перезавантаж сервер: `sudo reboot`
2. Зачекай 1-2 хвилини
3. Перевір чи запустився бот: `./status_bot.sh`
4. Подивись логи: `tail -f bot.log`
