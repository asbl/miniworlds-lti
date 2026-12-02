FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements-prod.txt .
RUN pip install --no-cache-dir -r requirements-prod.txt

COPY app ./app

# Fester, unprivilegierter Benutzer; das Image braucht kein Schreibverzeichnis.
RUN groupadd --gid 10001 lti \
 && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin lti
USER 10001:10001

EXPOSE 8100

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8100/health', timeout=3)"

# Kein Zugriffslog: dort stünden IPs, Query-Strings und state-Parameter.
CMD ["uvicorn", "app.main:create_app", "--factory", \
     "--host", "0.0.0.0", "--port", "8100", \
     "--no-access-log", "--no-server-header"]
