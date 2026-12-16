"""Generate a short offline video from the application-produced evidence."""
import json
import subprocess
from pathlib import Path
from html.parser import HTMLParser
from PIL import Image, ImageDraw, ImageFont, features
from matplotlib import get_data_path
import imageio_ffmpeg

root = Path(__file__).resolve().parents[1]
out = root / "demo-output"
evidence = json.loads((out / "evidence.json").read_text(encoding="utf-8"))
assert evidence["fixture"] == "synthetic" and not evidence["published"]
fontdir = Path(get_data_path()) / "fonts" / "ttf"
def font(size, bold=False):
    return ImageFont.truetype(str(fontdir / ("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf")), size)
class Plain(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
    def handle_data(self, data):
        self.parts.append(data)
parser = Plain()
parser.feed(evidence["rendered_html"])
draft = "".join(parser.parts)
raqm = features.check_feature("raqm")
def persian(draw, text, xy, size, color):
    f = font(size)
    if raqm:
        draw.text(xy, text, font=f, fill=color, anchor="ra", direction="rtl", language="fa")
    else:
        import arabic_reshaper
        from bidi.algorithm import get_display
        draw.text(xy, get_display(arabic_reshaper.reshape(text)), font=f, fill=color, anchor="ra")
stages = [
    ("01 / INGESTION", "Incoming source", "A fictional Persian news item enters the editorial workflow.", [evidence["input"]]),
    ("02 / VALIDATION", "Structured editorial draft", "Hand-authored provider response processed by the real decoder.", [evidence["structured_response"]["headline"], "source_type: none"]),
    ("03 / HUMAN REVIEW", "Actual rendered preview", "Application-generated text; publication still requires approval.", [s for s in draft.splitlines() if s.strip()])
]
for i,(label,title,description,lines) in enumerate(stages,1):
    im=Image.new("RGB",(1280,720),"#111827")
    d=ImageDraw.Draw(im)
    d.rectangle((0,0,1280,8),fill="#8b5cf6")
    d.text((62,44),"HissAZone",font=font(30,True),fill="#a5b4fc")
    d.rounded_rectangle((886,38,1210,84),radius=18,fill="#28344d")
    d.text((906,50),label,font=font(17,True),fill="#bae6fd")
    d.text((62,113),title,font=font(48,True),fill="#f8fafc")
    d.text((64,181),description,font=font(22),fill="#cbd5e1")
    d.rounded_rectangle((62,242,1218,586),radius=24,fill="#1e293b",outline="#475569",width=2)
    d.text((91,270),"SOURCE / EDITORIAL EVIDENCE",font=font(16,True),fill="#94a3b8")
    for j,line in enumerate(lines[:5]):
        if any("\u0600" <= ch <= "\u06ff" for ch in line):
            persian(d,line,(1175,333+j*47),29 if j==0 else 24,"#f8fafc")
        else:
            d.text((92,331+j*47),line,font=font(24),fill="#f8fafc")
    for k in range(3):
        d.rounded_rectangle((62+k*120,616,170+k*120,624),radius=4,fill="#a78bfa" if k<i else "#334155")
    d.text((62,651),"Synthetic fixture  |  Actual decoder / renderer  |  No live API calls  |  Not published",font=font(18),fill="#94a3b8")
    im.save(out/f"frame-{i}.png")
concat=out/"frames.txt"
concat.write_text("file 'frame-1.png'\nduration 4\nfile 'frame-2.png'\nduration 4\nfile 'frame-3.png'\nduration 4\nfile 'frame-3.png'\n",encoding="utf-8")
subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(),"-y","-f","concat","-safe","0","-i",str(concat),"-vf","fps=25,format=yuv420p","-c:v","libx264","-movflags","+faststart","-t","12",str(out/"walkthrough.mp4")],check=True)
assert (out/"walkthrough.mp4").stat().st_size>10000
print("Verified MP4 generated from actual editorial evidence.")
