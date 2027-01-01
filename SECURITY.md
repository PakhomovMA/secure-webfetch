# Security scope

For the optional research path include the tool registry, pending-call binding, topic and result schemas, provider sockets, Docker launch arguments, task budgets, cancellation and policy recheck. Stop the foreground research broker with Ctrl-C before service teardown. Rotate the two service credentials separately after suspected exposure. See [operator procedures](docs/zeroclaw.md).

Review the URL parser, policy reload, connection authorization, TLS identity, body limits, redirect transitions, parser disposal, scheduling, cache delivery, ingress, broker and runtime permissions. Raw pages and error diagnostics must never grant authority. Keep authentication material, attacker-controlled strings and page contents out of audit logs. Exercise security tests only on synthetic local endpoints. Report suspected issues privately to the operator with the affected component, expected control and observed behavior.

During an incident stop the operator broker and any proxy instance with `scripts/proxy down`, then run `make dev-down`, retain redacted logs according to local policy and revalidate before restart.
