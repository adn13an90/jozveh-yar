import re
import shutil
import uuid
from pathlib import Path
from typing import Dict

from dotenv import load_dotenv
from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse

from transcriber import transcribe_file
from word_builder import create_word_document

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent
STORAGE_DIR = BASE_DIR / "temp_jobs"
STORAGE_DIR.mkdir(exist_ok=True)

app = FastAPI(title="جزوه‌یار هوشمند")

JOBS: Dict[str, dict] = {}


def _parse_keywords(raw_keywords: str) -> list[str]:
    if not raw_keywords:
        return []
    parts = re.split(r"[,،\n]+", raw_keywords)
    return [p.strip() for p in parts if p.strip()]


def _run_job(job_id: str, input_path: Path, original_stem: str, keywords: list[str]):
    work_dir = STORAGE_DIR / job_id
    output_docx = STORAGE_DIR / f"{job_id}.docx"

    def update_progress(percent: int, message: str):
        # نگاشت پیشرفت پردازش از ۲۰٪ تا ۹۹٪ (۰ تا ۲۰٪ مربوط به آپلود است)
        mapped = 20 + int(percent * 0.79)
        JOBS[job_id]["progress"] = min(mapped, 99)
        JOBS[job_id]["message"] = message

    try:
        sections = transcribe_file(
            input_path=input_path,
            work_dir=work_dir,
            custom_vocab=keywords,
            progress_callback=update_progress,
        )
        create_word_document(
            title=original_stem,
            sections=sections,
            output_path=output_docx,
        )

        full_text = "\n\n".join(
            f"--- بخش {s['part']} ({s['time_range']}) ---\n{s['text']}"
            if len(sections) > 1
            else s["text"]
            for s in sections
        )

        JOBS[job_id].update(
            {
                "status": "done",
                "progress": 100,
                "message": "جزوه آماده دانلود است!",
                "docx_path": str(output_docx),
                "download_name": f"{original_stem}_جزوه.docx",
                "preview_text": full_text,
            }
        )
    except Exception as exc:
        JOBS[job_id].update(
            {
                "status": "error",
                "progress": 0,
                "message": str(exc),
            }
        )
    finally:
        if work_dir.exists():
            shutil.rmtree(work_dir, ignore_errors=True)


@app.get("/", response_class=HTMLResponse)
async def home():
    html_file = BASE_DIR / "static" / "index.html"
    return html_file.read_text(encoding="utf-8")


@app.post("/api/upload/init")
async def init_upload(
    filename: str = Form(...),
    keywords: str = Form(""),
):
    job_id = uuid.uuid4().hex
    work_dir = STORAGE_DIR / job_id
    work_dir.mkdir(parents=True, exist_ok=True)

    original_path = Path(filename)
    ext = original_path.suffix or ".bin"
    original_stem = original_path.stem or "جزوه"
    saved_input_path = work_dir / f"input{ext}"
    saved_input_path.touch()

    JOBS[job_id] = {
        "status": "uploading",
        "progress": 0,
        "message": "آماده دریافت فایل...",
        "preview_text": "",
        "input_path": str(saved_input_path),
        "original_stem": original_stem,
        "keywords": _parse_keywords(keywords),
    }
    return {"job_id": job_id}


@app.post("/api/upload/chunk/{job_id}")
async def upload_chunk(
    job_id: str,
    offset: int = Form(...),
    chunk: UploadFile = File(...),
):
    job = JOBS.get(job_id)
    if not job or job["status"] != "uploading":
        raise HTTPException(status_code=404, detail="شناسه آپلود معتبر نیست.")

    input_path = Path(job["input_path"])
    data = await chunk.read()
    # نوشتن در موقعیت دقیق (offset) تا در صورت تلاش مجدد، دیتای تکراری نوشته نشود
    with open(input_path, "r+b") as f:
        f.seek(offset)
        f.write(data)

    return {"ok": True}


@app.post("/api/upload/complete/{job_id}")
async def complete_upload(job_id: str, background_tasks: BackgroundTasks):
    job = JOBS.get(job_id)
    if not job or job["status"] != "uploading":
        raise HTTPException(status_code=404, detail="شناسه آپلود معتبر نیست.")

    job["status"] = "processing"
    job["progress"] = 20
    job["message"] = "فایل کامل دریافت شد. شروع پردازش..."

    background_tasks.add_task(
        _run_job,
        job_id,
        Path(job["input_path"]),
        job["original_stem"],
        job["keywords"],
    )
    return {"job_id": job_id}


@app.get("/api/status/{job_id}")
async def get_status(job_id: str):
    job = JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="این پردازش پیدا نشد.")
    return {
        "status": job["status"],
        "progress": job["progress"],
        "message": job["message"],
        "preview_text": job.get("preview_text", ""),
    }


@app.get("/api/download/{job_id}")
async def download_docx(job_id: str):
    job = JOBS.get(job_id)
    if not job or job.get("status") != "done":
        raise HTTPException(status_code=404, detail="فایل آماده نیست.")

    docx_path = Path(job["docx_path"])
    if not docx_path.exists():
        raise HTTPException(status_code=404, detail="فایل روی سرور پیدا نشد.")

    return FileResponse(
        path=docx_path,
        filename=job["download_name"],
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
