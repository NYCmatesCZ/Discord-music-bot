import json
import logging
import os
import sys

import discord
import wavelink
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv

load_dotenv()

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("discord-music-bot")

DISCORD_TOKEN = os.getenv("DISCORD_TOKEN")
GUILD_ID = os.getenv("GUILD_ID")
LAVALINK_URI = os.getenv("LAVALINK_URI")
LAVALINK_PASSWORD = os.getenv("LAVALINK_PASSWORD")

if not DISCORD_TOKEN:
    logger.error("DISCORD_TOKEN is not set")
    sys.exit(1)
if not LAVALINK_URI:
    logger.error("LAVALINK_URI is not set")
    sys.exit(1)
if not LAVALINK_PASSWORD:
    logger.error("LAVALINK_PASSWORD is not set")
    sys.exit(1)

PLAYLISTS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "playlists.json")


def load_playlists() -> dict[str, list[dict[str, str]]]:
    try:
        with open(PLAYLISTS_FILE, "r", encoding="utf-8") as file:
            data = json.load(file)
            return data if isinstance(data, dict) else {}
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return {}


def save_playlists(data: dict[str, list[dict[str, str]]]) -> None:
    with open(PLAYLISTS_FILE, "w", encoding="utf-8") as file:
        json.dump(data, file, ensure_ascii=False, indent=2)


playlists = load_playlists()


class MusicBot(commands.Bot):
    def __init__(self) -> None:
        intents = discord.Intents.default()
        intents.message_content = False
        super().__init__(command_prefix="!", intents=intents)


bot = MusicBot()


def guild_object() -> discord.Object | None:
    if not GUILD_ID:
        return None
    try:
        return discord.Object(id=int(GUILD_ID))
    except ValueError:
        logger.error("GUILD_ID must contain only a numeric Discord server ID")
        return None


GUILD = guild_object()


async def resolve_tracks(query: str):
    try:
        result = await wavelink.Playable.search(query, source=wavelink.TrackSource.YouTube)
        return result
    except Exception:
        if "://" in query:
            return await wavelink.Pool.fetch_tracks(query)
        return await wavelink.Pool.fetch_tracks("ytsearch:" + query)


@bot.event
async def on_ready() -> None:
    logger.info("Logged in as %s (%s)", bot.user, bot.user.id if bot.user else "unknown")
    try:
        await wavelink.Pool.connect(
            nodes=[wavelink.Node(
                uri=LAVALINK_URI,
                password=LAVALINK_PASSWORD,
                client=bot,
                inactive_player_timeout=300,
                inactive_channel_tokens=3,
            )],
            client=bot,
        )
        logger.info("Connected to Lavalink at %s", LAVALINK_URI)
    except Exception as exc:
        logger.exception("Failed to connect to Lavalink: %s", exc)

    try:
        if GUILD:
            bot.tree.copy_global_to(guild=GUILD)
            synced = await bot.tree.sync(guild=GUILD)
            logger.info("Synced %d slash commands to guild %s", len(synced), GUILD.id)
        else:
            synced = await bot.tree.sync()
            logger.info("Synced %d global slash commands", len(synced))
    except discord.HTTPException:
        logger.exception("Failed to sync slash commands")


@bot.event
async def on_wavelink_node_ready(payload: wavelink.NodeReadyEventPayload) -> None:
    logger.info("Lavalink node ready: %s", payload.node.identifier)


@bot.event
async def on_wavelink_track_start(payload: wavelink.TrackStartEventPayload) -> None:
    logger.info("Track started: %s", payload.track.title)


@bot.event
async def on_wavelink_track_end(payload: wavelink.TrackEndEventPayload) -> None:
    logger.info("Track ended: %s (%s)", payload.track.title, payload.reason)


