const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const { execFile } = require('node:child_process');
const { promisify } = require('node:util');
const execFileAsync = promisify(execFile);

require('dotenv').config({ path: path.join(__dirname, '..', '.env') });

const {
  Client,
  GatewayIntentBits,
  Events,
  REST,
  Routes,
  SlashCommandBuilder,
  ChannelType,
} = require('discord.js');
const {
  joinVoiceChannel,
  getVoiceConnection,
  createAudioPlayer,
  createAudioResource,
  AudioPlayerStatus,
  entersState,
  VoiceConnectionStatus,
  demuxProbe,
  StreamType,
  NoSubscriberBehavior,
} = require('@discordjs/voice');

const DISCORD_TOKEN = process.env.DISCORD_TOKEN;
const GUILD_ID = process.env.GUILD_ID;

if (!DISCORD_TOKEN) {
  console.error('DISCORD_TOKEN is not set');
  process.exit(1);
}

const TEMP_DIR = path.join(os.tmpdir(), 'discord-music-no-lavalink');
fs.mkdirSync(TEMP_DIR, { recursive: true });

const client = new Client({
  intents: [GatewayIntentBits.Guilds, GatewayIntentBits.GuildVoiceStates],
});

const guildQueues = new Map();
const guildLoop = new Map();
const savedPlaylists = new Map();

function queueFor(guildId) {
  if (!guildQueues.has(guildId)) {
    guildQueues.set(guildId, []);
  }
  return guildQueues.get(guildId);
}

