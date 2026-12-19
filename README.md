# Discord Music Bot

Lehký Discord hudební bot v Pythonu. Přehraje YouTube odkazy nebo názvy skladeb pomocí `discord.py`, `yt-dlp` a FFmpeg. Nepoužívá Lavalink a nevyžaduje hlasovací systém.

## Požadavky

- Python 3.11 nebo novější
- FFmpeg dostupné v `PATH`
- Discord aplikace a bot token
- Discord server s oprávněním připojit bota do hlasového kanálu

## Discord Developer Portal

1. Otevři https://discord.com/developers/applications a vytvoř aplikaci.
2. V části **Bot** vytvoř bota a zkopíruj token.
3. V části **Bot → Privileged Gateway Intents** postačují výchozí `Server Members` a `Presence` vypnuté; bot nepoužívá message content ani tyto privileged intents.
4. U bot role požaduj alespoň `View Channels`, `Send Messages`, `Connect` a `Speak`.
5. Pozvi bot přes OAuth2 URL Generator se scope `bot` a `applications.commands`.

## Lokální spuštění

```bash
python -m venv .venv

# Windows
.venv\Scripts\activate

# Linux/macOS
source .venv/bin/activate

pip install -r requirements.txt
cp .env.example .env
```

Do `.env` vlož token:

```env
DISCORD_TOKEN=tvuj_reality_discord_token
GUILD_ID=
YTDLP_COOKIES_FROM_BROWSER=
# Zadej cestu k cookies.txt nebo Brave/Chrome exportní soubor, pokud vyžaduješ cookie.
YTDLP_COOKIES_FILE=
```

Spusť:

```bash
python bot.py
```

`GUILD_ID` je volitelný. Číselné ID testovacího serveru způsobí rychlou synchronizaci slash commands na tomto serveru. Pokud není nastavené, bot synchronizuje globální příkazy, což může trvat až několik hodin.

## Příkazy

- `/play <odkaz nebo název>` – přidá skladbu a začne přehrávat
- `/join` – připojí bota
- `/queue` – zobrazí aktuální skladbu a frontu
- `/loop <off|track|queue>` – vypne opakování, opakuje skladbu nebo celou frontu
- `/skip` – přeskočí skladbu
- `/stop` – zastaví přehrávání a vyčistí frontu
- `/pause` – pozastaví
- `/resume` – pokračuje
- `/leave` – odpojí a vyčistí frontu

## Ubuntu VPS

```bash
sudo apt update
sudo apt install -y python3 python3-venv python3-pip ffmpeg git

git clone <URL_TVEHO_REPOZITARE> discord-music-bot
cd discord-music-bot
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
nano .env
python bot.py
```

Spuštění na pozadí přes `systemd`:

```bash
sudo nano /etc/systemd/system/discord-music-bot.service
```

Obsah služby uprav cestu k projektu a uživatele:

```ini
[Unit]
Description=Discord Music Bot
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=ubuntu
WorkingDirectory=/home/ubuntu/discord-music-bot
EnvironmentFile=/home/ubuntu/discord-music-bot/.env
ExecStart=/home/ubuntu/discord-music-bot/.venv/bin/python /home/ubuntu/discord-music-bot/bot.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now discord-music-bot
sudo systemctl status discord-music-bot
sudo journalctl -u discord-music-bot -f
```

Alternativně přes PM2:

```bash
sudo npm install -g pm2
source .venv/bin/activate
pm2 start bot.py --name discord-music-bot --interpreter .venv/bin/python
pm2 save
pm2 startup
```

## Microsoft Azure B1s

Na Ubuntu VM použij stejné kroky jako na Ubuntu VPS. V `/env` nebo jako App Configuration Secret nastav `DISCORD_TOKEN` a volitelně `GUILD_ID`. Spusť bot přes systemd pro automatický restart. B1s je vhodné pro jednoho až několik hlasových kanálů; současné přehrávání více serverů zvýší CPU a síťovou zátěž.

## Heroku

1. Přidej aplikaci na Heroku a nastav typ procesu `worker` podle `Procfile`.
2. Přidej buildpack FFmpeg. Například přes CLI:

```bash
heroku buildpacks:add --index 1 https://github.com/jonathanong/heroku-buildpack-ffmpeg-latest.git
heroku buildpacks:add --index 2 heroku/python
```

3. Nastav v Heroku Config Vars:

```text
DISCORD_TOKEN=tvuj_discord_token
GUILD_ID=volitelne_id_testovaciho_serveru
```

4. Nasazení:

```bash
heroku create
heroku config:set DISCORD_TOKEN=tvuj_discord_token
git init
git add .
git commit -m "Initial Discord music bot"
git push heroku main
heroku ps:scale worker=1
heroku logs --tail
```

Heroku bezplatné dyno již není poskytováno; u jiného pracovního tariffu ověř náklady a v případě úspěšného nasazení použij `worker=1`.

## Bezpečnost

- Token čti pouze z `DISCORD_TOKEN`.
- Nikdy neukládej token do `bot.py`, Git repozitáře ani screenshotů.
- Lokální soubor `.env` je ignorován přes `.gitignore`.
- Na YouTube může časem dojít ke změně nebo omezení streamování. Bot průběžně zaznamenává výjimky a nespadne kvůli běžné chybě skladby.
