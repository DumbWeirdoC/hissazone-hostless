# Optional container distribution

This directory provides an isolated Docker build recipe for the existing HissAZone worker. It does not replace the current Hostless deployment configuration.

Build from the repository root:

```bash
docker build -f packaging/Dockerfile -t hissazone:33.8 .
```

Supply the required environment variables using a secure file outside version control:

```bash
docker run --rm --env-file /path/to/private/hissazone.env hissazone:33.8
```

A configured PostgreSQL service, authorized Telegram sessions, an approved review group and the relevant AI provider credentials are required. The application is a background worker; it does not expose a web port. Run only one instance per reader session.

The image uses a non-root account and an explicit application-file allowlist. It must not include credentials or local session files. The recipe is provided for reproducibility; a successful image build and live deployment must be verified before describing the container as production-ready. No published registry image is claimed here.

## CI distribution

The [Container distribution workflow](https://github.com/DumbWeirdoC/hissazone-hostless/actions/workflows/container.yml) builds and smoke-tests the image, exports a SHA-256-checksummed Docker archive, and attempts to publish a versioned image to `ghcr.io/dumbweirdoc/hissazone-worker`. Registry publication is only considered available when the registry push succeeds. If registry permissions deny the push, use the actual `hissazone-container` artifact from a completed build, when available, with `docker load -i hissazone-worker.tar.gz`.
