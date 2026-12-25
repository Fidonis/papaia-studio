# Security policy

papaia Studio sits on a security boundary: it runs untrusted app code next to company data. We take
every report seriously and handle it in a coordinated way.

## Reporting a vulnerability

**Do not open a public issue, discussion or pull request for a security problem.**

papaia Studio is one module of the papaia suite, and the suite has **one intake** for all modules.
Report privately through either of:

- e-mail to `security@fidonis.de`,
- GitHub's private vulnerability reporting of this repository:
  <https://github.com/Fidonis/papaia-studio/security/advisories/new> (or of any other suite
  repository).

You do not need to know which module a finding belongs to; the security lead moves the report to
the repository that owns it. Every installation names both contacts in
`https://<shell host>/.well-known/security.txt` (RFC 9116).

Please include, as far as you can:

- affected component(s) and version or commit,
- a description of the issue and its impact,
- steps to reproduce or a proof of concept,
- any known mitigations.

If neither works for you, contact the maintainers listed in [GOVERNANCE.md](GOVERNANCE.md) and ask
for a private channel; do not include details in the first message.

## Supported versions

| Version | Supported |
|---|---|
| `main` (unreleased) | Yes, best effort |
| 0.3.x | Yes |
| 0.2.x | Yes, fixes land in 0.3.x |
| < 0.2 | No |

Once 1.0 is released, the latest minor release and the previous minor release receive security
fixes. This table is updated with every release.

## Coordinated vulnerability disclosure timeline

The suite is moving to one policy text with one set of deadlines for all modules, kept in the
papaia core repository. Once it is published, this file links to it and keeps only the scope below;
until then, the following targets apply, and a stricter suite-wide target replaces them.

| Step | Target |
|---|---|
| Acknowledgement of the report | within 3 working days |
| Initial assessment and severity (CVSS v4) | within 10 working days |
| Fix or mitigation for critical / high severity | within 30 days |
| Fix or mitigation for medium / low severity | within 90 days |
| Public advisory (GHSA, CVE requested via GitHub) | when a fixed release is available, at the latest 90 days after the report unless agreed otherwise |

We keep the reporter informed at each step and credit them in the advisory unless they prefer to
stay anonymous. If a vulnerability is actively exploited, we may shorten the timeline and publish
mitigations early.

## Handling aligned with the EU Cyber Resilience Act

papaia Studio is free and open-source software. Its handling process follows the vulnerability-handling
requirements of Regulation (EU) 2024/2847 (Cyber Resilience Act) so that organisations integrating
papaia Studio into their own products can rely on it:

- **Single point of contact** for vulnerability reports (private advisories above).
- **Documented process** (this file) with defined response and remediation targets.
- **Software bill of materials** (CycloneDX) published with every release and every container image.
- **Signed artefacts**: container images are signed with the release key (cosign, no public transparency log) and
  carry provenance; [release.md](docs/operations/release.md#signature-and-sbom) shows how to check both.
- **Security updates without delay**, separated from feature releases where possible, and free of charge.
- **Public advisories** describing the vulnerability, affected versions, impact and remediation.
- **Actively exploited vulnerabilities** and severe incidents are communicated so that integrators
  can meet their own reporting obligations.

## Scope

In scope: all code in this repository, the published container images and Helm chart, and the
default configuration they ship with.

Out of scope: vulnerabilities in third-party connectors, identity providers or LLM backends that are
not part of this repository (please report those upstream), findings that require a compromised
administrator account, and missing hardening that the documentation explicitly assigns to the
operator.

## Safe harbour

We will not pursue legal action against researchers who act in good faith, avoid privacy
violations and service disruption, only test against their own installations, and give us
reasonable time to fix the issue before disclosure.
