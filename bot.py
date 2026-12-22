import discord
from discord.ext import commands
from discord import app_commands
import yt_dlp
import asyncio
import importlib.util
import os
import shutil

import imageio_ffmpeg
from dotenv import load_dotenv

intents = discord.Intents.default()
bot = commands.Bot(command_prefix="!", intents=intents)

ytdl_format_options = {
    "format": "bestaudio/best",
    "noplaylist": True,
    "quiet": True,
    "no_warnings": True,
    "default_search": "auto",
}

ffmpeg_options = {
    "before_options": "-reconnect 1 -reconnect_streamed 1 -reconnect_on_network_error 1 -reconnect_delay_max 5",
    "options": "-vn",
}

ytdl = yt_dlp.YoutubeDL(ytdl_format_options)
DEFAULT_VOLUME = 0.2
music_queues: dict[int, list[dict[str, str]]] = {}


def voice_backend_available() -> bool:
    return (
        importlib.util.find_spec("nacl") is not None
        and importlib.util.find_spec("davey") is not None
    )


def is_missing_voice_dependency_error(error: RuntimeError) -> bool:
    message = str(error).lower()
    return (
        "pynacl library needed" in message
        or "davey library needed" in message
        or "library needed in order to use voice" in message
    )


def get_ffmpeg_executable() -> str | None:
    system_ffmpeg = shutil.which("ffmpeg")
    if system_ffmpeg:
        return system_ffmpeg

    try:
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def log_playback_error(error: Exception | None):
    if error is not None:
        print(f"Erro durante reprodução: {error}")


def get_music_queue(guild_id: int) -> list[dict[str, str]]:
    return music_queues.setdefault(guild_id, [])


def clear_music_queue(guild_id: int):
    music_queues.pop(guild_id, None)


class YTDLSource:
    @staticmethod
    async def from_url(url: str, loop=None):
        loop = loop or asyncio.get_event_loop()
        data = await loop.run_in_executor(
            None, lambda: ytdl.extract_info(url, download=False)
        )

        if "entries" in data:
            data = data["entries"][0]

        return {
            "title": data.get("title", "Desconhecido"),
            "url": data["url"],
        }


def build_audio_source(data: dict[str, str], ffmpeg_executable: str):
    source = discord.FFmpegPCMAudio(
        data["url"],
        executable=ffmpeg_executable,
        before_options=ffmpeg_options["before_options"],
        options=ffmpeg_options["options"],
    )
    return discord.PCMVolumeTransformer(source, volume=DEFAULT_VOLUME)


async def play_next_queued_track(guild_id: int):
    queue = music_queues.get(guild_id)
    if not queue:
        return

    guild = bot.get_guild(guild_id)
    if guild is None or guild.voice_client is None:
        return

    voice_client = guild.voice_client
    if voice_client.is_playing() or voice_client.is_paused():
        return

    ffmpeg_executable = get_ffmpeg_executable()
    if not ffmpeg_executable:
        print("FFmpeg não encontrado para tocar a próxima música da fila.")
        return

    data = queue.pop(0)
    source = build_audio_source(data, ffmpeg_executable)

    def after_queue(error: Exception | None):
        if error:
            print(f"Erro ao tocar música da fila: {error}")
        asyncio.run_coroutine_threadsafe(play_next_queued_track(guild_id), bot.loop)

    voice_client.play(source, after=after_queue)


async def play_query_now(voice_client: discord.VoiceClient, query: str):
    ffmpeg_executable = get_ffmpeg_executable()
    if not ffmpeg_executable:
        raise FileNotFoundError("FFmpeg não encontrado para reprodução.")

    data = await YTDLSource.from_url(query, loop=bot.loop)
    source = build_audio_source(data, ffmpeg_executable)
    voice_client.play(source, after=log_playback_error)
    return data


@bot.event
async def on_ready():
    await bot.tree.sync()
    print(f"Bot online como {bot.user}")


@bot.tree.command(name="join", description="Entrar no canal de voz")
async def join(interaction: discord.Interaction):
    if not interaction.user.voice or not interaction.user.voice.channel:
        await interaction.response.send_message(
            "Você precisa estar em um canal de voz.", ephemeral=True
        )
        return

    if not voice_backend_available():
        await interaction.response.send_message(
            "Dependência de voz ausente. Instale requirements.txt e reinicie o bot.",
            ephemeral=True,
        )
        return

    channel = interaction.user.voice.channel

    if interaction.guild.voice_client:
        await interaction.guild.voice_client.move_to(channel)
    else:
        try:
            await channel.connect()
        except RuntimeError as e:
            if is_missing_voice_dependency_error(e):
                await interaction.response.send_message(
                    "Dependência de voz ausente. Instale requirements.txt e reinicie o bot.",
                    ephemeral=True,
                )
                return
            raise

    await interaction.response.send_message(f"Entrei em {channel.name}.")


