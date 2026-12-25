"""The ``papaia-studio`` command line (spec section 11, ADR-0013, ADR-0022).

Author commands: ``init``, ``dev``, ``check``, ``push``, ``pull``, ``diff``,
``log``, ``drafts``, ``restore``, ``request-review``, ``versions``,
``rollback`` (preview and console link). Account commands: ``login``, ``logout``, ``whoami``,
``doctor``. Administration: ``admin apply`` and ``admin export``.

The module only parses arguments and renders results; the logic lives in the
modules it calls, which are tested on their own.

Conventions every command follows:

* ``--json`` prints one JSON document on stdout and nothing else there; an
  error becomes ``{"error": {"message", "code", "status"}}`` on stdout with a
  non-zero exit code, so scripts can parse both outcomes.
* Errors are one plain-language sentence (German with ``--lang de``) followed
  by the stable reason code, e.g. ``(reason: draft_moved)``.
* Exit codes: ``0`` success, ``1`` a negative result the person can act on,
  ``2`` the command could not run (see :mod:`papaia_studio_cli.errors`).
* Nothing here publishes, approves, rolls back or requests a release: that
  is a human click in the console (spec principle 8). ``request-review`` and
  ``rollback`` show what would happen and print the console link.
"""

from __future__ import annotations

import asyncio
import functools
import json
import os
import shutil
import webbrowser
from collections.abc import Callable, Coroutine, Sequence
from pathlib import Path
from typing import Annotated, Any, Final

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from papaia_studio_cli import __version__, oauth
from papaia_studio_cli.admin import Action, apply_plan, build_plan, documents_from_server
from papaia_studio_cli.api import DEFAULT_DRAFT, ApiClient
from papaia_studio_cli.bundling import collect_bundle
from papaia_studio_cli.checking import (
    FailOn,
    FixRun,
    exit_code_for,
    fixes_json,
    render_fixes,
    render_report,
    report_json,
    run_fixes,
    run_local_check,
)
from papaia_studio_cli.config import Settings, resolve_server
from papaia_studio_cli.configdocs import (
    EXPORTABLE,
    ConfigError,
    ConfigKind,
    document_name,
    dump_documents,
    load_path,
)
from papaia_studio_cli.credentials import CredentialStore, default_store
from papaia_studio_cli.doctor import Status, run_doctor
from papaia_studio_cli.errors import (
    EXIT_FAILURE,
    EXIT_NEGATIVE,
    ApiError,
    CliError,
    error_json,
    plain_message_for,
)
from papaia_studio_cli.messages import normalize_locale
from papaia_studio_cli.session import SessionContext, open_api
from papaia_studio_cli.templates import (
    TemplateError,
    list_templates,
    load_template,
    personalize_manifest,
)
from papaia_studio_cli.workflows import (
    FileDiff,
    diff_commits,
    diff_local,
    manifest_of,
    plan_rollback,
    pull_draft,
    push_bundle,
    resolve_app,
    restore_commit,
    review_preview,
    rollback_link,
    write_files,
)

__all__ = ["app", "main"]

_HTTP_SERVER_ERROR: Final = 500
DEFAULT_DEV_PORT: Final = 4870

app = typer.Typer(
    name="papaia-studio",
    help="Build, check and push papaia Studio apps. Publishing happens in the console.",
    no_args_is_help=True,
    add_completion=True,
    pretty_exceptions_enable=False,
    rich_markup_mode=None,
)
admin_app = typer.Typer(help="Configuration as code for platform administrators.")
drafts_app = typer.Typer(help="List and create drafts of an app.")
app.add_typer(admin_app, name="admin")
app.add_typer(drafts_app, name="drafts")

out = Console(highlight=False, soft_wrap=True)
err = Console(stderr=True, highlight=False, soft_wrap=True)

#: Hook for tests: produces the credential store used by commands.
store_factory: Callable[[], CredentialStore] = default_store
#: Hook for tests: opens a URL in the browser.
open_browser: Callable[[str], bool] = webbrowser.open

_state: dict[str, str | None] = {"lang": None}


def _locale(explicit: str | None = None) -> str:
    return normalize_locale(
        explicit
        or _state.get("lang")
        or os.environ.get("PAPAIA_STUDIO_LANG")
        or os.environ.get("LC_ALL")
        or os.environ.get("LANG")
    )


def _emit_json(data: Any) -> None:
    typer.echo(json.dumps(data, indent=2, ensure_ascii=False, default=str))


