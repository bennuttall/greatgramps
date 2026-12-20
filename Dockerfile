# Debian release determines the Gramps version: trixie has 6.0, bookworm has 5.1
ARG DEBIAN_RELEASE=trixie
# Not the slim variant, which leaves out translations
FROM debian:${DEBIAN_RELEASE}

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ghostscript \
        gramps \
        locales-all \
        python3-icu \
        python3-venv \
    && rm -rf /var/lib/apt/lists/*

# Gramps comes from apt, so the venv needs to see the system packages
RUN python3 -m venv --system-site-packages /opt/greatgramps
ENV PATH=/opt/greatgramps/bin:$PATH

COPY . /src
RUN pip install --no-cache-dir "/src[cli,html,pdf]"

# Gramps creates its data directory on import, so it must be writable by any user
ENV HOME=/gramps GRAMPSHOME=/gramps LANG=en_US.UTF-8
RUN mkdir -p /gramps/gramps && chmod -R 777 /gramps

COPY docker-entrypoint.sh /usr/local/bin/
WORKDIR /site
ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["build"]
