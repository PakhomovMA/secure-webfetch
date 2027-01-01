FROM searxng/searxng@sha256:98cd9865379b7e9140baffe5f2f6682a707ace5360c1f8dc4b47ae94f3790fa8
COPY docker/search-settings.yml /etc/searxng/settings.yml
COPY dmz/uplink.py docker/search_server.py ./
USER 977:977
ENV GRANIAN_HOST=127.0.0.1 GRANIAN_WORKERS=1 PYTHONDONTWRITEBYTECODE=1
ENTRYPOINT ["/usr/local/searxng/.venv/bin/python", "-B", "search_server.py"]