async def ensure_player(interaction: discord.Interaction) -> wavelink.Player | None:
    if interaction.guild is None:
        await interaction.followup.send("Tento příkaz lze použít pouze na serveru.", ephemeral=True)
        return None
    if interaction.user.voice is None or interaction.user.voice.channel is None:
        await interaction.followup.send("Nejprve se připoj do hlasového kanálu.", ephemeral=True)
        return None

    player = interaction.guild.voice_client
    if isinstance(player, wavelink.Player):
        player.autoplay = wavelink.AutoPlayMode.partial
        if player.channel != interaction.user.voice.channel:
            await player.move_to(interaction.user.voice.channel)
        return player

    try:
        player = await interaction.user.voice.channel.connect(cls=wavelink.Player)
        player.autoplay = wavelink.AutoPlayMode.partial
        return player
    except Exception as exc:
        logger.exception("Failed to connect Lavalink player: %s", exc)
        await interaction.followup.send("Nepodařilo se připojit voice přehrávač.", ephemeral=True)
        return None


@bot.tree.command(name="join", description="Připojí bot do tvého hlasového kanálu")
async def join(interaction: discord.Interaction) -> None:
    await interaction.response.defer(thinking=True)
    player = await ensure_player(interaction)
    if player:
        await interaction.followup.send(f"Připojeno do **{player.channel.name}** přes Lavalink.")


@bot.tree.command(name="leave", description="Odpojí bot a vyčistí frontu")
async def leave(interaction: discord.Interaction) -> None:
    await interaction.response.defer(thinking=True)
    if interaction.guild is None:
        await interaction.followup.send("Tento příkaz lze použít pouze na serveru.", ephemeral=True)
        return
    player = interaction.guild.voice_client
    if isinstance(player, wavelink.Player):
        player.queue.clear()
        await player.disconnect()
        await interaction.followup.send("Odpojeno a fronta byla vyčištěna.")
    else:
        await interaction.followup.send("Bot není připojený k hlasovému kanálu.", ephemeral=True)


@bot.tree.command(name="play", description="Přehraje YouTube odkaz nebo vyhledá skladbu")
@app_commands.describe(query="YouTube odkaz nebo název skladby")
async def play(interaction: discord.Interaction, query: str) -> None:
    await interaction.response.defer(thinking=True)
    player = await ensure_player(interaction)
    if player is None:
        return

    try:
        tracks = await resolve_tracks(query)
    except Exception as exc:
        logger.exception("Track search failed: %s", exc)
        await interaction.followup.send("YouTube skladbu se nepodařilo načíst.", ephemeral=True)
        return

    if not tracks:
        await interaction.followup.send("Skladba nebyla nalezena.", ephemeral=True)
        return

    if isinstance(tracks, wavelink.Playlist):
        playlist_tracks = list(tracks.tracks)
        if not playlist_tracks:
            await interaction.followup.send("Playlist neobsahuje žádné skladby.", ephemeral=True)
            return
        track = playlist_tracks[0]
        remaining = playlist_tracks[1:]
        if remaining:
            await player.queue.put_wait(remaining)
        await interaction.followup.send(f"Přidán playlist: **{tracks.name}** ({len(playlist_tracks)} skladeb)")
    else:
        track = tracks[0]
        await interaction.followup.send(f"Přidáno: **{track.title}**")

    if not player.playing:
        if player.queue.mode is wavelink.QueueMode.loop:
            await player.queue.put_wait(track)
            track = player.queue.get()
        await player.play(track)
    elif not isinstance(tracks, wavelink.Playlist):
        await player.queue.put_wait(track)


@bot.tree.command(name="skip", description="Přeskočí aktuální skladbu")
async def skip(interaction: discord.Interaction) -> None:
    await interaction.response.defer(thinking=True)
    if interaction.guild is None:
        await interaction.followup.send("Tento příkaz lze použít pouze na serveru.", ephemeral=True)
        return
    player = interaction.guild.voice_client
    if isinstance(player, wavelink.Player):
        if not player.playing:
            await interaction.followup.send("Nic se nepřehrává.", ephemeral=True)
            return
        await player.skip()
        await interaction.followup.send("Aktuální skladba byla přeskočena.")
    else:
        await interaction.followup.send("Nic se nepřehrává.", ephemeral=True)