def _fail(text: str, code: str | None, exit_code: int, as_json: bool, status: int | None) -> None:
    if as_json:
        _emit_json(error_json(text, code, status))
        return
    label = "Fehler" if _locale() == "de" else "Error"
    reason = f" [dim](reason: {escape(code)})[/]" if code else ""
    err.print(f"[bold red]{label}:[/] {escape(text)}{reason}")


def handle_errors[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    """Turn :class:`CliError` and :class:`ApiError` into a message and exit code."""

    @functools.wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        as_json = bool(kwargs.get("as_json", False))
        try:
            return func(*args, **kwargs)
        except CliError as exc:
            _fail(exc.message, exc.code, exc.exit_code, as_json, None)
            raise typer.Exit(exc.exit_code) from None
        except ApiError as exc:
            code = EXIT_FAILURE if exc.status >= _HTTP_SERVER_ERROR else EXIT_NEGATIVE
            _fail(plain_message_for(exc, _locale()), exc.effective_code, code, as_json, exc.status)
            if exc.findings and not as_json:
                for finding in exc.findings[:10]:
                    where = finding.get("file") or "(bundle)"
                    err.print(f"  - {escape(str(finding.get('code')))} {escape(str(where))}")
            raise typer.Exit(code) from None

    return wrapper


def _run[T](coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


def _context(server: str | None) -> SessionContext:
    return SessionContext(resolve_server(server), store_factory())


ServerOption = Annotated[
    str | None,
    typer.Option("--server", help="papaia Studio address, e.g. https://tools.example.com."),
]
JsonOption = Annotated[bool, typer.Option("--json", help="Machine-readable JSON output.")]
PathArgument = Annotated[
    Path, typer.Argument(help="App directory.", file_okay=False, resolve_path=True)
]
AppOption = Annotated[
    str | None, typer.Option("--app", help="App slug (default: from papaia-studio.yaml).")
]
DraftOption = Annotated[str, typer.Option("--draft", "-d", help="Draft name.")]


def _version_callback(value: bool) -> None:
    if value:
        out.print(f"papaia-studio {__version__}")
        raise typer.Exit


@app.callback()
def _root(
    version: Annotated[
        bool,
        typer.Option("--version", callback=_version_callback, is_eager=True, help="Show version."),
    ] = False,
    lang: Annotated[
        str | None,
        typer.Option(
            "--lang", help="Message language: en or de (default: PAPAIA_STUDIO_LANG, LANG)."
        ),
    ] = None,
) -> None:
    """Build, check and push papaia Studio apps. Publishing happens in the console."""
    _state["lang"] = lang


def _slug_for(path: Path, app_slug: str | None) -> str:
    if app_slug:
        return app_slug
    return manifest_of(dict(collect_bundle(path).files)).metadata.slug


def _print_diffs(diffs: Sequence[FileDiff], *, stat_only: bool) -> None:
    symbols = {"added": "[green]A[/]", "modified": "[yellow]M[/]", "deleted": "[red]D[/]"}
    for item in diffs:
        out.print(f"{symbols[item.status.value]} {escape(item.path)}")
    if stat_only:
        return
    for item in diffs:
        if item.patch:
            out.print(item.patch, markup=False, highlight=False, end="")
        elif item.patch is None:
            out.print(f"[dim]Binary or large file {escape(item.path)} differs.[/]")


# ---------------------------------------------------------------------------
# init
# ---------------------------------------------------------------------------
@app.command()
@handle_errors
def init(  # noqa: PLR0917 - one parameter per command-line option
    directory: Annotated[
        Path | None, typer.Argument(help="New app directory (its name becomes the slug).")
    ] = None,
    template: Annotated[
        str | None, typer.Option("--template", "-t", help="Starter template to copy.")
    ] = None,
    name: Annotated[str | None, typer.Option(help="Display name of the app.")] = None,
    slug: Annotated[str | None, typer.Option(help="App address; default: directory name.")] = None,
    list_only: Annotated[
        bool, typer.Option("--list", help="List the available templates and exit.")
    ] = False,
    as_json: JsonOption = False,
) -> None:
    """Create a new app from a starter template."""
    if list_only or template is None:
        templates = list_templates()
        if not templates:
            raise CliError(
                "No templates are installed. Set PAPAIA_STUDIO_TEMPLATES_DIR.", code="no_templates"
            )
        if as_json:
            _emit_json([{"name": t.name, "description": t.description} for t in templates])
            return
        table = Table("Template", "Description", show_header=True, header_style="bold")
        for item in templates:
            table.add_row(item.name, item.description)
        out.print(table)
        if template is None and not list_only:
            out.print("Choose one with: papaia-studio init <directory> --template <name>")
        return
    if directory is None:
        raise CliError(
            "Name the new app directory, e.g. 'papaia-studio init my-app --template ...'."
        )
    target = directory.resolve()
    if target.exists() and (not target.is_dir() or any(target.iterdir())):
        raise CliError(
            f"{directory} already exists and is not empty. Choose another directory.",
            code="target_not_empty",
        )
    try:
        files = personalize_manifest(load_template(template), slug or target.name, name)
    except TemplateError as exc:
        raise CliError(str(exc), code="template_error") from exc
    created_root = not target.exists()
    try:
        for rel, content in sorted(files.items()):
            path = target / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
    except OSError as exc:
        if created_root:
            shutil.rmtree(target, ignore_errors=True)
        raise CliError(f"Could not create the app directory: {exc.strerror}.") from exc
    if as_json:
        _emit_json({"directory": str(target), "template": template, "files": sorted(files)})
        return
    out.print(f"[green]Created[/] {directory} from template '{template}' ({len(files)} files).")
    out.print(f"Next: cd {directory} && papaia-studio dev")


# ---------------------------------------------------------------------------
# dev
# ---------------------------------------------------------------------------
@app.command()
@handle_errors
def dev(
    path: PathArgument = Path(),
    port: Annotated[
        int, typer.Option(min=1024, max=65534, help="Shell port; the app uses port + 1.")
    ] = DEFAULT_DEV_PORT,
    fixtures: Annotated[
        Path | None,
        typer.Option(help="JSON file with recorded responses, merged over fixtures/*.json."),
    ] = None,
) -> None:
    """Run the app locally: shell, sandboxed iframe with production CSP, mock gateway."""
    from papaia_studio_cli.dev.server import (  # noqa: PLC0415 - keeps other commands fast
        DevServerConfig,
        describe,
        find_sdk_dist,
        run_dev_server,
    )

    if not path.is_dir():
        raise CliError(f"{path} is not a directory.")
    config = DevServerConfig(
        app_dir=path,
        sdk_dist=find_sdk_dist(),
        shell_port=port,
        app_port=port + 1,
        recorded=fixtures.resolve() if fixtures is not None else None,
    )
    for problem in config.state().problems:
        err.print(f"[yellow]Note:[/] {problem}")
    urls = describe(config)
    out.print(f"Open [bold]{urls['shell']}[/] (app served from {urls['app']}). Ctrl+C stops.")

    def reloaded() -> None:
        out.print("[dim]Change detected, reloading the app.[/]")

    try:
        _run(run_dev_server(config, reloaded))
    except KeyboardInterrupt:
        out.print("Stopped.")


# ---------------------------------------------------------------------------
# check
# ---------------------------------------------------------------------------
@app.command()
@handle_errors
def check(  # noqa: PLR0917 - one parameter per command-line option
    path: PathArgument = Path(),
    as_json: JsonOption = False,
    preset: Annotated[str, typer.Option(help="Governance preset to check against.")] = "midsize",
    catalog: Annotated[
        Path | None,
        typer.Option(help="Connector/view/LLM catalog (config-as-code file or directory)."),
    ] = None,
    fail_on: Annotated[
        FailOn, typer.Option(help="Lowest severity that fails the check.")
    ] = FailOn.BLOCK,
    show_info: Annotated[bool, typer.Option("--all", help="Also show notes.")] = False,
    lang: Annotated[str | None, typer.Option(help="Message language: en or de.")] = None,
    fix: Annotated[
        bool,
        typer.Option(
            "--fix",
            help="Apply safe automatic fixes to the files, then check again.",
        ),
    ] = False,
) -> None:
    """Run the server's check pipeline locally (exit 0 ok, 1 findings, 2 error)."""
    result = run_local_check(path, preset=preset, catalog=catalog)
    locale = _locale(lang)
    fixes: FixRun | None = None
    if fix:
        fixes = run_fixes(result)
        if fixes.written:
            result = run_local_check(path, preset=preset, catalog=catalog)
    if as_json:
        data = report_json(result.report, locale)
        if fixes is not None:
            data["fixes"] = fixes_json(fixes)
        _emit_json(data)
    else:
        if fixes is not None:
            render_fixes(out, fixes, locale)
        render_report(out, result, locale, show_info=show_info)
    raise typer.Exit(exit_code_for(result.report, fail_on))


# ---------------------------------------------------------------------------
# login / logout / whoami / doctor
# ---------------------------------------------------------------------------
async def _login(server: str, store: CredentialStore, *, browser: bool, quiet: bool) -> str:
    async with ApiClient.new_http_client() as client:
        metadata = await oauth.discover(client, server)
        authorization = await oauth.start_device_authorization(client, metadata)
        link = authorization.verification_uri_complete or authorization.verification_uri
        console = err if quiet else out
        console.print(f"Open [bold]{escape(link)}[/] in your browser")
        console.print(f"and confirm the code [bold]{escape(authorization.user_code)}[/].")
        console.print("Check that the code shown in the browser is the same before you confirm.")
        if browser:
            open_browser(link)
        console.print("[dim]Waiting for confirmation...[/]")
        token = await oauth.poll_for_token(client, metadata, authorization)
    return store.save(server, token)


@app.command()
@handle_errors
def login(
    server: ServerOption = None,
    browser: Annotated[
        bool, typer.Option("--open/--no-open", help="Open the confirmation page in a browser.")
    ] = False,
    as_json: JsonOption = False,
) -> None:
    """Log in with your company account (device code; no password typed here)."""
    target = resolve_server(server)
    location = _run(_login(target, store_factory(), browser=browser, quiet=as_json))
    Settings(server=target).save()
    keychain = location == "keyring"
    if as_json:
        _emit_json({"server": target, "storage": "keyring" if keychain else "file"})
        return
    if keychain:
        out.print(f"[green]Logged in[/] to {target}. Session stored in the system keychain.")
        return
    out.print(f"[green]Logged in[/] to {target}.")
    err.print(
        f"[yellow]Warning:[/] no system keychain is available. The session is stored in "
        f"{escape(location)}, readable by your user account only. Anyone with access to this "
        "account can use it; run 'papaia-studio logout' when you are done on shared machines."
    )


async def _logout(server: str, store: CredentialStore) -> bool:
    token = store.load(server)
    if token is None or os.environ.get("PAPAIA_STUDIO_TOKEN"):
        return False
    async with ApiClient.new_http_client() as client:
        try:
            metadata = await oauth.discover(client, server)
        except CliError:
            return False
        return await oauth.revoke(client, metadata, token)


@app.command()
@handle_errors
def logout(server: ServerOption = None, as_json: JsonOption = False) -> None:
    """End the session at the server and forget it on this computer."""
    target = resolve_server(server)
    store = store_factory()
    revoked = _run(_logout(target, store))
    store.delete(target)
    if as_json:
        _emit_json({"server": target, "revoked": revoked, "deleted": True})
        return
    out.print(f"Logged out from {target}.")
    if not revoked:
        err.print(
            "[yellow]Note:[/] the server could not confirm that the session was ended; it "
            "expires on its own. The local copy was deleted."
        )


@app.command()
@handle_errors
def whoami(server: ServerOption = None, as_json: JsonOption = False) -> None:
    """Show who you are signed in as, your qualification and platform roles."""

    async def run() -> dict[str, Any]:
        async with open_api(_context(server)) as api:
            return await api.me()

    me = _run(run())
    if as_json:
        _emit_json(me)
        return
    qualification = me.get("qualification")
    level = qualification.get("level") if isinstance(qualification, dict) else None
    valid = qualification.get("valid_until") if isinstance(qualification, dict) else None
    raw_roles = me.get("roles")
    roles: list[Any] = raw_roles if isinstance(raw_roles, list) else []
    out.print(
        f"Signed in as [bold]{escape(str(me.get('sub')))}[/] ({escape(str(me.get('tenant')))})"
    )
    out.print(
        f"Qualification: {escape(str(level or 'none'))}"
        + (f", valid until {valid}" if valid else "")
    )
    out.print("Platform roles: " + (", ".join(escape(str(r)) for r in roles) or "none"))


@app.command()
@handle_errors
def doctor(server: ServerOption = None, as_json: JsonOption = False) -> None:
    """Check installation, connection, login and API access, and say what to fix."""
    checks = _run(run_doctor(server, store_factory()))
    failed = any(c.status is Status.FAIL for c in checks)
    if as_json:
        _emit_json({"ok": not failed, "checks": [c.to_dict() for c in checks]})
    else:
        style = {
            Status.OK: "[green]ok  [/]",
            Status.WARN: "[yellow]warn[/]",
            Status.FAIL: "[bold red]FAIL[/]",
            Status.SKIP: "[dim]skip[/]",
        }
        for item in checks:
            out.print(f"{style[item.status]} {item.name:<17} {escape(item.message)}")
            if item.hint:
                out.print(f"     {'':<17} [dim]{escape(item.hint)}[/]")
    raise typer.Exit(EXIT_NEGATIVE if failed else 0)


# ---------------------------------------------------------------------------
# push / pull / diff / log / drafts / restore / request-review
# ---------------------------------------------------------------------------
@app.command()
@handle_errors
def push(  # noqa: PLR0917 - one parameter per command-line option
    path: PathArgument = Path(),
    message: Annotated[str, typer.Option("--message", "-m", help="Change note.")] = "Update",
    draft: DraftOption = DEFAULT_DRAFT,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Show what would be pushed, push nothing.")
    ] = False,
    server: ServerOption = None,
    as_json: JsonOption = False,
) -> None:
    """Check the app and upload it as a commit to a draft (publishing is done in the console)."""
    result = run_local_check(path)
    if result.report.blocked and not as_json:
        render_report(err, result, _locale(), show_info=False)
    files = dict(collect_bundle(path).files)

    if dry_run:

        async def preview() -> Any:
            async with open_api(_context(server)) as api:
                return await diff_local(api, files, draft)

        _, _, diffs = _run(preview())
        if as_json:
            _emit_json({"dry_run": True, "changes": [d.to_dict() for d in diffs]})
        elif diffs:
            _print_diffs(diffs, stat_only=True)
        else:
            out.print("Nothing to push; the draft is up to date.")
        return

    async def run() -> Any:
        async with open_api(_context(server)) as api:
            return await push_bundle(api, files, result.report, message=message, draft=draft)

    pushed = _run(run())
    if as_json:
        _emit_json(pushed.to_dict())
        return
    if not pushed.changes:
        out.print("Nothing changed; the draft is up to date.")
        return
    verb = "Created app and pushed" if pushed.created_app else "Pushed"
    out.print(
        f"[green]{verb}[/] {len(pushed.changes)} file change(s) to draft '{pushed.draft}' "
        f"(commit {str(pushed.commit)[:12]})."
    )
    out.print("Next: 'papaia-studio request-review' shows the review impact and the console link.")


@app.command()
@handle_errors
def pull(  # noqa: PLR0917 - one parameter per command-line option
    slug: Annotated[str, typer.Argument(help="App slug.")],
    directory: Annotated[
        Path | None, typer.Argument(help="Target directory (default: the slug).")
    ] = None,
    draft: DraftOption = DEFAULT_DRAFT,
    force: Annotated[
        bool, typer.Option("--force", help="Write into a non-empty directory.")
    ] = False,
    server: ServerOption = None,
    as_json: JsonOption = False,
) -> None:
    """Download the files of a draft, e.g. after editing it in the console builder."""

    async def run() -> Any:
        async with open_api(_context(server)) as api:
            return await pull_draft(api, slug, draft)

    _, head, files = _run(run())
    target = directory or Path(slug)
    written = write_files(target, files, overwrite=force)
    if as_json:
        _emit_json(
            {"directory": str(target.resolve()), "commit": head.head_sha, "files": sorted(files)}
        )
        return
    out.print(f"[green]Pulled[/] {len(written)} file(s) of draft '{draft}' into {target}.")


@app.command()
@handle_errors
def diff(  # noqa: PLR0917 - one parameter per command-line option
    path: PathArgument = Path(),
    app_slug: AppOption = None,
    draft: DraftOption = DEFAULT_DRAFT,
    from_commit: Annotated[
        str | None, typer.Option("--from", help="Compare this commit ...")
    ] = None,
    to_commit: Annotated[str | None, typer.Option("--to", help="... with this commit.")] = None,
    stat_only: Annotated[bool, typer.Option("--stat", help="Only list changed files.")] = False,
    server: ServerOption = None,
    as_json: JsonOption = False,
) -> None:
    """Show changes: local directory against a draft, or between two commits."""
    if (from_commit is None) != (to_commit is None):
        raise CliError("Give both --from and --to, or neither.", EXIT_NEGATIVE, code="usage")

    async def run() -> list[FileDiff]:
        async with open_api(_context(server)) as api:
            if from_commit is not None and to_commit is not None:
                found = await resolve_app(api, _slug_for(path, app_slug))
                return await diff_commits(api, found, from_commit, to_commit)
            _, _, diffs = await diff_local(api, dict(collect_bundle(path).files), draft)
            return diffs

    diffs = _run(run())
    if as_json:
        _emit_json([d.to_dict() for d in diffs])
        return
    if not diffs:
        out.print("No differences.")
        return
    _print_diffs(diffs, stat_only=stat_only)


@app.command()
@handle_errors
def log(
    path: PathArgument = Path(),
    app_slug: AppOption = None,
    draft: Annotated[
        str | None, typer.Option("--draft", "-d", help="Only commits of this draft.")
    ] = None,
    server: ServerOption = None,
    as_json: JsonOption = False,
) -> None:
    """Show the commit history (console, CLI and builder changes in one history)."""
    slug = _slug_for(path, app_slug)

    async def run() -> Any:
        async with open_api(_context(server)) as api:
            found = await resolve_app(api, slug)
            return await api.list_commits(found.id, draft)

    commits = sorted(_run(run()), key=lambda c: c.created_at, reverse=True)
    if as_json:
        _emit_json(
            [
                {
                    "sha": c.sha,
                    "parent": c.parent_sha,
                    "draft": c.draft,
                    "message": c.message,
                    "via": c.via,
                    "created_at": c.created_at,
                }
                for c in commits
            ]
        )
        return
    table = Table("Commit", "Draft", "Via", "Created", "Message", show_header=True)
    for c in commits:
        table.add_row(c.sha[:12], c.draft, c.via, c.created_at, escape(c.message))
    out.print(table)


@drafts_app.command("list")
@handle_errors
def drafts_list(
    path: PathArgument = Path(),
    app_slug: AppOption = None,
    server: ServerOption = None,
    as_json: JsonOption = False,
) -> None:
    """List the drafts of the app."""
    slug = _slug_for(path, app_slug)

    async def run() -> Any:
        async with open_api(_context(server)) as api:
            found = await resolve_app(api, slug)
            return await api.list_drafts(found.id)

    drafts = _run(run())
    if as_json:
        _emit_json(
            [{"name": d.name, "head": d.head_sha, "updated_at": d.updated_at} for d in drafts]
        )
        return
    table = Table("Draft", "Head", "Updated", show_header=True)
    for d in drafts:
        table.add_row(d.name, d.head_sha[:12], d.updated_at or "-")
    out.print(table)


@drafts_app.command("create")
@handle_errors
def drafts_create(  # noqa: PLR0917 - one parameter per command-line option
    name: Annotated[str, typer.Argument(help="Name of the new draft, e.g. 'new-layout'.")],
    path: Annotated[Path, typer.Option("--path", help="App directory.")] = Path(),
    app_slug: AppOption = None,
    from_commit: Annotated[
        str | None, typer.Option("--from", help="Start from this commit (default: main).")
    ] = None,
    server: ServerOption = None,
    as_json: JsonOption = False,
) -> None:
    """Start a new draft, so work in progress does not disturb 'main'."""
    slug = _slug_for(path, app_slug)

    async def run() -> Any:
        async with open_api(_context(server)) as api:
            found = await resolve_app(api, slug)
            return await api.create_draft(found.id, name, from_commit)

    created = _run(run())
    if as_json:
        _emit_json({"name": created.name, "head": created.head_sha})
        return
    out.print(f"[green]Created[/] draft '{created.name}'. Push to it with --draft {created.name}.")


@app.command()
@handle_errors
def restore(  # noqa: PLR0917 - one parameter per command-line option
    commit: Annotated[str, typer.Argument(help="Commit whose state the draft gets back.")],
    path: Annotated[Path, typer.Option("--path", help="App directory.")] = Path(),
    app_slug: AppOption = None,
    draft: DraftOption = DEFAULT_DRAFT,
    message: Annotated[str | None, typer.Option("--message", "-m", help="Change note.")] = None,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Do not ask for confirmation.")] = False,
    server: ServerOption = None,
    as_json: JsonOption = False,
) -> None:
    """Restore an earlier state of a draft as a new commit (history stays intact)."""
    slug = _slug_for(path, app_slug)
    if (
        not yes
        and not as_json
        and not typer.confirm(
            f"Restore draft '{draft}' of '{slug}' to commit {commit[:12]}?", default=False
        )
    ):
        raise CliError("Restore cancelled.", EXIT_NEGATIVE, code="cancelled")

    async def run() -> Any:
        async with open_api(_context(server)) as api:
            found = await resolve_app(api, slug)
            return await restore_commit(api, found, commit, draft=draft, message=message)

    created, diffs = _run(run())
    if as_json:
        _emit_json(
            {"commit": created.sha if created else None, "changes": [d.to_dict() for d in diffs]}
        )
        return
    if created is None:
        out.print("The draft already has this state; nothing to restore.")
        return
    _print_diffs(diffs, stat_only=True)
    out.print(f"[green]Restored[/] as commit {created.sha[:12]} on draft '{draft}'.")


@app.command("request-review")
@handle_errors
def request_review(  # noqa: PLR0917 - one parameter per command-line option
    path: PathArgument = Path(),
    app_slug: AppOption = None,
    draft: DraftOption = DEFAULT_DRAFT,
    browser: Annotated[
        bool, typer.Option("--open/--no-open", help="Open the console page in a browser.")
    ] = False,
    server: ServerOption = None,
    as_json: JsonOption = False,
) -> None:
    """Show what a review of the draft covers and where to submit it in the console.

    The CLI never publishes or submits the request itself: a person does that
    in the console, after seeing the capability changes and the data sheet.
    """
    slug = _slug_for(path, app_slug)
    context = _context(server)

    async def run() -> Any:
        async with open_api(context) as api:
            return await review_preview(api, context.server, slug, draft)

    preview = _run(run())
    if browser:
        open_browser(preview.link)
    if as_json:
        _emit_json(preview.to_dict())
        return
    data = preview.to_dict()
    base = f"release {data['base_release']}" if data["base_release"] else "an empty app"
    out.print(
        f"Draft '{preview.draft.name}' at {preview.draft.head_sha[:12]} compared with {base}:"
    )
    if preview.changes:
        table = Table("Change", "Subject", "Tier", show_header=True)
        for change in preview.changes:
            table.add_row(
                f"{change['op']} {change['kind']}", escape(change["subject"]), change["tier"]
            )
        out.print(table)
    else:
        out.print("No capability changes; the release can follow without a new review.")
    if data["blocked"]:
        out.print("[bold red]Blocking findings:[/] fix them before a review can be requested.")
    out.print(f"Expected review tier: [bold]{data['risk_tier'] or 'unknown'}[/]")
    out.print(f"Submit the request in the console: [bold]{escape(preview.link)}[/]")


# ---------------------------------------------------------------------------
# versions / rollback
# ---------------------------------------------------------------------------
@app.command()
@handle_errors
def versions(
    path: PathArgument = Path(),
    app_slug: AppOption = None,
    as_json: JsonOption = False,
    server: ServerOption = None,
) -> None:
    """List the releases of the app."""
    slug = _slug_for(path, app_slug)

    async def run() -> Any:
        async with open_api(_context(server)) as api:
            found = await resolve_app(api, slug)
            return await api.list_releases(found.id, found.current_release_id)

    releases = _run(run())
    if as_json:
        _emit_json([r.to_dict() for r in releases])
        return
    if not releases:
        out.print("No releases yet. Run 'papaia-studio request-review' for the next step.")
        return
    table = Table("Version", "Status", "Tier", "Reviewed", "Created", "Commit", show_header=True)
    for release in releases:
        marker = " (live)" if release.current else ""
        table.add_row(
            release.version + marker,
            release.status,
            release.tier,
            "yes" if release.reviewed else "no",
            release.created_at,
            release.commit_sha[:12],
        )
    out.print(table)


@app.command()
@handle_errors
def rollback(
    path: Annotated[Path, typer.Option("--path", help="App directory.")] = Path(),
    app_slug: AppOption = None,
    browser: Annotated[
        bool, typer.Option("--open/--no-open", help="Open the console page in a browser.")
    ] = False,
    server: ServerOption = None,
    as_json: JsonOption = False,
) -> None:
    """Show which version a rollback returns to, and where to confirm it in the console.

    Rolling back changes what every user runs, so it is confirmed in the
    console with a fresh sign-in; the CLI never sends it itself.
    """
    slug = _slug_for(path, app_slug)
    context = _context(server)

    async def plan() -> Any:
        async with open_api(context) as api:
            return await plan_rollback(api, slug)

    found, planned = _run(plan())
    link = rollback_link(context.server, found)
    if browser:
        open_browser(link)
    if as_json:
        _emit_json(
            {
                "from": planned.current.to_dict(),
                "to": planned.target.to_dict(),
                "console_url": link,
                "rolled_back": False,
            }
        )
        return
    out.print(
        f"A rollback returns '{slug}' from version {planned.current.version} to version "
        f"{planned.target.version} for all users (code only; stored data stays as it is)."
    )
    out.print(f"Confirm it in the console: [bold]{escape(link)}[/]")


# ---------------------------------------------------------------------------
# admin apply / export
# ---------------------------------------------------------------------------
_ACTION_TEXT: Final = {
    Action.CREATE: "[green]create[/]",
    Action.UPDATE: "[yellow]update[/]",
    Action.UNCHANGED: "unchanged",
    Action.PROPOSE: "[cyan]propose (needs a second administrator)[/]",
    Action.APPLIED: "[green]applied[/]",
    Action.PENDING_CONFIRMATION: "[yellow]waiting for a second administrator[/]",
    Action.FAILED: "[red]not applied[/]",
}


@admin_app.command("apply")
@handle_errors
def admin_apply(
    files: Annotated[
        list[Path],
        typer.Option("--file", "-f", help="YAML file or directory; repeatable."),
    ],
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Show the diff against the server, change nothing.")
    ] = False,
    server: ServerOption = None,
    as_json: JsonOption = False,
) -> None:
    """Apply presets, data sources, connectors, views and LLM models (diff first)."""
    documents = []
    try:
        for item in files:
            documents.extend(load_path(item))
    except ConfigError as exc:
        raise CliError(
            f"Invalid configuration: {exc}", EXIT_NEGATIVE, code="invalid_config"
        ) from exc
    if not documents:
        raise CliError("No configuration documents found.", EXIT_NEGATIVE, code="no_documents")

    async def run() -> Any:
        async with open_api(_context(server)) as api:
            plan = await build_plan(api, documents)
            if dry_run:
                return plan
            return await apply_plan(api, plan)

    results = _run(run())
    if as_json:
        _emit_json({"dry_run": dry_run, "operations": [op.to_dict() for op in results]})
        if any(op.action is Action.FAILED for op in results):
            raise typer.Exit(EXIT_NEGATIVE)
        return
    for op in results:
        out.print(f"{op.kind.value}/{escape(op.name)}: {_ACTION_TEXT[op.action]}")
        if op.problem:
            out.print(f"  {escape(op.problem)}")
        if op.action is not Action.UNCHANGED and (
            dry_run or op.action is Action.PENDING_CONFIRMATION
        ):
            out.print(op.diff, markup=False, highlight=False, end="")
    if dry_run:
        out.print("[dim]Dry run: nothing was changed.[/]")
    pending = sum(1 for op in results if op.action is Action.PENDING_CONFIRMATION)
    if pending:
        out.print(f"{pending} change(s) take effect after a second administrator approves them.")
        if any(op.action is Action.PENDING_CONFIRMATION and op.tools for op in results):
            out.print("Run the command again after the approval: it then adds the functions.")
    if any(op.action is Action.FAILED for op in results):
        raise typer.Exit(EXIT_NEGATIVE)


