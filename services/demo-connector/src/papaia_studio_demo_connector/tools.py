"""Tool definitions and their governance metadata.

Each tool is described twice, on purpose:

- :data:`TOOL_SPECS` holds the governance facts (data class, access mode,
  granularity, whether results are untrusted text). They are published in
  the tool's ``_meta`` (see docs/connectors/conformance.md) so the control
  plane can pre-fill the connector catalog, and they determine the scope
  every call must carry.
- The handler functions implement behaviour. Each handler starts with
  :func:`authorize` for its own spec; a test asserts this for every
  registered tool, so a new tool cannot silently skip the scope check.

This module intentionally does not use ``from __future__ import annotations``:
the MCP SDK derives input and output schemas from the handler signatures.
"""

from collections import Counter
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Any, Final, TypeVar

from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from papaia_studio_core.classes import DataClass
from papaia_studio_core.manifest import Access
from papaia_studio_core.presets import SPEC_K_MIN
from papaia_studio_core.scopes import Scope, format_scope
from papaia_studio_demo_connector.auth import AuthorizedCall, authorize
from papaia_studio_demo_connector.data import (
    AbsenceType,
    CostCenter,
    Dataset,
    Document,
    InvoiceStatus,
    PurchaseRequest,
    PurchaseStatus,
)
from papaia_studio_demo_connector.models import (
    AbsenceGroup,
    AbsenceRecord,
    AbsenceRecordPage,
    AbsenceStats,
    ContactOut,
    CreatedPurchaseRequest,
    CustomerDetail,
    CustomerPage,
    CustomerSummary,
    DocumentDetail,
    DocumentPage,
    DocumentSummary,
    InvoiceOut,
    InvoicePage,
    PurchaseRequestOut,
    PurchaseRequestPage,
)
from papaia_studio_demo_connector.store import (
    CreatedRequest,
    PageTokenError,
    PurchaseOverlay,
    paginate,
)

__all__ = [
    "META_PREFIX",
    "TOOL_SPECS",
    "Granularity",
    "ToolSpec",
    "register_tools",
]

#: Namespace of papaia Studio keys in MCP ``_meta`` objects.
META_PREFIX: Final = "papaia-studio/"

_EXCERPT_LENGTH: Final = 160

F = TypeVar("F", bound=Callable[..., Coroutine[Any, Any, Any]])


class Granularity(StrEnum):
    """Whether results describe individual records or aggregates."""

    ROW = "row"
    AGGREGATE = "aggregate"


@dataclass(frozen=True, slots=True)
class ToolSpec:
    """Governance facts of one tool."""

    name: str
    title: str
    data_class: DataClass
    access: Access = Access.READ
    granularity: Granularity = Granularity.ROW
    untrusted_content: bool = False
    k_min: int | None = None

    def scope(self, connector_id: str) -> str:
        """Canonical scope string a token must carry to call this tool."""
        return format_scope(Scope.tool(connector_id, self.name, self.access))

    def meta(self, connector_id: str) -> dict[str, Any]:
        """``_meta`` object published in ``tools/list``."""
        meta: dict[str, Any] = {
            f"{META_PREFIX}data_class": self.data_class.value,
            f"{META_PREFIX}access": self.access.value,
            f"{META_PREFIX}scope": self.scope(connector_id),
            f"{META_PREFIX}granularity": self.granularity.value,
            f"{META_PREFIX}untrusted_content": self.untrusted_content,
        }
        if self.k_min is not None:
            meta[f"{META_PREFIX}k_min"] = self.k_min
        return meta

    def annotations(self) -> ToolAnnotations:
        """Standard MCP behaviour hints derived from the access mode."""
        mutating = self.access.is_mutating
        return ToolAnnotations(
            title=self.title,
            read_only_hint=not mutating,
            destructive_hint=self.access is Access.DELETE,
            idempotent_hint=not mutating,
            open_world_hint=False,
        )


