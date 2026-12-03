"""Console image: account dates follow SOURCE_DATE_EPOCH, whatever day it is built.

The busybox upgrade in the console image adds the account ``klogd`` and writes the
day of the build into /etc/shadow as its last password change, so two builds of one
commit on different days gave two digests. The install step sets every such day
later than SOURCE_DATE_EPOCH to that day. The test reads the step from the
Dockerfile and runs its awk program on a sample file; no test starts a container.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DOCKERFILE = REPO / "apps" / "console" / "Dockerfile"
DAY = 1796201677 // 86400  # SOURCE_DATE_EPOCH of a release build: 2026-12-02
AWK = re.compile(r'awk -F: -v OFS=: -v day="\$\{day\}" "(?P<program>[^"]+)" /etc/shadow')


def _install_step() -> str:
    """The RUN instruction that installs the pinned packages, continuation lines joined."""
    text = DOCKERFILE.read_text(encoding="utf-8").replace("\\\n", " ")
    steps = [line for line in text.splitlines() if line.startswith("RUN ") and "busybox=" in line]
    assert len(steps) == 1, steps
    return steps[0]


def test_the_install_step_dates_the_accounts_after_the_packages() -> None:
    step = _install_step()
    assert step.index("/etc/shadow") > step.index("apk add")
    assert "day=$((SOURCE_DATE_EPOCH / 86400))" in step
    # Writing through `cat` keeps the owner and the mode of /etc/shadow.
    assert "cat /tmp/shadow > /etc/shadow && rm -f /tmp/shadow" in step
    assert AWK.search(step), step


def test_only_days_after_source_date_epoch_move(tmp_path: Path) -> None:
    match = AWK.search(_install_step())
    assert match
    program = match.group("program").replace("\\$", "$")
    shadow = tmp_path / "shadow"
    lines = [
        "root:*::0:::::",
        f"nginx:!:{DAY - 44}:0:99999:7:::",
        f"ntp:!:{DAY}:0:99999:7:::",
        f"klogd:!:{DAY + 1}:0:99999:7:::",
    ]
    shadow.write_text("\n".join(lines) + "\n", encoding="utf-8")
    result = subprocess.run(  # noqa: S603 - fixed program from the Dockerfile, test file
        ["awk", "-F:", "-v", "OFS=:", "-v", f"day={DAY}", program, str(shadow)],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.splitlines() == [*lines[:3], f"klogd:!:{DAY}:0:99999:7:::"]
