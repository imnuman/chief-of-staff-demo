FROM python:3.10-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1

RUN useradd --create-home --uid 10001 app
WORKDIR /app

COPY pyproject.toml ./
RUN pip install "claude-agent-sdk>=0.2.202" "python-telegram-bot[job-queue]>=22.0" "faster-whisper>=1.0"

COPY cos ./cos

# Run unprivileged. HOME holds only this container's agent state, never the host's ~/.claude.
USER app
ENV HOME=/home/app HF_HOME=/home/app/.cache/huggingface

CMD ["python", "-m", "cos"]
