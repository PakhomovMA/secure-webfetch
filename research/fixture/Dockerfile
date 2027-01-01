FROM searxng/searxng@sha256:98cd9865379b7e9140baffe5f2f6682a707ace5360c1f8dc4b47ae94f3790fa8
COPY settings.yml /etc/searxng/settings.yml
COPY dmz_fixture.py searx/engines/
USER 977:977
ENTRYPOINT ["/usr/local/searxng/.venv/bin/granian","searx.webapp:app"]
