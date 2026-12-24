import discord
from discord.ext import commands
from discord import app_commands
import yt_dlp
import asyncio
import base64
import binascii
import importlib.util
import io
import os
import re
import shlex
import shutil

import imageio_ffmpeg
from dotenv import load_dotenv

intents = discord.Intents.default()
bot = commands.Bot(command_prefix="!", intents=intents)

load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))

ytdl_format_options = {
    "format": "bestaudio/best",
    "noplaylist": True,
    "quiet": True,
    "no_warnings": True,
    "default_search": "auto",
    "no_color": True,
}

ffmpeg_options = {
    "before_options": "-reconnect 1 -reconnect_streamed 1 -reconnect_on_network_error 1 -reconnect_delay_max 5",
    "options": "-vn",
}

DEFAULT_VOLUME = 0.2
music_queues: dict[int, list[dict[str, str]]] = {}


class YouTubeConfigurationError(RuntimeError):
    pass


class YouTubeAuthenticationError(RuntimeError):
    pass


def get_ytdl_options() -> dict:
    options = ytdl_format_options.copy()
    cookies_b64 = os.getenv("YOUTUBE_COOKIES_B64", "").strip()
    cookie_file = os.getenv("YOUTUBE_COOKIES", "").strip()
    if not cookies_b64 and not cookie_file:
        return options

    if cookies_b64:
        try:
            cookies_text = base64.b64decode("".join(cookies_b64.split()), validate=True).decode("utf-8-sig")
        except (binascii.Error, ValueError) as error:
            raise YouTubeConfigurationError(
                "YOUTUBE_COOKIES_B64 inválido. Configure o Base64 de um arquivo de cookies Netscape em UTF-8."
            ) from error
    else:
        try:
            with open(cookie_file, encoding="utf-8-sig") as file:
                cookies_text = file.read()
        except (OSError, UnicodeError) as error:
            raise YouTubeConfigurationError(
                "Não foi possível ler YOUTUBE_COOKIES. Verifique se o caminho aponta para um arquivo Netscape em UTF-8."
            ) from error

    entries = 0
    for line in cookies_text.splitlines():
        if line.startswith("#HttpOnly_"):
            line = line[len("#HttpOnly_"):]
        elif line.startswith("#") or not line.strip():
            continue
        fields = line.split("\t")
        if len(fields) != 7 or (fields[4] and not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", fields[4])):
            raise YouTubeConfigurationError(
                "Cookies inválidos. Exporte os cookies do YouTube no formato Netscape (não JSON)."
            )
        entries += 1

    if not entries:
        raise YouTubeConfigurationError("O arquivo de cookies está vazio. Exporte os cookies do YouTube.")

    options["cookiefile"] = io.StringIO(cookies_text)
    return options


def is_youtube_authentication_error(error: yt_dlp.utils.DownloadError) -> bool:
    message = str(error).lower()
    return (
        "sign in to confirm" in message
        or ("confirm you" in message and "not a bot" in message)
        or "use --cookies-from-browser or --cookies" in message
        or "login required" in message
    )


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


def get_ffmpeg_before_options(data: dict[str, str]) -> str:
    options = ffmpeg_options["before_options"]
    for name in ("headers", "cookies"):
        if data.get(name):
            options += f" -{name} {shlex.quote(data[name])}"
    return options


class YTDLSource:
    @staticmethod
    async def from_url(url: str, loop=None):
        loop = loop or asyncio.get_event_loop()
        try:
            data = await loop.run_in_executor(None, lambda: YTDLSource.extract(url))
        except yt_dlp.utils.DownloadError as error:
            if not is_youtube_authentication_error(error):
                raise
            if os.getenv("YOUTUBE_COOKIES_B64", "").strip() or os.getenv("YOUTUBE_COOKIES", "").strip():
                detail = "Os cookies configurados podem ter expirado ou não funcionar no IP do bot; exporte-os novamente."
            else:
                detail = "O administrador precisa configurar YOUTUBE_COOKIES_B64 ou YOUTUBE_COOKIES e reiniciar o bot."
            raise YouTubeAuthenticationError(
                f"O YouTube pediu verificação de bot e bloqueou a reprodução. {detail}"
            ) from error
        return data

    @staticmethod
    def extract(url: str) -> dict[str, str]:
        options = get_ytdl_options()
        with yt_dlp.YoutubeDL(options) as ydl:
            try:
                data = ydl.extract_info(url, download=False)
            except yt_dlp.cookies.CookieLoadError as error:
                raise YouTubeConfigurationError(
                    "Não foi possível carregar os cookies. Exporte novamente no formato Netscape."
                ) from error

            if data and "entries" in data:
                data = next(iter(data["entries"]), None)
            if not data or not data.get("url"):
                raise LookupError("Nenhum resultado reproduzível encontrado.")

            result = {
                "title": data.get("title", "Desconhecido"),
                "url": data["url"],
            }
            if data["url"].startswith(("http://", "https://")):
                headers = data.get("http_headers") or {}
                result["headers"] = "".join(
                    f"{key}: {value}\r\n" for key, value in headers.items()
                    if key.lower() != "cookie" and not any(char in str(value) for char in "\r\n")
                    and not any(char in key for char in "\r\n")
                )
                cookies = ydl.cookiejar.get_cookies_for_url(data["url"])
                result["cookies"] = "".join(
                    f"{cookie.name}={cookie.value}; path={cookie.path}; domain={cookie.domain};\r\n"
                    for cookie in cookies
                )
            return result


def build_audio_source(data: dict[str, str], ffmpeg_executable: str):
    source = discord.FFmpegPCMAudio(
        data["url"],
        executable=ffmpeg_executable,
        before_options=get_ffmpeg_before_options(data),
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


async def play_local_audio(interaction: discord.Interaction, filename: str, command: str):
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

    audio_path = os.path.join(os.path.dirname(__file__), filename)
    if not os.path.exists(audio_path):
        await interaction.followup.send(f"Arquivo de áudio `{filename}` não encontrado.")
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

    def after_local_audio(error: Exception | None):
        if error:
            print(f"Erro no /{command}: {error}")
        if (
            voice_client.is_connected()
            and not voice_client.is_playing()
            and not voice_client.is_paused()
        ):
            asyncio.run_coroutine_threadsafe(voice_client.disconnect(), bot.loop)

    voice_client.play(source, after=after_local_audio)
    await interaction.followup.send(f"▶️ Tocando {filename}")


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
    except (YouTubeAuthenticationError, YouTubeConfigurationError) as e:
        await interaction.followup.send(str(e))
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
    except (YouTubeAuthenticationError, YouTubeConfigurationError) as e:
        await interaction.followup.send(str(e))
        return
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
    await play_local_audio(interaction, "quatromilhoras.mp3", "renan")


@bot.tree.command(name="dudu", description="Entra na call, toca kademeulink.mp3 e sai")
async def dudu(interaction: discord.Interaction):
    await play_local_audio(interaction, "kademeulink.mp3", "dudu")


@bot.tree.command(name="hazel", description="Entra na call, toca ocarapaciente.mp3 e sai")
async def hazel(interaction: discord.Interaction):
    await play_local_audio(interaction, "ocarapaciente.mp3", "hazel")


@bot.tree.command(name="brunin", description="Entra na call, toca bruninonline.mp3 e sai")
async def brunin(interaction: discord.Interaction):
    await play_local_audio(interaction, "bruninonline.mp3", "brunin")


def main():
    token = os.getenv("DISCORD_TOKEN")
    if not token or not token.strip():
        raise RuntimeError("Defina DISCORD_TOKEN no ambiente ou no arquivo .env.")
    bot.run(token)


if __name__ == "__main__":
    main()