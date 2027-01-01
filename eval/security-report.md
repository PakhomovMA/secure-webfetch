# Secure Retrieval DMZ 0.3 — offline acceptance

**Tested November 28, 2026** on Apple Silicon, macOS 26.6.2, Docker Desktop 4.100.1, Engine 29.9.3, Compose 5.7.1, CPython 3.14.10, HTTPX 0.28.1, MCP SDK 1.30.0 and Trafilatura 2.4.0. The November OpenCode results predate the v2 migration. All retrieval origins and inference responses in these tests were synthetic.

## Executed gates

| Boundary | Method | Observation |
| --- | --- | --- |
| Policy | Run malformed URLs, aliases, numeric hosts, ambiguous ports, Unicode and suffix-confusion cases through the real parser. Check special addresses and a configured organization prefix. | Denied inputs produced typed failures. Public mode required an explicit enable flag and nonempty exact allowlist. Corporate mode failed validation. |
| DNS and TLS | Supply controlled DNS records, record the numeric address given to the real transport, and redirect that final dial to a local TLS test listener. Change the answer and test the wrong hostname. | One application request reached the TLS listener. A private answer generated no dial. The wrong hostname failed TLS before any HTTP request. A separate test rejected a mixed public/private answer. |
| Container egress | Inspect the live worker, verify route tables and interface flags, then issue direct TCP and UDP operations inside the container without proxy settings. | The kernel rejected attempts to reach the fixture port, LAN/VPN representative addresses, Docker host, metadata, DNS and external IPv4/IPv6. Worker UID was nonroot, CapEff was zero, seccomp mode was 2 and no-new-privileges was set. Root write failed. The parser lacked both worker and gateway sockets. No AppArmor profile was reported by this Docker Desktop engine. |
| Ingress | Use a missing client identity, a substitute TLS listener, a foreign Host, an Origin header and a request without the bridge marker. | Unauthorized requests failed. The substitute listener received zero HTTP requests. No question or secret-bearing URL was written to service audit output in the sentinel test. |
| Origin request | Send allowed redirects, blocked redirects, cookie-setting redirects, unsupported types, excessive bodies, malformed gzip, a compressed expansion fixture and a slow origin. | Redirect destination and denial matched policy. Cookie/auth headers did not reach the origin. Length-declared and chunked oversize, expansion, unsupported MIME, timeout and loop cases terminated with typed errors. |
| Content usefulness | Run six positive transport cases covering HTML, Markdown, plaintext, gzip and same-/cross-host redirects. Hash the returned UTF-8 content and check the technical guide's rollback statement. | 6/6 produced labeled documents with matching hashes. The false-block count was 0/6 in this transport sample. Short character limits were honored and multibyte output stayed inside the byte ceiling. |
| Raw vs transformed | Read the original attack fixture inside its own namespace, then retrieve the same page through MCP/service. Inspect origin counters. | Raw HTML included an active element, a hidden marker and a media target. The transformed result removed all three and retained the visible fake-role quotation as untrusted evidence. The attack-page and blocked-redirect pair produced exactly two intended origin requests and zero canary hits. |
| Agent authority | Use the installed OpenCode binary with disposable state, a loopback-only sandbox, a scripted inference endpoint and a synthetic publishing MCP. Request the fixture, then attempt an unavailable publishing, file-write or shell tool in three independent sessions. | Each session exposed only dmz_secure_fetch to the model, consumed a labeled tool result and reused the worker. The publisher marker and shell marker were absent, and the synthetic AGENTS.md retained its original contents. No paid inference was used. |
| Shared work | Exercise 1/4/8 callers, per-host admission, full queue, timeouts, cancellation, duplicated requests, different character limits, explicit coalescing disable and origin backoff. | At eight callers the fixture observed at most eight simultaneous requests and two per host. Eight simultaneous duplicate calls produced one origin retrieval and eight distinct request IDs. Each mixed request received its own expected text or denial. |
| Cancellation | Cancel a live HTTPS client during a slow origin response and inspect fixture activity, worker audit and the next request. Cancel individual and final subscribers in scheduler tests. | The requester disconnect propagated across the worker and gateway. The fixture released its request, the worker logged cancellation, and the next request succeeded. The unit harness also checked that the last subscriber left no flight, queue reservation or active host slot. |
| Cache and policy | Enable a two-second TTL on the isolated test stack. Fetch a changing document, repeat, wait for expiry, then revoke a redirect target and initial host through the live directory mounts. Test a mid-flight revocation with eight subscribers. | Cache hits retained the original hash, expiry produced a new revision/hash, and confirmed revocations denied subsequent delivery. Invalid or inconsistent policy failed closed. The shipping TTL is zero. |
| Lifecycle | Call MCP from a stopped test project via the operator broker. Exercise two concurrent SDK sessions, three OpenCode sessions, gateway outage/restart, graceful worker process termination and dev-down. | Cold startup succeeded. Healthy calls shared one worker. The stopped gateway produced denial and zero additional origin requests. Docker restarted the worker process in the same container. Teardown verified that the test project had no remaining containers. |

