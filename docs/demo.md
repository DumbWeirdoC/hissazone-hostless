# Offline editorial demonstration

This reproducible example exercises the **actual** structured editorial decoder and renderer. It uses a fictional library announcement and a hand-authored model response. It makes no Telegram, Gemini, Groq or OpenAI calls, and does not publish anything.

Run from the repository root:

```bash
python -m pip install -r requirements.txt
python tools/offline_demo.py
```

The script generates a three-stage visual presentation, an actual rendered HTML draft and JSON evidence under `demo-output/`. GitHub Actions also produces these files and, when the runner supports the necessary browser and video tools, an MP4 walkthrough. Download the `editorial-demo` artifact from the [Container distribution workflow](https://github.com/DumbWeirdoC/hissazone-hostless/actions/workflows/container.yml).

The demonstration illustrates input, validated structured output, and a publication preview. It does **not** show live model quality, actual editor authorization, live Telegram delivery, or production performance. The source fixture is deliberately synthetic to protect private messages.
