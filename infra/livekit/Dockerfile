FROM public.ecr.aws/docker/library/alpine:3.20
RUN apk add --no-cache ca-certificates curl tar
COPY . /tmp/lk-ctx/
RUN if [ -x /tmp/lk-ctx/.cache/livekit-server ]; then \
        cp /tmp/lk-ctx/.cache/livekit-server /usr/local/bin/livekit-server; \
    else \
        curl -fsSL https://github.com/livekit/livekit/releases/download/v1.14.1/livekit_1.14.1_linux_amd64.tar.gz \
          | tar -xz -C /usr/local/bin livekit-server; \
    fi \
    && chmod +x /usr/local/bin/livekit-server \
    && rm -rf /tmp/lk-ctx
EXPOSE 7880 7881 50000-50060/udp
ENTRYPOINT ["/usr/local/bin/livekit-server"]