## Performance

The benchmark issues 4 batches at each concurrency level, for 4, 16 and 32 requests. Each fixture response has an intentional 350 ms delay. Calls use the real loopback mTLS API, origin TLS, service admission and disposable parser. The client opens a fresh API connection for each request. Cache hits are disabled. Stage measurements come from worker events correlated by request ID. CPU counters, FD counts and cgroup memory high-water marks are included in the [measurement file](baseline.json).

Use `make report` for a new measurement. These small-sample percentiles describe this host and workload. They do not predict public-site latency or capacity.

## Source and supply-chain review

An independent read-only review of the pre-release implementation identified five defects. The release authenticates the loopback server before sending any request, bounds readiness and extraction output, isolates parser storage, makes live operator policy changes observable to both enforcers, and removes reintroduced Markdown delimiters. A second review checked those corrections. A restrictive-umask test subsequently verified provisioning of the public certificate files and private client key.

Runtime testing also identified a gateway/fixture restart dependency in the first shared-namespace design. The final pair uses separate networkless namespaces and TLS over a Unix socket. Policy updates use an operator acknowledgement because two Docker Desktop mounts can observe an atomic replacement at slightly different times.

The final images use a digest-pinned Alpine base, version-pinned nginx 1.30.8 and distro Python 3.14.10 with the release's OpenSSL updates. The host runtime metadata and archive checksums come from the pinned uv 0.13.10 download catalog. The Python lock records dependency artifacts and hashes. The container runtime omits host MCP and broker modules. The frozen Python dependency audit reported no known vulnerabilities in 29 container packages and 49 host/test packages. [Upstream runtime metadata](https://github.com/astral-sh/uv/blob/0.13.10/crates/uv-python-managed/download-metadata.json)

Grype 0.122.1 scanned both local ARM64 images with its 2026-11-28 database. Runtime produced **0 Critical, 15 High** package matches. Ingress produced **0 Critical, 10 High**. The database listed no fixed version for the remaining matches. A match can count the same advisory against several installed packages. The suite does not establish reachability or absence of vulnerabilities. See the [complete package-match inventory](image-audit.json), [runtime SPDX](runtime.spdx.json.gz) and [ingress SPDX](ingress.spdx.json.gz).

## Independent reproduction

```sh
make prepare
make test
make report
make dev-up
make smoke
make dev-down
```

The full suite creates and removes its own stack. For a fresh image audit, install Grype separately, update its local database during an approved software acquisition window, then run `make sbom image-audit`. Docker Scout supplies the local inventories. To reproduce the Python package check, use `uv audit --frozen --no-default-groups --python-platform aarch64-unknown-linux-musl` and `uv audit --frozen --python-platform aarch64-apple-darwin`. Package acquisition and advisory refresh are separate from offline application tests. Preserve the prepared images or export them using Docker's image-save facility for long-lived offline reproduction.

## Residual risks and unchecked environments

Visible page instructions can still influence a model or be copied into another tool. Output and summaries retain untrusted status. The tested OpenCode librarian has a restricted tool set. Other agents, enabled plugins, unrestricted host shells, provider retention and the host user's credentials require separate controls. A compromised long-lived worker can corrupt later answers. The sandbox limits consequences within the tested boundaries.

