"""Local FastAPI UI for the single-image, textured Hunyuan3D workflow."""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
import sys
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from time import monotonic

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles


PROJECT_ROOT = Path(__file__).resolve().parents[1]
WEB_ROOT = PROJECT_ROOT / "web"
UPLOAD_ROOT = PROJECT_ROOT / "web_uploads"
RUNS_ROOT = PROJECT_ROOT / "runs"
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
STAGE_MESSAGES = {
    "queued": "任务正在排队，GPU 一次只处理一张图片。",
    "preparing": "正在校验图片并准备 Hunyuan3D 运行环境。",
    "generating_shape": "正在生成 3D 几何；单图会补全不可见部分。",
    "generating_texture": "正在从原图推断材质并烘焙纹理，这是耗时最长的阶段。",
    "exporting": "正在导出带材质的 GLB 文件。",
    "completed": "模型与材质均已生成，可以开始预览。",
    "failed": "生成失败；任务目录和错误日志已保留，便于排查。",
}


@dataclass
class Job:
    id: str
    original_name: str
    upload_path: Path
    run_root: Path
    log_path: Path
    status: str = "queued"
    stage: str = "queued"
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    started_at: datetime | None = None
    finished_at: datetime | None = None
    output_path: Path | None = None
    raw_output_path: Path | None = None
    error: str | None = None


app = FastAPI(title="Museum 3D Local MVP")
app.mount("/assets", StaticFiles(directory=WEB_ROOT), name="assets")
jobs: dict[str, Job] = {}
job_queue: asyncio.Queue[str] = asyncio.Queue()
active_job_id: str | None = None
worker_task: asyncio.Task[None] | None = None


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def set_stage(job: Job, stage: str) -> None:
    job.status = "running" if stage not in {"completed", "failed", "queued"} else stage
    job.stage = stage


def read_final_result(job: Job) -> None:
    metadata_path = job.run_root / "metadata.json"
    if not metadata_path.is_file():
        return
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    results = metadata.get("results", [])
    if not results:
        return
    result = results[0]
    output_file = result.get("output_file")
    raw_output_file = result.get("raw_output_file")
    if output_file:
        job.output_path = job.run_root / output_file
    if raw_output_file:
        job.raw_output_path = job.run_root / raw_output_file
    if result.get("status") != "success":
        job.error = result.get("error_summary") or result.get("texture_error_summary")


async def run_job(job: Job) -> None:
    job.started_at = utc_now()
    set_stage(job, "preparing")
    command = [
        sys.executable,
        str(PROJECT_ROOT / "scripts" / "generate_models.py"),
        "--input",
        str(job.upload_path),
        "--model",
        "mini-turbo",
        "--seed",
        "1234",
        "--project-root",
        str(PROJECT_ROOT),
        "--run-root",
        str(job.run_root),
        "--texture",
        "--texture-resolution",
        "1024",
        "--texture-max-faces",
        "40000",
    ]
    job.log_path.parent.mkdir(parents=True, exist_ok=True)
    with job.log_path.open("w", encoding="utf-8") as log_file:
        process = subprocess.Popen(
            command,
            cwd=PROJECT_ROOT,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            text=True,
        )
        set_stage(job, "generating_shape")
        while process.poll() is None:
            if (job.run_root / "output" / "model-01.glb").is_file():
                set_stage(job, "generating_texture")
            await asyncio.sleep(1)

    read_final_result(job)
    job.finished_at = utc_now()
    if process.returncode == 0 and job.output_path is not None and job.output_path.is_file():
        set_stage(job, "exporting")
        await asyncio.sleep(0.15)
        set_stage(job, "completed")
        return

    set_stage(job, "failed")
    if job.error is None:
        job.error = f"生成进程退出，退出码 {process.returncode}。请查看日志：{job.log_path}"


async def queue_worker() -> None:
    global active_job_id
    while True:
        job_id = await job_queue.get()
        active_job_id = job_id
        job = jobs.get(job_id)
        try:
            if job is not None:
                await run_job(job)
        except Exception as error:  # Keep the queue alive for the next task.
            if job is not None:
                job.error = f"{type(error).__name__}: {error}"
                job.finished_at = utc_now()
                set_stage(job, "failed")
        finally:
            active_job_id = None
            job_queue.task_done()


@app.on_event("startup")
async def start_worker() -> None:
    global worker_task
    UPLOAD_ROOT.mkdir(parents=True, exist_ok=True)
    if worker_task is None:
        worker_task = asyncio.create_task(queue_worker())


@app.on_event("shutdown")
async def stop_worker() -> None:
    if worker_task is not None:
        worker_task.cancel()


def job_payload(job: Job) -> dict[str, object]:
    now = job.finished_at or utc_now()
    elapsed = (now - (job.started_at or job.created_at)).total_seconds()
    queue_position = 0
    if job.status == "queued":
        queued_ids = list(job_queue._queue)  # noqa: SLF001 - local FIFO queue, used for UI only.
        queue_position = queued_ids.index(job.id) + 1 if job.id in queued_ids else 1
        if active_job_id is not None:
            queue_position += 1
    return {
        "id": job.id,
        "original_name": job.original_name,
        "status": job.status,
        "stage": job.stage,
        "message": STAGE_MESSAGES[job.stage],
        "elapsed_seconds": round(elapsed),
        "queue_position": queue_position,
        "created_at": job.created_at.isoformat(),
        "started_at": job.started_at.isoformat() if job.started_at else None,
        "finished_at": job.finished_at.isoformat() if job.finished_at else None,
        "output_path": str(job.output_path) if job.output_path else None,
        "raw_output_path": str(job.raw_output_path) if job.raw_output_path else None,
        "model_url": f"/api/jobs/{job.id}/model" if job.output_path else None,
        "log_path": str(job.log_path),
        "error": job.error,
    }


@app.get("/", include_in_schema=False)
async def index() -> FileResponse:
    return FileResponse(WEB_ROOT / "index.html")


@app.post("/api/jobs", status_code=202)
async def create_job(image: UploadFile = File(...)) -> dict[str, object]:
    original_name = Path(image.filename or "upload").name
    suffix = Path(original_name).suffix.lower()
    if suffix not in IMAGE_EXTENSIONS:
        allowed = ", ".join(sorted(IMAGE_EXTENSIONS))
        raise HTTPException(status_code=415, detail=f"仅支持 {allowed} 格式的图片。")

    content = await image.read(MAX_UPLOAD_BYTES + 1)
    if not content:
        raise HTTPException(status_code=400, detail="上传的图片为空。")
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="图片不能超过 20 MB。")

    job_id = uuid.uuid4().hex[:12]
    upload_path = UPLOAD_ROOT / f"{job_id}{suffix}"
    upload_path.write_bytes(content)
    job = Job(
        id=job_id,
        original_name=original_name,
        upload_path=upload_path,
        run_root=RUNS_ROOT / f"web_{job_id}",
        log_path=UPLOAD_ROOT / f"{job_id}.log",
    )
    jobs[job_id] = job
    await job_queue.put(job_id)
    return job_payload(job)


@app.get("/api/jobs/{job_id}")
async def get_job(job_id: str) -> dict[str, object]:
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在；服务重启后旧任务不会保留在内存列表中。")
    return job_payload(job)


@app.get("/api/jobs/{job_id}/model")
async def get_model(job_id: str) -> FileResponse:
    job = jobs.get(job_id)
    if job is None or job.output_path is None or not job.output_path.is_file():
        raise HTTPException(status_code=404, detail="带材质的 GLB 尚未生成。")
    return FileResponse(job.output_path, media_type="model/gltf-binary", filename=job.output_path.name)
