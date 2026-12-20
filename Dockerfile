FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

COPY pyproject.toml .
COPY rerouta ./rerouta

RUN pip install --no-cache-dir .

EXPOSE 8000

CMD ["uvicorn", "rerouta.api:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
