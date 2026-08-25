# Security Policy

## Reporting a vulnerability

Please report vulnerabilities privately through GitHub's **Report a
vulnerability** feature instead of opening a public issue. Include the affected
version, impact, and the shortest safe reproduction you can provide.

Do not include SSH credentials, private keys, clipboard contents, private host
names, terminal logs, or screenshots containing sensitive data in issues or
commits.

## Security boundary

The plugin reads a local clipboard image, sends it to the configured SSH host,
and types the returned remote path into the focused iTerm2 session. Review your
SSH configuration and the destination shown in the plugin log before using it
with sensitive images.
