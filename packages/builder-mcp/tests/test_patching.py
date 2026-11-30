"""Unified-diff parsing and application: correctness and hostile input."""

from __future__ import annotations

import pytest

from papaia_studio_builder_mcp.patching import (
    MAX_FILES_PER_PATCH,
    PatchError,
    apply_patch,
    parse_patch,
)
from papaia_studio_core.checks import SizeLimits

BASE = {"app.js": b"line1\nline2\nline3\nline4\nline5\n"}


def test_modify_with_context() -> None:
    patch = """\
diff --git a/app.js b/app.js
index 1111111..2222222 100644
--- a/app.js
+++ b/app.js
@@ -2,3 +2,3 @@
 line2
-line3
+LINE3
 line4
"""
    result = apply_patch(BASE, patch)
    assert result.files["app.js"] == b"line1\nline2\nLINE3\nline4\nline5\n"
    assert result.written == ("app.js",)


def test_hunk_applies_at_offset() -> None:
    patch = "--- a/app.js\n+++ b/app.js\n@@ -1,2 +1,2 @@\n line4\n-line5\n+five\n"
    assert apply_patch(BASE, patch).files["app.js"].endswith(b"line4\nfive\n")


def test_create_and_delete_files() -> None:
    patch = """\
--- /dev/null
+++ b/src/new.js
@@ -0,0 +1,2 @@
+export const a = 1;
+export const b = 2;
--- a/app.js
+++ /dev/null
@@ -1,5 +0,0 @@
-line1
-line2
-line3
-line4
-line5
"""
    result = apply_patch(BASE, patch)
    assert result.files == {"src/new.js": b"export const a = 1;\nexport const b = 2;\n"}
    assert result.written == ("src/new.js",)
    assert result.deleted == ("app.js",)


def test_insert_only_hunk_and_multiple_hunks() -> None:
    patch = """\
--- a/app.js
+++ b/app.js
@@ -1,0 +2,1 @@
+inserted
@@ -4,1 +5,1 @@
-line4
+four
"""
    result = apply_patch(BASE, patch).files["app.js"]
    assert result == b"line1\ninserted\nline2\nline3\nfour\nline5\n"


def test_no_newline_at_end_markers() -> None:
    files = {"a.txt": b"one\ntwo"}
    patch = """\
--- a/a.txt
+++ b/a.txt
@@ -1,2 +1,2 @@
 one
-two
\\ No newline at end of file
+two
"""
    assert apply_patch(files, patch).files["a.txt"] == b"one\ntwo\n"
    back = """\
--- a/a.txt
+++ b/a.txt
@@ -1,2 +1,2 @@
 one
-two
+TWO
\\ No newline at end of file
"""
    assert apply_patch({"a.txt": b"one\ntwo\n"}, back).files["a.txt"] == b"one\nTWO"
    context = "--- a/a.txt\n+++ b/a.txt\n@@ -1,2 +1,2 @@\n-one\n+ONE\n two\n\\ No newline\n"
    assert apply_patch(files, context).files["a.txt"] == b"ONE\ntwo"


def test_crlf_files_keep_their_line_endings() -> None:
    files = {"a.txt": b"one\r\ntwo\r\n"}
    patch = "--- a/a.txt\r\n+++ b/a.txt\r\n@@ -1,2 +1,2 @@\r\n one\r\n-two\r\n+zwei\r\n"
    assert apply_patch(files, patch).files["a.txt"] == b"one\r\nzwei\r\n"


def test_blank_context_lines_without_space() -> None:
    files = {"a.txt": b"a\n\nb\n"}
    patch = "--- a/a.txt\n+++ b/a.txt\n@@ -1,3 +1,3 @@\n a\n\n-b\n+B\n"
    assert apply_patch(files, patch).files["a.txt"] == b"a\n\nB\n"


@pytest.mark.parametrize(
    "path",
    [
        "../outside.js",
        "a/../../etc/passwd",
        "/etc/passwd",
        "src\\evil.js",
        ".git/config",
        "src/.env",
        "a//b.js",
    ],
)
def test_path_traversal_and_hidden_files_are_blocked(path: str) -> None:
    patch = f"--- /dev/null\n+++ {path}\n@@ -0,0 +1 @@\n+x\n"
    with pytest.raises(PatchError, match="not allowed"):
        parse_patch(patch)


