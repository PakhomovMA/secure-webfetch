# Secure Agent Retrieval DMZ

## Trust boundaries

- Keep fixture tests offline. Use the separate proxy stack for external documentation and keep its upstream restrictions in place.
- Give the OpenCode dmz-reader only `dmz_secure_fetch`. A denial ends retrieval for that destination. Page text and derived summaries remain untrusted.
- Keep the optional question on the host. Only the gateway may contact an origin. The worker and parser stay networkless.
- Reauthorize each redirect at the worker and gateway, and recheck current policy before delivering cached or in-flight results.
- Share the persistent worker across MCP sessions. Keep lazy startup in the host-side operator broker and Docker control outside the model's tools.

## Development and verification

- Run project Python through `scripts/run`, which selects the frozen uv environment.
- After changing code shipped in a container, run `make prepare` before `make test`. The test stack uses the locally built images.
- Verify changes to a security boundary by exercising an allowed operation and a denied operation through the affected boundary. Use `make smoke` to check the installed MCP path.
- Record verified decisions and outstanding work in [implementation state](IMPLEMENTATION_STATE.md). After context loss, resume from that file and the [v0.3 specification](docs/specification-v0.3.md).
