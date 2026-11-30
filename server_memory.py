import ollama
from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
app = FastAPI(title="EXAONE Session Memory API")
SESSION_STORE: dict[str, list[dict]] = {}
@app.get("/", include_in_schema=False)
async def root():
    return RedirectResponse(url="/docs")
class ChatReq(BaseModel):
    session_id: str = "default"
    message: str
@app.post("/chat")
async def chat(req: ChatReq):
    hist = SESSION_STORE.setdefault(req.session_id, [])
    hist.append({"role": "user", "content": req.message})
    opts = {"temperature": 0.6, "num_ctx": 4096}
    try:
        res = ollama.chat(model="exaone-1.2b-3gb", messages=hist, options=opts)
    except Exception as e:
        if "CUDA error" in str(e) or "500" in str(e):
            opts["num_gpu"] = 0
            res = ollama.chat(model="exaone-1.2b-3gb", messages=hist, options=opts)
        else:
            raise
    reply = res["message"]["content"]
    hist.append({"role": "assistant", "content": reply})
    return {"session_id": req.session_id, "reply": reply, "history_len": len(hist)}
