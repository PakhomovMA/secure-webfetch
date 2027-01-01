# Secure Agent Retrieval DMZ

[ADR-0001 · План развития Deep Research](docs/adr/0001-secure-deep-research.md) описывает переход от текущего итеративного поиска к проверяемому исследованию. Работы DR-01…DR-09 запланированы. Инструкции ниже относятся к существующей версии.

**Провайдер ZeroClaw выбирается в конфигурации.** Один раз выполните `make provider` для уже собранного стека. В `.runtime/zeroclaw/config.toml` измените `agents.research.model_provider`. Следующая задача использует выбранную модель. [Настройка и ограничения](docs/zeroclaw.md) · [Проверка фабрики](eval/native-provider.md)

**Живой поиск** использует выбранную оператором модель. Шаблон новой установки выбирает локальную Ollama. Активную модель можно проверить командой `scripts/research --public --check`. Облачные профили передают тему и фрагменты внешней модели. Для разового поиска выполните `scripts/research --public "JavaScript Array map"`. Для OpenCode запустите `scripts/research --public` без темы, затем в другом терминале `scripts/research-opencode "JavaScript Array map"`. [Сравнение Kimi и DeepSeek](eval/cloud-comparison.md) · [Локальный профиль](eval/public-local.md)

A local documentation retrieval service for OpenCode and other MCP clients. The only tool, `secure_fetch`, returns bounded plaintext with untrusted provenance. The default installation can reach four synthetic documentation origins. Docker Desktop runs a persistent worker shared by every client session.

For an existing workstation bundle, follow the [workstation installation instructions](INSTALL_AGENT.md). The offline ZIP is distributed separately. For a fresh Git clone, use the source instructions below and the [ZeroClaw guide](docs/zeroclaw.md). [Proxy commands and troubleshooting](docs/operator-proxy.md)

The commands below are for development and verification from source.

## Run on macOS

Use Docker Desktop with Linux containers and Compose v2.24.4 or later, `uv`, and Make. The full client acceptance test also requires OpenCode v2 and macOS `sandbox-exec`. The pinned host runtime is CPython 3.14.10. Run from this directory.

```sh
make dev-up
make smoke
make test
```

The first command installs the locked host environment, provisions local TLS identities, builds the two pinned images, starts the five services and calls the real MCP tool. Initial setup needs access to public software distribution registries. After preparation the fixture suite uses the local images, installed environment and synthetic endpoints. To start with the network disconnected:

```sh
docker compose up -d --no-build --pull never --wait
make smoke
```

`make dev-down` removes the containers, private network and all stack socket volumes. The operator policy and TLS identities survive shutdown. `make prepare` rebuilds images after source changes. Repeat it before testing modified container code. Tests use a separate Compose project, private certificates, temporary workspace and loopback port. They leave the operator's running stack available.

## Use the tool

OpenCode loads the project configuration in `opencode.json`. Start OpenCode here and select **dmz-reader**. The reader defaults to deny and permits the single MCP tool `dmz_secure_fetch`. To inspect the installation without invoking a model:

```sh
opencode --standalone debug agents
opencode api GET /api/skill --param "location[directory]=$PWD"
opencode mcp list
```

