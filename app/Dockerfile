# ubuntu:24.04 (Python 3.12, ffmpeg 6.1)
FROM ubuntu@sha256:541f4bc68ba6724c7bbf055e3f8e9fd1be134f690a5521a22e7904249ed82f09

# Lo que no lleva versión viene de las actualizaciones de seguridad: Ubuntu retira las anteriores
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg=7:6.1.1-3ubuntu5 python3-venv ca-certificates tzdata \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.lock /app/
# De los complementos de beets solo se usa el de MusicBrainz: los demás no se instalan
RUN python3 -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir --only-binary :all: --require-hashes -r /app/requirements.lock \
    && find /opt/venv/lib/python3*/site-packages/beetsplug -mindepth 1 -maxdepth 1 ! -name musicbrainz.py ! -name _typing.py ! -name _utils -exec rm -r {} +
COPY . /app

WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
CMD ["/opt/venv/bin/python", "-m", "mlm"]
