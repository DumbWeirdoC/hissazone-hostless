# Optional container build; the Hostless worker entry point remains unchanged.
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && groupadd --system --gid 10001 hissazone \
    && useradd --system --uid 10001 --gid 10001 --home-dir /app hissazone
COPY --chown=10001:10001 ai_proofreader.py ai_rewriter.py ai_source.py brief_news_v24.py editorial_gemini_v333.py editorial_pipeline_v31.py editorial_v332.py formatter.py gemini_outlets_v333.py gemini_transport_v26.py groq_transport_v27.py headline_emoji.py main.py manual_edit.py news_cleanup.py news_outlet_registry.py pg_store.py rejected_ai_preview_v323.py review_edit_v339.py review_presentation_v326.py review_tools_v338.py safe_ai_fallback_v322.py short_news_budget_v32.py short_news_dedupe.py short_title_v25.py source_attribution.py source_body_dedupe.py source_credit_policy.py telegram_server_copy.py news_outlet_fa.json news_outlets.json rules.json ./
RUN chown 10001:10001 /app
USER 10001:10001
CMD ["python", "main.py"]