@bot.tree.command(name="play", description="Tocar música por link ou busca")
@app_commands.describe(query="Link do YouTube ou termo de busca")
async def play(interaction: discord.Interaction, query: str):
    await interaction.response.defer()

    if not interaction.user.voice or not interaction.user.voice.channel:
        await interaction.followup.send("Você precisa estar em um canal de voz.")
        return

    if not voice_backend_available():
        await interaction.followup.send(
            "Dependência de voz ausente. Instale requirements.txt e reinicie o bot."
        )
        return

    voice_client = interaction.guild.voice_client

    if voice_client is None:
        try:
            voice_client = await interaction.user.voice.channel.connect()
        except RuntimeError as e:
            if is_missing_voice_dependency_error(e):
                await interaction.followup.send(
                    "Dependência de voz ausente. Instale requirements.txt e reinicie o bot."
                )
                return
            raise

    try:
        clear_music_queue(interaction.guild.id)
        if voice_client.is_playing():
            voice_client.stop()

        data = await play_query_now(voice_client, query)
        await interaction.followup.send(f"▶️ Tocando: **{data['title']}**")
    except FileNotFoundError:
        await interaction.followup.send(
            "FFmpeg não encontrado para reprodução. Verifique a instalação e reinicie o bot."
        )
    except Exception as e:
        await interaction.followup.send(f"Erro ao tocar música: {e}")


@bot.tree.command(name="stop", description="Parar música")
async def stop(interaction: discord.Interaction):
    voice_client = interaction.guild.voice_client

    if not voice_client:
        await interaction.response.send_message("Não estou em canal de voz.")
        return

    clear_music_queue(interaction.guild.id)

    if voice_client.is_playing():
        voice_client.stop()

    await interaction.response.send_message("⏹️ Música parada.")


@bot.tree.command(name="leave", description="Sair do canal de voz")
async def leave(interaction: discord.Interaction):
    voice_client = interaction.guild.voice_client

    if not voice_client:
        await interaction.response.send_message("Não estou em canal de voz.")
        return

    clear_music_queue(interaction.guild.id)

    await voice_client.disconnect()
    await interaction.response.send_message("👋 Saí do canal de voz.")


@bot.tree.command(name="next", description="Adicionar música na fila para tocar")
@app_commands.describe(query="Link do YouTube ou termo de busca")
async def next_track(interaction: discord.Interaction, query: str):
    await interaction.response.defer()

    if not interaction.user.voice or not interaction.user.voice.channel:
        await interaction.followup.send("Você precisa estar em um canal de voz.")
        return

    if not voice_backend_available():
        await interaction.followup.send(
            "Dependência de voz ausente. Instale requirements.txt e reinicie o bot."
        )
        return

    ffmpeg_executable = get_ffmpeg_executable()
    if not ffmpeg_executable:
        await interaction.followup.send(
            "FFmpeg não encontrado. Instale o FFmpeg no sistema ou mantenha o pacote imageio-ffmpeg instalado na venv."
        )
        return

    try:
        data = await YTDLSource.from_url(query, loop=bot.loop)
    except Exception as e:
        await interaction.followup.send(f"Erro ao adicionar na fila: {e}")
        return

    channel = interaction.user.voice.channel
    voice_client = interaction.guild.voice_client

    if voice_client is None:
        try:
            voice_client = await channel.connect()
        except RuntimeError as e:
            if is_missing_voice_dependency_error(e):
                await interaction.followup.send(
                    "Dependência de voz ausente. Instale requirements.txt e reinicie o bot."
                )
                return
            raise
    elif voice_client.channel != channel:
        await voice_client.move_to(channel)

    queue = get_music_queue(interaction.guild.id)

    if voice_client.is_playing() or voice_client.is_paused():
        queue.append(data)
        await interaction.followup.send(
            f"➕ Adicionada à fila na posição {len(queue)}: **{data['title']}**"
        )
        return

    try:
        queue.append(data)
        await play_next_queued_track(interaction.guild.id)
        await interaction.followup.send(f"▶️ Tocando: **{data['title']}**")
    except FileNotFoundError:
        queue.pop()
        await interaction.followup.send(
            "FFmpeg não encontrado para reprodução. Verifique a instalação e reinicie o bot."
        )


@bot.tree.command(name="renan", description="Mostrar a copypasta do Renan")
async def renan(interaction: discord.Interaction):
    await interaction.response.defer()

    if not interaction.user.voice or not interaction.user.voice.channel:
        await interaction.followup.send("Você precisa estar em um canal de voz.")
        return

    if not voice_backend_available():
        await interaction.followup.send(
            "Dependência de voz ausente. Instale requirements.txt e reinicie o bot."
        )
        return

    ffmpeg_executable = get_ffmpeg_executable()
    if not ffmpeg_executable:
        await interaction.followup.send(
            "FFmpeg não encontrado. Instale o FFmpeg no sistema ou mantenha o pacote imageio-ffmpeg instalado na venv."
        )
        return

    clear_music_queue(interaction.guild.id)

    audio_path = os.path.join(os.path.dirname(__file__), "quatromilhoras.mp3")
    if not os.path.exists(audio_path):
        await interaction.followup.send("Arquivo de áudio `quatromilhoras.mp3` não encontrado.")
        return

    channel = interaction.user.voice.channel
    voice_client = interaction.guild.voice_client

    if voice_client is None:
        try:
            voice_client = await channel.connect()
        except RuntimeError as e:
            if is_missing_voice_dependency_error(e):
                await interaction.followup.send(
                    "Dependência de voz ausente. Instale requirements.txt e reinicie o bot."
                )
                return
            raise
    elif voice_client.channel != channel:
        await voice_client.move_to(channel)

    if voice_client.is_playing():
        voice_client.stop()

    source = discord.FFmpegPCMAudio(audio_path, executable=ffmpeg_executable)

    def after_dudu(error: Exception | None):
        if error:
            print(f"Erro no /dudu: {error}")
        if voice_client.is_connected():
            asyncio.run_coroutine_threadsafe(voice_client.disconnect(), bot.loop)

    voice_client.play(source, after=after_dudu)
    await interaction.followup.send("▶️ Tocando quatromilhoras.mp3")

