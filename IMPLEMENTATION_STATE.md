# Secure Agent Retrieval DMZ implementation state

## 2027-01-02 · MAX-25, MAX-26 and MAX-36

- [DR-03](docs/zeroclaw-dr03.md) adds an opt-in bounded plan for Deep, per-question evidence, gaps, conflict signals and redacted decisions. The default contract still matched MAX-35 byte for byte. With planning enabled, three DR-09 repeats scored 20/20 development and 8/8 held-out Deep tasks by evidence and refusal criteria, up from 17/20 and 6/8. All 84 Quick attempts matched the baseline. Coverage is lexical. Claim verification is DR-05 work.
- [DR-04](docs/zeroclaw-dr04.md) gates a single preapproved refinement per exact topic. A local search receiver verified approved and denied requests, including replay suppression. The target ranked first in 3/4 synthetic pairs with the dictionary and 0/4 without it. Both experiments default to off. A Kimi K‑3.2 Flash public planning check completed with two Docker pages in one search. Public refinement utility remains unmeasured.
- [Rust-01](eval/rust01/README.md) passed the nine MAX-35 contract groups, real SDK and OpenCode checks and rollback with the existing broker on `785adb9`. Ready-stack discovery p95 fell from 1074.22 to 15.37 ms. Quick p95 changed by +2.39% and Deep by −0.78%. The prototype qualifies for further integration on the baseline profile. Automatic startup, public use and the extended planning response require separate verification.
- The full offline suite passed 195 tests with one existing optional PySocks warning. After refining the coverage rules, 96 focused checks passed with the real fixture stack. The installed Secure Fetch launcher passed both smoke controls.

## 2027-01-02 · MAX-24 and MAX-40

- [DR-02](docs/zeroclaw-dr02.md) adds a bounded evidence ledger in broker RAM for each request. The broker binds passage IDs and character ranges to verified document provenance. Parallel same-topic turns were isolated and foreign IDs were rejected. The broker clears the ledger on completion, failure and cancellation. The public MCP contract matched MAX-35 byte for byte. All 168 DR-09 observations matched in evidence, outcomes, safety and budget. A local Qwen Deep query that supplied out-of-range word indices failed on both the original and revised broker.
- Public DR-02 checks with Kimi K‑3.2 Flash via ZeroClaw passed Quick on MDN and Deep on two Docker pages. The model selected seven broker-issued passage IDs in total. The operator shut down after idle.
- [Rust-05](eval/rust05/README.md) qualifies the corrected Rust trafilatura renderer for parser integration. On the exact MAX-35 runtime image, the original output again changed 148 text digests and 140 sets of excerpts. The corrected renderer matched Python on all 310 original and 12 additional cases, including all 675 annotated facts. HTML p95 fell from 395.44 to 215.02 ms on the 212 successful original HTML inputs. Process-level rollback passed on eight cases. The benchmark shares Python pre- and post-processing. Service integration, deployment rollback and end-to-end measurements are outstanding.

## 2027-01-02 · MAX-23 ZeroClaw capabilities

The offline Rust probe produced identical observations on ZeroClaw `db1b7513` and upstream `cc982472`. The real native child saw only the supplied read tool, shared its parent's PID and workspace and started with a fresh transcript. The memory checks covered the empty backend, scoped SQLite access and per-session deletion. The execution tree check preserved the final iteration for the root.

Keep `NoneMemory` and the supplied-only tool registry. DR-02 stores research evidence in broker RAM per task. The broker retains ownership of separate containers for any DR-07 experiments. [API, decisions and reproduction](docs/zeroclaw-dr01.md)

## 2027-01-02 · MAX-32 on-demand research operator

The OpenCode research profiles enable `--auto`. The client validates the request, starts a fixed detached operator under a private lock and waits for its socket before sending the task. The operator owns its Compose project and shuts it down after 120 seconds of inactivity by default. Manual brokers and concurrent first calls share the lock. A request arriving during idle cleanup can start a fresh operator after the lock is released.

The offline integration used OpenCode v2.7.0 in a normal project, the real stdio MCP, a loopback parent and the scripted ZeroClaw model. OpenCode started the broker and a second client joined during startup. Both received evidence in 23.20 s. The test exercised a startup error and recovery, an active request beyond the idle window, cancellation, restart during cleanup, a redirect denial and removal of both owned stacks.

