"""백그라운드 작업 큐 (한 번에 하나씩 순차 실행).

수집/생성 작업은 브라우저 프로필과 API 할당량을 공유하므로 동시 실행하지 않는다.
각 작업의 print() 출력은 스레드별 라우터로 가로채 작업 로그에 저장한다.
"""

from __future__ import annotations

import io
import queue
import sys
import threading
import time
import traceback
import uuid
from dataclasses import dataclass, field
from typing import Callable, Optional


class _ThreadLogRouter(io.TextIOBase):
    """현재 스레드가 작업 스레드면 작업 로그로, 아니면 원래 stdout으로 write."""

    def __init__(self, original):
        self.original = original
        self._sinks: dict[int, list[str]] = {}
        self._lock = threading.Lock()

    def register(self, thread_id: int, sink: list[str]) -> None:
        with self._lock:
            self._sinks[thread_id] = sink

    def unregister(self, thread_id: int) -> None:
        with self._lock:
            self._sinks.pop(thread_id, None)

    def write(self, text: str) -> int:
        sink = self._sinks.get(threading.get_ident())
        if sink is not None:
            if text and text != "\n":
                sink.append(text.rstrip("\n"))
            return len(text)
        return self.original.write(text)

    def flush(self) -> None:
        self.original.flush()


_router: Optional[_ThreadLogRouter] = None


def _install_router() -> _ThreadLogRouter:
    global _router
    if _router is None:
        _router = _ThreadLogRouter(sys.stdout)
        sys.stdout = _router
    return _router


@dataclass
class Job:
    id: str
    kind: str
    title: str
    product_id: str = ""
    status: str = "queued"       # queued | running | waiting_user | done | failed
    log: list[str] = field(default_factory=list)
    error: str = ""
    waiting_message: str = ""
    resume_event: threading.Event = field(default_factory=threading.Event)
    created_at: float = field(default_factory=time.time)
    finished_at: float | None = None

    def to_dict(self, *, log_tail: int = 200) -> dict:
        return {
            "id": self.id,
            "kind": self.kind,
            "title": self.title,
            "product_id": self.product_id,
            "status": self.status,
            "log": self.log[-log_tail:],
            "error": self.error,
            "waiting_message": self.waiting_message,
            "created_at": self.created_at,
            "finished_at": self.finished_at,
        }


class JobManager:
    def __init__(self) -> None:
        self._queue: "queue.Queue[tuple[Job, Callable[[Job], None]]]" = queue.Queue()
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self._router = _install_router()
        self._worker = threading.Thread(target=self._run_loop, daemon=True)
        self._worker.start()

    def submit(self, kind: str, title: str, fn: Callable[[Job], None], *, product_id: str = "") -> Job:
        job = Job(id=uuid.uuid4().hex[:10], kind=kind, title=title, product_id=product_id)
        with self._lock:
            self._jobs[job.id] = job
        self._queue.put((job, fn))
        return job

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def recent(self, limit: int = 20) -> list[Job]:
        jobs = sorted(self._jobs.values(), key=lambda j: j.created_at, reverse=True)
        return jobs[:limit]

    def active(self) -> Job | None:
        for job in self._jobs.values():
            if job.status in ("queued", "running", "waiting_user"):
                return job
        return None

    def has_active_for(self, product_id: str, kinds: tuple[str, ...] | None = None) -> bool:
        for job in self._jobs.values():
            if job.product_id != product_id:
                continue
            if job.status in ("queued", "running", "waiting_user"):
                if kinds is None or job.kind in kinds:
                    return True
        return False

    def resume(self, job_id: str) -> bool:
        job = self._jobs.get(job_id)
        if job and job.status == "waiting_user":
            job.resume_event.set()
            return True
        return False

    def _run_loop(self) -> None:
        while True:
            job, fn = self._queue.get()
            job.status = "running"
            self._router.register(threading.get_ident(), job.log)
            try:
                fn(job)
                job.status = "done"
            except Exception as exc:
                job.status = "failed"
                job.error = str(exc)
                job.log.append(f"오류: {exc}")
                job.log.extend(traceback.format_exc().splitlines()[-5:])
            finally:
                job.finished_at = time.time()
                self._router.unregister(threading.get_ident())
                self._queue.task_done()
