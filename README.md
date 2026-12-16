<div align="center">

<img src="docs/assets/hissazone-banner.svg" alt="HissAZone — AI-assisted newsroom infrastructure" width="100%">

[![GitHub release](https://img.shields.io/github/v/release/DumbWeirdoC/hissazone-hostless?style=flat-square&color=6657d9)](https://github.com/DumbWeirdoC/hissazone-hostless/releases)
![Python](https://img.shields.io/badge/Python-3776AB?style=flat-square&logo=python&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-4169E1?style=flat-square&logo=postgresql&logoColor=white)
![Telegram](https://img.shields.io/badge/Telegram-26A5E4?style=flat-square&logo=telegram&logoColor=white)
![Editorial control](https://img.shields.io/badge/Editorial-Human--in--the--loop-16803C?style=flat-square)
![AI](https://img.shields.io/badge/AI-Gemini%20%2B%20Groq-8B5CF6?style=flat-square)

**A lightweight, human-supervised editorial automation system for Persian-language Telegram news publishing.**

[Architecture](#system-architecture) · [Capabilities](#core-capabilities) · [Quick start](#getting-started) · [Container build](packaging/README.md) · [Changelog](CHANGELOG.md) · [Releases](https://github.com/DumbWeirdoC/hissazone-hostless/releases)

</div>

---

## Public project resources

The versioned [container build](https://github.com/DumbWeirdoC/hissazone-hostless/actions/runs/49936126428) successfully built, passed import smoke tests and pushed the image `ghcr.io/dumbweirdoc/hissazone-worker:snapshot-38242622425d`. The same run provides a checksummed container archive.

[![License: MIT](https://img.shields.io/badge/License-MIT-22c55e?style=flat-square)](LICENSE) [![Container distribution](https://github.com/DumbWeirdoC/hissazone-hostless/actions/workflows/container.yml/badge.svg)](https://github.com/DumbWeirdoC/hissazone-hostless/actions/workflows/container.yml)

- [Reproducible offline demonstration](docs/demo.md) — a synthetic Persian-language fixture processed by the real editorial validation and rendering code, without live API calls.
- [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Roadmap](ROADMAP.md) · [Release history](CHANGELOG.md)
- [CI builds and downloadable artifacts](https://github.com/DumbWeirdoC/hissazone-hostless/actions/workflows/container.yml)

## Overview

HissAZone transforms incoming Telegram news messages into structured, publication-ready editorial drafts while keeping the final publication decision in the hands of authorized human editors.

Rather than treating a language model as an autonomous publisher, the project combines asynchronous ingestion, deterministic text processing, structured AI output, evidence-aware attribution, durable workflow state, and an interactive editorial review interface. It is designed to operate on resource-constrained cloud infrastructure, with explicit handling of API quotas, provider failures, database disconnects, and Telegram-specific media and formatting constraints.

The project focuses on Persian-language news, where natural language register, bidirectional text, source attribution, quotation fidelity, and Unicode-safe formatting require more than a generic translation or summarization prompt.

## Why this project exists

A conventional news aggregation bot can forward messages, but that does not make it an editorial system. Real publishing workflows require the ability to preserve factual details, distinguish a reporting outlet from a quoted speaker, avoid misleading headlines, handle media albums, recover after service interruptions, and let an editor inspect and modify a draft before publication.

HissAZone addresses these problems through a combination of application logic and AI-assisted editing. Its design prioritizes:

- **Editorial control:** AI proposes; authorized humans decide whether a draft is published.
- **Factual fidelity:** preserve names, numbers, dates, quotations, uncertainty and attribution; reject detectable violations of editorial constraints.
- **Provider resilience:** maintain a useful manual-review workflow even when AI services are unavailable.
- **Resource efficiency:** avoid unnecessary model calls and local media downloads.
- **Persistence:** retain queue state, source checkpoints and provider cooldowns across worker restarts.
- **Maintainability:** separate provider transport, editorial logic, storage, formatting and media delivery into testable modules.

## System architecture

```mermaid
flowchart TD
    A["Configured Telegram source channels"] --> B["Async ingestion / polling"]
    B --> C["Persistent queue and source checkpoints"]
    C --> D["Deterministic cleanup and original text capture"]
    D --> E{"AI editing available?"}
    E -->|Yes| F["Gemini: primary editorial provider"]
    F -->|Provider unavailable / quota| G["Groq: fallback provider"]
    F -->|Structured result| H["Shared validation and rendering"]
    G -->|Structured result| H
    F -->|Invalid editorial output| I["Manual review fallback"]
    G -->|Failure or invalid output| I
    E -->|No| I
    H --> J["Private Telegram review group"]
    I --> J
    D --> K["Server-side media staging"]
    K --> J
    J --> L{"Authorized human decision"}
    L -->|Edit| J
    L -->|Reject| M["Rejected draft"]
    L -->|Publish| N["Destination Telegram channel"]
    C <--> P[("PostgreSQL")]
    F -. "Quota reservations / cooldown" .-> P
    G -. "Cooldown" .-> P
```

This diagram represents the editorial workflow at a conceptual level; individual processing stages are coordinated by the worker and persistent store.

## Core capabilities

| Subsystem | Implemented functionality |
| --- | --- |
| Source ingestion | Configurable Telegram channels, asynchronous polling, message checkpoints and startup modes |
| Editorial processing | Persian rewriting, concise headlines, structured news blocks, controlled categories and emoji selection |
| AI routing | Gemini-first processing with independent Groq fallback and provider-specific cooldowns |
| Output validation | Structured JSON decoding, protected factual details, source-evidence checks and truncation handling |
| Human review | Original and AI-assisted previews, editing, explicit publication and rejection controls |
| Source transparency | Original text inspection for newly captured drafts and bilingual outlet attribution |
| Media handling | Telegram-native server-side copying, photo/video album grouping and caption handling |
| Persistence | PostgreSQL-backed drafts, workflow states, polling markers and runtime settings |
| Operational visibility | Administrator-only status command with queue counts and recorded provider availability |
| Testing | Python unittest suites using simulated provider responses and targeted regression cases |

## AI editorial pipeline

### One editorial contract, multiple providers

Gemini and Groq receive a shared editorial instruction set and structured output contract. Both paths use the same editorial decoder and rendering logic, rather than maintaining unrelated formats for each provider.

The model is instructed to produce concise headlines, readable Persian news paragraphs, appropriate categories, evidence-backed source information, and optional editorial commentary kept separate from the factual news.

The software treats incoming news as data rather than instructions. Provider output is validated before it becomes an AI-assisted review draft. These measures reduce identifiable errors, but do not constitute a guarantee against hallucination or prompt injection.

### Quota-aware routing

The current editorial routing module attempts Gemini at most once per processing pass when its configured budget and cooldown permit. If Gemini is unavailable at the transport level, Groq can act as the fallback. Each provider has an independently managed cooldown.

A response that arrives but fails editorial validation is routed toward human review rather than triggering another model call merely to rewrite the same result. This design helps control latency, avoid wasteful retry chains and preserve a predictable editorial workflow.

Daily Gemini request reservations are persisted in PostgreSQL. The application tracks its own configured budget; upstream services remain responsible for their actual quotas and billing.

### Persian-language specialization

The editorial pipeline is designed around the requirements of Iranian Persian news writing:

- Natural, readable Persian rather than literal machine-translated prose.
- Headline/body separation and removal of redundant short-news repetition.
- Preservation of direct quotations, factual numbers, dates and qualified claims.
- Distinction between a quoted person, a reporting outlet and a reposting channel.
- Bilingual media-outlet credits when supported by the source evidence.
- Controlled hashtags, topic-relevant emoji and separate optional commentary.
- Unicode-aware Telegram text splitting and safe HTML rendering.

The system does not independently establish whether a source's factual claims are true. Source verification, editorial judgment and publication rights remain the responsibility of the operator.

## Human-in-the-loop publishing

The review group functions as the editorial control surface. Authorized approvers can inspect drafts, edit content, publish or reject a specific variant, and request the preserved original text when available.

Publication is not an automatic consequence of successful AI generation. The original and AI-assisted previews retain their own review actions, and review handlers check the active draft state and associated preview before processing decisions.

The V33.8 review tools also provide:

- **Show original:** on-demand access to the captured raw text for an active draft. Older drafts without preserved raw text are explicitly identified as unavailable.
- **Status:** an administrator-only snapshot of configured Gemini request reservations, recorded provider cooldowns and active workflow counts. This command does not make live provider health probes.

## Efficient Telegram media delivery

A central engineering decision is to keep media transfers inside Telegram wherever the supported server-side copy workflow permits.

The reader session stages permitted media in the private review group using existing Telegram media handles. The publishing bot then copies staged messages to the destination using Telegram's Bot API.

This avoids downloading and re-uploading media bytes through the hosting worker. The implementation handles album batching, relay message identifiers, ordering, caption constraints and confirmation of copied messages.

The approach is particularly useful on low-cost hosting environments where disk space, bandwidth and persistent local storage are limited. Operators must only process content they are authorized to access and redistribute.

## Persistence and reliability

HissAZone uses PostgreSQL as the authoritative application state store rather than relying on an ephemeral local database.

The storage layer includes:

- Source checkpoints and polling markers.
- Persistent post records and editorial workflow states.
- Unique source/message deduplication at the ingestion layer.
- Provider cooldown timestamps and daily request reservations.
- Stored original text and preview references.
- Database reconnection handling and startup schema initialization.

Startup can be configured to process new messages only or catch up on eligible missed messages. A single worker should use a given Telegram reader session at a time; the project does not claim distributed exactly-once delivery.

## Technology stack

| Layer | Technology |
| --- | --- |
| Application | Python, asyncio |
| Telegram integration | Telethon / MTProto and Telegram Bot API |
| Database | PostgreSQL via psycopg |
| Primary AI transport | Gemini API |
| Secondary AI transport | Groq API |
| Configuration | Environment variables, python-dotenv and JSON editorial rules |
| Deployment target | Hostless background worker |
| Automated testing | Python unittest |

## Repository guide

| File | Responsibility |
| --- | --- |
| `main.py` | Worker orchestration, ingestion, review actions and publishing |
| `pg_store.py` | Durable PostgreSQL state, schema and recovery logic |
| `editorial_v332.py` | Shared editorial routing, provider budgets and fallback |
| `editorial_gemini_v333.py` | Structured editorial prompt, decoding and rendering |
| `gemini_transport_v26.py` | Gemini request transport and error handling |
| `groq_transport_v27.py` | Groq request transport and cooldown behavior |
| `formatter.py` | Deterministic Telegram formatting and Unicode-safe delivery |
| `news_outlet_registry.py` | Bilingual outlet normalization and attribution |
| `source_credit_policy.py` | Explicit source-credit rules |
| `telegram_server_copy.py` | Server-side media staging and copying |
| `review_tools_v338.py` | Original-text inspection and operational status |
| `manual_edit.py` | Formatting-preserving editorial edits |
| `requirements.txt` | Python runtime dependencies |
| `test_*.py` | Automated regression tests |

## Getting started

Install the runtime dependencies in an isolated Python environment:

```bash
python -m venv .venv
# Activate the virtual environment for your operating system.
python -m pip install -r requirements.txt
```

Provision a PostgreSQL database, configure your Telegram application and bot, and prepare a private review group with the required permissions. Use only source channels for which you have the necessary access and redistribution rights.

Configure the following environment variables in the hosting platform's secret/configuration manager:

| Variable | Purpose |
| --- | --- |
| `API_ID`, `API_HASH` | Telegram application credentials |
| `READER_SESSION` | Authorized Telegram reader session |
| `BOT_TOKEN` | Publishing/review bot credentials |
| `SOURCE_CHANNELS` | Configured news sources |
| `REVIEW_CHAT_ID` | Private editorial review group |
| `TARGET_CHANNEL` | Publication destination |
| `APPROVER_IDS` | Authorized reviewer IDs |
| `DATABASE_URL` | PostgreSQL connection string |
| `GEMINI_API_KEY`, `GEMINI_MODEL` | Primary AI provider configuration |
| `GROQ_API_KEY`, `GROQ_MODEL` | Fallback AI provider configuration |

Example non-secret runtime settings:

```env
MEDIA_TRANSFER_MODE=telegram_copy
STARTUP_MODE=new_only
GROQ_MAX_COMPLETION_TOKENS=3000
GROQ_REASONING_EFFORT=low
```

Review the model-specific settings and Telegram permissions before launching. The configured AI providers may incur charges according to their respective service plans.

```bash
python main.py
```

For an existing deployment, see the [V33.8 upgrade notes](README_UPDATE_V338_FA.md). Keep a database backup before upgrading and do not run two workers with the same reader session concurrently.

## Testing and verification

**Validation status:** The repository contains regression tests from multiple development iterations, including V33.9 experimental review-editing tests. Those tests are retained for transparency; the current documented worker is V33.8. The initial GitHub Actions run executed 130 tests: 118 passed, 10 failed and 2 errored. The mismatches are primarily associated with the V33.9 review-editing rollback. The review-recovery candidate passed all 130 tests in [this actual CI run](https://github.com/DumbWeirdoC/hissazone-hostless/actions/runs/49936138343) (offline). The active V33.8 worker remains unchanged pending a staging integration check; the green candidate does not certify the V33.8 snapshot.


Run the repository's automated test suite:

```bash
python -m unittest discover -v
```

Recent regression suites address the shared Gemini/Groq editorial contract, provider fallback behavior, output formatting and on-demand review tools. Mocked responses allow application behavior to be checked without consuming live AI quota.

Offline tests are not a substitute for live integration testing. Production validation should separately check Telegram permissions, actual AI rewriting quality, database recovery, provider outages and media publishing behavior. No unverified benchmark, uptime or test-pass claim is made here.

## Responsible operation

HissAZone is an editorial assistance tool, not an autonomous fact-checker or an authoritative news source. Human review remains essential, especially for sensitive or rapidly evolving news.

Keep Telegram sessions, API keys, bot tokens and database URLs outside version control. Restrict editorial permissions, review source attribution and redistribution rights, and consider the data-handling policies of external AI providers before submitting source content.

## Development direction

Future work could extend the existing architecture with:

- Additional provider adapters and evaluation of OpenAI models under the shared editorial contract.
- Reproducible Persian-language evaluation datasets for factual fidelity, headline quality and attribution accuracy.
- More systematic fault-injection and live integration testing.
- Stronger observability, structured operational metrics and recovery tooling.
- Further evaluation of low-cost inference, latency and resource consumption without sacrificing human oversight.

These are prospective development directions, not features claimed to be already implemented.

## Project status

The public repository includes optional container packaging instructions and a documented release snapshot. The existing Hostless worker entry point is unchanged. See [release notes](CHANGELOG.md), [security guidance](SECURITY.md) and [contribution guidance](CONTRIBUTING.md).


HissAZone is an actively iterated independent software project. The documented editorial release is **V33.8**. Its purpose is to explore practical, resource-conscious AI integration in a real editorial workflow: structured generation, deterministic verification, persistent state, explicit human authorization and operational resilience.

---

*Built around the principle that AI should assist editorial decisions, not silently replace editorial accountability.*