@bot.tree.command(name="stop", description="Zastaví přehrávání a vyčistí frontu")
async def stop(interaction: discord.Interaction) -> None:
    await interaction.response.defer(thinking=True)
    if interaction.guild is None:
        await interaction.followup.send("Tento příkaz lze použít pouze na serveru.", ephemeral=True)
        return
    player = interaction.guild.voice_client
    if isinstance(player, wavelink.Player):
        player.queue.clear()
        if player.playing or player.paused:
            await player.stop()
        await interaction.followup.send("Přehrávání zastaveno a fronta vyčištěna.")
    else:
        await interaction.followup.send("Nic se nepřehrává.", ephemeral=True)


@bot.tree.command(name="pause", description="Pozastaví přehrávání")
async def pause(interaction: discord.Interaction) -> None:
    await interaction.response.defer(thinking=True)
    if interaction.guild is None:
        await interaction.followup.send("Tento příkaz lze použít pouze na serveru.", ephemeral=True)
        return
    player = interaction.guild.voice_client
    if isinstance(player, wavelink.Player):
        if not player.playing:
            await interaction.followup.send("Nic se nepřehrává.", ephemeral=True)
            return
        await player.pause(True)
        await interaction.followup.send("Přehrávání pozastaveno.")
    else:
        await interaction.followup.send("Nic se nepřehrává.", ephemeral=True)


@bot.tree.command(name="resume", description="Obnoví pozastavené přehrávání")
async def resume(interaction: discord.Interaction) -> None:
    await interaction.response.defer(thinking=True)
    if interaction.guild is None:
        await interaction.followup.send("Tento příkaz lze použít pouze na serveru.", ephemeral=True)
        return
    player = interaction.guild.voice_client
    if isinstance(player, wavelink.Player):
        if not player.paused:
            await interaction.followup.send("Přehrávání není pozastavené.", ephemeral=True)
            return
        await player.pause(False)
        await interaction.followup.send("Přehrávání obnoveno.")
    else:
        await interaction.followup.send("Nic se nepřehrává.", ephemeral=True)


@bot.tree.command(name="queue", description="Zobrazí aktuální frontu")
async def queue_command(interaction: discord.Interaction) -> None:
    await interaction.response.defer(thinking=True)
    if interaction.guild is None:
        await interaction.followup.send("Tento příkaz lze použít pouze na serveru.", ephemeral=True)
        return
    player = interaction.guild.voice_client
    if not isinstance(player, wavelink.Player):
        await interaction.followup.send("Fronta je prázdná.", ephemeral=True)
        return

    lines = []
    if player.current:
        lines.append(f"**Nyní:** {player.current.title}")
    if player.queue:
        for index, track in enumerate(player.queue, start=1):
            if index > 10:
                break
            lines.append(f"{index}. {track.title}")
    if len(lines) == 1 and not player.queue:
        lines.append("Fronta je prázdná.")

    mode_labels = {wavelink.QueueMode.normal: "off", wavelink.QueueMode.loop: "track", wavelink.QueueMode.loop_all: "queue"}
    lines.append(f"Opakování: **{mode_labels[player.queue.mode]}**")
    await interaction.followup.send("\n".join(lines))


@bot.tree.command(name="loop", description="Nastaví opakování skladby nebo celé fronty")
@app_commands.describe(mode="off = vypnuto, track = jedna skladba, queue = celá fronta")
@app_commands.choices(mode=[
    app_commands.Choice(name="off", value="off"),
    app_commands.Choice(name="track", value="track"),
    app_commands.Choice(name="queue", value="queue"),
])
async def loop_command(interaction: discord.Interaction, mode: app_commands.Choice[str]) -> None:
    await interaction.response.defer(thinking=True)
    if interaction.guild is None:
        await interaction.followup.send("Tento příkaz lze použít pouze na serveru.", ephemeral=True)
        return
    player = interaction.guild.voice_client
    if not isinstance(player, wavelink.Player):
        await interaction.followup.send("Bot není připojený k hlasovému kanálu.", ephemeral=True)
        return

    if mode.value == "track":
        if player.current and player.current not in player.queue:
            await player.queue.put_wait(player.current)
        player.queue.mode = wavelink.QueueMode.loop
    elif mode.value == "queue":
        player.queue.mode = wavelink.QueueMode.loop_all
    else:
        player.queue.mode = wavelink.QueueMode.normal

    labels = {"off": "vypnuto", "track": "aktuální skladba", "queue": "celá fronta"}
    await interaction.followup.send(f"Opakování nastaveno na: **{labels[mode.value]}**")