async function resolveTrack(query) {
  const fileId = `${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
  const outputTemplate = path.join(TEMP_DIR, `${fileId}.%(ext)s`);

  const target = /^https?:\/\//i.test(query) ? query : `ytsearch1:${query}`;
  const args = [
    '--no-playlist',
    '--js-runtimes', 'deno',
    '-f', 'bestaudio/best',
    '-o', outputTemplate,
    '--print', 'after_move:filepath',
    target,
  ];

  const { stdout, stderr } = await execFileAsync('yt-dlp', args, { windowsHide: true, maxBuffer: 10 * 1024 * 1024 });
  const filePath = stdout.trim().split(/\r?\n/).filter(Boolean).at(-1);

  if (!filePath || !fs.existsSync(filePath)) {
    throw new Error(stderr || 'yt-dlp did not create an audio file');
  }

  return { filePath, title: path.basename(filePath), query };
}

async function createResource(track) {
  const ffmpegArgs = [
    '-i', track.filePath,
    '-analyzeduration', '0',
    '-loglevel', '0',
    '-f', 's16le',
    '-ar', '48000',
    '-ac', '2',
  ];

  const { spawn } = require('node:child_process');
  const ffmpeg = spawn('ffmpeg', ffmpegArgs, { stdio: ['ignore', 'pipe', 'pipe'], windowsHide: true });

  const resource = createAudioResource(ffmpeg.stdout, { inputType: StreamType.Raw });
  ffmpeg.stderr.on('data', () => {});
  return resource;
}

process.on('uncaughtException', error => {
  if (error?.message?.includes('IP discovery')) {
    console.error('Voice IP discovery failed; retrying voice connection:', error.message);
  } else {
    console.error('Uncaught process error:', error);
  }
});

process.on('unhandledRejection', error => {
  console.error('Unhandled promise rejection:', error);
});

async function ensureConnection(interaction) {
  if (!interaction.guild) throw new Error('Příkaz lze použít pouze na serveru');
  const member = interaction.member;
  const channel = member?.voice?.channel;
  if (!channel) throw new Error('Nejprve se připoj do hlasového kanálu');

  let connection = getVoiceConnection(interaction.guildId);
  if (!connection || connection.joinConfig.channelId !== channel.id) {
    connection = joinVoiceChannel({
      channelId: channel.id,
      guildId: interaction.guildId,
      adapterCreator: interaction.guild.voiceAdapterCreator,
      selfDeaf: true,
      selfMute: false,
    });
  }

  connection.on('error', error => {
    console.error(`Voice connection error in guild ${interaction.guildId}:`, error.message);
  });

  try {
    await entersState(connection, VoiceConnectionStatus.Ready, 20_000);
  } catch (error) {
    if (error?.message?.includes('IP discovery')) {
      connection.destroy();
    }
    throw error;
  }
  return connection;
}

function getPlayer(connection) {
  let player = connection.state.subscription?.player;
  if (!player) {
    player = createAudioPlayer({ behaviors: { noSubscriber: NoSubscriberBehavior.Pause } });
    connection.subscribe(player);
  }
  return player;
}

async function playNext(guildId, connection) {
  const queue = queueFor(guildId);
  if (!queue.length) return false;

  const player = getPlayer(connection);
  const track = queue[0];

  try {
    const resource = await createResource(track);
    player.play(resource);

    player.once(AudioPlayerStatus.Idle, async () => {
      const mode = guildLoop.get(guildId) || 'off';
      if (mode === 'track') {
        await playNext(guildId, connection);
      } else {
        queue.shift();
        if (track.filePath && fs.existsSync(track.filePath)) fs.rmSync(track.filePath, { force: true });
        if (mode === 'queue' && track) queue.push(track);
        if (queue.length) await playNext(guildId, connection);
      }
    });

    return true;
  } catch (error) {
    console.error('Failed to play track', error);
    queue.shift();
    if (queue.length) await playNext(guildId, connection);
    return false;
  }
}

async function destroyConnection(guildId) {
  const connection = getVoiceConnection(guildId);
  if (connection) connection.destroy();
  guildQueues.set(guildId, []);
  guildLoop.set(guildId, 'off');
}

const commands = [
  new SlashCommandBuilder().setName('join').setDescription('Připojí bota'),
  new SlashCommandBuilder().setName('leave').setDescription('Odpojí bota'),
  new SlashCommandBuilder().setName('play').setDescription('Přehraje YouTube odkaz nebo název').addStringOption(o => o.setName('query').setDescription('YouTube odkaz nebo název').setRequired(true)),
  new SlashCommandBuilder().setName('skip').setDescription('Přeskočí aktuální skladbu'),
  new SlashCommandBuilder().setName('stop').setDescription('Zastaví přehrávání a vyčistí frontu'),
  new SlashCommandBuilder().setName('pause').setDescription('Pozastaví přehrávání'),
  new SlashCommandBuilder().setName('resume').setDescription('Obnoví přehrávání'),
  new SlashCommandBuilder().setName('queue').setDescription('Zobrazí frontu'),
  new SlashCommandBuilder().setName('loop').setDescription('Nastaví opakování').addStringOption(o => o.setName('mode').setDescription('Režim').setRequired(true).addChoices({name:'off',value:'off'}, {name:'track',value:'track'}, {name:'queue',value:'queue'})),
  new SlashCommandBuilder().setName('papi').setDescription('Přehraje Cupcakke remixy'),
  new SlashCommandBuilder().setName('playlist').setDescription('Správa pojmenovaných playlistů').addSubcommand(s => s.setName('add').setDescription('Přidá skladbu').addStringOption(o => o.setName('name').setDescription('Název playlistu').setRequired(true)).addStringOption(o => o.setName('query').setDescription('YouTube odkaz nebo název').setRequired(true))).addSubcommand(s => s.setName('play').setDescription('Pustí playlist').addStringOption(o => o.setName('name').setDescription('Název playlistu').setRequired(true))).addSubcommand(s => s.setName('list').setDescription('Zobrazí playlisty')),
];

client.once(Events.ClientReady, async () => {
  console.log(`Logged in as ${client.user.tag} (${client.user.id})`);
  const rest = new REST({ version: '10' }).setToken(DISCORD_TOKEN);

  if (GUILD_ID) {
    await rest.put(Routes.applicationGuildCommands(client.user.id, GUILD_ID), { body: commands });
    console.log(`Synced ${commands.length} guild commands`);
  } else {
    await rest.put(Routes.applicationCommands(client.user.id), { body: commands });
    console.log(`Synced ${commands.length} global commands`);
  }
});

client.on(Events.InteractionCreate, async interaction => {
  if (!interaction.isChatInputCommand()) return;

  try {
    if (interaction.commandName === 'join') {
      await interaction.deferReply();
      const connection = await ensureConnection(interaction);
      await interaction.editReply(`Připojeno do **${interaction.member.voice.channel.name}**.`);
    } else if (interaction.commandName === 'leave') {
      await interaction.deferReply();
      await destroyConnection(interaction.guildId);
      await interaction.editReply('Odpojeno a fronta vyčištěna.');
    } else if (interaction.commandName === 'play') {
      await interaction.deferReply();
      const connection = await ensureConnection(interaction);
      const track = await resolveTrack(interaction.options.getString('query', true));
      const queue = queueFor(interaction.guildId);
      queue.push(track);
      const player = getPlayer(connection);
      if (player.state.status !== AudioPlayerStatus.Playing && player.state.status !== AudioPlayerStatus.Paused) {
        await playNext(interaction.guildId, connection);
      }
      await interaction.editReply(`Přidáno: **${track.title}**`);
    } else if (interaction.commandName === 'skip') {
      await interaction.deferReply();
      const connection = getVoiceConnection(interaction.guildId);
      if (!connection) return interaction.editReply('Bot není připojený.');
      const player = getPlayer(connection);
      const stopped = player.stop();
      await interaction.editReply(stopped ? 'Skladba přeskočena.' : 'Nic se nepřehrává.');
    } else if (interaction.commandName === 'stop') {
      await interaction.deferReply();
      queueFor(interaction.guildId).length = 0;
      guildLoop.set(interaction.guildId, 'off');
      const connection = getVoiceConnection(interaction.guildId);
      if (connection) getPlayer(connection).stop();
      await interaction.editReply('Přehrávání zastaveno a fronta vyčištěna.');
    } else if (interaction.commandName === 'pause') {
      await interaction.deferReply();
      const connection = getVoiceConnection(interaction.guildId);
      if (!connection) return interaction.editReply('Bot není připojený.');
      getPlayer(connection).pause();
      await interaction.editReply('Přehrávání pozastaveno.');
    } else if (interaction.commandName === 'resume') {
      await interaction.deferReply();
      const connection = getVoiceConnection(interaction.guildId);
      if (!connection) return interaction.editReply('Bot není připojený.');
      getPlayer(connection).unpause();
      await interaction.editReply('Přehrávání obnoveno.');
    } else if (interaction.commandName === 'queue') {
      await interaction.deferReply();
      const queue = queueFor(interaction.guildId);
      await interaction.editReply(queue.length ? queue.map((t, i) => `${i + 1}. ${t.title}`).join('\n') : 'Fronta je prázdná.');
    } else if (interaction.commandName === 'loop') {
      await interaction.deferReply();
      guildLoop.set(interaction.guildId, interaction.options.getString('mode', true));
      await interaction.editReply(`Opakování: **${guildLoop.get(interaction.guildId)}**`);
    } else if (interaction.commandName === 'papi') {
      await interaction.deferReply();
      const connection = await ensureConnection(interaction);
      const { stdout } = await execFileAsync('yt-dlp', [
        'ytsearch25:Cupcakke remix',
        '--flat-playlist',
        '--print', 'https://www.youtube.com/watch?v=%(id)s',
      ], { windowsHide: true, maxBuffer: 10 * 1024 * 1024 });
      const urls = stdout.trim().split(/\r?\n/).filter(Boolean).slice(0, 25);
      if (!urls.length) return interaction.editReply('Cupcakke remixy nebyly nalezeny.');

      const queue = queueFor(interaction.guildId);
      queue.length = 0;
      for (const url of urls) {
        try {
          queue.push(await resolveTrack(url));
        } catch (error) {
          console.warn('Failed to resolve PAPI track', error.message);
        }
      }

      if (queue.length) {
        await playNext(interaction.guildId, connection);
        await interaction.editReply(`PAPI fronta připravena: **${queue.length} remixů**`);
      } else {
        await interaction.editReply('Cupcakke remixy se nepodařilo načíst.');
      }
    }
  } catch (error) {
    console.error('Interaction error:', error);
    const detail = error?.message ? ` Chyba: ${error.message}` : '';
    const message = `Příkaz selhal kvůli interní nebo voice chybě.${detail}`;
    if (interaction.deferred || interaction.replied) await interaction.editReply(message).catch(() => {});
    else await interaction.reply({ content: message, ephemeral: true }).catch(() => {});
  }
});

client.on(Events.Error, error => console.error('Discord client error', error));
client.login(DISCORD_TOKEN);
