# Security policy

## Reporting a vulnerability

Please **do not** open a public issue for security problems. Email **contact@kotan.ai** with:

- a description of the issue and its impact,
- steps to reproduce, or a proof of concept,
- the version or commit you tested.

We aim to acknowledge reports within 5 working days and to keep you informed while we fix the issue.
We are happy to credit you in the release notes unless you prefer otherwise.

## Scope and known limitations

KOTAN.ai is currently a **demo**, and some of its limits are by design. They are documented and are not
vulnerabilities in themselves:

- **Demo mode** (`YI_DEMO_MODE=true`, the default) maps every request without an API key to one shared
  tenant. It is not authentication.
- The optional site password (`KOTAN_DEMO_PASSWORD`) is a single shared password for keeping a public
  demo link private. It is not per-user authentication, and every signed-in visitor shares one
  workspace.
- Storage is local SQLite and Parquet, without encryption at rest.

Do not deploy KOTAN.ai with real customer data on a shared or public server without adding real
authentication and per-user workspaces. See
[docs/architecture.md](docs/architecture.md#path-to-production).

Reports that bypass these mechanisms beyond their stated purpose are still welcome, for example
reading another tenant's data when API keys are configured, path traversal, or cross-site scripting.
