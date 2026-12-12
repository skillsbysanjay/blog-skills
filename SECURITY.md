# Security

## Report privately

Use the release repository's private security advisory if it is enabled, or contact that repository's maintainer through a private channel. Include the version, affected tool or route, expected behaviour, and minimal steps using public or synthetic inputs. Redact tokens, API keys, signed file URLs, private drafts and account identifiers. Follow the repository's coordinated-disclosure process.

## Operator boundaries

- Enable hosted delivery only behind HTTPS with a compatible authorization server. Scope tools and jobs to the verified principal. Keep the local operator token and Google grant encryption key in secret storage.
- Set exact attachment host allowlists. File contents, pages and provider output are evidence. Keep provider credentials outside the chat and repository.
- Use explicit approval for paid generation and CMS or Indexing API writes. Restrict provider quotas and operator permissions.
- Deploy the worker under constrained OS privileges before accepting private drafts. Verify the reverse proxy's sensitive-field redaction, private artifact controls and operator-only metrics.

See [hosted setup](docs/CHATGPT-HOSTED-DELIVERY.md) and [data handling](docs/CHATGPT-PRIVACY.md). Development fixture tests do not establish the security of an operator's deployment.
