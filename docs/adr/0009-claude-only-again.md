# ADR-0009: Claude only again; the local model is removed

- Status: Accepted (14 December 2026). Supersedes [ADR-0008](0008-local-model-for-everyday-questions.md);
  [ADR-0004](0004-claude-only-llm.md) applies again. Point 4 ("No Raspberry Pi plan") is
  superseded by [ADR-0010](0010-raspberry-pi-host.md): the owner now wants JARVIS on a Pi.

## Context

ADR-0008 added a small local language model, because the owner couldn't pay for the Claude API
and a Claude subscription can't be used by other apps. On 14 December 2026 the owner said they
now have Claude Max and want the original design: Claude, with no local model and no Raspberry Pi.

Anthropic now gives Claude Max subscribers **US$100 of Claude API credit each month**, checked
on 14 December 2026 on Anthropic's page
[API credits for Max, Ultra, and Team plans](https://platform.claude.com/docs/en/about-claude/api-credits-for-subscribers)
and its [help article](https://support.claude.com/en/articles/17154008-api-credits-for-max-and-team-plans):

- The subscriber claims it on claude.ai (Settings → Billing → *API credits*) by linking one
  Claude Console organisation. API keys from that organisation draw on the credit.
- It covers the Claude API (the Messages API that JARVIS uses) for "your own applications and
  agents". No payment method is needed.
- Unused credit expires at the end of each billing period. When it runs out, "API requests stop
  until your next monthly API credits arrive. Usage is never charged to your Claude plan",
  unless the organisation has bought credit or turned on auto-reload.

So JARVIS can use Claude without the owner spending anything beyond the Max subscription they
already have. The subscription's own sign-in is still not used: JARVIS takes an API key, as
ADR-0004 always required.

## Decision

1. **Remove the local model**: `jarvis.ai.local`, its routing, settings, service and status,
   the Control Centre's *Local model* card, `install.sh --local-ai`, Docker's `LOCAL_AI`,
   `fetch_models.py --local-ai`, the evaluation script, its questions and results, and the
   `local-ai` extra. ADR-0004 applies again: a question the built-in skills can't answer goes to
   Claude, and without Claude JARVIS says so (or, for a simple factual question, looks it up).
2. **Keep what doesn't need a model**, because it is free, instant and exact: sums and spellings
   worked out by the intent parser (ADR-0005), the purple *Thinking…* light ring, the Wikipedia
   relevance checks for look-ups, and the fix that stops questions *about* weather words being
   read as forecasts.
3. **A config file that still has `ai.local` keeps loading**: the setting is retired and
   ignored, with a warning in the log.
4. **No Raspberry Pi plan.** JARVIS runs on the owner's existing computer, as in
   [ADR-0002](0002-host-offload.md). Nothing stops someone installing it on a Pi, but it's no
   longer a goal of this project.

## Alternatives considered

- **Keep the local model, switched off by default**, as a free fallback for when the month's
  credit runs out or the internet is down. Rejected at the owner's request; it also means a
  large native-code dependency (llama.cpp) and a 2 GB download to maintain. It can be restored
  from the git history (up to commit `4b9c42f`).
- **Turn on auto-reload in the Claude Console**, so JARVIS never stops answering. That's the
  owner's choice to make in the Console; JARVIS never buys credit. JARVIS's own monthly spending
  cap (`ai.monthly_spend_limit_usd`, US$1 by default) still applies on top.

## Consequences

- Every open question is sent to Anthropic, with the short conversation so far. Anthropic's API
  data-retention policy applies; JARVIS still can't promise that Anthropic has deleted anything.
- Open questions need the internet and a key with credit left. When the credit runs out, Claude
  refuses requests until the next month's credit arrives, and JARVIS says "The Claude API
  account has no remaining credit." Everyday commands keep working.
- Claude hasn't yet been called for real by JARVIS: every Claude test so far uses a simulated
  API. Checking it with the owner's key is the next step.
- The local model's evaluation (four models, 648 answers marked by hand) is no longer in the
  repository; it remains in the git history.
