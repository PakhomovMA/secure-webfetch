# Architecture and enforcement

The optional [research architecture](zeroclaw.md) adds an independent OpenCode profile, host broker and disposable ZeroClaw kernel above this API. Both paths use the same persistent worker and the gateway described below. The operator selects one profile. The original reader never receives the research tool.

```mermaid
flowchart LR
    A[Restricted OpenCode librarian] -->|stdio MCP| B[Host bridge]
    B -->|mutual TLS on host loopback| I[nginx ingress]
    I -->|API Unix socket| W[Persistent networkless worker]
    W -->|single-hop Unix socket| G[Networkless gateway]
    G -->|TLS over origin Unix socket| F[Synthetic fixture]
    W -->|bounded bytes over parser Unix socket| P[Networkless parser]
    P -->|fixed stdin and stdout| X[Disposable extraction process]
    B -. fixed readiness signal .-> H[Optional operator broker]
    H -. bounded Compose startup .-> I
```

The worker validates the request and enforces aggregate budgets. For each hop the gateway independently authorizes the URL against the same operator policy. In fixture mode it maps the canonical host to one private origin socket and authenticates the requested name using a fixture-only certificate. It sets the HTTP Host itself and accepts no supplied transport settings. The gateway returns decoded bytes or one validated redirect to the worker. The worker reacquires the destination budget for a redirect and repeats policy checks before delivering a result.

The personal-public implementation rejects all numeric URL hosts, validates every resolved address including mixed IPv4/IPv6 answers, then dials a selected numeric address. HTTP Host and TLS SNI remain the original name. Each hop gets a fresh TLS client, so DNS authorization, cookies and pooled sessions cannot cross hops. The worker pools connections on its private gateway and parser sockets. Microsoft's Python AntiSSRF integration targets requests sessions. The implementation uses explicit HTTPX dial pinning and tests what address the HTTP backend receives. [Microsoft AntiSSRF Python](https://github.com/microsoft/AntiSSRF/blob/main/python/README.md) · [HTTPX transports](https://www.python-httpx.org/advanced/transports/)

Each container runs as UID/GID 65532. Root filesystems are read-only. All capabilities are dropped. The stack sets no-new-privileges, uses Docker's default seccomp, and limits CPU, memory, PIDs, file descriptors and temporary storage. Socket volumes use 128 KiB tmpfs mounts. A producer has the writable end of each socket directory. Its callers mount that directory read-only. The parser has neither the worker API socket nor the gateway socket. Docker access belongs to the operator broker and optional operator proxy process. Default Docker Desktop may expose dormant tunnel devices. Tests inspect their flags and route tables and require the kernel to reject direct connections. [Docker network isolation](https://docs.docker.com/engine/network/drivers/none/) · [Docker Desktop networking](https://docs.docker.com/desktop/features/networking/)

Only ingress joins a dedicated bridge with masquerading disabled and a port bound to 127.0.0.1. Its external listener uses TLS 1.3 and client certificate verification, and rejects foreign Host and Origin headers. Its internal health port is bound to container loopback. The other four services have separate networkless namespaces. The gateway authenticates the fixture on readiness. The worker verifies gateway policy identity and parser liveness. A gateway, policy or parser outage fails closed.

The parser accepts supported UTF-8 text and rejects malformed UTF-8, binary controls and deeply nested HTML. At 50,000 HTML elements it stops ingestion and may return a marked excerpt from already closed visible blocks. It removes active elements, forms, attributes, inline styles and explicitly hidden elements, then uses Trafilatura for readable text. CPU limits, a bounded input/output pipe, a wall deadline and process reaping contain each extraction. CSS computed visibility, prose meaning and factual correctness remain outside those guarantees. [Trafilatura extraction](https://trafilatura.readthedocs.io/en/latest/corefunctions.html)

The worker admits work against global and destination limits without consuming an active slot while waiting for a busy host. A 429/503 causes a short origin-specific backoff. Identical inflight requests share only when canonical URL, policy bytes, transform version and requested length match. Each subscriber retains its own deadline and ID. The last cancellation tears down the shared operation. The optional cache contains sanitized documents and expires entries in memory. Delivery checks both the current policy version and every recorded destination. Positive results carry the original fetch time even on a cache hit.

The FastMCP stdio adapter validates the strict schema, fixes its network endpoint and revalidates the response. The OpenCode v2 reader denies all actions and grants only `dmz_secure_fetch`. Code Mode is disabled for the DMZ server so the model calls the tool directly. The secure-research skill launches the reader on a private server and the tests check discovery, model-visible tools and policy denials. Other MCP clients can use the same contract and require their own tool-permission tests. [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) · [OpenCode MCP servers](https://opencode.ai/docs/mcp-servers/) · [OpenCode skills](https://opencode.ai/docs/skills/)

## Audit events

Worker logs distinguish request completion (`event=request`) from origin work (`event=retrieval`). Each subscriber keeps its own request ID, decision and end-to-end latency. Subscribers to the same retrieval reference one `flight_id`. Sum wire and decoded bytes from the single terminal retrieval event per flight. It also records measured queue, network and extraction time even if the initiating caller has disconnected. Cache hits and requests denied before scheduling have no new flight.

## Optional public transport

The shipped policy lists fixture hosts only. The personal overlay example requires a separately provisioned and filtered `retrieval-dmz-approved-egress` Docker network, explicit public-mode flags at both enforcers, and a reviewed policy containing exact public hosts. Model input cannot select a mode. Operators must enforce LAN, VPN and company-owned ranges upstream, including globally routed company prefixes, and list additional denied networks in policy. Standard Docker bridge NAT alone cannot provide those guarantees.

On November 28, 2026, a separate home test stack retrieved official Python and RFC Editor documents through the public connector. A disposable gateway network namespace admitted only TCP/443 to a validated DNS snapshot for those names. The operator installed the kernel filter before starting the gateway. Both the gateway and the worker retained zero Linux capabilities. The operator removed the public stack after testing. See the [observed requests and scope](../eval/security-report.md#personal-public-internet-pilot).

## Operator HTTP proxy transport

The optional macOS overlay keeps the gateway networkless. Four operator-initiated Docker stdio lanes share one private loopback accept queue. The operator relay reads CONNECT for an exact approved host and port 443, validates all DNS answers and supplies only the selected numeric address to the fixed upstream proxy. System libcurl handles Negotiate using the host login. Only tunnel bytes cross back into the gateway, where TLS authenticates the requested DNS name. The operator may explicitly supply trust anchors for TLS inspection. [Setup and limits](operator-proxy.md)

## Rotation and failure recovery

Client/server identities expire after one year. Stop the broker and stack, preserve the reviewed policy and provision a new private identity directory with `DMZ_CONFIG_DIR`. Recreate ingress and reconnect clients to that same directory. The ephemeral fixture certificate lasts 30 days and rotates when the fixture restarts. A failed fixture TLS probe makes readiness fail. Restart the fixture to renew its certificate. Health checks identify a failed dependency. Docker's restart policy restarts exited services. An unhealthy live service can be rejected by the broker until the operator corrects its policy or dependency.
