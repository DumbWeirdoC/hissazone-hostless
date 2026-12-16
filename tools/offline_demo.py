"""Reproducible, credential-free demonstration of actual editorial rendering."""
import html
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import editorial_gemini_v333 as editorial
import editorial_v332 as router
from formatter import load_rules

OUT = ROOT / "demo-output"
OUT.mkdir(exist_ok=True)
news = "کتابخونه تازه‌ای توی تبریز افتتاح شد."
data = dict.fromkeys(editorial.FIELDS, "")
data.update(headline="افتتاح یه کتابخونه تازه توی تبریز", blocks=[],
            people=[], tag="#خبر", emoji="📚", source_type="none")
response = {"response": json.dumps(data, ensure_ascii=False), "done_reason": "stop"}
result = editorial.decode_result(response, news)
rendered = router.render_news(result, load_rules(ROOT / "rules.json"))
assert rendered and "<b>" in rendered and "https://t.me/HissAZone" in rendered
(OUT / "rendered-draft.html").write_text(rendered, encoding="utf-8")
(OUT / "evidence.json").write_text(json.dumps({
    "fixture": "synthetic", "provider_response": "hand-authored",
    "source_revision": os.getenv("GITHUB_SHA", "local"),
    "input": news, "structured_response": data, "rendered_html": rendered,
    "live_api_calls": 0, "published": False
}, ensure_ascii=False, indent=2), encoding="utf-8")

def page(step, title, explanation, body):
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<style>
*{{box-sizing:border-box}}body{{margin:0;background:#111827;color:#f8fafc;font:24px system-ui,Arial,sans-serif}}
main{{padding:48px 65px;max-width:1280px;margin:auto}}.brand{{font-weight:800;font-size:26px;color:#a5b4fc}}
h1{{font-size:45px;margin:22px 0 12px}}p{{color:#cbd5e1}}article{{background:#1e293b;border:1px solid #475569;border-radius:20px;padding:35px;margin-top:27px;font-size:29px;min-height:180px;white-space:pre-wrap}}
footer{{margin-top:30px;font-size:18px;color:#94a3b8}}a{{color:#7dd3fc}}
</style><main><div class="brand">HISSAZONE / OFFLINE DEMO / {step} OF 3</div>
<h1>{html.escape(title)}</h1><p>{html.escape(explanation)}</p>{body}
<footer>Synthetic source · Actual application decoder and renderer · No network calls · Not published</footer></main></html>"""

frames = [
    page(1, "Incoming news", "A fictional Persian-language source fixture.", f'<article dir="rtl">{html.escape(news)}</article>'),
    page(2, "Structured editorial response", "A hand-authored response goes through the real decoder.", f'<article dir="rtl">{html.escape(data["headline"])}<br><br>{html.escape(data["tag"])} · {html.escape(data["emoji"])}<br><span dir="ltr">source_type: none</span></article>'),
    page(3, "Human review preview", "Actual HTML returned by the application. Publication is not performed.", f'<article dir="rtl">{rendered}</article>')
]
for i, frame in enumerate(frames, 1):
    (OUT / f"frame-{i}.html").write_text(frame, encoding="utf-8")
print("Generated offline editorial evidence and three demonstration frames.")
