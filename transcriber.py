import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Callable, Optional

import imageio_ffmpeg
from google import genai

CHUNK_SECONDS = 900  # هر تکه ۱۵ دقیقه (۹۰۰ ثانیه)


def _get_ffmpeg_exe() -> str:
    """پیدا کردن FFmpeg از سیستم یا استفاده از نسخه همراه imageio-ffmpeg"""
    return shutil.which("ffmpeg") or imageio_ffmpeg.get_ffmpeg_exe()


def _format_time(seconds: int) -> str:
    h = seconds // 3600
    m = (seconds % 3600) // 60
    s = seconds % 60
    if h > 0:
        return f"{h:02d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def split_media_to_mp3_chunks(input_path: Path, chunks_dir: Path) -> list[Path]:
    """هر فرمت صوتی یا ویدیویی را به تکه‌های ۱۵ دقیقه‌ای MP3 مونو تبدیل می‌کند"""
    chunks_dir.mkdir(parents=True, exist_ok=True)
    ffmpeg_exe = _get_ffmpeg_exe()
    output_pattern = str(chunks_dir / "chunk_%03d.mp3")

    cmd = [
        ffmpeg_exe,
        "-y",
        "-i", str(input_path),
        "-vn",                    # حذف تصویر در صورت ویدیویی بودن فایل
        "-ac", "1",               # صدای مونو (بهینه برای تشخیص گفتار)
        "-ar", "16000",           # نرخ نمونه‌برداری ۱۶ کیلوهرتز
        "-c:a", "libmp3lame",
        "-b:a", "48k",            # بیت‌ریت سبک برای آپلود سریع
        "-f", "segment",
        "-segment_time", str(CHUNK_SECONDS),
        "-reset_timestamps", "1",
        output_pattern,
    ]

    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"خطا در پردازش فایل با FFmpeg:\n{result.stderr[-500:]}")

    chunks = sorted(chunks_dir.glob("chunk_*.mp3"))
    if not chunks:
        raise RuntimeError("هیچ صدای قابل پردازشی در این فایل پیدا نشد.")
    return chunks


def _transcribe_single_chunk(
    client: genai.Client,
    chunk_path: Path,
    custom_vocab: list[str],
) -> str:
    """ارسال یک تکه صوتی به Gemini Transcribe 1 با تلاش مجدد در صورت محدودیت موقت"""
    transcription_config: dict = {
        "language_codes": ["fa-IR", "en-US"],
        "mode": {"type": "verbatim"},
    }
    if custom_vocab:
        transcription_config["custom_vocabulary"] = custom_vocab[:1000]

    max_retries = 3
    for attempt in range(1, max_retries + 1):
        uploaded_file = None
        try:
            uploaded_file = client.files.upload(file=str(chunk_path))
            interaction = client.interactions.create(
                model="gemini-transcribe-1",
                input=[
                    {
                        "type": "audio",
                        "uri": uploaded_file.uri,
                        "mime_type": uploaded_file.mime_type or "audio/mp3",
                    }
                ],
                generation_config={"transcription_config": transcription_config},
            )
            return (getattr(interaction, "output_text", None) or "").strip()
        except Exception as exc:
            err_text = str(exc)
            is_rate_limit = "429" in err_text or "RESOURCE_EXHAUSTED" in err_text
            if attempt < max_retries:
                wait_seconds = 35 if is_rate_limit else 10
                time.sleep(wait_seconds)
            else:
                raise RuntimeError(f"خطا در ارتباط با هوش مصنوعی: {err_text}") from exc
        finally:
            if uploaded_file is not None:
                try:
                    client.files.delete(name=uploaded_file.name)
                except Exception:
                    pass
    return ""


def transcribe_file(
    input_path: Path,
    work_dir: Path,
    custom_vocab: list[str],
    progress_callback: Optional[Callable[[int, str], None]] = None,
) -> list[dict]:
    """کل فرآیند تبدیل فرمت، برش و پیاده‌سازی دقیق"""
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("کلید GEMINI_API_KEY در فایل .env تنظیم نشده است.")

    def report(percent: int, message: str):
        if progress_callback:
            progress_callback(percent, message)

    report(8, "در حال استخراج صدا و تقسیم‌بندی فایل به بخش‌های ۱۵ دقیقه‌ای...")
    chunks_dir = work_dir / "chunks"
    chunks = split_media_to_mp3_chunks(input_path, chunks_dir)

    client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta"})
    total = len(chunks)
    sections = []

    for idx, chunk_path in enumerate(chunks, start=1):
        base_percent = 15 + int(((idx - 1) / total) * 75)
        report(base_percent, f"در حال پیاده‌سازی دقیق بخش {idx} از {total}...")

        text = _transcribe_single_chunk(client, chunk_path, custom_vocab)

        start_sec = (idx - 1) * CHUNK_SECONDS
        end_sec = idx * CHUNK_SECONDS
        sections.append(
            {
                "part": idx,
                "time_range": f"{_format_time(start_sec)} تا {_format_time(end_sec)}",
                "text": text,
            }
        )

        # مکث کوتاه بین بخش‌ها تا روی فایل‌های خیلی طولانی سقف دقیقه‌ای پر نشود
        if idx < total:
            report(
                15 + int((idx / total) * 75),
                f"بخش {idx} از {total} تمام شد. آماده‌سازی بخش بعدی...",
            )
            time.sleep(12)

    report(95, "در حال ساخت فایل Word راست‌به‌چپ...")
    return sections
