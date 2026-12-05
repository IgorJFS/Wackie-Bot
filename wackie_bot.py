from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import subprocess
import tempfile
from logging.handlers import RotatingFileHandler
from pathlib import Path
from urllib.parse import urlsplit
from contextlib import ExitStack

import discord
import keyring
from discord import app_commands
from discord.ext import commands
from yt_dlp import YoutubeDL

APP_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "WackieBot"
LOG_DIR = DATA_DIR / "logs"
DOWNLOAD_DIR = DATA_DIR / "downloads"
CONFIG_PATH = APP_DIR / "config.json"
TOKEN_SERVICE = "WackieBot"
TOKEN_USERNAME = "discord_bot_token"
MAX_CONCURRENT_DOWNLOADS = 2
MAX_ATTACHMENTS_PER_MESSAGE = 10

LOG_DIR.mkdir(parents=True, exist_ok=True)
logger = logging.getLogger("wackie")
logger.setLevel(logging.INFO)
handler = RotatingFileHandler(
    LOG_DIR / "wackie.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8"
)
handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
logger.addHandler(handler)


def load_config() -> dict:
    try:
        config = json.loads(CONFIG_PATH.read_text(encoding="utf-8-sig"))
        return config if isinstance(config, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, json.JSONDecodeError):
        logger.exception("Não foi possível ler a configuração local.")
        return {}


CONFIG = load_config()


def get_bot_token() -> str | None:
    try:
        return keyring.get_password(TOKEN_SERVICE, TOKEN_USERNAME)
    except Exception:
        logger.exception("Falha ao acessar o Windows Credential Manager.")
        return None


def validate_url(value: str) -> str:
    try:
        parsed = urlsplit(value.strip())
        hostname = (parsed.hostname or "").lower().rstrip(".")
    except ValueError as exc:
        raise ValueError("O link não é válido.") from exc

    supported_domains = {
        "youtube.com",
        "youtu.be",
        "instagram.com",
        "x.com",
        "twitter.com",
    }
    if (
        parsed.scheme != "https"
        or parsed.username is not None
        or parsed.password is not None
        or parsed.port not in (None, 443)
        or not any(
            hostname == domain or hostname.endswith("." + domain)
            for domain in supported_domains
        )
    ):
        raise ValueError("Use um link HTTPS do YouTube, Instagram ou X/Twitter.")
    return value.strip()


def make_ytdlp_options(output_dir: Path) -> dict:
    options = {
        "format": "bestvideo*+bestaudio/best",
        "outtmpl": str(
            output_dir
            / "%(playlist_index)05d-%(autonumber)05d-%(id)s.%(ext)s"
        ),
        "merge_output_format": "mp4",
        "noplaylist": False,
        "quiet": True,
        "no_warnings": True,
        "ignoreerrors": False,
        "retries": 2,
        "fragment_retries": 2,
        "socket_timeout": 30,
        "restrictfilenames": True,
        "overwrites": False,
    }
    browser = CONFIG.get("cookie_browser")
    if browser in {"edge", "chrome", "firefox"}:
        options["cookiesfrombrowser"] = (browser,)
    return options


def download_media(url: str, output_dir: Path) -> list[Path]:
    with YoutubeDL(make_ytdlp_options(output_dir)) as downloader:
        downloader.extract_info(url, download=True)
    files = [
        path
        for path in output_dir.iterdir()
        if path.is_file() and not path.name.endswith((".part", ".ytdl"))
    ]
    files.sort(key=lambda path: path.name.lower())
    if not files:
        raise RuntimeError("A plataforma não retornou arquivos para este link.")
    return files


def probe_video(path: Path) -> tuple[float, int, int] | None:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return None
    result = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height:format=duration",
            "-of",
            "json",
            str(path),
        ],
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    if result.returncode != 0:
        return None
    try:
        metadata = json.loads(result.stdout)
        stream = metadata["streams"][0]
        return (
            float(metadata["format"]["duration"]),
            int(stream["width"]),
            int(stream["height"]),
        )
    except (KeyError, IndexError, TypeError, ValueError, json.JSONDecodeError):
        return None


