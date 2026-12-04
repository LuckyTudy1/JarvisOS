# ADR-0004: Claude is the only language model; provider disabled until legitimately connected

- Status: Accepted; amended by [ADR-0008](0008-local-model-for-everyday-questions.md) (4 December 2026):
  a local model now answers everyday questions, and Claude is the only *cloud* model, for big jobs.
## Decision
`ai.providers.claude` (official `anthropic` SDK) is the sole language-model provider. The
provider is disabled until an owner-supplied Claude API credential is stored. Subscription
OAuth tokens are not accepted (Anthropic's terms restrict them to Claude Code and claude.ai).
Model IDs live in `config/models.yaml` and are refreshed from the Models API; aliases such as
`latest:haiku` resolve at runtime. Escalation to Sonnet/Opus happens only on explicit request.
A mock provider exists only under `tests/` and is never loadable by `jarvisd`.
