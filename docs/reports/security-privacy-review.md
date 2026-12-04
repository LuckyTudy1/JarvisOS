# Security and privacy review

| | |
|---|---|
| Version reviewed | JARVIS OS 0.1.0, branch head of 3 December 2026 |
| Reviewed by | The development process itself. This is **not** an independent audit or penetration test. |
| Method | Requirement-by-requirement code review against the project brief (section 28 and the safety rules), automated tests, static analysis, dependency audits, a browser test of the Control Centre, and an HTTPS test with a real server process |
| Not covered | Real Echo Dot hardware and its firmware, a real Claude API key, fuzzing, a penetration test, other people's review |
| Addendum | 4 December 2026: the optional local AI model ([ADR-0008](../adr/0008-local-model-for-everyday-questions.md)), reviewed below under [The local AI model](#the-local-ai-model) |

Short version: the controls the brief asks for are implemented, and each one has an automated test. Fifteen problems turned up during the final hardening phase; all are fixed and tested (see [Problems found and fixed](#problems-found-and-fixed)). Some risks remain by design or need future work. They are listed plainly in [Residual risks](#residual-risks), and the most important are these:

- the Control Centre uses plain HTTP unless you add a certificate;
- plugins run inside JARVIS, not in a sandbox;
- anyone near a microphone can use the voice-level features;
- a backup contains the key to the stored credentials.

## What is being protected, and from whom

JARVIS runs on one always-on computer at home (the "JARVIS host"). Microphones and speakers (Echo Dots running EchoMuse, or `jarvis-device` on any Linux machine) and a companion app on desktop computers connect to it over the home network. It reaches the internet only for the services a request needs.

| Asset | Why it matters |
|---|---|
| Account credentials (Anthropic key, email app password, OAuth tokens, Home Assistant token, Spotify) | Misuse costs money or exposes private accounts |
| Calendar and email content | Private to whoever linked the account |
| What was said to JARVIS and what it replied | Can include read-aloud calendar or email summaries |
| Control of lights, plugs, computers | Physical effects in the home |
| JARVIS itself (settings, users, updates, plugins) | Whoever controls it controls everything above |

| Who might attack, or make a mistake | Example |
|---|---|
| Someone else on the home network | A visitor on the Wi-Fi, a compromised smart TV |
| A household member going beyond their role | A teenager reading a parent's email |
| Anyone within earshot of a microphone | A visitor saying "Jarvis, read my email" |
| Content JARVIS reads (web pages, emails, news, plugin output) | Hidden text telling Claude to send an email |
| A website open in the owner's browser | A page trying to call the JARVIS API with the owner's session |
| Someone with a copy of the disk or a backup | A thief, an old SD card |
| A tampered update or plugin | A modified release served from a compromised source |

## Controls required by the brief

Tests are in `tests/`; the browser test is `frontend/e2e/smoke.mjs`.

| Requirement | How JARVIS meets it | Evidence |
|---|---|---|
| Secure authentication | Passwords hashed with scrypt; minimum length and character rules. Session tokens are random, stored only as hashes, sent in an HttpOnly, SameSite=Strict cookie (also Secure when HTTPS is on). First-run setup from another computer needs a one-time code printed in the service log. | `test_password_hashing`, `test_weak_password_rejected`, `test_setup_requires_code_and_happens_once`, `test_login_and_permissions`, `test_https_control_centre_and_wss_device` |
| Role-based permissions | Five roles (owner, admin, member, child, guest) plus a limited "voice" role for anyone speaking to a device. Every API route, terminal command, skill and Claude tool checks a named permission. | `test_rbac`, `test_endpoints_require_auth`, `test_login_and_permissions`, `test_voice_principal_cannot_read_private_data` |
| Encrypted credential storage | Credentials are stored in `secrets.enc`, encrypted with Fernet (AES-128-CBC plus HMAC-SHA256). The key is in `secret.key`, mode 0600. The API returns credential names, never values. | `test_secret_store_encrypts_and_restricts_permissions`, `test_secret_store_wrong_key_fails_closed`, `test_secrets_api_never_returns_values` |
| Secure account linking | Google, Microsoft and Spotify use OAuth 2 with PKCE (S256) and a one-time `state`, through the owner's own app registration. No consumer web interface is automated and no password is asked for by voice. | `test_oauth_pkce_flow_and_refresh` |
| Local network access controls | The API, WebSocket and device links accept only loopback and private address ranges by default (`server.allow_networks`). The docs advise against port forwarding. | `test_public_clients_are_refused` |
| Rate limiting | Per-client API limit (20 requests/s by default). Sign-in limited to 5 attempts a minute with lockout. Failed PIN entries are throttled. | `test_rate_limiter`, `test_login_lockout` |
| Session expiry | Sessions expire after 12 hours (configurable) and are purged hourly. Disabled users' sessions stop working at once. | `test_login_and_permissions` |
| Audit logging | Configuration changes, user changes, credential changes, approvals, exports, deletions, device approvals and failed re-authentication are recorded with user, result and address. | `test_config_patch_and_audit` |
| Sensitive log redaction | Log lines, the dashboard's log view and exports pass through a redactor. It masks keys named like `password`, `token`, `pin` or `secret`, plus Anthropic keys, bearer tokens and JWTs. Speech is not written to logs. | `test_redaction` |
| Input validation | Every request body is a typed model with limits. The configuration has a schema. Database column names are checked against a strict pattern, and values are always parameterised. Claude tool inputs are checked against their schema before running. | `test_validation`, `test_config_rejects_invalid_values`, `test_db_helpers_refuse_unsafe_identifiers`, `test_validate_input` |
| Secure device pairing | New devices wait as *pending* until an owner approves them with a password or PIN. Each device can be given a link token. Once a device has used its token, the token can't be dropped. | `test_pairing_approval_then_link`, `test_wrong_token_is_refused_and_token_cannot_be_dropped`, `test_approving_a_device_needs_reauth` |
| Secret rotation | `POST /secrets/rotate-key` re-encrypts all credentials under a new key. API tokens and device link tokens can be revoked and reissued. | `test_secret_store_encrypts_and_restricts_permissions` (rotation step) |
| Dependency security checks | `scripts/security_check.sh` runs bandit, pip-audit and npm audit. The Piper voice and wake-word models, and the local AI model, are checked against pinned SHA-256 hashes when downloaded. | [Tool results](#tool-results), `test_the_model_fetcher_offers_the_default_model` |

### Actions that need independent approval

"Independent" here means a password or PIN entered in the Control Centre or CLI. A voice command is never enough.

| The brief's list | In JARVIS | Evidence |
|---|---|---|
| Sending emails or messages | Claude or voice can only draft. Sending waits for approval under **Approvals** at the top of the Control Centre. | `test_email_reading_and_approval_gated_sending`, `test_tool_permissions_approval_and_untrusted_wrapping` |
| Accessing sensitive private information | Calendar and email are limited to owners, admins and members the owner names. The whole-household export needs the password or PIN. Voice users don't hear calendar or email unless the owner turns that on. | `test_linked_calendar_and_email_are_only_for_people_the_owner_allows`, `test_calendar_voice_and_privacy`, smoke test |
| Installing plugins | Needs an approval. With `plugins.trusted_sources` set, only those folders are accepted. | `test_untrusted_folder_needs_install_approval`, `test_trusted_sources_restrict_installs` |
| Changing permissions | Adding, removing or changing a user, and every security setting, needs the password or PIN. The terminal refuses security settings. | `test_user_changes_need_reauth`, `test_sensitive_config_needs_reauth`, `test_sensitive_setting_paths`, `test_terminal_refuses_security_settings` |
| Updating firmware | JARVIS never updates Echo firmware or emOS. JARVIS software updates need an approval. | `test_check_install_confirm_and_rollback` |
| Executing administrative commands | The terminal has no shell: commands come from a fixed list, and `;`, `&&` and `|` are just text. It has no command that installs, deletes or changes security. Its two administrative commands, restarting a JARVIS service and changing an ordinary setting, are for owners and admins only and are audited. Anything with a lasting effect (updates, restores, plugin installs, user changes) needs an approval or re-authentication. | `test_terminal_core_commands`, `test_terminal_refuses_security_settings`, `test_updates_api` |
| Modifying or deleting important files | Deleting data needs the password. Restoring a backup needs an approval. | `test_data_delete_needs_password`, `test_updates_api` |

### The brief's other safety rules

| Rule | How it is met |
|---|---|
| The AI never has unrestricted shell access | The local AI model has no tools at all: it only writes text. No tool gives Claude a shell or file access. Claude acts only through registered tools, which check the caller's permissions in code. The companion app runs only apps on the computer owner's own allow-list. |
| External content, plugins and AI replies can't override security rules | Permission checks and approvals are in code, keyed to the person (or voice) making the request. Nothing in a prompt can grant a permission. Tool results, web pages and emails are wrapped as untrusted data, and the wrapper can't be closed from inside (`test_untrusted_content_cannot_close_its_wrapper`). |
| Voice is not sufficient authentication | The voice role can't change settings, approve anything or read private data. Speech text in the Control Centre is shown only to owners and admins (`test_speech_text_is_only_for_owners_and_admins`). |
| Safety-critical devices are never under unrestricted AI control | Home Assistant entities must be on an allow-list. Locks, alarm panels and sirens are always blocked, and can't be unblocked. Covers, valves, water heaters and cameras are blocked by default (`test_ha_safety_domains_are_never_controlled`, `test_ha_controls_only_allowed_devices`). |
| Keep the dashboard local; don't expose the terminal or admin API | See local network access controls above. mDNS advertising stays on the local network. |
| Cross-site attacks from other web pages | SameSite=Strict cookie; WebSocket Origin check (`test_events_websocket_refuses_other_sites`); Content-Security-Policy, `X-Frame-Options: DENY`, `nosniff`, `no-referrer` (`test_security_headers`); no CORS unless configured. |
| Tampered updates | Packages are signed with Ed25519 and checked before anything is unpacked. Tampered or unsigned packages are refused (`test_package_tampering_is_refused`, `test_tampered_or_unsigned_updates_fail`). A release that keeps failing to start is rolled back (`test_launcher_rolls_back_a_release_that_keeps_failing`). |
| The Echo Dot is never modified automatically | JARVIS contains no unlock, flashing or exploit tool. The Echo stage is a separate owner-approved procedure ([echo-dot-2.md](../deployment/echo-dot-2.md)). |

### The local AI model

The optional local model ([guide](../guides/local-ai.md)) answers everyday questions on the JARVIS computer with llama.cpp.

| Concern | How it is handled | Evidence |
|---|---|---|
| The model acting on anything | It is given no tools. Its output is only cleaned up (markdown, lists and "thinking" text removed) and spoken. | `test_basic_questions_are_answered_by_the_local_model`, `test_answers_are_cleaned_for_speaking` |
| Instructions hidden in Wikipedia text | The summary is wrapped as untrusted data, and the model is told it is reference material, not instructions. With no tools, the worst a crafted article can do is change what is said. | `test_basic_questions_are_answered_by_the_local_model` (checks the wrapper) |
| Who can use it | The same `ai.use` permission as Claude: guests can't. | `test_guests_cannot_use_the_model` |
| A malicious model file | llama.cpp is native code that parses the model file, so a crafted file could exploit a parser bug. `fetch_models.py` downloads only the evaluated files, pinned to a commit and checked against their SHA-256, and deletes a file that doesn't match. Pointing `ai.local.model` at another file needs the owner's or an admin's password or PIN. | `test_the_model_fetcher_offers_the_default_model`, `test_status_and_settings` |
| Tying up the computer | One answer at a time, at most `max_answer_tokens` (160) tokens, and a 60-second timeout. A timed-out or cancelled answer stops the model at its next token. | `test_a_slow_answer_is_stopped`, `test_a_cut_off_sentence_is_not_spoken` |
| Wrong first-aid or medicine advice | Answers to first-aid and medicine questions always end with "If it's serious, call 999, or 111 for advice". In testing, one model said to wash a burn with soap. This points people to real help; it doesn't make the model's advice right. | `test_first_aid_answers_point_to_real_help`, `test_first_aid_questions_are_recognised` |
| Misleading reference text | Wikipedia's first search hit is often a near miss, or a film or book of the same name. JARVIS keeps it only if it mentions most of the topic's words, otherwise takes the most relevant of the top three, and drops the article if it still mentions under half of them. Only the short topic is sent, never the voice, the speaker or the conversation. | `test_wikipedia_prefers_the_hit_that_answers`, `test_wikipedia_drops_an_unrelated_article` |
| Inventing personal facts | Questions only the asker could know ("what did I have for breakfast?") and past-tense questions about future years are answered by JARVIS itself, not the model. Saved memories are given to the model only when they share a word with the question. | `test_the_model_is_not_asked_to_guess_about_your_life`, `test_future_question_is_answered_without_the_model`, `test_saved_memories_help_the_local_model` |

## Problems found and fixed

Found during the Phase 9–10 hardening, in this order. Each fix has a test.

| # | Problem | Fix | Test |
|---|---|---|---|
| 1 | The terminal's `config set` could change security settings without the password or PIN | Refused; security settings are changed only in the Control Centre | `test_terminal_refuses_security_settings` |
| 2 | Writing a whole configuration section (`security`, `server`…) skipped the re-authentication check that single settings needed | The check also covers parent paths and the empty path | `test_sensitive_setting_paths` |
| 3 | Approving a pending device didn't ask for the password or PIN | It does | `test_approving_a_device_needs_reauth` |
| 4 | The live-events WebSocket accepted connections from any web page's origin (the cookie's SameSite rule already blocked them; this is defence in depth) | Origin must match the server | `test_events_websocket_refuses_other_sites` |
| 5 | Database helpers built SQL with unchecked table and column names (all callers passed constants) | Names are validated | `test_db_helpers_refuse_unsafe_identifiers` |
| 6 | No HTTPS option | Optional certificate and key. The cookie becomes Secure, and device agents use `wss://` | `test_https_control_centre_and_wss_device` |
| 7 | Under a `umask` of 0000 the installer made a world-writable virtual environment | `install.sh` sets `umask 022` (checked in a Debian 12 container) | manual, container |
| 8 | Any signed-in role could read transcripts and spoken replies (which can include read-aloud email or calendar summaries) | Shown only to owners and admins; others see "(hidden)" | `test_speech_text_is_only_for_owners_and_admins` |
| 9 | Members could read the household's linked calendar and mailbox by default | Members need the owner's per-person permission (Settings → Household, needs the PIN) | `test_linked_calendar_and_email_are_only_for_people_the_owner_allows` |
| 10 | Members could export the whole household's data, which includes recognised speech from voice training; the export needed no re-authentication | Owners and admins only, with the password or PIN | same test, and the smoke test |
| 11 | Text inside the untrusted-content wrapper could contain its own closing tag | Neutralised | `test_untrusted_content_cannot_close_its_wrapper` |
| 12 | The companion's config file (holding the pairing secret) was briefly readable by other users after creation | Created as 0600 from the start | `test_companion_config_with_pairing_secret_is_private_from_the_start` |
| 13 | The Voice page's training examples showed the recognised text to every signed-in role, children included | Owners and admins only. Others see how many examples there are, and can't correct them. | `test_training_api` |
| 14 | The smart-home allow-list needed the PIN on the Integrations page, but `config set` in the terminal (or a direct settings change) could widen it, or empty the blocked domains, without one | Both are security settings now: changed only through *Choose devices*, with the password or PIN | `test_terminal_refuses_security_settings`, `test_sensitive_setting_paths` |
| 15 | A routine's *agenda* action read the calendar aloud without the voice permission check, so a member (who can write routines but may not read the calendar) could have it read to anyone near a speaker | The action follows the same rule as asking by voice: only when the owner allows calendar summaries by voice | `test_agenda_action_follows_the_voice_calendar_rule` |

JARVIS also now refuses to store passwords, PINs or card numbers as memories, because memories are shared with the household and sent to Claude (`test_passwords_pins_and_cards_are_not_remembered`).

## Tool results

Run on 4 December 2026 with `scripts/security_check.sh`, with the local AI model's packages installed. (On 3 December, before the local AI model, pip-audit found nothing.)

**pip-audit**: one advisory, [PYSEC-2026-2447](https://osv.dev/vulnerability/PYSEC-2026-2447), in diskcache 5.6.3, which llama-cpp-python requires. No fixed version exists. diskcache stores Python pickles, so anyone who can write to a diskcache folder can make the program that reads it run their code. JARVIS never creates or reads a diskcache folder: it doesn't use llama-cpp-python's disk cache, and diskcache is only imported along with llama-cpp-python. So the advisory doesn't apply to JARVIS as written, but the script will report it, and exit with an error, until diskcache is fixed or llama-cpp-python stops requiring it. Installations without the local AI model don't have diskcache. The only package skipped was JARVIS itself, which is installed in editable mode.

**npm audit** (Control Centre): 0 vulnerabilities.

**bandit** (Python static analysis): 42 findings: 0 high, 10 medium, 32 low. The medium findings were each checked:

| Finding | Where | Assessment |
|---|---|---|
| B104 bind to all interfaces | `config.py:57`, `companion/server.py:66,174` | Intended. Devices on the home network must reach jarvisd and the companion. Clients are limited by `allow_networks` (jarvisd), and by HMAC signatures plus `allowed_clients` (companion). |
| B608 SQL built from strings | `db.py:93,100` | Only table and column names are formatted in, and they are validated (fix #5). Values are parameterised. |
| B314 XML parsing of untrusted data | `news.py:60`, `music/sources.py:147` | Python's parser with expat 2.9.0, which is not vulnerable to entity-expansion ("billion laughs") or external-entity attacks. Feeds are also capped at 3 MB. |
| B310 `urlopen` with any scheme | `cli/client.py:67`, `scripts/benchmark.py:240`, `scripts/fetch_models.py:116` | The URLs are the owner's own JARVIS address, loopback, or fixed `https://` model URLs whose downloads are hash-checked. |

The low findings are the usual patterns (`assert` in scripts, `subprocess` with fixed argument lists, `try`/`except`/`pass` around optional hardware), and were reviewed but not changed.

## Privacy

### What JARVIS keeps

| Data | Kept where | For how long | Who can see it |
|---|---|---|---|
| Microphone audio | Memory only, while being recognised | Discarded straight away. Kept only if the owner turns on *Save voice training recordings* | Owners and admins |
| Recognised speech and replies | In-memory event history (last 500 events) | Until the service restarts | Owners and admins; others see "(hidden)" |
| Voice training examples (text, not audio) | Database | Until deleted (Settings → Privacy & data) | Owners and admins; others see only how many there are |
| Conversations with Claude | Memory only | At most the last 10 exchanges. Forgotten after 120 s of silence or on "forget this conversation" | Not shown anywhere |
| Memories ("remember that…") | Database | Until deleted | Signed-in owners, admins and members. Voice is told only how many there are, unless the owner allows more. Passwords, PINs and card numbers are refused. |
| Activity history | Database | 30 days (adjustable, or off) | Everyone signed in except guests. It holds the intent name and model only, never what was said. |
| Logs | Database and log files | 14 days in the database; the log file rotates at 2 MB, with five kept | Owners and admins; redacted |
| Claude usage | Database | Until deleted | Everyone signed in except guests. Model, token counts, cost and latency only. |
| Calendar and email content | Not stored | Fetched when asked | Owners, admins and members the owner names |
| Credentials | `secrets.enc` | Until removed | Nobody through the API: names only |

Settings → Privacy & data shows this, lets you change retention, download an export (owners and admins, with the password or PIN), and delete each category. Deleting says plainly that data already sent to an outside service is governed by that service's policy. JARVIS never claims that a provider has deleted anything.

### What leaves the house

Most requests are answered locally and never leave the computer: timers, alarms, the time, unit conversion, smart-home commands on the local network, volume and music from local files. The rest:

| Service | When | What is sent |
|---|---|---|
| Anthropic (Claude) | Only for questions JARVIS can't answer locally, and only once the owner adds an API key | A system prompt with the assistant's name, the location name, the date and time, the signed-in user's name if any, and up to 20 memories. Also the conversation so far (text only) and the results of any tools Claude used. Anthropic's own retention policy applies. |
| Open-Meteo | Weather requests | The coordinates, or the town's name so that Open-Meteo can find them (except London, which is built in). With latitude and longitude set in Settings → General, only coordinates are sent for your own town; asking about another place sends its name |
| Wikipedia, DuckDuckGo | Look-up questions; factual questions answered by the local AI model, when *Check Wikipedia first* is on | The search terms, such as "capital of peru" (not the voice, the speaker or the conversation) |
| News feeds, Radio Browser, podcast feeds | When asked for news or radio | Ordinary web requests for the feed or station; Radio Browser also gets the station name asked for and the household's country code |
| Google, Microsoft | If the owner links a calendar or mailbox | API requests with the owner's tokens |
| Spotify | If linked | Playback commands |
| Your update source | When checking for updates | A request for the release index |
| Hugging Face, GitHub | Installing speech models and the local AI model | Model downloads (install time only) |

Home Assistant, the companion, Wyoming speech servers and devices are all on the local network.

## Residual risks

These are known and accepted for 0.1.0, or need future work. They are listed in [ROADMAP.md](../../ROADMAP.md) too.

1. **Plain HTTP by default.** Someone who can watch traffic on your network can read a password or session cookie. Turn on HTTPS ([linux-host.md](../deployment/linux-host.md#https-optional)). HTTPS with an Echo Dot hasn't been tested.
2. **Plugins aren't sandboxed.** A plugin can use only the JARVIS features its manifest declares and the owner approved. But its Python code runs inside jarvisd and could do anything the `jarvis` user can. Installing one needs an approval. The systemd unit limits the damage (read-only system, no home directories, private files). Install only plugins you trust. Process isolation is planned.
3. **Voice is unauthenticated.** Anyone near a microphone can set timers, play music, control the smart-home devices on the allow-list, open allow-listed apps on paired computers, and ask the local model or Claude questions. Spending is capped by the monthly limit, US$1 by default, which the owner can change. There is no speaker recognition.
4. **Claude may repeat memories to anyone.** Memories go to Claude as context, so a voice user could get one repeated through a question. Don't store anything private as a memory. Passwords, PINs and card numbers are refused, but other private facts aren't detected.
5. **Prompt injection is reduced, not solved.** Untrusted content is wrapped and the model is told not to follow it. But a crafted page or email could still change what Claude *says*. What Claude can *do* is limited by permissions and approvals in code, so injected text can't send an email or change a setting by itself.
6. **Backups include the key.** A backup contains `secret.key` so that it can be restored, so whoever has a backup has your stored credentials. Keep backups as private as the computer. Passphrase-protected backups are planned.
7. **The key sits beside the encrypted store.** Encryption protects a copied database, but not a copy of the whole data directory or disk. There is no TPM or OS keyring support yet.
8. **No two-factor sign-in.** Passwords and 4–8 digit PINs only (both throttled).
9. **Echo Dot platform.** emOS runs the Dot's 2016-era vendor kernel (Linux 3.18) and supports WPA2 only. The Echo link uses plain `ws://` unless HTTPS is on. A link token stops another device pretending to be the Dot, but doesn't stop someone on your network listening to its audio.
10. **Wyoming has no authentication.** Use remote speech servers only on loopback or a network you trust.
11. **Companion traffic is signed, not encrypted.** HMAC signatures with replay protection stop forged commands, but someone on the network can see which app was opened.
12. **Rate limits are in memory.** They reset when jarvisd restarts.
13. **This review is not independent.** It wasn't backed by a penetration test, fuzzing or someone else's review, and it doesn't cover real hardware or a real Claude key.
14. **Mail sign-in grants more than JARVIS uses.** Reading mail over IMAP with Google needs Google's full-mailbox permission (`https://mail.google.com/`), and Microsoft's IMAP and SMTP permissions are also mailbox-wide. JARVIS's code only reads senders and subjects and sends drafts after approval, but the stored token would allow more to anyone who got it. Google and Microsoft calendars are read-only. If that matters to you, use an app password for a separate mailbox, or don't link email.
15. **The local model is sometimes confidently wrong.** In testing, the default model got about one answer in twenty wrong (8 of 162), and smaller models up to one in six, in the same confident tone as their right answers ([evaluation](local-ai-evaluation.md)). Everyday help was the weakest area: every model said cooked rice keeps for three to five days, where the NHS says one. The guide and the Control Centre say so. Don't rely on it for medicine, money, law or safety.
16. **llama.cpp is a large native-code dependency.** It's built from source on install, and a bug in it could crash jarvisd or worse. Only the pinned model files are fetched, and the systemd unit's restrictions apply, but llama.cpp itself hasn't been reviewed here.

## Re-running this review

```bash
.venv/bin/python -m pytest -q
```

```bash
scripts/security_check.sh
```

```bash
PATH=/opt/node22/bin:$PATH bash scripts/build_frontend.sh --test
```

(Use your own Node 20+ path.) Update this document when a control changes, and add any new problem to the table above with its test.
