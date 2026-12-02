FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HEADLESS=true \
    HOST=0.0.0.0 \
    PORT=8000 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

WORKDIR /app

# Install Python dependencies first for better layer caching
COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt

# Install Chromium and OS-level Playwright browser dependencies into a world-readable path
RUN playwright install --with-deps chromium \
    && chmod -R a+rX /ms-playwright

# Copy application code
COPY . .

# Create runtime directories and ensure writable permissions for non-root cloud runtimes
RUN mkdir -p /app/logs /app/.browser_profile /app/data \
    && chmod -R a+rwX /app

EXPOSE 8000

CMD ["sh", "-c", "uvicorn app.main:app --host ${HOST:-0.0.0.0} --port ${PORT:-8000}"]
