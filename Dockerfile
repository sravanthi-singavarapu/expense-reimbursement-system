FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    EXPENSE_HOST=0.0.0.0 \
    PORT=8000

WORKDIR /app

COPY run.py ./
COPY app ./app

RUN mkdir -p /app/data /app/uploads/receipts /app/exports

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", 8000)}/api/health', timeout=3)" || exit 1

CMD ["python", "run.py"]
