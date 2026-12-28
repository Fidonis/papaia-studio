"""Pinned add-on images and the reproducible release build of papaia Studio (PLT-36).

``check``       holds every compose file of the add-on to
                ``name:version@sha256:digest`` for the seven images built here
                (version = project version) and every third-party image (never
                ``latest``, ``dev`` or a branch: a tag that names a version), one
                digest per image, and the
                ``.env.example`` beside it to the same pins.
``build``       builds each of the seven images for linux/amd64 and linux/arm64
                from a clean export of the committed inputs (nothing the
                working tree holds besides them, ignored files included),
                with the BuildKit pinned by digest, ``SOURCE_DATE_EPOCH`` of the
                last commit that changed an image input, rewritten layer times
                and no attestation inside the index, into one OCI archive per
                image (``<out>/<component>.oci.tar``); nothing is pushed.
``pin``         writes the digests of the last build (``<out>``) into the
                compose files and ``.env.example``; every entry of one image
                moves together.
``verify-pin``  builds and compares each digest with the pin (``build
                --verify-pin`` does the same).
``built``       prints ``name:version@digest`` of the last build.
``summary``     Markdown of the last build for the CI step summary: built
                reference, its state against the pin and the manifest digest
                of each platform.
``layouts``     unpacks the archives of the last build into one OCI layout
                per image and platform (for the scanner) and prints
                ``reference platform layout`` per line.
``push``        (release job only) builds again with the same settings,
                pushes by digest, compares that digest with the pin and only
                then tags ``name:version``; the provenance of each platform
                (buildx metadata) is written to
                ``<out>/<component>.provenance.<arch>.json`` for the signed
                attestation, since the index itself carries none.

The release digests are the ones of the CI build: ``pin --digest
component=sha256:...`` writes digests taken from the step summary of that
run instead of those of a local build.

The same commit gives the same digests on the same platform: the context is
the committed inputs (``INPUTS``) alone, and the revision label and the time
come from the last commit of an input, so neither local files nor writing the
pins change what they pin. Standard library and PyYAML only.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

OWN_PREFIX = "ghcr.io/fidonis/papaia-studio-"
PLATFORMS = ("linux/amd64", "linux/arm64")
BUILDKIT_IMAGE = (
    "docker.io/moby/buildkit:v0.27.1"
    "@sha256:1e110c71d389d6d24f67b9438e2f7b8da749a6ff407b22a1631e025c95599368"
)
ADDON = Path("deploy/papaia-addon")
VERSION_FILE = "packages/core/pyproject.toml"

# Every path of the build context that can change the bytes of an image: what
# the Dockerfiles copy, the Python workspace `COPY . .` builds from and the
# ignore files. The build context is exactly these paths as committed
# (export_context), so nothing else can reach an image; the newest commit
# among them gives revision and time.
INPUTS = (
    ".dockerignore",
    ".gitignore",
    ".python-version",
    "LICENSE",
    "THIRD_PARTY_LICENSES.md",
    "apps/console",
    "kit.lock",
    "package-lock.json",
    "package.json",
    "packages",
    "pyproject.toml",
    "services",
    "templates",
    "tsconfig.base.json",
    "uv.lock",
    "vendor",
)

DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
SEMVER = re.compile(r"(?:0|[1-9]\d{0,3})\.(?:0|[1-9]\d{0,3})\.(?:0|[1-9]\d{0,3})")
REFERENCE = re.compile(
    r"(?P<name>[a-z0-9][a-z0-9._/-]{0,254}[a-z0-9])"
    r"(?::(?P<tag>[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}))?"
    r"(?:@(?P<digest>sha256:[0-9a-f]{64}))?"
)
COMPOSE_DEFAULT = re.compile(r"\$\{(?P<var>[A-Z][A-Z0-9_]{0,63}):-(?P<ref>[^}]+)\}")
EXAMPLE_LINE = re.compile(r"^#?\s*(?P<var>[A-Z][A-Z0-9_]{0,63}_IMAGE)=(?P<ref>\S*)\s*$")
# A third-party tag must name a version (``16.16-alpine``, ``v0.27.1``), never a branch.
VERSION_TAG = re.compile(r"v?[0-9][A-Za-z0-9_.-]{0,127}")
MOVING_TAGS = frozenset(
    {"latest", "dev", "develop", "main", "master", "edge", "stable", "nightly", "head", "trunk"}
)
BUILDER = re.compile(r"[a-z0-9][a-z0-9_-]{0,62}")
REVISION = re.compile(r"[0-9a-f]{40}")
MAX_RECORD_BYTES = 1 << 20
MAX_INDEX_BYTES = 1 << 20
# The entries `docker buildx build --output type=oci` writes, nothing else.
LAYOUT_ENTRY = re.compile(
    r"(?:oci-layout|index\.json|blobs|blobs/sha256|blobs/sha256/[0-9a-f]{64})/?"
)
MAX_CONTEXT_BYTES = 2 << 30


class ImageError(Exception):
    """An input is missing, malformed or a build step failed; nothing is trusted."""


@dataclass(frozen=True)
class Image:
    component: str
    dockerfile: str

    @property
    def name(self) -> str:
        return OWN_PREFIX + self.component

    @property
    def variable(self) -> str:
        return f"PAPAIA_STUDIO_{self.component.upper().replace('-', '_')}_IMAGE"


IMAGES = (
    Image("console", "apps/console/Dockerfile"),
    Image("gateway", "services/gateway/Dockerfile"),
    Image("control-plane", "services/control-plane/Dockerfile"),
    Image("app-host", "services/app-host/Dockerfile"),
    Image("builder-mcp", "packages/builder-mcp/Dockerfile"),
    Image("demo-connector", "services/demo-connector/Dockerfile"),
    Image("postgres", "services/postgres/Dockerfile"),
)
BY_COMPONENT = {image.component: image for image in IMAGES}


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ImageError(f"cannot read {path}") from exc


def _version(path: Path, where: str) -> str:
    try:
        data = tomllib.loads(_read(path))
    except tomllib.TOMLDecodeError as exc:
        raise ImageError(f"{where}: not valid TOML") from exc
    table = data.get("project", data)
    version = table.get("version") if isinstance(table, dict) else None
    if not isinstance(version, str) or not SEMVER.fullmatch(version):
        raise ImageError(f"{where}: version is not X.Y.Z")
    return version


def project_version(root: Path) -> str:
    """The version of ``packages/core``: the tag of every image built here."""
    return _version(root / VERSION_FILE, VERSION_FILE)


def kit_version(root: Path) -> str:
    return _version(root / "kit.lock", "kit.lock")


# --- check -------------------------------------------------------------------------------


def reference_problems(ref: str, version: str) -> list[str]:
    """Why ``ref`` is not ``name:version@sha256:digest``; empty when it is."""
    match = REFERENCE.fullmatch(ref)
    if match is None:
        return [f"image {ref!r} is malformed"]
    name, tag, digest = match.group("name", "tag", "digest")
    problems = []
    if tag is None:
        problems.append(f"image {ref!r} has no version tag")
    elif tag.lower() in MOVING_TAGS:
        problems.append(f"image {ref!r} has a moving tag")
    elif not name.startswith(OWN_PREFIX) and not VERSION_TAG.fullmatch(tag):
        problems.append(f"image {ref!r}: the tag is not a version")
    if digest is None:
        problems.append(f"image {ref!r} has no digest")
    if name.startswith(OWN_PREFIX) and tag is not None and tag != version:
        problems.append(f"image {ref!r} does not carry the project version {version}")
    return problems


def compose_files(root: Path) -> list[Path]:
    addon = root / ADDON
    patterns = ("docker-compose*.yml", "docker-compose*.yaml", "compose*.yml", "compose*.yaml")
    return sorted({path for pattern in patterns for path in addon.rglob(pattern)})


def compose_refs(path: Path) -> list[tuple[str, str | None, str]]:
    """(service, variable or None, reference) of every service with an image."""
    try:
        data = yaml.safe_load(_read(path)) or {}
    except yaml.YAMLError as exc:
        raise ImageError(f"{path}: not valid YAML") from exc
    services = data.get("services") if isinstance(data, dict) else None
    if not isinstance(services, dict):
        return []
    result: list[tuple[str, str | None, str]] = []
    for name, service in services.items():
        image = service.get("image") if isinstance(service, dict) else None
        if not isinstance(image, str):
            continue
        default = COMPOSE_DEFAULT.fullmatch(image.strip())
        if default is None:
            result.append((str(name), None, image.strip()))
        else:
            result.append((str(name), default.group("var"), default.group("ref")))
    return result


def example_refs(path: Path) -> dict[str, str]:
    """Image variable -> reference as documented in ``.env.example``."""
    found: dict[str, str] = {}
    for line in _read(path).splitlines():
        match = EXAMPLE_LINE.match(line)
        if match is not None:
            found[match.group("var")] = match.group("ref")
    return found


def _image_name(ref: str) -> str:
    return ref.split("@", 1)[0].rsplit(":", 1)[0]


def _file_problems(root: Path, path: Path, version: str, pins: dict[str, set[str]]) -> list[str]:
    """Problems of one compose file and its ``.env.example``; collects the pins."""
    where = str(path.relative_to(root))
    problems: list[str] = []
    defaults: dict[str, str] = {}
    for service, variable, ref in compose_refs(path):
        problems += [f"{where}: service {service}: {p}" for p in reference_problems(ref, version)]
        name = _image_name(ref)
        if name.startswith(OWN_PREFIX) and name[len(OWN_PREFIX) :] not in BY_COMPONENT:
            problems.append(f"{where}: service {service}: {name} is not built here")
        pins.setdefault(name, set()).add(ref)
        if variable is not None and defaults.setdefault(variable, ref) != ref:
            problems.append(f"{where}: {variable} has two defaults")
    example = path.parent / ".env.example"
    if example.is_file():
        documented = example_refs(example)
        for variable in sorted(set(defaults) | set(documented)):
            if documented.get(variable) != defaults.get(variable):
                problems.append(
                    f"{example.relative_to(root)}: {variable} is {documented.get(variable)!r},"
                    f" the compose file uses {defaults.get(variable)!r}"
                )
    return problems


def check(root: Path) -> list[str]:
    version = project_version(root)
    files = compose_files(root)
    if not files:
        return [f"{ADDON}: no compose file"]
    problems: list[str] = []
    pins: dict[str, set[str]] = {}
    for path in files:
        problems += _file_problems(root, path, version, pins)
    for image in IMAGES:
        if image.name not in pins:
            problems.append(f"{ADDON}: {image.name} is not named by any service")
    for name, refs in sorted(pins.items()):
        if len(refs) > 1:
            problems.append(f"{ADDON}: {name} has {len(refs)} pins: {sorted(refs)}")
    return problems


def _pinned_digests(root: Path, image: Image) -> set[str]:
    return {
        ref.partition("@")[2]
        for path in compose_files(root)
        for _, _, ref in compose_refs(path)
        if _image_name(ref) == image.name
    }


def pinned(root: Path) -> dict[str, str]:
    """Component -> the one digest the add-on pins for it."""
    result = {}
    for image in IMAGES:
        digests = _pinned_digests(root, image)
        if len(digests) != 1 or not DIGEST.fullmatch(next(iter(digests))):
            raise ImageError(f"{image.name}: the add-on pins no single digest ({sorted(digests)})")
        result[image.component] = digests.pop()
    return result


# --- pin ---------------------------------------------------------------------------------


def given_digests(values: Sequence[str]) -> dict[str, str]:
    """``component=sha256:...`` as taken from the step summary of the CI build."""
    result: dict[str, str] = {}
    for value in values:
        component, sep, digest = value.partition("=")
        if not sep:
            raise ImageError(f"{value[:80]!r} is not component=sha256:<digest>")
        if component in result:
            raise ImageError(f"{component}: given twice")
        result[component] = digest
    return _checked_digests(result)


def _checked_digests(digests: Mapping[str, str]) -> dict[str, str]:
    for component, digest in digests.items():
        if component not in BY_COMPONENT:
            raise ImageError(f"no image {component!r} is built here")
        if not DIGEST.fullmatch(digest):
            raise ImageError(f"{component}: {digest!r} is not a sha256 digest")
    return dict(digests)


def pin(root: Path, digests: Mapping[str, str]) -> list[Path]:
    """Write ``name:version@digest`` wherever the add-on names one of the images."""
    checked = _checked_digests(digests)
    version = project_version(root)
    targets = [*compose_files(root)]
    targets += [p.parent / ".env.example" for p in targets if (p.parent / ".env.example").is_file()]
    texts = {path: _read(path) for path in dict.fromkeys(targets)}
    changed = []
    for path, text in texts.items():
        new = text
        for component, digest in checked.items():
            pattern = re.compile(
                rf"(?<![A-Za-z0-9._/]){re.escape(BY_COMPONENT[component].name)}"
                r":[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}(?:@sha256:[0-9a-f]{64})?(?![A-Za-z0-9_.-])"
            )
            new = pattern.sub(f"{BY_COMPONENT[component].name}:{version}@{digest}", new)
        if new != text:
            changed.append(path)
            texts[path] = new
    for path in changed:
        path.write_text(texts[path], encoding="utf-8")
    return changed


# --- build -------------------------------------------------------------------------------


def _git(root: Path, *args: str) -> str:
    done = subprocess.run(  # noqa: S603 - fixed git subcommands, paths from this file
        ["git", "-C", str(root), *args],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0:
        raise ImageError(f"git {args[0]} failed: {done.stderr.strip()[:200]}")
    return done.stdout


def dirty_inputs(root: Path) -> list[str]:
    """Inputs that differ from the commit, new files included."""
    status = _git(root, "status", "--porcelain", "--untracked-files=all", "--", *INPUTS)
    return [line[3:] for line in status.splitlines() if line.strip()]


def input_revision(root: Path) -> tuple[str, int]:
    """(commit, commit time) of the last change of any input; refuses a dirty tree."""
    changed = dirty_inputs(root)
    if changed:
        raise ImageError(f"uncommitted inputs {changed[:5]}; commit them first")
    last = _git(root, "log", "-1", "--format=%H %ct", "--", *INPUTS)
    revision, _, epoch = last.strip().partition(" ")
    if not REVISION.fullmatch(revision) or not epoch.isdigit():
        raise ImageError("no commit changes an image input")
    return revision, int(epoch)


def export_context(root: Path, revision: str, dest: Path) -> Path:
    """Write the inputs as committed at ``revision`` into the empty ``dest``.

    The build reads this directory, never the working tree: files git ignores
    (vendored SDK copies, generated screens, local builds) and every path that
    is not an input stay out, and modes are git's (0644, 0755) whatever the
    umask, so one commit gives one context on every machine.
    """
    if not REVISION.fullmatch(revision):
        raise ImageError("revision must be a full commit id")
    if dest.exists() and any(dest.iterdir()):
        raise ImageError(f"{dest}: the context directory is not empty")
    listed = _git(root, "ls-tree", "-z", "--name-only", revision, "--", *INPUTS)
    present = [path for path in listed.split("\0") if path]
    if not present:
        raise ImageError(f"{revision[:12]}: no image input is committed")
    archive = subprocess.run(  # noqa: S603 - fixed git command, validated revision
        ["git", "-C", str(root), "-c", "tar.umask=0022", "archive", "--format=tar",  # noqa: S607
         revision, "--", *present],
        capture_output=True,
        check=False,
    )  # fmt: skip
    if archive.returncode != 0:
        raise ImageError(f"git archive failed: {archive.stderr.decode(errors='replace')[:200]}")
    if len(archive.stdout) > MAX_CONTEXT_BYTES:
        raise ImageError("the build context is larger than 2 GiB")
    dest.mkdir(parents=True, exist_ok=True)
    try:
        with tarfile.open(fileobj=io.BytesIO(archive.stdout), mode="r:") as tar:
            tar.extractall(dest, filter="data")
    except (tarfile.TarError, OSError) as exc:
        raise ImageError(f"cannot unpack the build context ({exc.__class__.__name__})") from exc
    return dest


def copied_sources(dockerfile: str) -> list[str]:
    """Context paths the Dockerfile copies (``COPY``/``ADD`` without ``--from``)."""
    joined = re.sub(r"\\\n", " ", dockerfile)
    sources = []
    for line in joined.splitlines():
        words = line.split()
        if not words or words[0].upper() not in {"COPY", "ADD"}:
            continue
        flags = [w for w in words[1:] if w.startswith("--")]
        if any(flag.startswith("--from=") for flag in flags):
            continue
        sources += [w.rstrip("/") or "." for w in words[1:-1] if not w.startswith("--")]
    return sources


def builder_create_command(builder: str) -> list[str]:
    if not BUILDER.fullmatch(builder):
        raise ImageError(f"builder name {builder!r} is not [a-z0-9][a-z0-9_-]*")
    return [
        "docker", "buildx", "create", "--name", builder, "--driver", "docker-container",
        "--driver-opt", f"image={BUILDKIT_IMAGE}", "--bootstrap",
    ]  # fmt: skip


def builder_problems(inspect: str) -> list[str]:
    """Why the output of ``docker buildx inspect`` is not a builder of the pinned BuildKit."""
    problems = []
    if not re.search(r"^Driver:\s+docker-container\s*$", inspect, flags=re.MULTILINE):
        problems.append("the builder does not use the docker-container driver")
    if f'image="{BUILDKIT_IMAGE}"' not in inspect:
        problems.append(f"the builder does not run {BUILDKIT_IMAGE}")
    return problems


def ensure_builder(builder: str) -> None:
    """Use the named builder of the pinned BuildKit; create it when it does not exist."""
    create = builder_create_command(builder)
    done = subprocess.run(  # noqa: S603 - fixed docker command, validated name
        ["docker", "buildx", "inspect", builder],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0:
        if subprocess.run(create, check=False).returncode != 0:  # noqa: S603
            raise ImageError(f"cannot create the builder {builder}")
        return
    problems = builder_problems(done.stdout)
    if problems:
        raise ImageError(f"builder {builder}: {'; '.join(problems)}")


def build_command(
    context: Path,
    image: Image,
    *,
    builder: str,
    version: str,
    kit_version: str,
    revision: str,
    epoch: int,
    out: Path,
) -> list[str]:
    """The buildx call on ``context`` (export_context); every setting that shapes the bytes."""
    if not SEMVER.fullmatch(version) or not SEMVER.fullmatch(kit_version):
        raise ImageError("version and kit version must be X.Y.Z")
    if not REVISION.fullmatch(revision) or epoch < 0:
        raise ImageError("revision must be a full commit id and the time a non-negative integer")
    if not BUILDER.fullmatch(builder):
        raise ImageError(f"builder name {builder!r} is not [a-z0-9][a-z0-9_-]*")
    output = [
        "type=oci",
        f"dest={out / f'{image.component}.oci.tar'}",
        "rewrite-timestamp=true",
        "oci-mediatypes=true",
        "compression=gzip",
        "force-compression=true",
    ]
    return [
        "docker", "buildx", "build",
        "--builder", builder,
        "--file", str(context / image.dockerfile),
        "--platform", ",".join(PLATFORMS),
        "--provenance=false", "--sbom=false",
        "--build-arg", f"VERSION={version}",
        "--build-arg", f"KIT_VERSION={kit_version}",
        "--build-arg", f"REVISION={revision}",
        "--build-arg", f"SOURCE_DATE_EPOCH={epoch}",
        "--metadata-file", str(out / f"{image.component}.build.json"),
        "--output", ",".join(output),
        str(context),
    ]  # fmt: skip


def read_digest(record: Path) -> str:
    """The index digest buildx recorded for a build."""
    try:
        if record.stat().st_size > MAX_RECORD_BYTES:
            raise ImageError(f"{record}: build record too large")
        data: Any = json.loads(record.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ImageError(f"{record}: no build record ({exc.__class__.__name__})") from exc
    digest = data.get("containerimage.digest") if isinstance(data, dict) else None
    if not isinstance(digest, str) or not DIGEST.fullmatch(digest):
        raise ImageError(f"{record}: the build recorded no sha256 digest")
    return digest


def built(out: Path, components: Sequence[str] | None = None) -> dict[str, str]:
    """Component -> digest of the last build in ``out``."""
    names = components or [image.component for image in IMAGES]
    return {name: read_digest(out / f"{name}.build.json") for name in names}


def build(
    root: Path, out: Path, *, builder: str, components: Sequence[str], no_cache: bool
) -> dict[str, str]:
    version, kit = project_version(root), kit_version(root)
    revision, epoch = input_revision(root)
    ensure_builder(builder)
    out.mkdir(parents=True, exist_ok=True)
    result = {}
    with tempfile.TemporaryDirectory(prefix="papaia-studio-context-") as temporary:
        context = export_context(root, revision, Path(temporary) / "context")
        for component in components:
            image = BY_COMPONENT[component]
            (out / f"{component}.build.json").unlink(missing_ok=True)
            command = build_command(
                context, image, builder=builder, version=version, kit_version=kit,
                revision=revision, epoch=epoch, out=out,
            )  # fmt: skip
            if no_cache:
                command.insert(3, "--no-cache")
            print(f"build {image.name}:{version} ({revision[:12]}, {epoch})", file=sys.stderr)
            env = {**os.environ, "SOURCE_DATE_EPOCH": str(epoch)}
            if subprocess.run(command, check=False, env=env).returncode != 0:  # noqa: S603
                raise ImageError(f"{image.name}: build failed")
            result[component] = read_digest(out / f"{component}.build.json")
    return result


def push_command(
    context: Path,
    image: Image,
    *,
    builder: str,
    version: str,
    kit_version: str,
    revision: str,
    epoch: int,
    out: Path,
) -> list[str]:
    """The release build to the registry: every setting of ``build_command``, pushed by digest.

    No tag is pushed here; ``push`` tags ``name:version`` only after the
    pushed digest equals the pin.
    """
    command = build_command(
        context, image, builder=builder, version=version, kit_version=kit_version,
        revision=revision, epoch=epoch, out=out,
    )  # fmt: skip
    output = command.index("--output") + 1
    shaping = [o for o in command[output].split(",") if not o.startswith(("type=", "dest="))]
    command[output] = ",".join(
        ["type=image", f"name={image.name}", "push-by-digest=true", "name-canonical=true",
         "push=true", *shaping]
    )  # fmt: skip
    command[command.index("--metadata-file") + 1] = str(out / f"{image.component}.push.json")
    return command


def write_provenance(record: Path, out: Path, component: str) -> list[Path]:
    """One SLSA provenance predicate per platform from the buildx metadata of a push."""
    try:
        if record.stat().st_size > MAX_RECORD_BYTES * 16:
            raise ImageError(f"{record}: build record too large")
        data: Any = json.loads(record.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ImageError(f"{record}: no build record ({exc.__class__.__name__})") from exc
    written = []
    for platform in PLATFORMS:
        predicate = (
            data.get(f"buildx.build.provenance/{platform}") if isinstance(data, dict) else None
        )
        if not isinstance(predicate, dict) or not isinstance(predicate.get("buildType"), str):
            raise ImageError(f"{record.name}: no provenance for {platform}")
        target = out / f"{component}.provenance.{platform.rpartition('/')[2]}.json"
        target.write_text(json.dumps(predicate, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        written.append(target)
    return written


def registry_digest(ref: str) -> str:
    """Digest of the index the registry serves for ``ref`` (hash of the raw bytes)."""
    if REFERENCE.fullmatch(ref) is None:
        raise ImageError(f"{ref[:120]!r} is not an image reference")
    done = subprocess.run(  # noqa: S603 - fixed docker command, validated reference
        ["docker", "buildx", "imagetools", "inspect", "--raw", ref],  # noqa: S607
        capture_output=True,
        check=False,
    )
    if done.returncode != 0 or not done.stdout or len(done.stdout) > MAX_INDEX_BYTES:
        raise ImageError(f"{ref}: the registry gave no index")
    return "sha256:" + hashlib.sha256(done.stdout).hexdigest()


def push(root: Path, out: Path, *, builder: str, components: Sequence[str]) -> dict[str, str]:
    """Push the pinned build of each component; tag it only when its digest is the pin."""
    version, kit = project_version(root), kit_version(root)
    revision, epoch = input_revision(root)
    pins = pinned(root)
    ensure_builder(builder)
    out.mkdir(parents=True, exist_ok=True)
    result = {}
    with tempfile.TemporaryDirectory(prefix="papaia-studio-context-") as temporary:
        context = export_context(root, revision, Path(temporary) / "context")
        for component in components:
            image = BY_COMPONENT[component]
            (out / f"{component}.push.json").unlink(missing_ok=True)
            command = push_command(
                context, image, builder=builder, version=version, kit_version=kit,
                revision=revision, epoch=epoch, out=out,
            )  # fmt: skip
            print(f"push {image.name} by digest ({revision[:12]}, {epoch})", file=sys.stderr)
            env = {**os.environ, "SOURCE_DATE_EPOCH": str(epoch)}
            if subprocess.run(command, check=False, env=env).returncode != 0:  # noqa: S603
                raise ImageError(f"{image.name}: push failed")
            digest = read_digest(out / f"{component}.push.json")
            if digest != pins[component]:
                raise ImageError(
                    f"{image.name}: pushed {digest} by digest, the add-on pins"
                    f" {pins[component]}; no tag was written"
                )
            write_provenance(out / f"{component}.push.json", out, component)
            tag = f"{image.name}:{version}"
            create = ["docker", "buildx", "imagetools", "create", "--tag", tag,
                      f"{image.name}@{digest}"]  # fmt: skip
            if subprocess.run(create, check=False).returncode != 0:  # noqa: S603
                raise ImageError(f"{tag}: tagging failed")
            if registry_digest(tag) != digest:
                raise ImageError(f"{tag}: the registry does not name {digest}")
            result[component] = digest
    return result


# --- summary and layouts -----------------------------------------------------------------


def _layout_member(tar: tarfile.TarFile, name: str) -> Any:
    try:
        member = tar.getmember(name)
    except KeyError as exc:
        raise ImageError(f"no {name} in the archive") from exc
    handle = tar.extractfile(member)
    if handle is None or member.size > MAX_INDEX_BYTES:
        raise ImageError(f"{name}: not a readable index")
    try:
        return json.loads(handle.read())
    except ValueError as exc:
        raise ImageError(f"{name}: not JSON") from exc


def _open_layout(archive: Path) -> tarfile.TarFile:
    try:
        tar = tarfile.open(archive, mode="r:")  # noqa: SIM115 - closed by the callers
    except (OSError, tarfile.TarError) as exc:
        raise ImageError(f"{archive}: no OCI archive ({exc.__class__.__name__})") from exc
    for member in tar.getmembers():
        if not (member.isfile() or member.isdir()) or not LAYOUT_ENTRY.fullmatch(member.name):
            tar.close()
            raise ImageError(f"{archive.name}: unexpected entry {member.name[:120]!r}")
    return tar


def _index_of(tar: tarfile.TarFile) -> tuple[str, dict[str, str]]:
    """(index digest, platform -> manifest digest) of an archive opened by ``_open_layout``."""
    top = _layout_member(tar, "index.json")
    entries = top.get("manifests") if isinstance(top, dict) else None
    if not isinstance(entries, list) or len(entries) != 1 or not isinstance(entries[0], dict):
        raise ImageError("index.json does not name exactly one image index")
    index_digest = entries[0].get("digest")
    if not isinstance(index_digest, str) or not DIGEST.fullmatch(index_digest):
        raise ImageError("index.json names no sha256 digest")
    index = _layout_member(tar, f"blobs/sha256/{index_digest[7:]}")
    manifests = index.get("manifests") if isinstance(index, dict) else None
    if not isinstance(manifests, list):
        raise ImageError(f"{index_digest}: not an image index")
    found: dict[str, str] = {}
    for entry in manifests:
        platform = entry.get("platform") if isinstance(entry, dict) else None
        if not isinstance(platform, dict):
            continue
        key = f"{platform.get('os')}/{platform.get('architecture')}"
        digest = entry.get("digest")
        if key in PLATFORMS and isinstance(digest, str) and DIGEST.fullmatch(digest):
            found[key] = digest
    missing = [platform for platform in PLATFORMS if platform not in found]
    if missing:
        raise ImageError(f"{index_digest}: no manifest for {', '.join(missing)}")
    return index_digest, {platform: found[platform] for platform in PLATFORMS}


def platform_manifests(archive: Path) -> dict[str, str]:
    """Platform -> manifest digest of the image index in an OCI archive of ``build``."""
    with _open_layout(archive) as tar:
        try:
            return _index_of(tar)[1]
        except ImageError as exc:
            raise ImageError(f"{archive.name}: {exc}") from exc


def unpack(archive: Path, out: Path, component: str) -> dict[str, Path]:
    """One OCI layout per platform (``<out>/<component>.<arch>``) for the scanner.

    The blobs are unpacked once into ``<out>/<component>.oci``; each platform
    layout holds an index that names only its manifest and links the blobs.
    """
    if component not in BY_COMPONENT:
        raise ImageError(f"no image {component!r} is built here")
    full = out / f"{component}.oci"
    with _open_layout(archive) as tar:
        _, manifests = _index_of(tar)
        shutil.rmtree(full, ignore_errors=True)
        tar.extractall(full, filter="data")
    layouts = {}
    for platform, digest in manifests.items():
        target = out / f"{component}.{platform.rpartition('/')[2]}"
        shutil.rmtree(target, ignore_errors=True)
        target.mkdir(parents=True)
        (target / "blobs").symlink_to(Path("..") / full.name / "blobs", target_is_directory=True)
        (target / "oci-layout").write_text('{"imageLayoutVersion":"1.0.0"}', encoding="utf-8")
        size = (full / "blobs" / "sha256" / digest[7:]).stat().st_size
        index = {
            "schemaVersion": 2,
            "mediaType": "application/vnd.oci.image.index.v1+json",
            "manifests": [
                {
                    "mediaType": "application/vnd.oci.image.manifest.v1+json",
                    "digest": digest,
                    "size": size,
                    "platform": dict(zip(("os", "architecture"), platform.split("/"), strict=True)),
                }
            ],
        }
        (target / "index.json").write_text(json.dumps(index), encoding="utf-8")
        layouts[platform] = target
    return layouts


def summary(root: Path, out: Path) -> str:
    """Markdown of the last build: reference, state against the pin, manifest per platform."""
    version = project_version(root)
    digests = built(out)
    lines = [
        f"### Studio images {version} (both platforms)",
        "",
        "| Built reference | Pin | " + " | ".join(f"{p} manifest" for p in PLATFORMS) + " |",
        "|---|---|" + "---|" * len(PLATFORMS),
    ]
    for image in IMAGES:
        digest = digests[image.component]
        with _open_layout(out / f"{image.component}.oci.tar") as tar:
            index_digest, manifests = _index_of(tar)
        if index_digest != digest:
            raise ImageError(f"{image.component}: the archive holds {index_digest}, not {digest}")
        pins = _pinned_digests(root, image)
        pin_digest = next(iter(pins)) if len(pins) == 1 else ""
        if not DIGEST.fullmatch(pin_digest):
            state = "no pin"
        elif pin_digest == digest:
            state = "equals the pin"
        else:
            state = f"differs from the pin `{pin_digest}`"
        cells = " | ".join(f"`{manifests[p]}`" for p in PLATFORMS)
        lines.append(f"| `{image.name}:{version}@{digest}` | {state} | {cells} |")
    given = " ".join(f"{image.component}={digests[image.component]}" for image in IMAGES)
    lines += ["", f'Pin this build: `make image-pin IMAGE_DIGESTS="{given}"`', ""]
    return "\n".join(lines)


def mismatches(pins: Mapping[str, str], digests: Mapping[str, str]) -> list[str]:
    problems = []
    for component, pin_digest in sorted(pins.items()):
        got = digests.get(component)
        if got != pin_digest:
            problems.append(f"{OWN_PREFIX}{component}: built {got}, the add-on pins {pin_digest}")
    return problems


# --- command line --------------------------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check", help="pins of the add-on")
    for name in ("build", "verify-pin", "pin", "built", "summary", "layouts", "push"):
        command = sub.add_parser(name)
        command.add_argument("--out", type=Path, default=Path("dist/images"))
        if name not in ("summary",):
            command.add_argument(
                "--component", action="append", choices=sorted(BY_COMPONENT), dest="components"
            )
        if name in ("build", "verify-pin", "push"):
            command.add_argument("--builder", default="papaia-studio-images")
        if name in ("build", "verify-pin"):
            command.add_argument("--no-cache", action="store_true")
        if name == "build":
            command.add_argument("--verify-pin", action="store_true", dest="verify_pin")
        if name == "pin":
            command.add_argument(
                "--digest", action="append", default=[], metavar="COMPONENT=sha256:DIGEST"
            )
    return parser


def _report(problems: list[str]) -> int:
    for problem in problems:
        print(f"release-images: {problem}", file=sys.stderr)
    return 1 if problems else 0


def _references(digests: Mapping[str, str], version: str) -> None:
    for component, digest in digests.items():
        print(f"{BY_COMPONENT[component].name}:{version}@{digest}")


def _layouts(out: Path, components: Sequence[str], version: str) -> int:
    for component, digest in built(out, components).items():
        for platform, layout in unpack(out / f"{component}.oci.tar", out, component).items():
            print(f"{BY_COMPONENT[component].name}:{version}@{digest} {platform} {layout}")
    return 0


def _pin(root: Path, out: Path, components: Sequence[str], given: Sequence[str]) -> int:
    digests = given_digests(given) if given else built(out, components)
    for path in pin(root, digests):
        print(f"release-images: pinned in {path.relative_to(root)}")
    return _report(check(root))


def _build(args: argparse.Namespace, out: Path, components: Sequence[str], version: str) -> int:
    root: Path = args.root
    digests = build(root, out, builder=args.builder, components=components, no_cache=args.no_cache)
    _references(digests, version)
    if args.command == "verify-pin" or getattr(args, "verify_pin", False):
        expected = {c: d for c, d in pinned(root).items() if c in components}
        return _report(mismatches(expected, digests))
    return 0


def _run(args: argparse.Namespace) -> int:
    root: Path = args.root
    if args.command == "check":
        problems = check(root)
        if not problems:
            print(f"release-images: {len(IMAGES)} own images and every other image pinned")
        return _report(problems)
    components = getattr(args, "components", None) or [image.component for image in IMAGES]
    out = args.out if args.out.is_absolute() else root / args.out
    version = project_version(root)
    if args.command == "built":
        _references(built(out, components), version)
    elif args.command == "summary":
        print(summary(root, out))
    elif args.command == "layouts":
        return _layouts(out, components, version)
    elif args.command == "push":
        _references(push(root, out, builder=args.builder, components=components), version)
    elif args.command == "pin":
        return _pin(root, out, components, args.digest)
    else:
        return _build(args, out, components, version)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return _run(args)
    except ImageError as exc:
        print(f"release-images: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
