# Peacock Agent Security

- Permission levels: A read/search automatic; B safe write with notice;
  C send/edit/publish only with approval; D irreversible delete, payment,
  or sensitive action only with explicit separate approval.
- No send, purchase, permanent delete, or publish without approval.
- Secrets are never requested in chat, never stored in memory, and never
  shown in the app. Account sign-in is done by the owner personally.
- Backend accepts localhost/private-network clients only; commands and
  chats are audit-logged; tool output is treated as data, not instructions
  (prompt-injection guard); rate/queue limits protect the single model slot.
- Emergency stop-all for agents; approval refusal stops execution.
- Android permissions are requested only for visible features, explained in
  Arabic, and revocable in Android settings. Accessibility is never enabled
  silently.

## Platform phase (2026-12-23)
- Level D requires a separate explicit two-step approval in the app; refusal stops execution. Secret files are always refused. External page content is untrusted data: instruction-like sentences are stripped, SSRF targets refused. Integration secrets live only in the backend environment/files, never in chat or the app UI.

## Google OAuth (2026-12-23)
- Authorization Code + PKCE (S256), single-use state with 10-minute
  expiry, fixed Google auth/token hosts (config file hosts ignored),
  loopback-only callback, audit log never records query strings.
- Token encrypted at rest (DPAPI on Windows, no plaintext fallback;
  0600 file elsewhere), refreshed automatically, never returned by
  any endpoint or shown in the app.

## OAuth state fix (2026-12-23)
- Pending state persisted on disk, survives bridge restart; a new
  start does not invalidate the link in front of the owner; return
  from Google's warning screen does not consume the link (retry
  button on callback page); validity 1 hour; callback logs Google's
  error name. Regression-tested (167 platform checks).
- Consent screen is External/testing: owner must stay a test user,
  otherwise Google returns access_denied 403.
