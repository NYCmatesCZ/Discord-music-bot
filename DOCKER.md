# Docker nasazení

## Lokální ověření

Docker Compose musí mít vytvořený `.env`:

```env
DISCORD_TOKEN=replace_with_your_discord_bot_token
GUILD_ID=867102271887245313
LAVALINK_PASSWORD=replace_with_a_strong_lavalink_password
```

Spuštění:

```powershell
cp .env.example .env
# doplň tajné hodnoty do .env
docker compose up -d --build
docker compose ps
docker compose logs --tail=100 lavalink bot
```

Lavalink port 2333 není zveřejněný do internetu; bot se připojí přes službu `lavalink`.

## Azure VM Ubuntu

```bash
sudo apt update
sudo apt install -y ca-certificates curl git
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc

sudo tee /etc/apt/sources.list.d/docker.sources >/dev/null <<'EOF'
Types: deb
URIs: https://download.docker.com/linux/ubuntu
Suites: $(. /etc/os-release && echo "$${UBUNTU_CODENAME:-$VERSION_CODENAME}")
Components: stable
Architectures: $(dpkg --print-architecture)
Signed-By: /etc/apt/keyrings/docker.asc
EOF

sudo apt update
sudo apt install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo systemctl enable --now docker
sudo usermod -aG docker $USER
```

Odhlášení a přihlášení obnoví Docker oprávnění.

```bash
git clone <URL_REPOZITARE> discord-music-bot
cd discord-music-bot
cp .env.example .env
nano .env
sudo docker compose up -d --build
sudo docker compose ps
sudo docker compose logs --tail=100
```

## Swap pro 1 GB RAM VM

```bash
sudo fallocate -l 2G /swapfile
sudo chmod 600 /swapfile
sudo mkswap /swapfile
sudo swapon /swapfile
printf '/swapfile none swap sw 0 0\n' | sudo tee -a /etc/fstab
free -h
```

Lavalink je omezen Java heapem `-Xmx512m` a Compose limitem `650m`.

## Aktualizace

```bash
sudo docker compose pull
sudo docker compose up -d --build
sudo docker compose restart lavalink bot
```
