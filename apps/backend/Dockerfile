FROM golang:1.26.2-alpine AS builder

WORKDIR /src
COPY apps/backend/go.mod apps/backend/go.sum ./
RUN go mod download

COPY apps/backend/ ./
RUN CGO_ENABLED=0 GOOS=linux go build -trimpath -ldflags="-s -w" -o /out/api ./cmd/app

FROM alpine:3.21

RUN apk add --no-cache ca-certificates tzdata \
    && addgroup -S app && adduser -S -G app app

COPY --from=builder /out/api /usr/local/bin/api
COPY contracts/openapi/bundled/openapi.yaml /app/openapi.yaml

ENV OPENAPI_SPEC_PATH=/app/openapi.yaml

USER app
EXPOSE 8080

ENTRYPOINT ["api"]