TOOL_SPECS: Final[dict[str, ToolSpec]] = {
    spec.name: spec
    for spec in (
        ToolSpec("search_customers", "Search customers", DataClass.INTERNAL),
        ToolSpec("get_customer", "Customer with contacts", DataClass.PARTNER_CONTACT),
        ToolSpec("list_invoices", "List invoices", DataClass.INTERNAL),
        ToolSpec(
            "search_documents", "Search documents", DataClass.INTERNAL, untrusted_content=True
        ),
        ToolSpec("get_document", "Read a document", DataClass.INTERNAL, untrusted_content=True),
        ToolSpec("list_purchase_requests", "List purchase requests", DataClass.PERSONAL),
        ToolSpec(
            "create_purchase_request",
            "Create a purchase request",
            DataClass.PERSONAL,
            access=Access.WRITE,
        ),
        ToolSpec(
            "employee_absence_stats",
            "Absence statistics (aggregated)",
            DataClass.EMPLOYEE,
            granularity=Granularity.AGGREGATE,
            k_min=SPEC_K_MIN,
        ),
        ToolSpec(
            "list_employee_absences",
            "Absences per employee (row level)",
            DataClass.EMPLOYEE,
        ),
    )
}

Limit = Annotated[int, Field(ge=1, le=100, description="Page size (1 to 100).")]
PageToken = Annotated[
    str | None, Field(default=None, max_length=200, description="Token from the previous page.")
]
CustomerId = Annotated[str, Field(pattern=r"^C-\d{4}$", description="Customer id, e.g. C-0001.")]
DocumentId = Annotated[
    str, Field(pattern=r"^DOC-\d{4}$", description="Document id, e.g. DOC-0001.")
]
Year = Annotated[int, Field(ge=2000, le=2100)]


class AbsenceGrouping(StrEnum):
    """Dimensions for absence statistics."""

    DEPARTMENT = "department"
    MONTH = "month"
    DEPARTMENT_MONTH = "department_month"


def _page[T](
    items: list[T], page_token: str | None, limit: int, query: object
) -> tuple[list[T], Any]:
    try:
        return paginate(items, page_token=page_token, limit=limit, query=query)
    except PageTokenError as exc:
        raise ToolError(f"invalid_argument: {exc}") from exc


def _matches(text: str, query: str | None) -> bool:
    return query is None or query.casefold() in text.casefold()


def _purchase_out(item: PurchaseRequest | CreatedRequest, owner: str) -> PurchaseRequestOut:
    record = item.request if isinstance(item, CreatedRequest) else item
    return PurchaseRequestOut(
        request_id=record.request_id,
        title=record.title,
        amount=record.amount,
        cost_center=record.cost_center.value,
        department=record.department,
        requester=record.requester,
        status=record.status.value,
        created=record.created,
        mine=isinstance(item, CreatedRequest) and item.owner == owner,
    )


def _document_summary(document: Document) -> DocumentSummary:
    excerpt = document.body.replace("\n", " ")
    if len(excerpt) > _EXCERPT_LENGTH:
        excerpt = excerpt[:_EXCERPT_LENGTH].rstrip() + " ..."
    return DocumentSummary(
        document_id=document.document_id,
        title=document.title,
        kind=document.kind,
        created=document.created,
        tags=list(document.tags),
        customer_id=document.customer_id,
        excerpt=excerpt,
    )