def compress_video(path: Path, max_bytes: int, output_dir: Path) -> Path | None:
    ffmpeg = shutil.which("ffmpeg")
    metadata = probe_video(path)
    if not ffmpeg or not metadata:
        return None
    duration, width, height = metadata
    if duration <= 0 or width <= 0 or height <= 0:
        return None

    target_bytes = max(256_000, int(max_bytes * 0.92))
    total_kbps = max(160, int(target_bytes * 8 / duration / 1000))
    for index, target_height in enumerate((720, 480, 360)):
        scale = min(1.0, target_height / height)
        out_width = max(2, int(width * scale) // 2 * 2)
        out_height = max(2, int(height * scale) // 2 * 2)
        video_kbps = max(80, int((total_kbps - 96) * (0.82**index)))
        target = output_dir / f"compressed-{index + 1}.mp4"
        result = subprocess.run(
            [
                ffmpeg,
                "-y",
                "-i",
                str(path),
                "-map",
                "0:v:0",
                "-map",
                "0:a?",
                "-vf",
                f"scale={out_width}:{out_height}",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-b:v",
                f"{video_kbps}k",
                "-maxrate",
                f"{video_kbps}k",
                "-bufsize",
                f"{video_kbps * 2}k",
                "-c:a",
                "aac",
                "-b:a",
                "96k",
                "-movflags",
                "+faststart",
                str(target),
            ],
            check=False,
            capture_output=True,
            timeout=max(120, int(duration * 3)),
        )
        if result.returncode == 0 and target.exists() and target.stat().st_size <= max_bytes:
            return target
    return None


def compress_image(path: Path, max_bytes: int, output_dir: Path) -> Path | None:
    try:
        from PIL import Image

        with Image.open(path) as source:
            image = source.convert("RGB")
            for scale in (1.0, 0.8, 0.6, 0.45):
                candidate = image.copy()
                if scale < 1.0:
                    candidate.thumbnail(
                        (max(1, int(image.width * scale)), max(1, int(image.height * scale))),
                        Image.Resampling.LANCZOS,
                    )
                target = output_dir / f"compressed-image-{int(scale * 100)}.jpg"
                for quality in (88, 75, 60, 45):
                    candidate.save(target, format="JPEG", quality=quality, optimize=True)
                    if target.stat().st_size <= max_bytes:
                        return target
        return None
    except Exception:
        logger.exception("Falha ao reduzir uma imagem.")
        return None


def prepare_upload(path: Path, max_bytes: int, output_dir: Path) -> Path | None:
    if path.stat().st_size <= max_bytes:
        return path
    if path.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp", ".bmp"}:
        return compress_image(path, max_bytes, output_dir)
    return compress_video(path, max_bytes, output_dir)


def display_error(error: Exception) -> str:
    message = str(error).replace(chr(10), " ").strip()
    return (message or "A plataforma não conseguiu fornecer esta mídia.")[:350]


intents = discord.Intents.none()
bot = commands.Bot(command_prefix="!", intents=intents)
download_slots = asyncio.Semaphore(MAX_CONCURRENT_DOWNLOADS)
commands_synced = False


@bot.event
async def on_ready() -> None:
    global commands_synced
    if commands_synced:
        return
    try:
        synced = await bot.tree.sync()
        commands_synced = True
        logger.info("Comandos sincronizados: %d", len(synced))
    except Exception:
        logger.exception("Falha ao sincronizar os comandos do Discord.")
    logger.info("Bot conectado.")


@bot.tree.command(name="wackie", description="Baixa uma mídia do YouTube, Instagram ou X.")
@app_commands.describe(link="Link do vídeo, post, GIF ou foto")
@app_commands.guild_only()
async def wackie(interaction: discord.Interaction, link: str) -> None:
    await interaction.response.defer(ephemeral=True, thinking=True)
    try:
        safe_url = validate_url(link)
    except ValueError as exc:
        await interaction.followup.send(str(exc), ephemeral=True)
        return

    if interaction.channel is None:
        await interaction.followup.send("Não encontrei o canal para publicar as mídias.", ephemeral=True)
        return

    DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="request-", dir=DOWNLOAD_DIR) as temp_name:
        work_dir = Path(temp_name)
        try:
            async with download_slots:
                files = await asyncio.to_thread(download_media, safe_url, work_dir)
        except Exception as exc:
            logger.info("Falha de download (%s).", type(exc).__name__)
            await interaction.followup.send(
                f"Não consegui baixar este link. {display_error(exc)}\n{safe_url}",
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return

        upload_limit = int(getattr(interaction.guild, "filesize_limit", 8 * 1024 * 1024))
        successful = 0
        failures = 0
        for start in range(0, len(files), MAX_ATTACHMENTS_PER_MESSAGE):
            group = files[start : start + MAX_ATTACHMENTS_PER_MESSAGE]
            prepared: list[Path] = []
            for media in group:
                ready = await asyncio.to_thread(prepare_upload, media, upload_limit, work_dir)
                if ready is None:
                    failures += 1
                    continue
                prepared.append(ready)

            if not prepared:
                continue
            try:
                with ExitStack() as stack:
                    attachments = [
                        stack.enter_context(discord.File(path, filename=path.name))
                        for path in prepared
                    ]
                    await interaction.channel.send(
                        files=attachments,
                        allowed_mentions=discord.AllowedMentions.none(),
                    )
                successful += len(attachments)
            except discord.Forbidden:
                failures += len(prepared)
                logger.exception("O bot não tem permissão para anexar mídias neste canal.")
            except discord.HTTPException:
                logger.exception("Falha ao enviar um grupo de mídias ao Discord.")
                for media in prepared:
                    try:
                        ready = await asyncio.to_thread(prepare_upload, media, upload_limit, work_dir)
                        if ready is None:
                            failures += 1
                            continue
                        with discord.File(ready, filename=ready.name) as attachment:
                            await interaction.channel.send(
                                file=attachment,
                                allowed_mentions=discord.AllowedMentions.none(),
                            )
                        successful += 1
                    except Exception:
                        failures += 1
                        logger.exception("Falha ao enviar uma mídia individual.")

        if successful and not failures:
            await interaction.followup.send(f"Pronto: enviei {successful} mídia(s).", ephemeral=True)
        elif successful:
            await interaction.followup.send(
                f"Enviei {successful} mídia(s); {failures} não couberam ou não puderam ser enviadas. Link original: {safe_url}",
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )
        else:
            await interaction.followup.send(
                f"Não consegui enviar esta mídia dentro do limite do Discord. Link original: {safe_url}",
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )


def main() -> None:
    token = get_bot_token()
    if not token:
        logger.error("Token ausente no Windows Credential Manager.")
        return
    try:
        bot.run(token, log_handler=None)
    except Exception:
        logger.exception("O bot foi encerrado por um erro.")


if __name__ == "__main__":
    main()

