FROM public.ecr.aws/docker/library/alpine:3.20
RUN apk add --no-cache minio minio-client curl ca-certificates
EXPOSE 9000 9001
ENTRYPOINT ["/usr/bin/minio"]