playlist_group = app_commands.Group(name="playlist", description="Správa pojmenovaných playlistů")


@playlist_group.command(name="add", description="Přidá skladbu do pojmenovaného playlistu")
@app_commands.describe(name="Název playlistu", query="YouTube odkaz nebo název skladby")
async def playlist_add(interaction: discord.Interaction, name: str, query: str) -> None:
    await interaction.response.defer(thinking=True)
    try:
        tracks = await resolve_tracks(query)
    except Exception as exc:
        logger.exception("Playlist track search failed: %s", exc)
        await interaction.followup.send("Skladbu se nepodařilo načíst.", ephemeral=True)
        return

    if not tracks:
        await interaction.followup.send("Skladba nebyla nalezena.", ephemeral=True)
        return

    if isinstance(tracks, wavelink.Playlist):
        items = [{"title": track.title, "query": track.identifier} for track in tracks.tracks]
    else:
        track = tracks[0]
        items = [{"title": track.title, "query": track.identifier}]

    normalized = name.strip().lower()
    if not normalized:
        await interaction.followup.send("Zadej název playlistu.", ephemeral=True)
        return

    playlists.setdefault(normalized, []).extend(items)
    save_playlists(playlists)
    await interaction.followup.send(f"Přidáno do playlistu **{name}**: **{items[0]['title']}**" + (f" a dalších {len(items)-1}" if len(items)>1 else ""))


@playlist_group.command(name="play", description="Přidá všechny skladby playlistu do fronty")
@app_commands.describe(name="Název playlistu")
async def playlist_play(interaction: discord.Interaction, name: str) -> None:
    await interaction.response.defer(thinking=True)
    player = await ensure_player(interaction)
    if player is None:
        return

    normalized = name.strip().lower()
    items = playlists.get(normalized)
    if not items:
        await interaction.followup.send("Playlist neexistuje nebo je prázdný.", ephemeral=True)
        return

    resolved = []
    failed = 0
    for item in items:
        try:
            result = await resolve_tracks(item["query"])
            if isinstance(result, wavelink.Playlist):
                resolved.extend(list(result.tracks))
            elif result:
                resolved.append(result[0])
            else:
                failed += 1
        except Exception:
            failed += 1

    if not resolved:
        await interaction.followup.send("Žádnou skladbu z playlistu se nepodařilo načíst.", ephemeral=True)
        return

    if not player.playing:
        track = resolved[0]
        remaining = resolved[1:]
        if remaining:
            await player.queue.put_wait(remaining)
        await player.play(track)
    else:
        await player.queue.put_wait(resolved)

    message = f"Playlist **{name}** přidán do fronty: **{len(resolved)} skladeb**"
    if failed:
        message += f"; {failed} skladeb se nepodařilo načíst"
    await interaction.followup.send(message)


@playlist_group.command(name="list", description="Zobrazí uložené playlisty nebo skladby playlistu")
@app_commands.describe(name="Volitelný název playlistu")
async def playlist_list(interaction: discord.Interaction, name: str | None = None) -> None:
    await interaction.response.defer(thinking=True)
    if name:
        normalized = name.strip().lower()
        items = playlists.get(normalized)
        if not items:
            await interaction.followup.send("Playlist neexistuje.", ephemeral=True)
            return
        lines = [f"**{name}** ({len(items)} skladeb)"]
        for index, item in enumerate(items, start=1):
            if index > 25:
                lines.append(f"… a dalších {len(items)-index+1}")
                break
            lines.append(f"{index}. {item['title']}")
        await interaction.followup.send("\n".join(lines))
        return

    if not playlists:
        await interaction.followup.send("Neexistují žádné uložené playlisty.")
        return
    await interaction.followup.send("\n".join(["Uložené playlisty:"] + [f"• **{key}** ({len(value)} skladeb)" for key, value in playlists.items()]))