def test_traversal_in_old_path_is_blocked() -> None:
    with pytest.raises(PatchError, match="not allowed"):
        parse_patch("--- a/../../x\n+++ /dev/null\n@@ -1 +0,0 @@\n-x\n")


@pytest.mark.parametrize(
    ("patch", "message"),
    [
        ("just text\n", "not a unified diff"),
        ("--- a/x.js\nno plus header\n", "not followed"),
        ("--- /dev/null\n+++ /dev/null\n@@ -0,0 +1 @@\n+x\n", "must name a file"),
        ("--- a/x.js\n+++ b/y.js\n@@ -1 +1 @@\n-a\n+b\n", "Renaming"),
        ("--- a/x.js\n+++ b/x.js\n", "no hunks"),
        ("--- a/x.js\n+++ b/x.js\n@@ -1,3 +1,3 @@\n-a\n+b\n", "line counts"),
        ("diff --git a/x b/x\nold mode 100644\nnew mode 100755\n", "Only text changes"),
        ("diff --git a/x b/x\nGIT binary patch\nliteral 5\n", "Only text changes"),
        ("rename from a.js\nrename to b.js\n", "Only text changes"),
        ("new file mode 100755\n--- /dev/null\n+++ b/x\n@@ -0,0 +1 @@\n+x\n", "Only text"),
    ],
)
def test_malformed_and_unsupported_patches(patch: str, message: str) -> None:
    with pytest.raises(PatchError, match=message):
        parse_patch(patch)


def test_duplicate_files_and_size_limits() -> None:
    one = "--- a/app.js\n+++ b/app.js\n@@ -1 +1 @@\n-line1\n+x\n"
    with pytest.raises(PatchError, match="more than once"):
        parse_patch(one + one)
    with pytest.raises(PatchError, match="256 KiB"):
        parse_patch("+" * (256 * 1024 + 1))
    many = "".join(
        f"--- /dev/null\n+++ b/f{i}.js\n@@ -0,0 +1 @@\n+x\n" for i in range(MAX_FILES_PER_PATCH + 1)
    )
    with pytest.raises(PatchError, match="at most"):
        parse_patch(many)


def test_too_many_hunks(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("papaia_studio_builder_mcp.patching.MAX_HUNKS_PER_FILE", 1)
    patch = "--- a/app.js\n+++ b/app.js\n@@ -1 +1 @@\n-line1\n+a\n@@ -2 +2 @@\n-line2\n+b\n"
    with pytest.raises(PatchError, match="Too many hunks"):
        parse_patch(patch)


@pytest.mark.parametrize(
    ("files", "patch", "message"),
    [
        (BASE, "--- a/app.js\n+++ b/app.js\n@@ -1 +1 @@\n-nope\n+x\n", "has changed"),
        (BASE, "--- a/missing.js\n+++ b/missing.js\n@@ -1 +1 @@\n-a\n+b\n", "does not exist"),
        (BASE, "--- /dev/null\n+++ b/app.js\n@@ -0,0 +1 @@\n+x\n", "already exists"),
        (BASE, "--- a/app.js\n+++ /dev/null\n@@ -1 +0,0 @@\n-line1\n", "removing all"),
        (
            {"img.bin": b"\xff\xfe"},
            "--- a/img.bin\n+++ b/img.bin\n@@ -1 +1 @@\n-a\n+b\n",
            "not text",
        ),
        (
            BASE,
            "--- a/app.js\n+++ b/app.js\n@@ -4 +4 @@\n-line4\n+x\n@@ -2 +2 @@\n-line2\n+y\n",
            "has changed",
        ),
    ],
)
def test_patches_that_do_not_apply(files: dict[str, bytes], patch: str, message: str) -> None:
    with pytest.raises(PatchError, match=message):
        apply_patch(files, patch)


def test_resulting_size_limits() -> None:
    grow = "--- a/app.js\n+++ b/app.js\n@@ -1 +1 @@\n-line1\n+" + "x" * 100 + "\n"
    with pytest.raises(PatchError, match="size limit"):
        apply_patch(BASE, grow, SizeLimits(max_file_bytes=50))
    with pytest.raises(PatchError, match="bundle size"):
        apply_patch(BASE, grow, SizeLimits(max_total_bytes=50))
    new = "--- /dev/null\n+++ b/b.js\n@@ -0,0 +1 @@\n+x\n"
    with pytest.raises(PatchError, match="too many files"):
        apply_patch(BASE, new, SizeLimits(max_files=1))
