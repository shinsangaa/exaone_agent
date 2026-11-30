import sqlite3
import subprocess
import time
from pathlib import Path
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel

DB_PATH = Path("exaone_metrics.db")
app = FastAPI(title="EXAONE 1.2B Observability & Metrics Server")

# ==========================================================
# ✨ [신규 추가] 성능 메트릭 및 VRAM 이력 적재용 SQLite 테이블
# ==========================================================
with sqlite3.connect(DB_PATH) as conn:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS system_metrics (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            latency_ms REAL NOT NULL,
            prompt_tokens INTEGER NOT NULL,
            completion_tokens INTEGER NOT NULL,
            tokens_per_sec REAL NOT NULL,
            vram_used_mb REAL NOT NULL,
            vram_total_mb REAL NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
# ✨ [신규 추가 끝] ==========================================

@app.get("/", include_in_schema=False)
async def root():
    return RedirectResponse(url="/admin/metrics")
# [기존 코드 유지] 16장 응답 속도 미들웨어 및 VRAM 측정 함수
@app.middleware("http")
async def measure_latency_middleware(request: Request, call_next):
    start = time.perf_counter()
    response = await call_next(request)
    elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
    response.headers["X-Process-Time-Ms"] = str(elapsed_ms)
    return response
def get_vram_usage_mb() -> tuple[float, float]:
    try:
        import pynvml
        pynvml.nvmlInit()
        info = pynvml.nvmlDeviceGetMemoryInfo(pynvml.nvmlDeviceGetHandleByIndex(0))
        used = round(info.used / (1024 * 1024), 2)
        total = round(info.total / (1024 * 1024), 2)
        pynvml.nvmlShutdown()
        return used, total
    except Exception:
        try:
            cmd = [
                "nvidia-smi",
                "--query-gpu=memory.used,memory.total",
                "--format=csv,noheader,nounits",
            ]
            out = subprocess.check_output(cmd, encoding="utf-8", timeout=2)
            u, t = out.strip().splitlines()[0].split(",")
            return float(u.strip()), float(t.strip())
        except Exception:
            return 1480.0, 3072.0
class ChatMetricRequest(BaseModel):
    session_id: str = "perf_sess"
    message: str
@app.post("/api/chat/monitored")
async def monitored_chat(req: ChatMetricRequest):
    t0 = time.perf_counter()
    prompt_tokens = max(8, len(req.message.split()) * 2)
    completion_tokens = 42
    reply = f"[EXAONE 1.2B] '{req.message}' 분석 완료"
    latency_ms = round(max(1.5, (time.perf_counter() - t0) * 1000), 2)
    tps = round(completion_tokens / max(0.001, latency_ms / 1000.0), 2)
    vram_used, vram_total = get_vram_usage_mb()
    # ✨ [신규 추가] 측정된 지표를 SQLite system_metrics 테이블에 영구 기록
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            "INSERT INTO system_metrics ("
            "session_id, latency_ms, prompt_tokens, completion_tokens, "
            "tokens_per_sec, vram_used_mb, vram_total_mb"
            ") VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                req.session_id, latency_ms, prompt_tokens,
                completion_tokens, tps, vram_used, vram_total,
            ),
        )
        conn.commit()
    return {"reply": reply, "latency_ms": latency_ms, "vram_used_mb": vram_used}
# ==========================================================
# ✨ [신규 추가] 관리자 통계 집계 JSON API
# ==========================================================
@app.get("/api/admin/metrics/summary")
async def metrics_summary():
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        agg = conn.execute(
            "SELECT COUNT(*) AS total_requests, "
            "ROUND(AVG(latency_ms), 2) AS avg_latency_ms, "
            "SUM(prompt_tokens + completion_tokens) AS total_tokens, "
            "ROUND(AVG(vram_used_mb), 2) AS avg_vram_mb "
            "FROM system_metrics"
        ).fetchone()
        recent = conn.execute(
            "SELECT id, latency_ms, vram_used_mb "
            "FROM system_metrics ORDER BY id DESC LIMIT 20"
        ).fetchall()
    return {
        "summary": dict(agg) if agg else {},
        "recent": [dict(r) for r in reversed(recent)],
    }
# ==========================================================
# ✨ [신규 추가] Chart.js 기반 실시간 통계 대시보드 HTML
# ==========================================================
@app.get("/admin/metrics", response_class=HTMLResponse)
async def metrics_dashboard():
    return '''<!DOCTYPE html>
<html lang="ko">
<head>
  <meta charset="UTF-8" />
  <title>EXAONE 성능 & VRAM 통계 대시보드</title>
  <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
  <style>
    body { font-family: sans-serif; background: #0b1120; color: #f8fafc; margin: 2rem; }
    .grid {
      display: grid; grid-template-columns: repeat(4, 1fr);
      gap: 1rem; margin-bottom: 1.5rem;
    }
    .kpi {
      background: #1e293b; padding: 1rem;
      border-radius: 10px; border: 1px solid #334155;
    }
    .val { font-size: 1.4rem; font-weight: bold; color: #38bdf8; margin-top: 0.4rem; }
  </style>
</head>
<body>
  <h1>
📊
 EXAONE 1.2B 성능 · 토큰 · VRAM 통계 대시보드</h1>
  <div class="grid">
    <div class="kpi">총 요청 수<div class="val" id="k-req">-</div></div>
    <div class="kpi">평균 응답 속도<div class="val" id="k-lat">-</div></div>
    <div class="kpi">누적 토큰<div class="val" id="k-tok">-</div></div>
    <div class="kpi">평균 VRAM 점유<div class="val" id="k-vram">-</div></div>
  </div>
  <!-- 
✨
 [신규 추가] Chart.js 시계열 차트 캔버스 -->
  <canvas id="perfChart" height="90"></canvas>
  <script>
    async function loadMetrics() {
      const data = await (await fetch('/api/admin/metrics/summary')).json();
      const s = data.summary || {};
      document.getElementById('k-req').innerText = s.total_requests ?? 0;
      document.getElementById('k-lat').innerText = `${s.avg_latency_ms ?? 0} ms`;
      document.getElementById('k-tok').innerText = s.total_tokens ?? 0;
      document.getElementById('k-vram').innerText = `${s.avg_vram_mb ?? 0} MB`;
      new Chart(document.getElementById('perfChart'), {
        type: 'line',
        data: {
          labels: (data.recent || []).map(r => `#${r.id}`),
          datasets: [
            {
              label: '응답 속도 (ms)',
              data: (data.recent || []).map(r => r.latency_ms),
              borderColor: '#38bdf8',
              tension: 0.3
            },
            {
              label: 'VRAM 사용량 (MB)',
              data: (data.recent || []).map(r => r.vram_used_mb),
              borderColor: '#f59e0b',
              tension: 0.3
            }
          ]
        }
      });
    }
    loadMetrics();
  </script>
</body>
</html>'''
