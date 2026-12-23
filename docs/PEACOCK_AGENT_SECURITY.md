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
