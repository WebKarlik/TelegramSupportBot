# TelegramSupportBot

Бот поддержки для Telegram, который вы ставите на свой сервер. Пользователи пишут боту,
а администраторы отвечают от его имени — в чате или через веб-панель.

## Возможности

- **Обращения.** Сообщения пользователя собираются в одно обращение, история сохраняется.
  Админы видят обращение под названием с датой и временем: `ticket-25:12:26-16:30`.
- **Любые вложения** в обе стороны: фото, видео, голосовые, файлы, стикеры.
- **Анонимные ответы.** Пользователь видит только бота.
- **Несколько админов.** Добавляются и удаляются прямо в Telegram.
- **Веб-панель** внутри Telegram: список обращений, поиск, переписка. Включается по желанию.
- **Антиспам** и хранение данных в SQLite на вашем сервере.

## Установка

Понадобятся:

- токен бота от [@BotFather](https://t.me/BotFather);
- ваш Telegram ID, его покажет [@userinfobot](https://t.me/userinfobot);
- сервер или компьютер с [Docker](https://docs.docker.com/get-docker/).

```bash
mkdir supportbot && cd supportbot
curl -fsSLO https://raw.githubusercontent.com/WebKarlik/TelegramSupportBot/main/docker-compose.yml
curl -fsSL -o .env https://raw.githubusercontent.com/WebKarlik/TelegramSupportBot/main/.env.example
```

Откройте `.env`, заполните `BOT_TOKEN` и `SUPERADMIN_IDS`, затем запустите бота:

```bash
docker compose pull
docker compose up -d
```

Напишите боту `/start` — придёт справка администратора.

### Своя версия

Чтобы изменить код, скачайте репозиторий целиком и соберите образ сами:

```bash
git clone https://github.com/WebKarlik/TelegramSupportBot.git
cd TelegramSupportBot
cp .env.example .env
docker compose up -d --build
```

### Без Docker

Нужен Python 3.11 или новее.

```bash
git clone https://github.com/WebKarlik/TelegramSupportBot.git
cd TelegramSupportBot
cp .env.example .env
```

Заполните `.env` и запустите:

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m bot
```

В Windows вместо `python3` используйте `python`, а вместо `.venv/bin/` — `.venv\Scripts\`.

## Настройки

| Переменная | Обязательна | Описание |
|---|---|---|
| `BOT_TOKEN` | да | Токен бота |
| `SUPERADMIN_IDS` | да | Telegram ID суперадминов через запятую |
| `SUPPORT_NAME` | нет | Название вашего сервиса в сообщениях бота |
| `TIMEZONE` | нет | Часовой пояс для названий обращений, по умолчанию `Europe/Moscow` |
| `WEBAPP_DOMAIN` | нет | Домен веб-панели |
| `WEBAPP_URL` | нет | Полный адрес панели, если HTTPS уже настроен |
| `RATE_LIMIT_MESSAGES`, `RATE_LIMIT_WINDOW` | нет | Антиспам: не больше 5 сообщений за 30 секунд |

После изменения `.env` выполните `docker compose up -d`.

## Веб-панель

Telegram открывает панель только по HTTPS, поэтому нужен домен.

1. Направьте домен на IP сервера (A-запись) и откройте порты 80 и 443.
2. Укажите в `.env`:
   ```
   WEBAPP_DOMAIN=support.example.com
   COMPOSE_PROFILES=webapp
   ```
3. Выполните `docker compose up -d`. Сертификат выпустится автоматически.

У админов в чате с ботом появится кнопка «Панель».

Если на сервере уже есть nginx или другой прокси, вместо этого укажите `WEBAPP_URL`
и направьте прокси на порт 8080. При запуске через Docker порт нужно открыть: создайте файл
`docker-compose.override.yml`

```yaml
services:
  bot:
    ports:
      - "127.0.0.1:8080:8080"
```

## Использование

Пользователь просто пишет боту. Админ отвечает одним из способов:

- нажимает **«Ответить»** под обращением и отправляет сообщение;
- отвечает (reply) на уведомление об обращении;
- пишет ответ в веб-панели.

| Команда | Кому доступна | Действие |
|---|---|---|
| `/tickets` | админам | Открытые обращения |
| `/cancel` | админам | Отменить начатый ответ |
| `/panel` | админам | Открыть веб-панель |
| `/admins` | суперадминам | Список админов |
| `/addadmin` | суперадминам | Добавить админа |
| `/deladmin ID` | суперадминам | Удалить админа |

Новый админ должен хотя бы раз нажать `/start` в боте, иначе бот не сможет ему писать.

## Обслуживание

```bash
# Логи
docker compose logs -f bot

# Обновление
docker compose pull
docker compose up -d

# Резервная копия базы в папку backup
docker compose stop bot
docker compose cp bot:/app/data ./backup
docker compose start bot
```

База хранится в Docker-томе и сохраняется при обновлениях.

## Лицензия

[MIT](LICENSE) — бота можно свободно использовать, изменять и распространять, в том числе в коммерческих проектах.
