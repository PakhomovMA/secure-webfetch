FROM scratch
LABEL org.opencontainers.image.source="https://github.com/zeroclaw-labs/zeroclaw" \
      org.opencontainers.image.revision="db1b7513a2eccb3c4999750781be02cb9cd0e615"
COPY --chmod=0555 dmz-research /agent
COPY LICENSE-MIT NOTICE /licenses/
ENV HOME=/tmp
USER 65532:65532
WORKDIR /tmp
ENTRYPOINT ["/agent"]
