# Peacock Agent Deployment

- Android: GitHub Actions builds a versioned release APK; install over the
  previous copy without deleting data; Android still asks for one install
  confirmation. The in-app updater ignores non-numeric release tags.
- Backend: runs on the owner's computer with auto-start tasks, a watchdog,
  and saved state for memory, goals, projects, and ecosystem tasks, so work
  resumes after restart. Access is private-network only.
- Rollback: keep the previous APK release and a dated backend backup before
  each backend change; redeploying the backup restores the prior behavior.

## Platform phase (2026-12-23)
- Backend deployed with backup and service restart; health, integrations, events and deep search verified live. Android release published from GitHub Actions; install over the previous copy, Android confirmation tap required.

## Configuration record (2026-12-23)
- Every non-secret setting/decision and the restore checklist are
  recorded in `docs/PEACOCK_RECOVERY.md` so setup is never rebuilt
  from scratch. Secrets stay only on the owner's laptop.
