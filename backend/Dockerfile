FROM python:3.12.8-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Pull in the distribution's security fixes on top of the pinned base image. The image scan (make scan)
# fails the release on a fixable HIGH or CRITICAL finding, so this keeps the pin from going stale.
RUN apt-get update && apt-get -y --no-install-recommends upgrade \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

RUN useradd --no-create-home --uid 10001 --shell /usr/sbin/nologin assistant
COPY app ./app
COPY bank ./bank
COPY db ./db
COPY mcp_servers ./mcp_servers
COPY fakellm ./fakellm
COPY migrations ./migrations
COPY data ./data
COPY alembic.ini ./

USER 10001
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
