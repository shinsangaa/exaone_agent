import json
from pathlib import Path
from pypdf import PdfReader

PDF_DIR = Path("company_pdfs")
OUT_JSONL = Path("company_train.jsonl")

records = []
for pdf in sorted(PDF_DIR.glob("*.pdf")):
    full_text = "\n".join(p.extract_text() or "" for p in PdfReader(str(pdf)).pages)
    lines = [ln.strip() for ln in full_text.splitlines() if ln.strip()]
    title = lines[0] if lines else pdf.stem
    records.append({
        "instruction": f"사내 문서 '{title}'의 핵심 규정과 실무 절차를 설명해 주세요.",
        "input": f"출처 파일: {pdf.name}",
        "output": "\n".join(lines[1:]),
    })
    
jsonl_body = "\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n"
OUT_JSONL.write_text(jsonl_body, encoding="utf-8")
print(f"[PASS] 학습용 JSONL 생성 완료: {OUT_JSONL} ({len(records)}건)")
