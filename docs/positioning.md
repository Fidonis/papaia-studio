# Positioning

## The problem: tool sprawl

Organisations depend on a layer of self-made tools: spreadsheets with macros, desktop databases,
small web pages, scripts on file shares, and increasingly apps generated with chat assistants in
minutes. They solve real problems quickly. The risk is less in building them than in leaving them
behind: no owner, no version, no inventory, unknown data flows, and no way to switch them off.

Bans do not work; people build tools anyway. papaia Studio's premise is that the safe path must be the
fastest path for harmless tools, and that control must concentrate where data moves.

**Core statement:** inventory, review and lifecycle for every small internal tool — self-hosted,
with LLM routing by data class, and designed for co-determination. Not "software that builds apps
for you".

## What papaia Studio provides

- An inventory of internal tools, including tools that are not hosted on papaia Studio (legacy-tool
  register).
- A sandboxed runtime for small static web apps that cannot reach the network themselves.
- One enforcing gateway: user rights ∩ app permissions ∩ data-class policy ∩ author ceiling.
- Risk-based review, qualification-gated authoring, owner lifecycle, kill switch.
- Logging that information security, data protection and works councils can agree on.
- Open formats and the MIT licence for everything, with no paid edition.

## Comparison

Neutral comparison of categories, not of specific product versions. Capabilities of other products
change; verify current features before deciding.

| Category | Typical strengths | Where papaia Studio differs | When to prefer the other |
|---|---|---|---|
| **Spreadsheets and list features in office suites** (the actual incumbent) | Everywhere, no barrier, flexible | Multi-user operation, owner and deputy, versions, reviewed releases, data from sources without manual export, target-value tests, spreadsheet import/export | Ad-hoc analysis, personal calculations, one-off reports |
| **Low-code platforms bundled with office suites** | Already licensed in many organisations; tight integration with that suite; admin data-loss policies | Self-hosted; no per-user or per-app pricing; qualification gate for authors; LLM routing by data class with self-chosen models; co-determination-ready logging and templates; open formats. Can complement them: such apps can be registered in the inventory | Deep integration with that suite's workflows and data platform is the main need |
| **Internal-tool builders for developers** (admin UIs on databases) | Fast CRUD UIs on databases, rich component sets | Aimed at business users and developers together; governance core (owner lifecycle, recertification, qualification, works-council and DPO roles) rather than RBAC only; data views instead of a service account per app | Developer teams building many database admin screens |
| **Python data-app frameworks** | Full Python freedom for data science | Governance, no credentials in code, no per-app operations; in-browser Python planned (0.3), server apps later (2.x) | Data-science prototypes needing arbitrary Python libraries today |
| **Artefacts from public chat assistants** | Highest convenience | Company data permissions, inventory, versioning, data stays in the chosen jurisdiction; such artefacts can be imported (0.3) | Personal experiments without company data |
| **Workflow automation tools** | Integration and automation | Integrated as a controlled egress channel (0.3), not replaced; no personal credentials in flows | Automation without a user-facing app |

## Who decides, who uses

Information security and IT leadership buy governance; business units carry adoption. A typical
start is **inventory first**: register existing tools during a sanction-free amnesty, assign owners,
then host the first apps from templates.

## What papaia Studio is not for

*(Resolves RF-15; also documents intended use, MFR-08.)*

| Not for | Why | Instead |
|---|---|---|
| Ad-hoc analysis and one-off reports | Nobody builds an app for a question asked once | Spreadsheets, BI tools |
| Offline and workshop-floor use without network | The gateway is required for every data access | Printable forms (PDF export), dedicated offline systems |
| Writing back into ERP and other systems of record (before 2.x) | Write-back needs approved, transactional actions per target system | Use the target system's own forms; papaia Studio collects and approves, exports or hands over via workflow |
| Arbitrary Python or server code (before 0.3 / 2.x) | The runtime is static by design | In-browser Python (0.3), server apps (2.x) |
| Business-critical processes on a single-instance deployment | The gateway fails closed | HA deployment, or keep the process on a system with matching availability |
| High-risk uses in the employment context (ranking, scoring, evaluating employees, recruitment screening, emotion inference) | Prohibited or high-risk under Regulation (EU) 2024/1689 and against co-determination | Not supported; hard-blocked |
| Replacing a DLP or endpoint-security solution | Screen capture and copying cannot be prevented | Organisation-wide DLP and policies |
| Public websites or customer portals | papaia Studio serves authenticated internal users | Web platforms; external forms are planned for 2.x only |

## Remaining bypasses, honestly

Even with papaia Studio, some tools will be built elsewhere: in office-suite low-code tools that are
already licensed, in local notebooks, in spreadsheets for single use. papaia Studio addresses this with
the legacy-tool register, discovery sources (MIG-11, 1.0), and templates for the most common cases
(form + approval + collection table + PDF), rather than claiming to replace everything.
