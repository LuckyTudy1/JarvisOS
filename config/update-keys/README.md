# Trusted update signing keys

JARVIS installs a release only if its `manifest.json` is signed by one of the Ed25519 public
keys in this folder (`*.pub`, one base64 key per file) or in `<data dir>/update-keys/`.

None is shipped yet. If you build your own releases:

```bash
python scripts/release.py keygen --out ~/jarvis-signing   # keeps the private key OUTSIDE the repo
cp ~/jarvis-signing/jarvis-release.pub "$JARVIS_DATA_DIR/update-keys/"
```

Never commit a private key (`*.key` is git-ignored). Anyone holding it can publish updates that
your JARVIS will accept.
