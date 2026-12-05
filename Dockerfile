FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS build
RUN apt-get update && apt-get install -y --no-install-recommends build-essential && rm -rf /var/lib/apt/lists/*
WORKDIR /build
COPY requirements.lock .
ENV CMAKE_BUILD_PARALLEL_LEVEL=2
RUN pip wheel --wheel-dir /wheels -r requirements.lock

FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 ca-certificates curl && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY --from=build /wheels /wheels
RUN pip install --no-cache-dir /wheels/*.whl && rm -rf /wheels
RUN mkdir -p /models /data && curl -fsSL --retry 3 \
    https://registry.ollama.ai/v2/library/qwen3/blobs/sha256:3e4cb14174460404e7a233e531675303b2fbf7749c02f91864fe311ab6344e4f \
    -o /models/qwen3-4b.gguf && \
    echo '3e4cb14174460404e7a233e531675303b2fbf7749c02f91864fe311ab6344e4f  /models/qwen3-4b.gguf' | sha256sum -c - && \
    chown 1000:1000 /data
ENV AZPU_MODEL_PATH=/models/qwen3-4b.gguf AZPU_DATABASE_PATH=/data/assessments.sqlite3
COPY backend backend
COPY ml ml
USER 1000:1000
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "backend.app:app", "--host", "0.0.0.0", "--port", "8000"]