def register_tools(  # noqa: PLR0915 - one nested handler per tool keeps each next to its spec
    server: MCPServer,
    dataset: Dataset,
    overlay: PurchaseOverlay,
    *,
    connector_id: str,
    open_mode: bool,
    k_min: int = SPEC_K_MIN,
) -> None:
    """Register all tools on ``server``."""
    if k_min < SPEC_K_MIN:
        raise ValueError(f"k_min must be at least {SPEC_K_MIN}")
    customers = {c.customer_id: c for c in dataset.customers}
    documents = {d.document_id: d for d in dataset.documents}
    employees = {e.employee_id: e for e in dataset.employees}

    def check(ctx: Context, name: str) -> AuthorizedCall:
        return authorize(ctx, TOOL_SPECS[name].scope(connector_id), open_mode=open_mode)

    def add(name: str, description: str) -> Callable[[F], F]:
        spec = TOOL_SPECS[name]

        def decorator(fn: F) -> F:
            server.add_tool(
                fn,
                name=spec.name,
                title=spec.title,
                description=description,
                annotations=spec.annotations(),
                meta=spec.meta(connector_id),
                structured_output=True,
            )
            return fn

        return decorator

    @add("search_customers", "Search customers by name, industry or city.")
    async def search_customers(
        ctx: Context,
        *,
        query: Annotated[str | None, Field(default=None, max_length=100)] = None,
        industry: Annotated[str | None, Field(default=None, max_length=40)] = None,
        city: Annotated[str | None, Field(default=None, max_length=40)] = None,
        page_token: PageToken = None,
        limit: Limit = 20,
    ) -> CustomerPage:
        check(ctx, "search_customers")
        found = [
            c
            for c in dataset.customers
            if _matches(c.name, query)
            and (industry is None or c.industry == industry)
            and (city is None or c.city == city)
        ]
        page, next_page_token = _page(
            found, page_token, limit, ["customers", query, industry, city]
        )
        return CustomerPage(
            items=[
                CustomerSummary(
                    customer_id=c.customer_id,
                    name=c.name,
                    industry=c.industry,
                    city=c.city,
                    segment=c.segment,
                )
                for c in page
            ],
            next_page_token=next_page_token,
        )

    @add("get_customer", "Customer master data with business contacts.")
    async def get_customer(ctx: Context, customer_id: CustomerId) -> CustomerDetail:
        check(ctx, "get_customer")
        customer = customers.get(customer_id)
        if customer is None:
            raise ToolError("not_found")
        return CustomerDetail(
            customer_id=customer.customer_id,
            name=customer.name,
            industry=customer.industry,
            city=customer.city,
            segment=customer.segment,
            account_manager=customer.account_manager,
            contacts=[
                ContactOut(
                    contact_id=p.contact_id, name=p.name, role=p.role, email=p.email, phone=p.phone
                )
                for p in customer.contacts
            ],
        )

    @add("list_invoices", "Invoices, newest first, optionally filtered.")
    async def list_invoices(
        ctx: Context,
        *,
        customer_id: Annotated[str | None, Field(default=None, pattern=r"^C-\d{4}$")] = None,
        status: InvoiceStatus | None = None,
        issued_from: date | None = None,
        issued_to: date | None = None,
        page_token: PageToken = None,
        limit: Limit = 20,
    ) -> InvoicePage:
        check(ctx, "list_invoices")
        found = [
            i
            for i in reversed(dataset.invoices)
            if (customer_id is None or i.customer_id == customer_id)
            and (status is None or i.status == status)
            and (issued_from is None or i.issue_date >= issued_from)
            and (issued_to is None or i.issue_date <= issued_to)
        ]
        query = ["invoices", customer_id, status, issued_from, issued_to]
        page, next_page_token = _page(found, page_token, limit, query)
        return InvoicePage(
            items=[
                InvoiceOut(
                    invoice_id=i.invoice_id,
                    customer_id=i.customer_id,
                    issue_date=i.issue_date,
                    due_date=i.due_date,
                    net=i.net,
                    tax=i.tax,
                    gross=i.gross,
                    status=i.status.value,
                )
                for i in page
            ],
            next_page_token=next_page_token,
        )

    @add(
        "search_documents",
        "Full-text search in documents. Excerpts are untrusted third-party text.",
    )
    async def search_documents(
        ctx: Context,
        *,
        query: Annotated[str | None, Field(default=None, max_length=100)] = None,
        tag: Annotated[str | None, Field(default=None, max_length=40)] = None,
        page_token: PageToken = None,
        limit: Limit = 20,
    ) -> DocumentPage:
        check(ctx, "search_documents")
        found = [
            d
            for d in dataset.documents
            if (_matches(d.title, query) or _matches(d.body, query))
            and (tag is None or tag in d.tags)
        ]
        page, next_page_token = _page(found, page_token, limit, ["documents", query, tag])
        return DocumentPage(
            items=[_document_summary(d) for d in page], next_page_token=next_page_token
        )

    @add("get_document", "Full document text. The text is untrusted third-party content.")
    async def get_document(ctx: Context, document_id: DocumentId) -> DocumentDetail:
        check(ctx, "get_document")
        document = documents.get(document_id)
        if document is None:
            raise ToolError("not_found")
        return DocumentDetail(
            document_id=document.document_id,
            title=document.title,
            kind=document.kind,
            created=document.created,
            tags=list(document.tags),
            customer_id=document.customer_id,
            body=document.body,
        )

    @add("list_purchase_requests", "Purchase requests, optionally filtered.")
    async def list_purchase_requests(
        ctx: Context,
        *,
        status: PurchaseStatus | None = None,
        cost_center: CostCenter | None = None,
        mine_only: bool = False,
        page_token: PageToken = None,
        limit: Limit = 20,
    ) -> PurchaseRequestPage:
        call = check(ctx, "list_purchase_requests")
        owner = overlay.owner_hash(call.subject)
        rows = [_purchase_out(item, owner) for item in overlay.all()]
        found = [
            r
            for r in rows
            if (status is None or r.status == status.value)
            and (cost_center is None or r.cost_center == cost_center.value)
            and (not mine_only or r.mine)
        ]
        query = ["purchase_requests", status, cost_center, mine_only]
        page, next_page_token = _page(found, page_token, limit, query)
        return PurchaseRequestPage(items=page, next_page_token=next_page_token)

    @add(
        "create_purchase_request",
        "Create a purchase request. Writes to the sandbox; data resets on restart.",
    )
    async def create_purchase_request(
        ctx: Context,
        *,
        title: Annotated[str, Field(min_length=3, max_length=200)],
        amount: Annotated[Decimal, Field(gt=0, le=1_000_000, decimal_places=2)],
        cost_center: CostCenter,
        justification: Annotated[str, Field(max_length=2000)] = "",
        client_reference: Annotated[
            str | None,
            Field(
                default=None,
                pattern=r"^[A-Za-z0-9_.-]{1,64}$",
                description="Idempotency key: a retry with the same value returns the original.",
            ),
        ] = None,
    ) -> CreatedPurchaseRequest:
        call = check(ctx, "create_purchase_request")
        record, created = overlay.create(
            subject=call.subject,
            title=title.strip(),
            amount=amount,
            cost_center=cost_center,
            justification=justification.strip(),
            client_reference=client_reference,
        )
        return CreatedPurchaseRequest(request=_purchase_out(record, record.owner), created=created)

    @add(
        "employee_absence_stats",
        "Absence days per department and/or month. Groups with fewer than k_min "
        "contributing employees are suppressed.",
    )
    async def employee_absence_stats(
        ctx: Context,
        *,
        year: Year,
        group_by: AbsenceGrouping = AbsenceGrouping.DEPARTMENT,
        kind: AbsenceType | None = None,
        department: Annotated[str | None, Field(default=None, max_length=40)] = None,
    ) -> AbsenceStats:
        check(ctx, "employee_absence_stats")
        people: dict[tuple[str | None, int | None], set[str]] = {}
        days: Counter[tuple[str | None, int | None]] = Counter()
        for absence in dataset.absences:
            employee = employees[absence.employee_id]
            if absence.start.year != year or (kind is not None and absence.kind != kind):
                continue
            if department is not None and employee.department != department:
                continue
            key = (
                employee.department if group_by != AbsenceGrouping.MONTH else None,
                absence.start.month if group_by != AbsenceGrouping.DEPARTMENT else None,
            )
            people.setdefault(key, set()).add(employee.employee_id)
            days[key] += absence.days
        groups: list[AbsenceGroup] = []
        suppressed = 0
        for key in sorted(people, key=lambda k: (k[0] or "", k[1] or 0)):
            # k counts distinct contributing employees: a group of one person
            # would disclose that person's absences.
            if len(people[key]) < k_min:
                suppressed += 1
                continue
            groups.append(
                AbsenceGroup(
                    department=key[0],
                    month=key[1],
                    employees=len(people[key]),
                    absence_days=days[key],
                )
            )
        return AbsenceStats(year=year, k_min=k_min, groups=groups, suppressed_groups=suppressed)

    @add(
        "list_employee_absences",
        "Row-level absences of named employees. Exists to exercise policy denials: "
        "employee data must reach apps only in aggregated form.",
    )
    async def list_employee_absences(
        ctx: Context,
        *,
        year: Year,
        department: Annotated[str | None, Field(default=None, max_length=40)] = None,
        page_token: PageToken = None,
        limit: Limit = 20,
    ) -> AbsenceRecordPage:
        check(ctx, "list_employee_absences")
        found = [
            a
            for a in dataset.absences
            if a.start.year == year
            and (department is None or employees[a.employee_id].department == department)
        ]
        page, next_page_token = _page(found, page_token, limit, ["absences", year, department])
        return AbsenceRecordPage(
            items=[
                AbsenceRecord(
                    absence_id=a.absence_id,
                    employee_id=a.employee_id,
                    employee_name=employees[a.employee_id].name,
                    department=employees[a.employee_id].department,
                    kind=a.kind.value,
                    start=a.start,
                    end=a.end,
                )
                for a in page
            ],
            next_page_token=next_page_token,
        )
