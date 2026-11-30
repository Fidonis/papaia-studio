# Cyber Resilience Act and product liability

How the papaia Studio project handles the obligations of a software supplier under Regulation (EU)
2024/2847 (Cyber Resilience Act, CRA) and Directive (EU) 2024/2853 (product liability), and what
organisations that integrate or commercially supply papaia Studio need to know. *(Resolves RF-06.)*
This is the project's working position, not legal advice; the classification of a specific
offering must be assessed by counsel.

## Classification

| Situation | Likely role under the CRA |
|---|---|
| papaia Studio as published in this repository: free and open-source software, MIT, no paid edition, no charge for the software | Not a product made available in the course of a commercial activity by the project; Fidonis GmbH acts as **open-source software steward** (Art. 24) for the project it supports on a sustained basis |
| An organisation that integrates papaia Studio into a product it sells, or charges for papaia Studio itself | That organisation is the **manufacturer** of its product and carries the full manufacturer obligations, including for integrated components (Art. 13(5) due diligence) |
| An organisation that runs papaia Studio internally | Not placed on the market; CRA manufacturer obligations do not apply; NIS2 supply-chain duties may (see [iso27001-nis2-mapping.md](iso27001-nis2-mapping.md)) |

Whether paid services around open-source software (hosting, support) make the software itself
"commercial" depends on the facts; the CRA recitals distinguish monetisation of the software from
services. Regardless of classification, the project follows manufacturer-grade practices so that
integrators can rely on them (requirement group MFR).

## Timeline

| Date | Obligation |
|---|---|
| 10 December 2024 | CRA entered into force |
| 11 September 2026 | Reporting of actively exploited vulnerabilities and severe incidents (Art. 14) applies |
| 11 December 2027 | Remaining obligations apply |
| 9 December 2026 | Transposition deadline for Directive (EU) 2024/2853 (product liability) |

## What the project provides

| Obligation area | Project practice | Requirement |
|---|---|---|
| Cybersecurity policy (steward, Art. 24(1)) | `SECURITY.md`, this document, governance in `GOVERNANCE.md` | MFR-01 |
| Coordinated vulnerability disclosure | Private advisories; acknowledgement ≤ 3 working days; assessment ≤ 10 working days; fix critical/high ≤ 30 days, medium/low ≤ 90 days | MFR-01 |
| SBOM | CycloneDX for every release and every container image; app bundles carry their own SBOM | MFR-02, VER-03 |
| Security updates | Free of charge, separate from feature releases where possible | MFR-03 |
| Support period | Pre-1.0: latest pre-release. From 1.0: current and previous minor; an LTS line with at least 24 months of security fixes | MFR-03 |
| Vulnerability handling | Dependency monitoring, image scanning, pinned CI actions, signed images with provenance | MFR-05 |
| Secure by default | Default preset `midsize`, no legacy passthrough, no telemetry, `connect-src 'none'` | MFR-06 |
| Technical documentation | Spec, ADRs, threat model, test evidence, SBOM — sufficient for integrators' conformity assessment | MFR-07 (1.0) |
| Intended use and limitations | [positioning.md](../positioning.md#what-papaia-studio-is-not-for), residual risks in [threat-model.md](../security/threat-model.md#residual-risks) | MFR-08 |

## Vulnerability reporting timeline

Manufacturers must report actively exploited vulnerabilities and severe incidents through the
single reporting platform to the CSIRT designated as coordinator and to ENISA (Art. 14):

| Step | Deadline (from awareness) |
|---|---|
| Early warning | 24 hours |
| Vulnerability / incident notification | 72 hours |
| Final report — actively exploited vulnerability | 14 days after a corrective measure is available |
| Final report — severe incident | 1 month after the notification |

The project's commitment for actively exploited vulnerabilities in papaia Studio (MFR-04):

1. Private notice to known integrators and a public advisory with mitigations **without undue
   delay**, aiming at the 24-hour window, so that manufacturers and NIS2 entities can meet their own
   deadlines.
2. Fix or mitigation as fast as possible, prioritised over all other work.
3. Where the steward role or a voluntary report applies, cooperation with the coordinating CSIRT.

## Product liability

Directive (EU) 2024/2853 treats software as a product. Free and open-source software developed or
supplied outside a commercial activity is excluded; an organisation that integrates papaia Studio into
a product it supplies commercially may be liable for defects of that product, including
components.

Measures that reduce liability risk for everyone:

- clearly documented **intended use** and **non-goals** (critical processes without HA, high-risk
  employment uses, ERP write-back before 2.x),
- documented **residual risks** that cannot be removed technically,
- **security updates** for the support period,
- **instructions** for secure installation and operation (operations manuals),
- **no warranty** beyond the MIT licence for the open-source distribution.

## Checklist for integrators

- [ ] Determine your role (manufacturer, distributor, internal operator).
- [ ] Subscribe to security advisories of the repository.
- [ ] Keep the SBOM of the deployed version with your technical documentation.
- [ ] Define your own support period for your product, covering integrated papaia Studio versions.
- [ ] Establish your reporting process for the 24 h / 72 h / 14 d deadlines.
- [ ] Review the residual risks and decide which you accept.
