# The Notefix server as an image, built from the download's server folder: the
# same files as `python3 server.py`, nothing added, no dependencies to install.
#
#   docker build -t notefix-store .
#   docker run -d -p 127.0.0.1:8097:8097 -e NOTES_BOARDS=staging \
#     -v notefix-data:/data notefix-store
#
# THE VOLUME IS THE NOTES. /data holds notefix.db, and vault.key, which unlocks
# the saved connection keys; without a volume, removing the container removes
# every note on it.

FROM python:3.12-slim

RUN useradd --system --uid 10001 --home-dir /app notefix \
 && mkdir -p /data && chown notefix /data

WORKDIR /app
COPY *.py ./
# The tag and the layer, which the server hands out under /v1/.
COPY embed/ ./embed/
# GitHub, Jira and Trello, for connections set up in the dashboard.
COPY connectors/ ./connectors/

USER notefix
ENV NOTES_DATA=/data NOTES_PORT=8097 PYTHONUNBUFFERED=1
VOLUME /data
EXPOSE 8097

HEALTHCHECK --interval=30s --timeout=3s \
  CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8097/health', timeout=2)"

CMD ["python3", "server.py"]