@bot.tree.command(name="dudu", description="Entra na call, toca kademeulink.mp3 e sai")
async def dudu(interaction: discord.Interaction):
    await interaction.response.defer()

    if not interaction.user.voice or not interaction.user.voice.channel:
        await interaction.followup.send("Você precisa estar em um canal de voz.")
        return

    if not voice_backend_available():
        await interaction.followup.send(
            "Dependência de voz ausente. Instale requirements.txt e reinicie o bot."
        )
        return

    ffmpeg_executable = get_ffmpeg_executable()
    if not ffmpeg_executable:
        await interaction.followup.send(
            "FFmpeg não encontrado. Instale o FFmpeg no sistema ou mantenha o pacote imageio-ffmpeg instalado na venv."
        )
        return

    clear_music_queue(interaction.guild.id)

    audio_path = os.path.join(os.path.dirname(__file__), "kademeulink.mp3")
    if not os.path.exists(audio_path):
        await interaction.followup.send("Arquivo de áudio `kademeulink.mp3` não encontrado.")
        return

    channel = interaction.user.voice.channel
    voice_client = interaction.guild.voice_client

    if voice_client is None:
        try:
            voice_client = await channel.connect()
        except RuntimeError as e:
            if is_missing_voice_dependency_error(e):
                await interaction.followup.send(
                    "Dependência de voz ausente. Instale requirements.txt e reinicie o bot."
                )
                return
            raise
    elif voice_client.channel != channel:
        await voice_client.move_to(channel)

    if voice_client.is_playing():
        voice_client.stop()

    source = discord.FFmpegPCMAudio(audio_path, executable=ffmpeg_executable)

    def after_dudu(error: Exception | None):
        if error:
            print(f"Erro no /dudu: {error}")
        if voice_client.is_connected():
            asyncio.run_coroutine_threadsafe(voice_client.disconnect(), bot.loop)

    voice_client.play(source, after=after_dudu)
    await interaction.followup.send("▶️ Tocando kademeulink.mp3")


@bot.tree.command(name="hazel", description="Entra na call, toca ocarapaciente.mp3 e sai")
async def hazel(interaction: discord.Interaction):
    await interaction.response.defer()

    if not interaction.user.voice or not interaction.user.voice.channel:
        await interaction.followup.send("Você precisa estar em um canal de voz.")
        return

    if not voice_backend_available():
        await interaction.followup.send(
            "Dependência de voz ausente. Instale requirements.txt e reinicie o bot."
        )
        return

    ffmpeg_executable = get_ffmpeg_executable()
    if not ffmpeg_executable:
        await interaction.followup.send(
            "FFmpeg não encontrado. Instale o FFmpeg no sistema ou mantenha o pacote imageio-ffmpeg instalado na venv."
        )
        return

    clear_music_queue(interaction.guild.id)

    audio_path = os.path.join(os.path.dirname(__file__), "ocarapaciente.mp3")
    if not os.path.exists(audio_path):
        await interaction.followup.send("Arquivo de áudio `ocarapaciente.mp3` não encontrado.")
        return

    channel = interaction.user.voice.channel
    voice_client = interaction.guild.voice_client

    if voice_client is None:
        try:
            voice_client = await channel.connect()
        except RuntimeError as e:
            if is_missing_voice_dependency_error(e):
                await interaction.followup.send(
                    "Dependência de voz ausente. Instale requirements.txt e reinicie o bot."
                )
                return
            raise
    elif voice_client.channel != channel:
        await voice_client.move_to(channel)

    if voice_client.is_playing():
        voice_client.stop()

    source = discord.FFmpegPCMAudio(audio_path, executable=ffmpeg_executable)

    def after_hazel(error: Exception | None):
        if error:
            print(f"Erro no /hazel: {error}")
        if voice_client.is_connected():
            asyncio.run_coroutine_threadsafe(voice_client.disconnect(), bot.loop)

    voice_client.play(source, after=after_hazel)
    await interaction.followup.send("▶️ Tocando ocarapaciente.mp3")


def main():
    load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))
    token = os.getenv("DISCORD_TOKEN")
    if not token or not token.strip():
        raise RuntimeError("Defina DISCORD_TOKEN no ambiente ou no arquivo .env.")
    bot.run(token)


if __name__ == "__main__":
    main()