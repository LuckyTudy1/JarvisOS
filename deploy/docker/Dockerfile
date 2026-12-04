# JARVIS OS in a container.
#   docker build -f deploy/docker/Dockerfile -t jarvis-os .
#   docker compose -f deploy/docker/compose.yaml up -d
#   docker build -f deploy/docker/Dockerfile --build-arg LOCAL_AI=1 -t jarvis-os .   # with the local AI model's
#       engine (llama.cpp, built for any CPU of this architecture); fetch the model itself into /data with
#       docker exec jarvis fetch_models.py --local-ai --no-speech
#
# Updates: pull or build a new image and recreate the container. The in-app updater is
# switched off here (JARVIS_DEPLOYMENT=docker) because a container's code is replaced, not
# patched; your data lives in the /data volume and survives.
# BASE can point at a mirror or a pinned digest.
ARG BASE=python:3.12-slim-bookworm
FROM ${BASE} AS build
WORKDIR /src
COPY pyproject.toml README.md LICENSE ./
COPY config config
COPY plugins plugins
COPY backend backend
COPY cli cli
COPY companion companion
COPY plugin-sdk plugin-sdk
COPY device/agent device/agent
ARG VOICE=voice-local
ARG LOCAL_AI=
# GGML_NATIVE=OFF: the image may run on another machine than the one that built it.
RUN if [ -n "$LOCAL_AI" ]; then \
      apt-get update && apt-get install -y --no-install-recommends cmake build-essential \
      && rm -rf /var/lib/apt/lists/*; fi \
 && python -m venv /opt/jarvis \
 && /opt/jarvis/bin/pip install --no-cache-dir --upgrade pip \
 && extras="$VOICE" && if [ -n "$LOCAL_AI" ]; then extras="${extras:+$extras,}local-ai"; fi \
 && CMAKE_ARGS="-DGGML_NATIVE=OFF" /opt/jarvis/bin/pip install --no-cache-dir ".${extras:+[$extras]}"

FROM ${BASE}
ARG LOCAL_AI=
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg ca-certificates ${LOCAL_AI:+libgomp1} \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --system --user-group --home-dir /data --shell /usr/sbin/nologin jarvis \
 && install -d -o jarvis -g jarvis -m 0750 /data
COPY --from=build /opt/jarvis /opt/jarvis
COPY --chmod=0755 scripts/fetch_models.py /opt/jarvis/bin/fetch_models.py
ENV PATH=/opt/jarvis/bin:$PATH \
    JARVIS_DATA_DIR=/data \
    JARVIS_DEPLOYMENT=docker \
    JARVIS__SERVER__HOST=0.0.0.0 \
    PYTHONUNBUFFERED=1
USER jarvis
VOLUME ["/data"]
EXPOSE 8780
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s \
  CMD python -c "import urllib.request,sys; sys.exit(urllib.request.urlopen('http://127.0.0.1:8780/api/v1/health', timeout=4).status != 200)"
CMD ["jarvisd"]