The public profile passed one cold start through the standard OpenCode CLI using local Ollama for both models. It made one MCP call in 27.79 s and cited the MDN Array.prototype.map page in the same session. The full CLI run took about 91 s. After the test idle interval of 20 s, the operator removed its socket, containers and volumes. The test used the personal network route with an exact copy of the active policy. [Setup and reproduction](docs/zeroclaw.md#автозапуск-в-обычном-opencode)

`DMZ_RESEARCH_TEST=1 make test` passed 151 tests in 230.94 s with the existing optional PySocks warning. The OpenCode-first scenario passed in a separate run.

## 2027-01-02 · MAX-35 and MAX-30 baseline

Both offline evaluations ran on the same Mac at `e038c2c56021008eadb30cd41173ce71044c69ab`. The checkout was clean before and after collection. The evaluation code and results were added afterwards. Runtime code and policy are unchanged.

- [Rust-00 measurements and MCP contracts](eval/rust00/README.md) cover 30 stack starts, 30 fresh sessions per launcher and 100 warm calls per scenario. The first lazy fetch had a p95 of 18.87 s. With services running, p95 through tool discovery was 1.15 s for Secure Fetch and 1.24 s for Research. OpenCode required an operator for cold startup. Both tools released the origin on cancellation and denied access after revocation.
- [DR-09 corpus, results and comparison](eval/dr09/README.md) cover 20 development and 8 held-out tasks, Quick and Deep, three repeats each. Deep solved 17/20 and 6/8 consistently. Both modes returned unrelated evidence on D20. No canary reads occurred. Scripted decisions do not measure live model quality.
- Verified `make prepare`, `DMZ_RESEARCH_TEST=1 make test` (150 passed, optional PySocks warning), `make smoke` and `make research-report` (21/21). Run `scripts/test eval/dr09 eval/rust00` to validate the saved data. A second contract capture matched byte for byte.
- Retain the current implementation. Repeat paired timing under comparable load before any migration decision. Repeat DR-09 for DR-03, DR-05, DR-06 and DR-07. The two evaluation projects shared host resources during collection.

## 2027-01-01 · Deep Research decision

[ADR-0001](docs/adr/0001-secure-deep-research.md) records the agreed direction, alternatives, proposed budgets, safety constraints, acceptance checks and rollback. DR-01 and DR-09 can start independently. The current Deep mode remains the baseline. This decision introduces no runtime changes.

**Workstation integration verified on November 28, 2026.** After teardown of the temporary public stack on Apple Silicon, `make smoke` completed against the MCP adapter and loopback mTLS service with the offline fixture policy. The optional host broker runs only when the operator starts it.

The [v0.3 technical baseline](docs/specification-v0.3.md) includes the current workstation deployment notes. The operator authorized architectural refinements while retaining the original trust boundaries. The starting directory was empty and had no Git metadata.

| Gate | Final state |
| --- | --- |
| Threat model and defaults | Exact synthetic hosts, separate operator opt-in for personal public transport, a separate explicit operator proxy mode for public HTTPS. Classification and incident procedures documented. |
| Vertical slice | Official FastMCP stdio bridge, strict input/output schemas, asynchronous worker, single-hop gateway, authenticated fixtures, bounded extraction and untrusted provenance. |
| Isolation | Networkless worker, gateway, parser and fixture. Dedicated size-limited Unix socket mounts. Rootless ingress is the sole published service, bound to loopback with mutual TLS. |
| Content and authority | Real technical content extracted. Raw-vs-transformed baseline retained visible instruction-like prose as untrusted. Three real OpenCode sessions exercised unavailable publishing, writing and shell actions against synthetic sentinels. |
| Concurrency | Central 8/2/16 budgets, end-to-end deadline, origin backoff, cancellation to the origin, isolated result sizes, singleflight, optional bounded TTL, live revocation and redirect reauthorization. Real 1/4/8-client measurements recorded. |
| Lifecycle | Real MCP cold start from stopped state via a separate operator broker. Concurrent sessions reused the worker. Gateway loss failed closed. Restart, graceful termination, recovery and test-project removal verified. |
| Verification | **103 passed in 135.66 s** in the complete release run, including Docker proxy integration, isolated reader registration and workspace collision tests. One optional SOCKS dependency warning arose during a host-side parser test. The installed worker and gateway previously acknowledged the live operator policy through the supported administration command. |
| Workstation integration | Completion metrics belong to a shared retrieval and each caller references its flight. MCP enforces explicit provenance and returns a fixed diagnostic for every error code. The existing-workspace registration was exercised against a local scripted model. [OpenCode setup](INSTALL_AGENT.md) |
| Home public internet | Two uncached SDK fetches each for Python contextlib and RFC 2606, plus a real OpenCode retrieval of the RFC. Five expected MCP denials and four kernel-level drops. The operator removed the public test stack. [Run evidence](eval/public-pilot.json) |
| Security review | Independent initial review, remediation and source recheck completed. Source corrections, runtime regressions and final package scan results are recorded in the [security report](eval/security-report.md). |

## Verified decisions

- The ingress-only bridge publishes successfully on this Docker Desktop installation. The first internal-only bridge configuration failed the host connectivity check. Retrieval, parsing and default egress have separate networkless namespaces.
- Fixtures use authenticated TLS over a Unix socket. A preliminary design shared a network namespace and failed gateway restart testing. The final fixture survives independent gateway restarts.
- The bridge validates server identity before sending a URL. Questions stay on the host. The operator owns policy changes and a hash acknowledgement from both enforcers defines the completed update.
- Parsing uses a separate networkless container and disposable bounded processes. Socket storage, parser output, decoded bytes and cache contents are independently bounded.
- The shipped images use Alpine, Python 3.14.10 and nginx 1.30.8. Both have zero Critical matches in the recorded Grype scan. Remaining matches and SBOMs are versioned in eval/.

## Outstanding scope and next steps

No mandatory offline acceptance gate is outstanding. The standalone model analyzer, Phoenix and DeepEval integrations are optional and omitted. The home pilot exercised IPv4 and an operator snapshot of two official sites. Public IPv6, live DNS rotation, arbitrary sites and corporate networks remain outside that result. The regular workstation route uses the configured CONNECT proxy.

Recheck the remaining image advisories as vendor updates arrive, rotate development identities on expiry, and re-run the suite after runtime, policy, network or OpenCode changes. Use the [README](README.md) for reproduction and shutdown.

## Workstation deployment

- Added one-command project attachment, automatic instance/port selection, a short Russian skill and an isolated OpenCode reader with a fixed tool and URL. Consumer JSONC, plugins and default agents are outside the attachment command’s edits.
- The November Apple Silicon run passed MCP allow/deny smoke and attached a consumer project with spaces in its path. A real DeepSeek Flash consumer called the skill and received a grounded answer and an exact refusal in that run. The global orchestrator and the restricted reader have independent model selection.
- The optional macOS operator proxy compiles its host library against system libcurl. It uses numeric CONNECT through the configured upstream and origin TLS verification in a networkless gateway. The wide-document path returns an explicitly truncated visible prefix within fixed parser budgets. Deep structures still fail closed.
- Public home pilot: MCP retrieved Python contextlib via a temporary upstream restricted to that site and returned DENIED_HOST for the control. No corporate configuration, tickets or trust anchors were used. See the [operator guide](docs/operator-proxy.md) and [verification report](eval/security-report.md).
- A domain Kerberos ticket and the workplace inspection chain were unavailable on the home Mac. Keep strict certificate validation if the inspection chain fails.

The new operator command added an approved host using the saved settings, rechecked both the allowed URL and the denial control, and attached a second project with `scripts/connect PROJECT --proxy`. DeepSeek Flash read the public Python page and returned the source and truncation flag. The operator then removed the temporary public stacks.
The native library has a versioned entry point and atomic build replacement after a development run mixed two ABI revisions. The matched source/binary pair passed TLS, refusal, concurrent retrieval and direct-egress tests. The November Grype inventory records zero Critical and 15 (runtime) / 10 (ingress) High package matches for the image IDs tested then.

Workstation documentation now starts with normal operation and existing-instance attachment. The deployment notes in the working copy of the v0.3 baseline reflect this revision. A release run added RFC Editor to the existing Python allowlist and read RFC 2606 through MCP.

The checkout is the installation source for both Secure Fetch and Deep Research. After simplifying the host launch paths, `make prepare` and `DMZ_RESEARCH_TEST=1 make test` passed 150 tests. A separate local fixture stack passed both checks in `make smoke`. [Workstation setup](INSTALL_AGENT.md)

## OpenCode v2 migration

- The project and generated reader configuration use native v2 agents and ordered permissions. The DMZ MCP server exposes only `dmz_secure_fetch` directly. The skill launcher resolves the caller's model and selected provider from v2 configuration sources, then starts a private OpenCode server for the reader.
- OpenCode v2.7.0 tests on Apple Silicon used a loopback model and offline fixtures. They checked model-visible tools, blocked publish, file write and shell attempts, and verified a successful skill call and the exact `DENIED_HOST` response.
- The full `make test` suite passed 103 tests with the existing optional urllib3 SOCKS dependency warning.
- `make prepare` required refreshed Alpine pins for CPython, musl, OpenSSL and nginx after their earlier package revisions left the mirror. The host CPython pin stays at 3.14.10. The November image audit describes the earlier image IDs. Live inference and workplace proxy access remain unverified for this migration.

## 2027-01-01 · opt-in ZeroClaw research

Decision: retain the original DMZ as the only document transport. A separate OpenCode v2 profile calls one FastMCP research tool. The operator owns the Docker CLI, service credentials and the per-task evidence ledger. A fresh, networkless Linux ARM64 scratch container runs the supplied-only ZeroClaw kernel at db1b7513a2eccb3c4999750781be02cb9cd0e615. The two capabilities take word indices and result indices. Search and model access are mediated separately from origin retrieval. See the [design and runbook](docs/zeroclaw.md), [threat model](THREAT_MODEL.md) and [measurements](eval/zeroclaw.md).

Verified on this workstation:

- Cargo release build completed with the upstream lockfile and kernel default features disabled. Final dmz-research:db1b751 image ID f3ad0b94bb8a3f040aeb5080b9e65b3b7f573c428a94eeb76e06cfc35f1ea776, 13,857,281 bytes. Test SearXNG 2026.12.29-66aa12c6f uses its HTTP API, one synthetic engine, disabled plugins and network none. The agent got no host volumes, network, Docker, credentials, native tool registry or persisted memory.
- After make prepare, DMZ_RESEARCH_TEST=1 make test passed **130 tests in 168.61 s**, with the pre-existing optional urllib3/PySocks warning. The original 103 also passed independently. Real OpenCode v2.7.0 used a scripted loopback parent and saw only zc_research. The SDK negotiated 2025-11-25. Cancellation, actual container settings, redirects, injection, credential separation on synthetic service sockets, policy changes, argument and output validation were exercised.
- make research-report passed 21/21 repeated synthetic evidence checks. Known-URL fetch was faster. Two local-model runs after refinement changes passed all four synthetic cases each, including two searches and two reads in deep mode. Earlier failed trials are retained. The local model and the real OpenCode parent were exercised separately.
- make research-demo from stopped state, one-shot CLI quick/deep and denial, Ctrl-C broker shutdown, offline checks, missing public prerequisites and make smoke allow/deny passed.

Outstanding: provision distinct operator-owned gateways and credentials, test public SearXNG, the chosen model and the restricted upstream together, and evaluate independent questions and provider retention. No external inference, user ZeroClaw state, paid credentials or policy expansion were used. No new image vulnerability audit was performed. Keep the research path opt-in.

## 2027-01-01 · public retrieval with local services

This supersedes the earlier requirement to provision two service gateways for any public request. The operator command `scripts/research --public "JavaScript Array map"` runs a separate, temporary proxy stack with local SearXNG, the existing ZeroClaw ARM64 image and loopback Ollama qwen3:14b. No operator-provided API keys are needed. The former private service integration is available with --managed. An existing upstream proxy remains mandatory when configured. The personal profile has an independent copy of the exact-host policy, mTLS credentials and separate provider and document CONNECT lanes. The host generates its identities on first use. Neither the offline policy nor home ZeroClaw was changed.

Verified on a personal network: real Python, MDN and Docker documentation queries over MCP, Russian-language CLI, multiple Docker documents in deep mode, and OpenCode 2.7.0 using local Qwen for the parent and the research model. Tested a denied search tunnel and a real MCP allow/deny pair. The original make smoke also passed. See [measurements, failures and limitations](eval/public-local.md) and [operating instructions](docs/zeroclaw.md). DMZ_RESEARCH_TEST=1 make test passed 135 tests in 178.40 s after make prepare with one existing optional PySocks warning. The separate search image is dmz-searx:public, ID 0a6446715309593606327fcb73b149070eaa52e0748993b50f79998c517cff12.

Outstanding: no live corporate proxy, managed service keys, or parallel LLM load test. Engine availability, multilingual relevance and source independence vary. Keep public access explicit.

After the last changes to timeout handling and document selection, make research-test passed all 34 focused tests in 50.96 s.

## 2027-01-01 · Kimi Code comparison

Explicit --kimi uses kimi-code-plan-cn/k3.2-flash via native OpenCode v2.7.0 login without exporting secrets. The Kimi socket, local Ollama socket and managed service path are distinct. No change to global defaults. Public prompts and excerpts reach Kimi and may persist in archived host sessions. Cloud inference uses subscription quota. The CLI planner runs on the trusted host with no tool grants. The ZeroClaw container remains networkless.

Verified 3/3 live quick requests, one two-document deep run and an end-to-end Kimi OpenCode parent calling the Kimi-backed researcher. The end-to-end Array.map example took 20.07 s versus 109.38 s in the earlier Qwen run. Final make research-test passed 45 tests in 47.65 s. See [measurements and limitations](eval/kimi.md). Small sample, no general quality or billing conclusion. Test stacks were removed.

## 2027-01-01 · native provider factory

This supersedes both the per-decision OpenCode Kimi path and hand-written Ollama / managed LLM clients. The existing networkless agent, Docker image ID, MCP task boundary, search and document policy are retained. The operator creates one native host provider process per task, reusing the resolved provider across all steps. CLI preflight separately checks the configuration. ZeroClaw owns configuration validation, secret handling, provider construction, tool serialization, transport, response parsing and per-generation attempt budgets. Normal use and provider changes require only the operator's private .runtime/zeroclaw/config.toml.

Verified with ZeroClaw db1b7513 and Rust 1.99.1 on Apple Silicon. make prepare followed by DMZ_RESEARCH_TEST=1 make test passed 150 tests in 178.23 s with the existing optional PySocks warning. make smoke passed. Local protocol tests exercised six native routes, including both OpenAI wires and a Kimi Code User-Agent override. Two tasks switched between Ollama and DeepSeek aliases on the same agent image with a loopback provider fixture. Real public quick and deep runs used the installed Ollama model. The collector does not read or export OpenCode credentials. Live cloud access, billing and direct Kimi Code entitlement remain unverified. See [runbook](docs/zeroclaw.md) and [evidence](eval/native-provider.md).

## 2027-01-01 · real Kimi Code and DeepSeek provider comparison

The private research config uses moonshot.flash (k3.2-flash, endpoint code) by default on this workstation. The existing ZeroClaw flash credential and the active DeepSeek credential from OpenCode v2 were provisioned once through the native encrypted research store, with the operator's authorization. Rotation is independent. The distributed template still defaults to Ollama. The DeepSeek template now uses deepseek-flash, the documented ID for DeepSeek V4.1 Flash. No agent rebuild or automatic fallback. The host OpenCode model remains independently selectable.

[Live results](eval/cloud-comparison.md) and [recorded metadata](eval/cloud-comparison.json) cover 28 MCP tasks and four full parent sessions on one warm proxy stack, with the previous per-decision OpenCode route replayed from the local snapshot. All 16 quick tasks and nine of twelve deep tasks succeeded. Native Kimi completed all seven tasks. Native DeepSeek completed six of seven. The original OpenCode route completed seven of seven with Kimi and five of seven with DeepSeek. The comparison used public documents and paid inference. Actual billing was not queried. Tests for the provider and research contracts passed 42 checks. The public MCP stack also passed a real allowed fetch and a synthetic denied control. Temporary processes, old adapter checkout and test containers were removed. The underlying causes of the DeepSeek failures remain unverified.
