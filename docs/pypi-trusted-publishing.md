# PyPI Trusted Publishing Configuration

This document describes the trusted publishing setup for Aurelia Download Manager.

## Overview

Trusted publishing uses OpenID Connect (OIDC) to authenticate with PyPI without API tokens. This is more secure and eliminates the need to store long-lived secrets.

## Configuration

### GitHub Repository Settings

1. Go to **Settings** → **Environments** → **New environment**
2. Name: `pypi`
3. **Protection rules**: None required (or add required reviewers)
4. **Deployment branches**: Selected branches → `main`, `master`

### PyPI Project Settings

1. Go to [PyPI Project](https://pypi.org/manage/project/aurelia-download-manager/)
2. Navigate to **Publishing** → **Add pending publisher**
3. Fill in:
   - **Owner**: `aditsoft`
   - **Repository name**: `aurelia-download-manager`
   - **Workflow name**: `release.yml`
   - **Environment name**: `pypi`

### Workflow Configuration

The `.github/workflows/release.yml` uses trusted publishing:

```yaml
pypi-publish:
  name: Publish to PyPI
  needs: release
  runs-on: ubuntu-latest
  environment:
    name: pypi
    url: https://pypi.org/p/aurelia-download-manager
  permissions:
    id-token: write  # Required for OIDC
  steps:
    - uses: pypa/gh-action-pypi-publish@release/v1
      with:
        attestations: true  # Generate SLSA provenance
        verbose: true
```

## Verification

After setup, push a tag to test:

```bash
git tag v0.3.0
git push origin v0.3.0
```

Check:
1. GitHub Actions runs `release.yml`
2. `pypi-publish` job uses OIDC token
3. Package appears on PyPI
4. Provenance attestation available on PyPI

## Security Benefits

- No API tokens stored in GitHub
- Short-lived OIDC tokens (expire after job)
- Cryptographically verifiable provenance
- Binding to specific workflow, repo, and environment
- Automatic revocation if workflow changes

## Troubleshooting

### "OIDC token not accepted"

- Verify environment name matches exactly: `pypi`
- Check workflow name matches: `release.yml`
- Ensure repository owner/name is correct

### "Package already exists"

- Version already on PyPI
- Create new version tag

### "Attestation failed"

- Ensure `id-token: write` permission
- Check PyPI supports attestations (requires recent version)