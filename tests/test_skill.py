"""The agent skill (.github/skills/bizzdesign) follows the Agent Skills format and ships its own copy of the CLI."""

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from fake_horizzon import API_CLIENT, API_SECRET, CP, R1

tomllib = pytest.importorskip("tomllib")  # Python 3.11+

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / ".github" / "skills" / "bizzdesign"
SCRIPTS = SKILL / "scripts"

sys.path.insert(0, str(ROOT / "tools"))
from sync_skill_cli import SRC, source_files  # noqa: E402


def frontmatter() -> tuple[dict[str, str], str]:
    text = (SKILL / "SKILL.md").read_text()
    assert text.startswith("---\n")
    head, body = text[4:].split("\n---\n", 1)
    fields = {}
    for line in head.splitlines():
        k, _, v = line.partition(":")
        fields[k.strip()] = v.strip()
    return fields, body


def test_bundled_cli_matches_src():
    bundled = source_files(SCRIPTS / "bzdcli")
    expected = source_files(SRC)
    assert bundled.keys() == expected.keys() and bundled == expected, (
        ".github/skills/bizzdesign/scripts/bzdcli is out of date: run `uv run python tools/sync_skill_cli.py`")


def _norm(req: str) -> str:
    return req.replace(" ", "").lower()


def test_bundled_dependencies_match_pyproject():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    expected = {_norm(d) for d in project["dependencies"]}
    for extra in ("browser", "keyring"):
        expected |= {_norm(d) for d in project["optional-dependencies"][extra]}
    block = re.search(r"^# /// script\n(.*?)^# ///$", (SCRIPTS / "bzd.py").read_text(), re.S | re.M).group(1)
    inline = tomllib.loads("\n".join(line[2:] for line in block.splitlines()))["dependencies"]
    assert {_norm(d) for d in inline} == expected
    reqs = [line.strip() for line in (SCRIPTS / "requirements.txt").read_text().splitlines()
            if line.strip() and not line.startswith("#")]
    assert {_norm(d) for d in reqs} == expected


def test_skill_frontmatter_is_spec_compliant():
    fm, body = frontmatter()
    assert fm["name"] == SKILL.name and re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", fm["name"]) and len(fm["name"]) <= 64
    assert 0 < len(fm["description"]) <= 1024
    assert len(fm["compatibility"]) <= 500
    assert set(fm) <= {"name", "description", "license", "compatibility", "metadata", "allowed-tools"}
    assert len(body.splitlines()) < 500  # keep SKILL.md small; details go to references/


def test_skill_links_resolve():
    for md in [SKILL / "SKILL.md", *sorted((SKILL / "references").glob("*.md"))]:
        for target in re.findall(r"\]\((\./)?(references/[^)#]+)\)", md.read_text()):
            assert (SKILL / target[1]).exists(), f"{md.name}: missing {target[1]}"


def test_claude_code_symlink():
    link = ROOT / ".claude" / "skills" / "bizzdesign"
    assert link.is_symlink() and link.resolve() == SKILL.resolve()


@pytest.mark.skipif(not shutil.which("uv") or not shutil.which("bash"), reason="needs uv and bash")
def test_bundled_launcher_against_fake_tenant(fake, tmp_path):
    def bzd(*args, env=None):
        import os
        e = {**os.environ, **(env or {})}
        return subprocess.run(["bash", str(SCRIPTS / "bzd.sh"), *args], capture_output=True, text=True,
                              timeout=300, env=e)

    assert bzd("configure", "--instance", fake.url, "--repository", str(R1)).returncode == 0
    res = bzd("login", "-m", "client", "--client-id", API_CLIENT, env={"BZD_CLIENT_SECRET": API_SECRET})
    assert res.returncode == 0, res.stderr
    res = bzd("search", "portal", "-t", "ArchiMate:ApplicationComponent", "-F", "json")
    assert res.returncode == 0, res.stderr
    assert json.loads(res.stdout)["rows"][0]["id"] == CP

    res = bzd("setup", "--no-browser", env={"BZD_BIN_DIR": str(tmp_path / "bin")})
    shim = tmp_path / "bin" / "bzd"
    assert shim.exists(), res.stderr
    res = subprocess.run([str(shim), "status"], capture_output=True, text=True, timeout=120)
    assert json.loads(res.stdout)["repository"] == R1
