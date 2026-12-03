# ADR-0004: Claude is the only language model; provider disabled until legitimately connected

- Status: Accepted
## Decision
`ai.providers.claude` (official `anthropic` SDK) is the sole language-model provider. The
provider is disabled until an owner-supplied Claude API credential is stored. Subscription
OAuth tokens are not accepted (Anthropic's terms restrict them to Claude Code and claude.ai).
Model IDs live in `config/models.yaml` and are refreshed from the Models API; aliases such as
`latest:haiku` resolve at runtime. Escalation to Sonnet/Opus happens only on explicit request.
A mock provider exists only under `tests/` and is never loadable by `jarvisd`.