@admin_app.command("export")
@handle_errors
def admin_export(
    kinds: Annotated[
        list[ConfigKind] | None,
        typer.Option("--kind", "-k", help="Kind to export; repeatable. Default: all."),
    ] = None,
    output: Annotated[
        Path | None,
        typer.Option("--output", "-o", help="Directory for one file per document."),
    ] = None,
    server: ServerOption = None,
    as_json: JsonOption = False,
) -> None:
    """Export the current configuration as YAML (config-as-code)."""
    selected = [k for k in (kinds or EXPORTABLE) if k in EXPORTABLE]
    if not selected:
        raise CliError(
            "These kinds are not managed through the API and cannot be exported.",
            EXIT_NEGATIVE,
            code="kind_not_api_managed",
        )

    async def run() -> Any:
        async with open_api(_context(server)) as api:
            return await documents_from_server(api, selected)

    docs = _run(run())
    if as_json:
        _emit_json(docs)
        return
    if output is None:
        out.print(dump_documents(docs), markup=False, end="")
        return
    written = 0
    for doc in docs:
        name = document_name(doc)
        if name is None:
            raise CliError("The server returned a document without a usable name.")
        target = output / str(ConfigKind(doc["kind"]).collection)
        target.mkdir(parents=True, exist_ok=True)
        (target / f"{name}.yaml").write_text(dump_documents([doc]), "utf-8")
        written += 1
    out.print(f"Exported {written} document(s) to {output}.")


def main() -> None:
    """Console-script entry point (``papaia-studio``)."""
    app(prog_name="papaia-studio")


if __name__ == "__main__":  # pragma: no cover - module execution
    main()
