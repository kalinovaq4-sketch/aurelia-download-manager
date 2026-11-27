# Security Policy

## Supported Versions

| Version | Supported          |
| ------- | ------------------ |
| 0.2.x   | :white_check_mark: |
| < 0.2   | :x:                |

## Reporting a Vulnerability

We take security seriously. If you discover a security vulnerability in Aurelia Download Manager, please report it responsibly:

**Do not** open a public GitHub issue for security vulnerabilities.

Instead, please email us at **security@aditsoft.com** with:
- A description of the vulnerability
- Steps to reproduce
- Potential impact
- Any suggested fixes (optional)

We will acknowledge receipt within 48 hours and provide a more detailed response within 5 business days.

## Security Features

- **Input Validation**: All URLs are validated and sanitized before processing
- **Path Traversal Protection**: Filenames are sanitized to prevent directory traversal
- **Secure Browser Bridge**: Token-based authentication with CORS restrictions
- **No Arbitrary Code Execution**: Downloads are written to user-specified directories only
- **Dependencies**: Regularly scanned for vulnerabilities via Dependabot and CodeQL

## Security Best Practices for Users

- Only download content you trust
- Keep the application updated to the latest version
- Verify file hashes when downloading sensitive content
- Use the browser extension only on trusted sites

## Disclosure Timeline

1. **Day 0**: Vulnerability reported
2. **Day 1-2**: Acknowledgment and initial assessment
3. **Day 3-10**: Investigation and fix development
4. **Day 11-30**: Testing and coordinated disclosure
5. **Day 30+**: Public disclosure after fix is released

We credit reporters who follow responsible disclosure (unless anonymity is requested).