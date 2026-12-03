# ADR-0007: Application updates are signed packages with A/B release directories

- Status: Accepted
## Decision
Releases are `.tar.gz` packages with a `manifest.json` (version, min compatible version,
sha256 of every file) signed with Ed25519. `jarvisd` installs into
`releases/<version>/`, backs up config + database first, runs migrations, switches the
`current` symlink and keeps the previous release for one-command rollback. A failed health
check after restart rolls back automatically. Device firmware updates are a separate,
manual, owner-approved procedure.
