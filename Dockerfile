FROM python:3.12-slim

WORKDIR /app

# Install deps first for better layer caching.
COPY pyproject.toml README.md ./
COPY sentinel ./sentinel
RUN pip install --no-cache-dir .

# Rule files and runtime state are mounted at runtime (see docker-compose.yml).
EXPOSE 8000
CMD ["python", "-m", "sentinel.main"]