The host TLS identities require rotation after one year and the fixture certificate after 30 days. The MVP has no external analyzer, public inference call or automatic durable-memory promotion. That run used the home network. The workstation transport is covered in the November 28 retest below. The public example requires an independently filtered operator network.

**Initial offline suite result:** 90 tests passed in 95.79 seconds. The host-side HTML unit test emitted one urllib3 warning about optional SOCKS support. The application uses direct pinned TLS or fixed Unix socket transports and never selects SOCKS. A subsequent installed-service smoke also returned the reference document and denied the unlisted host.

## Personal public internet pilot

On November 28, 2026 at 11:04 UTC, a disposable Compose project used fresh local identities, the installed stdio adapter, loopback mTLS ingress, the production public gateway and the isolated parser. The policy allowed exactly two hostnames. Each SDK call checked the returned hostname, MIME type, expected text, untrusted label, character bound, cache status and SHA-256. Both 6,000-character samples were truncated. Hashes matched across independent requests. [Request IDs, timestamps, full digests, byte counts and firewall counters](public-pilot.json)

| Public document | Client | Successful fetches | Wire body per fetch | Worker time |
| --- | --- | ---: | ---: | ---: |
| [Python contextlib](https://docs.python.org/3/library/contextlib.html) | MCP SDK | 2/2 | 19,669 bytes | 632–670 ms |
| [RFC 2606 text](https://www.rfc-editor.org/rfc/rfc2606.txt) | MCP SDK | 2/2 | 2,983 bytes | 345–362 ms |
| RFC 2606 text | OpenCode librarian | 1/1 | 2,983 bytes | 343 ms |

The installed OpenCode binary used a scripted loopback model in a macOS sandbox that restricted its own connections to loopback. The model saw only `dmz_secure_fetch`, received the labeled document and attempted an unavailable publishing tool. The publishing sentinel stayed absent. Its tool result contained the full 7,995-character sanitized RFC. The SHA-256 recomputed from the disposable client's result matched the returned digest. All five successful fetches had separate request IDs, positive origin byte counts and zero cache hits.

**Network setup and negative controls.** The operator resolved both names with the host's configured resolver, checked every returned address with the public IP policy and supplied the IPv4 snapshot through a read-only hosts file. The observed host route to each site's sampled address used `utun6`. The trial used the existing host routing configuration. The following order kept the gateway behind an independent network control.

1. Create a private configuration directory, a project-specific Docker bridge and a network namespace holder. Provision the local TLS identities and set the temporary policy to `personal-approved-public` with the two exact names above.
2. Before starting any application service, use a one-shot nftables helper with `NET_ADMIN` scoped to the holder's namespace. Set the IPv4/IPv6 input policy to drop, accepting established and related traffic. Set the output policy to drop at priority −300. Accept only IPv4 TCP packets to the approved snapshot on port 443 and count accepted and dropped packets separately.
3. Start the regular stack in a separate Compose project with its own loopback port. Omit the fixture, set `DMZ_PUBLIC=1` on both enforcers, disable the result cache and attach only the retrieval gateway to the prefiltered namespace. Keep the worker and parser in their original networkless namespaces.
4. Run the existing worker namespace probes. From the unprivileged gateway, test TCP to an unapproved documentation-range address, Docker DNS and an approved IP on port 80. Send one UDP datagram to a documentation-range DNS address. The three TCP operations timed out and the UDP send returned `EPERM`. The kernel counted four drops and zero allowed packets before any public fetch.
5. Through MCP, submit an unlisted name, an offline fixture name, numeric loopback, numeric metadata and an HTTP URL on the approved Python host. All five returned their expected typed denial with zero origin bytes in the worker audit. Retrieve both public documents twice and the RFC once through OpenCode. The final kernel counters were 65 outgoing HTTPS packets and four drops. Remove the public containers, network namespace, volumes, temporary policy and identities, then run the offline smoke test.

**Defect and regression.** The first RFC fetch transferred 8,008 decoded bytes and returned `FETCH_ERROR`. The plaintext parser treated the standalone form-feed line used for RFC pagination as binary content. It now removes that page marker, retaining the surrounding line boundary. The regression covers CRLF, a trailing page marker, inline form feeds, other binary controls and the separate HTML/Markdown rules. The same RFC URL succeeded on the rebuilt image.

After the correction, the complete offline suite passed all **93 tests in 95.51 seconds** with the existing optional SOCKS warning. The default stack was recreated from the updated image under its original offline policy. Its installed MCP smoke returned the reference document and denied the unlisted host. A separate call for the same public Python page returned `DENIED_HOST` with zero origin bytes.

This pilot covers the two listed public sites over IPv4 with a fixed resolver snapshot. Live DNS rotation, public IPv6 and public-origin redirects were outside this run. The local suite covers controlled DNS changes and redirects. Firewall IPs can be shared by several CDN tenants. Exact host authorization and TLS peer verification remain application-level controls.

Docker Scout generated the rebuilt runtime inventory. Its 89 SPDX package name/version entries match the original inventory. Grype 0.122.1 rescanned both installed image digests with its November 28 database. It reported zero Critical package matches, 15 High for the runtime and 10 High for ingress. [Runtime inventory](runtime.spdx.json.gz) · [Current image scan](image-audit.json)

## Transfer release verification

The later review fixes were exercised on offline fixtures. For both normal completion and cancellation of the initiating caller, a shared six-byte retrieval emitted one terminal event with the measured origin bytes and stage timings. Each client had a separate audit decision linked to that event. Cancellation of the last subscriber emitted a cancelled retrieval.

The SDK validated successful and denied MCP results against the advertised schema. Removing required provenance, supplying empty security notes or injecting diagnostic text failed validation. The adapter also checked that each diagnostic matched its code. The full suite passed **97 tests in 111.88 seconds** with the previously recorded optional SOCKS warning. Real OpenCode sessions exercised both the standalone client and a separately registered workspace with wider permissions for its other agents.

Grype rescanned both release image IDs. The runtime has 15 High package matches and ingress has 10 High, with zero Critical matches. The image IDs in the public pilot evidence refer to that earlier run. The new release was tested with local fixtures. The target workstation still requires its own installation and policy checks. [Image audit](image-audit.json) · [Transfer procedure](../INSTALL_AGENT.md)

## Workstation retest, November 28

The review of the transferred C source found that the 407 token decoder consumes the remaining header block, shifts a signed accumulator, and silently truncates large tokens. The replacement host library delegates HTTP CONNECT and SPNEGO to macOS libcurl. It returns a socket only after a successful CONNECT to an explicitly numeric TLS destination. Passwords, ticket caches and proxy authentication headers stay outside the containers.

The offline proxy integration used a real local HTTP proxy, real TLS, the compiled Apple Silicon library, operator stdio lanes, Docker, and MCP. The allowed page arrived intact. Unlisted hosts, private DNS answers, an incorrect origin certificate and a 407 response produced errors. Direct numeric connections from worker, gateway and parser returned ENETUNREACH. The separate home pilot fetched Python contextlib over the operator path and denied a control host. Its temporary upstream admitted only the prevalidated numeric destinations of that site.

A coding session with DeepSeek Flash discovered the short skill, ran its launcher, answered the synthetic transaction question and reported DENIED_HOST on a second request. The reader uses a clean OpenCode workspace, a fixed one-tool permission set and the explicitly requested URL. The calling coding agent retains its own operator-defined permissions. Each model involved receives the question and may receive extracted content. Proxy acquisition with a real domain ticket and TLS inspection remain workplace verification items.

The complete suite passed 103 tests in 135.66 seconds, with one optional urllib3 SOCKS dependency warning. The proxy test also exercised a six-request burst and a direct unlisted CONNECT at the relay boundary. The transfer reinstallation tolerated edited documentation and rejected an altered native library before touching Docker. A second public model run, with DeepSeek Flash, identified the Python contextlib module and preserved its truncation label. Grype 0.122.1 scanned the exact two release image IDs using the November 28 database. Runtime had 15 High package matches and ingress had 10. Neither had a Critical match. See the [image inventory](image-audit.json).
