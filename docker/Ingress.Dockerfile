FROM alpine:3.24@sha256:f59abe656b692d901e184be3445e084786602108599d2a51d229c0f5a48c71bf
RUN apk add --no-cache --upgrade nginx=1.30.9-r0 musl=1.2.6-r5 libcrypto3=3.5.10-r0 libssl3=3.5.10-r0 zlib=1.4-r0
COPY docker/nginx.conf /etc/nginx/nginx.conf
USER 65532:65532
ENTRYPOINT ["/usr/sbin/nginx", "-e", "stderr", "-g", "daemon off;"]