The skill and MCP lists may be empty while a new OpenCode v2 server initializes. The offline installer checks both through a private loopback server and waits for discovery to finish. [OpenCode v2 configuration](https://opencode.ai/docs/migrate-v1/#configuration)

For another MCP client, register an absolute path to `scripts/mcp` as a local stdio server. The executable starts a bridge for each client. All bridges use the shared worker. `scripts/run` selects the installed, frozen Python environment. Inference and provider credentials are unnecessary for the MCP service and test suite.

```json
{"url":"https://docs.fixture.test/guide","question":"When does validation roll back?","max_chars":12000}
```

The result includes `requested_url`, `final_url`, `redirect_chain`, UTC retrieval time, MIME type, SHA-256 of the exact returned UTF-8 plaintext, policy digest, truncation flag, cache status, request ID and the `untrusted_external_content` label. Success requires an explicit status, trust label and nonempty security notes. Every error includes `status`, `code`, `request_id` and a fixed `message` for that code. Client logic should branch on `code`. The bridge validates the optional question and keeps it local. Render content as plain text. The MCP tool definition supplies the strict input and output JSON Schemas through `tools/list`.

A separate personal-internet test retrieved Python documentation and RFC 2606 through MCP and exercised the OpenCode reader. The default installation uses the offline fixture policy. See the [public pilot results and network controls](eval/security-report.md#personal-public-internet-pilot).

## Optional lazy startup

Run `make prepare` once. In a trusted operator terminal, run `make broker` and leave it running. Start the client with `DMZ_LAZY=1`. For example, after `make dev-down`, run `DMZ_LAZY=1 make smoke`. The first tool call signals a private Unix socket. The broker snapshots the operator's Compose plan, coalesces concurrent starts, uses local images and waits for readiness. The model has no way to specify a Docker command, mount, argument or image. Ctrl-C stops the broker. Subsequent callers reuse any healthy stack regardless of how it started.

## Operate policy and limits

The installation creates `~/.config/secure-retrieval-dmz` with mode 0700. Its `policy` directory is the only operator directory mounted into the enforcers, read-only. Only the ingress certificate, its private key and the local CA certificate are projected into nginx. The client private key stays on the host. `DMZ_CONFIG_DIR` selects a different private directory and must agree across operator and clients. `DMZ_PORT` changes only the loopback port. The persistent host interpreter and environment live under `${XDG_DATA_HOME:-~/.local/share}/secure-retrieval-dmz`.

To change policy, edit a copy of `config/policy.json`, then run:

```sh
scripts/run -m dmz.admin /absolute/path/to/reviewed-policy.json
```

The command validates the candidate, atomically replaces the live file and waits for both enforcers to acknowledge the same SHA-256. Treat an update as confirmed only after that acknowledgement. Service readiness fails during a version mismatch. To stop all access immediately, stop the broker and run `make dev-down`. Keep workspaces, user home directories and credential stores outside the mounts.

| Setting | Default | Accepted values |
| --- | ---: | --- |
| DMZ_TOTAL | 8 | 1–8 active |
| DMZ_PER_HOST | 2 | 1–2 active per destination |
| DMZ_QUEUE | 16 | 0–16 waiting |
| DMZ_DEADLINE | 18 | 1–20 seconds including wait, redirects and parsing |
| DMZ_SINGLEFLIGHT | 1 | 1 enables coalescing |
| DMZ_CACHE_TTL | 0 | 0 disables caching, up to 120 seconds with at most 32 entries |

Apply changed process settings by recreating the worker with Compose. The gateway independently limits origin traffic. Each hop uses a checked TLS peer. The gateway closes redirect responses without streaming their bodies. A supported 200 response permits at most 5 MiB transferred and decoded, with bounded gzip expansion. The final plaintext also has a 150 KiB UTF-8 ceiling.

## Verification and operations

| Command | Scope |
| --- | --- |
| `make test` | Complete unit, Docker, MCP, crash recovery, policy, concurrency and real OpenCode suite |
| `make test-security` | Policy, connection pinning, content, sandbox and client permissions |
| `make test-concurrency` | Cancellation, admission, fairness, independent callers and deduplication |
| `make report` | Regenerate versioned offline latency and resource measurements |
| `make sbom` | Generate SPDX inventories from the local runtime and ingress images |
| `make image-audit` | Scan both installed images with Grype and its local advisory database |
| `docker compose logs worker` | Request IDs, authorized domains, timing, sizes and typed decisions |
| `make dev-down` | Graceful shutdown and removal of stack resources |

Read the [architecture](docs/architecture.md), [threat model](THREAT_MODEL.md), [security report](eval/security-report.md) and [workstation proxy commands](docs/operator-proxy.md). The [v0.3 technical baseline](docs/specification-v0.3.md), acceptance gates and implementation status are tracked in [IMPLEMENTATION_STATE.md](IMPLEMENTATION_STATE.md).
