# Slim LADIP v2 Docker image (Hugging Face Spaces CPU Basic / VPS).
# Requires ~2-4 GB RAM with RapidOCR + full 246k OCR lexicon.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    LADIP_ENABLE_LEGACY_DEMO_AUTH=false \
    LADIP_OCR_WARMUP=1 \
    LADIP_VOICE_PREWARM=0 \
    PORT=7860

WORKDIR /app

# rapidocr-onnxruntime 1.4.x pulls opencv-python transitively, which links
# against libGL and GLib on Linux slim images.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements-v2.txt ./
RUN pip install --upgrade pip && pip install -r requirements-v2.txt

COPY backend/ ./backend/
COPY src/ ./src/
COPY data/ ./data/
COPY scripts/ ./scripts/

# Build DDInter and OCR lexicon SQLite DBs at image build time when allowed.
# Pass --build-arg BUILD_DBS=0 for offline builds (mount data/ at runtime).
ARG BUILD_DBS=1
RUN if [ "$BUILD_DBS" = "1" ]; then \
        python scripts/build_ddinter_db.py \
            || echo "WARNING: ddinter.db build skipped/failed; running with overlay fallback"; \
        python scripts/build_ocr_lexicon.py --download \
            || echo "WARNING: ocr_lexicon.db build skipped/failed; running in demo_seed_only mode"; \
    fi

EXPOSE 7860

CMD ["sh", "-c", "exec uvicorn backend.v2_app:app --host 0.0.0.0 --port ${PORT:-7860}"]