@playlist_group.command(name="remove", description="Odebere skladbu podle pořadí z playlistu")
@app_commands.describe(name="Název playlistu", index="Číslo skladby")
async def playlist_remove(interaction: discord.Interaction, name: str, index: int) -> None:
    await interaction.response.defer(thinking=True)
    normalized = name.strip().lower()
    items = playlists.get(normalized)
    if not items:
        await interaction.followup.send("Playlist neexistuje.", ephemeral=True)
        return
    if index < 1 or index > len(items):
        await interaction.followup.send("Neplatné pořadí skladby.", ephemeral=True)
        return
    removed = items.pop(index - 1)
    if not items:
        playlists.pop(normalized, None)
    save_playlists(playlists)
    await interaction.followup.send(f"Odebráno z playlistu **{name}**: **{removed['title']}**")


@playlist_group.command(name="clear", description="Vymaže celý pojmenovaný playlist")
@app_commands.describe(name="Název playlistu")
async def playlist_clear(interaction: discord.Interaction, name: str) -> None:
    await interaction.response.defer(thinking=True)
    normalized = name.strip().lower()
    if normalized not in playlists:
        await interaction.followup.send("Playlist neexistuje.", ephemeral=True)
        return
    playlists.pop(normalized, None)
    save_playlists(playlists)
    await interaction.followup.send(f"Playlist **{name}** byl vymazán.")


bot.tree.add_command(playlist_group)


@bot.tree.command(name="papi", description="Přidá všechny nalezené Cupcakke remixy do fronty")
async def papi(interaction: discord.Interaction) -> None:
    await interaction.response.defer(thinking=True)
    player = await ensure_player(interaction)
    if player is None:
        return

    resolved: list[wavelink.Playable] = []
    identifiers: set[str] = set()

    try:
        search = await resolve_tracks("Cupcakke remix")
        if isinstance(search, wavelink.Playlist):
            candidates = list(search.tracks)
        elif search:
            candidates = list(search[:25])
        else:
            candidates = []

        for track in candidates:
            if track.identifier not in identifiers:
                identifiers.add(track.identifier)
                resolved.append(track)
    except Exception as exc:
        logger.warning("Papi search failed: %s", exc)

    for item in playlists.get("papi", []):
        try:
            result = await resolve_tracks(item["query"])
            candidates = list(result.tracks) if isinstance(result, wavelink.Playlist) else (list(result[:25]) if result else [])
            for track in candidates:
                if track.identifier not in identifiers:
                    identifiers.add(track.identifier)
                    resolved.append(track)
        except Exception as exc:
            logger.warning("Papi saved track failed: %s", exc)

    if not resolved:
        await interaction.followup.send("Cupcakke remixy nebyly nalezeny.", ephemeral=True)
        return

    player.queue.clear()
    track = resolved[0]
    remaining = resolved[1:]
    if remaining:
        await player.queue.put_wait(remaining)

    if player.playing:
        await player.stop()
    await player.play(track)

    await interaction.followup.send(f"PAPI fronta připravena: **{len(resolved)} Cupcakke remixů**")


@bot.tree.command(name="diag", description="Zobrazí stav Lavalink a přehrávače")
async def diag(interaction: discord.Interaction) -> None:
    await interaction.response.defer(thinking=True)
    node_lines = [f"Node: **{node.identifier}**, status: **{node.status.name}**, players: **{len(node.players)}**" for node in wavelink.Pool.nodes.values()]
    voice = interaction.guild.voice_client if interaction.guild else None
    voice_status = "not connected"
    if isinstance(voice, wavelink.Player):
        voice_status = f"connected=True, playing={voice.playing}, paused={voice.paused}, channel={voice.channel.name}"
    await interaction.followup.send("\n".join(node_lines + [f"Player: **{voice_status}**"]))


@bot.tree.error
async def on_app_command_error(interaction: discord.Interaction, error: app_commands.AppCommandError) -> None:
    logger.exception("Slash command failed: %s", error)
    message = "Příkaz selhal kvůli interní nebo Lavalink API chybě."
    try:
        if interaction.response.is_done():
            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.response.send_message(message, ephemeral=True)
    except discord.HTTPException:
        pass


if __name__ == "__main__":
    bot.run(DISCORD_TOKEN, log_handler=None)
