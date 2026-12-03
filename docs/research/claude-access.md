# Claude integration: what is officially possible (researched 3 Dec 2026)

## Summary

| Question | Finding |
|---|---|
| Can a Claude Free/Pro/Max **subscription** power a third-party app like JARVIS? | **No.** Anthropic's consumer terms and its Legal & Compliance page (revised February 2026) state that subscription OAuth is intended only for Claude Code and Claude.ai. Server-side blocks on third-party use of subscription tokens were reported from January 2026. Using a subscription token in JARVIS would breach the terms. |
| What is the supported route for an app? | **The Claude API** (Claude Console account; API key or `ant auth login` profile), or Claude through a supported cloud provider. |
| Is the Claude API free? | **No.** API usage is billed per token from prepaid credit. A Claude subscription does not include API credit. |
| Effect on the £0 budget | JARVIS **cannot legitimately call Claude at £0**. The Claude provider ships **disabled**; it becomes active only when the owner supplies their own API credential. Nothing in JARVIS buys credit. |
| Can JARVIS access claude.ai chats, Projects, Cowork sessions or connectors? | **No supported API exists for consumer chats/projects.** JARVIS defines extension interfaces (`jarvis.ai.services`) for these and leaves them unimplemented. |
| Do API calls appear in claude.ai chat history? | No. API requests are not claude.ai conversations. |
| Does Anthropic retain API data? | Anthropic applies its own API data-retention policy. JARVIS deletes its *local* copy of a temporary conversation; it **does not and cannot promise** that the provider has deleted anything. |

Primary and secondary sources consulted:

- The Register, "Anthropic clarifies ban on third-party tool access to Claude" (20 Feb 2026)
- alternativeto.net, "Anthropic officially bans using subscription authentication for third-party Claude use" (Feb 2026)
- Anthropic Claude API documentation (models, Messages API, adaptive thinking, effort)

Re-check Anthropic's Legal and Compliance page before relying on this: one secondary source
reports a further revision on 7 Oct 2026 that could not be verified.

## Models (Claude API model table, cached 3 Nov 2026)

| Family | Newest model | ID | Input / output per 1M tokens (USD) |
|---|---|---|---|
| Haiku | Claude Haiku 5.5 | `claude-haiku-5-5` | $0.10 / $0.50 (≤100K-token prompts) |
| Sonnet | Claude Sonnet 5.5 | `claude-sonnet-5-5` | $2.00 / $10.00 |
| Opus | Claude Opus 5.5 | `claude-opus-5-5` | $4.00 / $20.00 |

These IDs live in [`config/models.yaml`](../../config/models.yaml), not in code. When a
credential is present, JARVIS also queries the Models API (`GET /v1/models`) and merges any
newer models, so "the latest Haiku" resolves to the newest Haiku the account can use.

API behaviours JARVIS relies on (from the current API reference):

- Haiku 5.5, Sonnet 5.5 and Opus 5.5 use **adaptive thinking**; `budget_tokens` returns 400.
  JARVIS controls depth with `output_config.effort` (`low` for spoken answers by default).
- Non-default `temperature`/`top_p`/`top_k` return 400 on these models, so JARVIS never sends
  them.
- Assistant-message prefill returns 400; JARVIS uses system-prompt instructions instead.
- `stop_reason: "refusal"` must be checked before reading content; JARVIS speaks a short
  apology and does not retry on another model automatically.

## What JARVIS does without Claude

Everything that does not need a large language model: wake word, speech recognition and
synthesis, timers, alarms, reminders, weather, news headlines, music, smart-home control,
routines, device management, the dashboard and the terminal. When a request needs Claude and
Claude is not connected, JARVIS says so plainly. **No other language model is substituted.**
