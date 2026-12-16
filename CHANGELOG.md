# Changelog

## v33.8 — Public repository release snapshot

This is a documentation and distribution milestone for the existing V33.8 worker, not a new editorial engine.

### Editorial and operational features
- Shared Gemini/Groq editorial instructions, structured decoding and rendering.
- Gemini-first routing with quota reservations and independent provider cooldowns.
- Manual-review fallback when AI output is invalid or unavailable.
- Authorized original-text inspection and recorded status reporting.
- PostgreSQL persistence, Telegram-native media relay and explicit human approval.

### Distribution and documentation
- English project overview, architecture diagram and deployment instructions.
- Historical release notes retained in `junks/`.
- Optional Docker build for the existing worker; Hostless startup remains unchanged.
- Security and contribution guidance.

### Verification
- This snapshot has not received a complete independently verified regression or production integration run.
- Historical and experimental V33.9 files are retained; they are not advertised as active V33.9 worker functionality.

See [the original V33.8 upgrade notes](README_UPDATE_V338_FA.md) for deployment details.
