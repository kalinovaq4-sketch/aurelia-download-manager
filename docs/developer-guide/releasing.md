# Releasing

## Release Process Overview

Aurelia uses semantic versioning (MAJOR.MINOR.PATCH) and automated releases via GitHub Actions.

## Versioning

| Version | When |
|---------|------|
| **PATCH** (0.2.1) | Bug fixes, minor improvements |
| **MINOR** (0.3.0) | New features, backward compatible |
| **MAJOR** (1.0.0) | Breaking changes |

Pre-releases: `0.3.0-alpha.1`, `0.3.0-beta.1`, `0.3.0-rc.1`

## Release Checklist

### Pre-Release

- [ ] All CI checks pass on `main`
- [ ] Changelog updated (`CHANGELOG.md`)
- [ ] Version bumped in all files:
  - `pyproject.toml`
  - `download_manager/__version__.py`
  - `browser_extension/manifest.json`
- [ ] Tests pass locally: `pytest tests/ -v`
- [ ] Build works: `python -m build`
- [ ] Installer builds (Windows): `.\installer\build.ps1 -Version X.Y.Z`

### Release

1. **Create and push tag**:
   ```bash
   git tag -a v0.3.0 -m "Release v0.3.0"
   git push origin v0.3.0
   ```

2. **GitHub Actions runs**:
   - Builds package (sdist + wheel)
   - Creates GitHub Release with artifacts
   - Publishes to PyPI (trusted publishing)
   - Builds Windows installer
   - Attaches installer to release

3. **Verify**:
   - Check GitHub Release page
   - Check PyPI: `pip index versions aurelia-download-manager`
   - Test install: `pip install download-manager==0.3.0`

### Post-Release

- [ ] Announce in GitHub Discussions
- [ ] Update documentation if needed
- [ ] Close related issues
- [ ] Plan next version

## GitHub Actions Workflows

### Release Workflow (`.github/workflows/release.yml`)

Triggers on tag push (`v*`):

```yaml
on:
  push:
    tags:
      - 'v*'
```

Jobs:
1. **release** - Build, verify, create GitHub Release
2. **pypi-publish** - Publish to PyPI (needs release job)

### Required Secrets

| Secret | Purpose |
|--------|---------|
| `PYPI_API_TOKEN` | PyPI trusted publishing (OIDC) |

Configure in: Repository Settings → Secrets and variables → Actions

## Trusted Publishing (PyPI)

No API tokens needed! Uses OIDC:

1. Add project on PyPI: **Publishing** → **Add pending publisher**
2. Configure:
   - Owner: `aditsoft`
   - Repository: `aurelia-download-manager`
   - Workflow: `release.yml`
   - Environment: `pypi`
3. GitHub Actions automatically gets short-lived token

## Changelog

Format: [Keep a Changelog](https://keepachangelog.com/)

```markdown
## [0.3.0] - 2025-01-15

### Added
- New feature X

### Changed
- Improved Y

### Fixed
- Bug Z

### Security
- Vulnerability fix
```

Auto-generated from commit messages (conventional commits) via `release-changelog-builder-action`.

## Windows Installer Release

The installer is built as part of the release workflow and attached to GitHub Release.

### Manual Build

```bash
cd installer
.\build.ps1 -Version 0.3.0
```

Output: `installer/dist/AureliaDownloadManager_Setup.exe`

### Installer Version

The build script updates `setup.iss` with the version:
```powershell
#define MyAppVersion "0.3.0"
```

## Browser Extension Version

Update `browser_extension/manifest.json`:
```json
{
  "version": "0.3.0"
}
```

Extension versions should match package version.

## Rollback

If critical issue found:

1. **Revert tag** (if not published):
   ```bash
   git tag -d v0.3.0
   git push origin :refs/tags/v0.3.0
   ```

2. **PyPI yank** (if published):
   ```bash
   # On PyUI project page: "Manage" → "Yank release"
   # Or via API (requires token)
   ```

3. **Hotfix release**:
   ```bash
   git checkout -b hotfix/0.3.1 main
   # Fix issue
   git commit -m "fix: critical bug"
   git tag v0.3.1
   git push origin v0.3.1
   ```

## Release Environments

| Environment | Purpose | Trigger |
|-------------|---------|---------|
| `test` | Pre-release testing | RC tags (`v*rc*`) |
| `pypi` | Production PyPI | Stable tags (`v*.*.*`) |

## Monitoring

- **PyPI stats**: [pypistats.org](https://pypistats.org/packages/download-manager)
- **GitHub releases**: Watch for download counts
- **Issue tracker**: Monitor for regressions

## Code Signing the Windows Installer

Unsigned installers trigger the SmartScreen "Windows protected your PC" warning.
That warning is driven by whether the signing certificate chains to a root in the
Windows trust store, so **only a certificate from a CA that Microsoft trusts will
remove it.**

### What will not work

A self-signed certificate makes the warning *worse*, not better. It chains to an
untrusted root, so users see:

> A certificate chain processed, but terminated in a root certificate which is
> not trusted by the trust provider

Clearing it requires every user to install your certificate into Trusted Publishers
by hand, which trains people to click through trust prompts. Do not ship a private
key inside the repository or in the distributable folder.

For internal builds only, a self-signed certificate is still useful so developers
do not see warnings on their own machines. Generate one outside the repo:

```powershell
New-SelfSignedCertificate `
  -Subject "CN=Aurelia Download Manager (Development Only), O=AditSoft Technologies Ltd., C=GB" `
  -Type CodeSigningCert -CertStoreLocation "Cert:\CurrentUser\My" `
  -NotAfter (Get-Date).AddYears(5) -KeyAlgorithm RSA -KeyLength 3072 -HashAlgorithm SHA256
```

### Getting a certificate that actually helps

Buy a code-signing certificate from a CA in the Microsoft root program — DigiCert,
Sectigo, GlobalSign, or SSL.com. Expect roughly $70-500 per year, and expect the
vendor to verify your identity before issuing.

### Signing a build

```powershell
installer\build.ps1 -SignCertificate "C:\secrets\aurelia.pfx" `
                    -SignPassword $env:DOWNLOAD_MANAGER_SIGN_PASSWORD `
                    -SignTimestampUrl "http://timestamp.digicert.com"
```

Timestamping matters: without it the signature expires when the certificate does,
and Windows stops trusting the binary on the expiry date. `build.ps1` fails the
build if the certificate path does not exist, so a typo cannot silently ship an
unsigned installer.

Keep the `.pfx` outside the repository. `.gitignore` already excludes `*.pfx` and
`*.p12`, but the password is interpolated into the generated `.iss` inside the
build directory, which is deleted when the build ends. On a shared build machine,
pass the password through the environment rather than the command line.

Verify the result:

```powershell
Get-AuthenticodeSignature .\AureliaDownloadManager_Setup.exe | Select-Object Status, StatusMessage
```

A properly signed installer reports `Status: Valid` and a `StatusMessage` of
`UnknownError` is what you get from a self-signed certificate instead.