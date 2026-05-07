@echo off
echo ========================================
echo Деплой Trading Bot на GitHub
echo ========================================
echo.

echo Ініціалізую Git...
git init
git add .
git commit -m "Initial commit: Adaptive Trading Bot"
git branch -M main
git remote add origin https://github.com/Solipsist-crypto/trading-bot.git

echo.
echo ========================================
echo ЗАРАЗ ПОТРІБНО:
echo 1. Створити репозиторій на GitHub:
echo    - Назва: trading-bot
echo    - Public або Private (на твій вибір)
echo    - БЕЗ README
echo.
echo 2. Після створення натисни Enter
echo ========================================
pause

echo.
echo Пушу на GitHub...
git push -u origin main

echo.
echo ========================================
echo ✅ ГОТОВО!
echo.
echo Репозиторій:
echo https://github.com/Solipsist-crypto/trading-bot
echo ========================================
pause
