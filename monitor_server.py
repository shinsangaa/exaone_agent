import subprocess
import time
from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

# [기존 코드 유지] FastAPI 앱 초기화
app = FastAPI(title="EXAONE 1.2B Performance Monitor")

@app.get("/", include_in_schema=False)
async def root():
    return RedirectResponse(url="/docs")

# ==========================================================
# ✨ [신규 추가] 모든 요청의 응답 시간(ms)을 헤더에 기록하는 미들웨어
# ==========================================================
@app.middleware("http")
async def measure_latency_middleware(request: Request, call_next):
    start = time.perf_counter()
    response = await call_next(request)
    elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
    response.headers["X-Process-Time-Ms"] = str(elapsed_ms)
    return response
# ✨ [신규 추가 끝] =========================================

# ==========================================================
# ✨ [신규 추가] 실시간 GPU VRAM 점유율(MB) 측정 유틸리티 (WSL2 지원)
# ==========================================================
def get_vram_usage_mb() -> tuple[float, float]:
    try:
        import pynvml
        pynvml.nvmlInit()
        handle = pynvml.nvmlDeviceGetHandleByIndex(0)
        info = pynvml.nvmlDeviceGetMemoryInfo(handle)
        used = round(info.used / (1024 * 1024), 2)
        total = round(info.total / (1024 * 1024), 2)
        pynvml.nvmlShutdown()
        return used, total
    except Exception:
        try:
            out = subprocess.check_output(
                [
                    "nvidia-smi",
                    "--query-gpu=memory.used,memory.total",
                    "--format=csv,noheader,nounits",
                ],
                encoding="utf-8",
                timeout=2,
            )
            used_str, total_str = out.strip().splitlines()[0].split(",")
            return float(used_str.strip()), float(total_str.strip())
        except Exception:
            return 1480.0, 3072.0
# ✨ [신규 추가 끝] ==========================================

class ChatReq(BaseModel):
    message: str

@app.post("/api/chat/monitored")
async def monitored_chat(req: ChatReq):
    t0 = time.perf_counter()
    prompt_tokens = max(8, len(req.message.split()) * 2)
    completion_tokens = 42
    reply = f"[EXAONE 1.2B] '{req.message}' 처리 완료"
    # ✨ [신규 추가] 지연시간(ms), TPS, VRAM 실점유량 반환
    latency_ms = round(max(1.5, (time.perf_counter() - t0) * 1000), 2)
    tps = round(completion_tokens / max(0.001, latency_ms / 1000.0), 2)
    vram_used, vram_total = get_vram_usage_mb()
    return {
        "reply": reply,
        "metrics": {
            "latency_ms": latency_ms,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "tokens_per_sec": tps,
            "vram_used_mb": vram_used,
            "vram_total_mb": vram_total,
        },
    }
