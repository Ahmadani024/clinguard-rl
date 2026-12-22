"""v3.5.1 production verification: the CI workflows, the container image and the R8 release build.

The workflows themselves run on GitHub. These tests hold their contents in place and exercise
the release-shrinking check on a synthetic mapping file and a hand-built dex, so a change that
would quietly drop a check fails here first.
"""

import ast
import importlib.util
import json
import re
import struct
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"
ASSETS = ROOT / "android" / "app" / "src" / "main" / "assets"
BRIDGE_METHODS = ["clearTempScans", "showToast", "vibrateDanger", "vibrateSafe"]


def _load_release_check():
    spec = importlib.util.spec_from_file_location("verify_release_shrinking", ROOT / "scripts" / "verify_release_shrinking.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _workflow_triggers(text: str) -> list[str]:
    body = text.split("\non:\n", 1)[1]
    triggers = []
    for line in body.splitlines():
        if line and not line[0].isspace():
            break
        m = re.match(r"  ([a-z_]+):", line)
        if m:
            triggers.append(m.group(1))
    return triggers


# ----------------------------------------------------------------------------------------------
# CI workflow
# ----------------------------------------------------------------------------------------------
def test_ci_runs_the_whole_suite_with_node_ruff_and_bandit():
    text = (WORKFLOWS / "ci.yml").read_text(encoding="utf-8")
    assert _workflow_triggers(text) == ["push", "pull_request"]
    assert "\npermissions:\n  contents: read\n" in text
    assert "secrets." not in text

    # The whole suite, not the five legacy files the workflow used to name.
    assert re.search(r"^\s+run: python -m pytest -W default\s*$", text, flags=re.MULTILINE)
    assert "tests/test_training_v3.py tests/test_training_v3_2.py" not in text
    assert not re.search(r"pytest[^\n]*tests/test_", text)

    assert "actions/setup-node@v4" in text and re.search(r'node-version: "?20"?', text)
    assert "pip install -r requirements.txt pytest" in text
    assert re.search(r"^\s+run: ruff check src tests app\.py scripts\s*$", text, flags=re.MULTILINE)
    assert re.search(r"^\s+run: bandit -r src app\.py scripts -ll\s*$", text, flags=re.MULTILINE)
    assert re.search(r'"ruff==\d+\.\d+\.\d+"', text) and re.search(r'"bandit==\d+\.\d+\.\d+"', text)
    assert "--stage preflight" in text
    for job in ("verify-safety-and-dataset:", "lint-and-security:", "docker-smoke-test:"):
        assert f"\n  {job}\n" in text, job

    # Everything the pytest job needs to pass with nothing skipped is installed by requirements.txt.
    requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8")
    assert "streamlit" in requirements and "scipy" in requirements


def test_ci_builds_the_container_and_checks_health_as_the_non_root_user():
    text = (WORKFLOWS / "ci.yml").read_text(encoding="utf-8")
    job = text.split("\n  docker-smoke-test:\n", 1)[1]
    assert "docker build -t clinguard:ci ." in job  # the repository's own Dockerfile, unmodified
    assert "http://127.0.0.1:8501/_stcore/health" in job
    assert 'if [ "$code" != "200" ]; then docker logs clinguard-ci; exit 1; fi' in job
    assert 'test "$(docker exec clinguard-ci id -u)" = "10001"' in job
    assert "pk_brands.json" in job and "PK_BRAND_DB" in job
    assert "AppTest.from_file('app.py'" in job and "assert not at.exception" in job
    assert "blind*key*" in job
    assert "--read-only" in job
    assert "State.Health.Status" in job


def test_no_workflow_other_than_the_release_one_can_publish_or_write():
    """ci.yml and the Android workflow stay read-only; nothing here starts release.yml."""
    for name in ("ci.yml", "build-android-apk.yml"):
        text = (WORKFLOWS / name).read_text(encoding="utf-8")
        assert "\npermissions:\n  contents: read\n" in text, name
        assert "packages: write" not in text and "contents: write" not in text, name
        assert "release.yml" not in text and "gh release" not in text, name
        assert "secrets." not in text, name


# ----------------------------------------------------------------------------------------------
# Container
# ----------------------------------------------------------------------------------------------
def test_dockerfile_ships_what_the_app_reads_and_runs_as_non_root():
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    lines = [ln.strip() for ln in dockerfile.splitlines()]

    assert "COPY src/ ./src/" in lines  # carries src/rewards/data/pk_brands.json
    assert (ROOT / "src" / "rewards" / "data" / "pk_brands.json").exists()
    assert "COPY .streamlit/config.toml ./.streamlit/config.toml" in lines
    config = (ROOT / ".streamlit" / "config.toml").read_text(encoding="utf-8")
    assert "showErrorDetails = false" in config and "gatherUsageStats = false" in config

    # Non-root, fixed uid, a home it can write, and an app directory it cannot.
    assert "RUN useradd --create-home --uid 10001 clinguard" in lines
    assert lines.index("USER clinguard") > lines.index("RUN useradd --create-home --uid 10001 clinguard")
    assert "ENV HOME=/home/clinguard" in lines
    assert "chown" not in dockerfile
    assert not any(ln.startswith("USER root") for ln in lines[lines.index("USER clinguard"):])
    assert "STREAMLIT_BROWSER_GATHER_USAGE_STATS=false" in dockerfile
    assert "PYTHONDONTWRITEBYTECODE=1" in dockerfile  # nothing is written under /app at run time
    assert "http://localhost:8501/_stcore/health" in dockerfile and "HEALTHCHECK" in dockerfile
    assert lines[-1] == 'CMD ["streamlit", "run", "app.py", "--server.port=8501", "--server.address=0.0.0.0"]'

    # Every report file or chart app.py opens by path is inside a directory the image copies.
    copied_dirs = [m.group(1) for ln in lines if (m := re.match(r"COPY (\S+/) \./\S+/$", ln))]
    assert set(copied_dirs) == {"src/", "reports/", "docs/figures/"}
    literals = set()
    for node in ast.walk(ast.parse((ROOT / "app.py").read_text(encoding="utf-8"))):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "Path" and node.args
                and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)):
            literals.add(node.args[0].value)
    assert {p for p in literals if p.endswith(".png")}, "expected app.py to reference chart files"
    for rel in sorted(literals):
        assert (ROOT / rel).exists(), f"app.py reads {rel}, which is not in the repository"
        assert any(rel.startswith(d) or rel + "/" == d for d in copied_dirs), f"{rel} is not copied into the image"


def test_dockerignore_keeps_secrets_and_answer_keys_out_of_the_image():
    entries = [ln.strip() for ln in (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines() if ln.strip()]
    for needed in (".git/", ".env", ".streamlit/secrets.toml", "android/", "reports/**/blind_key_DO_NOT_OPEN.json",
                   "reports/blind_key_DO_NOT_OPEN.json", "reports/**/blind_answer_key_DO_NOT_SHARE.json"):
        assert needed in entries, needed
    # Nothing the app needs is ignored. Patterns without ** match from the context root only,
    # so "data/" leaves src/rewards/data/ alone.
    for needed_path in ("src", "src/", "reports", "reports/", "docs", "docs/", "app.py", "requirements.txt",
                        ".streamlit", ".streamlit/", "**/data", "**/data/", "*.json", "**/*.json"):
        assert needed_path not in entries, needed_path


# ----------------------------------------------------------------------------------------------
# Android release build
# ----------------------------------------------------------------------------------------------
def test_android_workflow_builds_debug_and_r8_release_and_checks_the_bridge():
    text = (WORKFLOWS / "build-android-apk.yml").read_text(encoding="utf-8")
    assert _workflow_triggers(text) == ["push", "pull_request", "workflow_dispatch"]
    assert text.index("gradle -p android assembleDebug --no-daemon") < text.index("gradle -p android assembleRelease --no-daemon")
    assert "scripts/verify_release_shrinking.py" in text
    assert "outputs/mapping/release/mapping.txt" in text
    assert "outputs/apk/release/app-release-unsigned.apk" in text
    assert "ANDROID_KEYSTORE" not in text  # CI never signs; a signed build is release.yml's job

    gradle = (ROOT / "android" / "app" / "build.gradle").read_text(encoding="utf-8")
    release = gradle.split("buildTypes {", 1)[1]
    assert "minifyEnabled true" in release and "shrinkResources true" in release
    assert "proguardFiles getDefaultProguardFile('proguard-android-optimize.txt'), 'proguard-rules.pro'" in release
    assert re.search(r'versionName "3\.5\.[01]"', gradle)

    rules = (ROOT / "android" / "app" / "proguard-rules.pro").read_text(encoding="utf-8")
    assert "-keepclassmembers class * { @android.webkit.JavascriptInterface <methods>; }" in rules
    assert "com.clinguard.ai.MainActivity$ClinGuardBridge" in rules


def test_release_check_reads_the_bridge_from_the_sources():
    check = _load_release_check()
    kotlin = check.MAIN_ACTIVITY.read_text(encoding="utf-8")
    page = (ASSETS / "index.html").read_text(encoding="utf-8")
    assert sorted(check.annotated_bridge_methods(kotlin)) == BRIDGE_METHODS
    assert sorted(check.called_bridge_methods(page)) == BRIDGE_METHODS  # all 4 native bridge calls intact
    assert 'addJavascriptInterface(ClinGuardBridge(' in kotlin and '"ClinGuardNative")' in kotlin
    assert check.called_bridge_methods("window.ClinGuardNative.launchMissiles(); window.Other.x()") == {"launchMissiles"}


def _uleb(value: int) -> bytes:
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        out.append(byte | (0x80 if value else 0))
        if not value:
            return bytes(out)


def _build_dex(classes: dict[str, list[str]]) -> bytes:
    """A minimal dex holding the given classes and their virtual methods (tables only, no code)."""
    strings = sorted({*classes, *(m for ms in classes.values() for m in ms)})
    types = sorted(classes)
    methods = sorted({(types.index(c), strings.index(m)) for c, ms in classes.items() for m in ms})

    string_ids_off = 0x70
    type_ids_off = string_ids_off + 4 * len(strings)
    method_ids_off = type_ids_off + 4 * len(types)
    class_defs_off = method_ids_off + 8 * len(methods)
    data_off = class_defs_off + 32 * len(types)

    data = bytearray()
    string_offsets = []
    for s in strings:
        string_offsets.append(data_off + len(data))
        data += _uleb(len(s)) + s.encode() + b"\x00"
    class_data_offsets = []
    for t_idx, cls in enumerate(types):
        class_data_offsets.append(data_off + len(data))
        own = sorted(i for i, (c, _n) in enumerate(methods) if c == t_idx)
        data += _uleb(0) + _uleb(0) + _uleb(0) + _uleb(len(own))
        previous = 0
        for i in own:
            data += _uleb(i - previous) + _uleb(1) + _uleb(0)
            previous = i

    header = bytearray(0x70)
    header[:8] = b"dex\n035\x00"
    struct.pack_into("<12I", header, 0x38, len(strings), string_ids_off, len(types), type_ids_off, 0, 0, 0, 0,
                     len(methods), method_ids_off, len(types), class_defs_off)
    body = b"".join(struct.pack("<I", off) for off in string_offsets)
    body += b"".join(struct.pack("<I", strings.index(t)) for t in types)
    body += b"".join(struct.pack("<HHI", c, 0, n) for c, n in methods)
    body += b"".join(struct.pack("<8I", i, 1, 0, 0, 0, 0, class_data_offsets[i], 0) for i in range(len(types)))
    return bytes(header) + body + bytes(data)


def _mapping(bridge_after: str, renames: dict[str, str] | None = None) -> str:
    renames = renames or {}
    lines = [
        "# compiler: R8",
        "com.clinguard.ai.MainActivity -> com.clinguard.ai.MainActivity:",
        "    1:9:void onCreate(android.os.Bundle):77:99 -> onCreate",
        f"com.clinguard.ai.MainActivity$ClinGuardBridge -> {bridge_after}:",
        '# {"id":"sourceFile","fileName":"MainActivity.kt"}',
        "    android.content.Context context -> a",
        "    1:1:void <init>(android.content.Context,android.webkit.WebView,kotlin.jvm.functions.Function0):196:196 -> <init>",
    ]
    for line_no, name in enumerate(BRIDGE_METHODS, 220):
        after = renames.get(name, name)
        args = "java.lang.String" if name == "showToast" else ""
        # An inlined callee appears as its own line mapped to the caller's name.
        lines.append(f"    1:1:void runIfTrusted(kotlin.jvm.functions.Function0):201:201 -> {after}")
        lines.append(f"    1:1:void {name}({args}):{line_no} -> {after}")
    return "\n".join(lines) + "\n"


def _write_apk(path: Path, dex_classes: dict[str, list[str]], page: bytes | None = None) -> Path:
    with zipfile.ZipFile(path, "w") as apk:
        apk.writestr("classes.dex", _build_dex(dex_classes))
        apk.writestr("assets/index.html", page if page is not None else (ASSETS / "index.html").read_bytes())
        apk.writestr("assets/pk_brands.js", (ASSETS / "pk_brands.js").read_bytes())
    return path


def test_dex_table_reader_lists_the_methods_each_class_defines():
    check = _load_release_check()
    dex = _build_dex({"Lcom/a/B;": ["vibrateDanger", "showToast"], "Lcom/a/C;": ["run"], "Lcom/a/Empty;": []})
    assert check.defined_methods_in_dex(dex) == {
        "Lcom/a/B;": {"vibrateDanger", "showToast"}, "Lcom/a/C;": {"run"}, "Lcom/a/Empty;": set(),
    }
    with pytest.raises(ValueError, match="not a dex file"):
        check.defined_methods_in_dex(b"PK\x03\x04 definitely not dex")


def test_release_check_passes_when_r8_keeps_the_bridge(tmp_path, capsys):
    check = _load_release_check()
    # R8 may rename the class itself; the page reaches it through addJavascriptInterface, not by name.
    mapping = tmp_path / "mapping.txt"
    mapping.write_text(_mapping("com.clinguard.ai.MainActivity$a"), encoding="utf-8")
    (tmp_path / "usage.txt").write_text("com.clinguard.ai.MainActivity:\n    private void unusedHelper()\n", encoding="utf-8")
    apk = _write_apk(tmp_path / "app-release-unsigned.apk", {
        "Lcom/clinguard/ai/MainActivity$a;": [*BRIDGE_METHODS, "<init>"],
        "Lcom/clinguard/ai/MainActivity;": ["onCreate"],
    })

    report, failures = check.verify(mapping, apk, tmp_path / "usage.txt")
    assert failures == []
    joined = "\n".join(report)
    for name in BRIDGE_METHODS:
        assert f"mapping.txt: {name}() kept under its own name" in joined
        assert f"dex: Lcom/clinguard/ai/MainActivity$a; defines {name}()" in joined
    assert "assets/index.html: identical to the repository file" in joined
    assert "assets/pk_brands.js: identical to the repository file" in joined

    assert check.main(["--mapping", str(mapping), "--apk", str(apk)]) == 0
    assert "Release shrinking check: passed" in capsys.readouterr().out


def test_release_check_fails_when_r8_renames_or_removes_a_bridge_method(tmp_path, capsys):
    check = _load_release_check()
    bridge = "Lcom/clinguard/ai/MainActivity$ClinGuardBridge;"

    # Renamed: the page would call vibrateDanger() and nothing would answer.
    mapping = tmp_path / "mapping.txt"
    mapping.write_text(_mapping("com.clinguard.ai.MainActivity$ClinGuardBridge", {"vibrateDanger": "a"}), encoding="utf-8")
    apk = _write_apk(tmp_path / "renamed.apk", {bridge: ["a", "clearTempScans", "showToast", "vibrateSafe"]})
    _, failures = check.verify(mapping, apk)
    assert "mapping.txt: vibrateDanger() maps to ['a'], not to its own name" in failures
    assert f"dex: {bridge} does not define vibrateDanger()" in failures
    assert check.main(["--mapping", str(mapping), "--apk", str(apk)]) == 1
    assert "Release shrinking check: FAILED" in capsys.readouterr().out

    # Removed method: no mapping line, absent from the dex, listed in usage.txt.
    mapping.write_text(
        "\n".join(ln for ln in _mapping("com.clinguard.ai.MainActivity$ClinGuardBridge").splitlines() if "clearTempScans" not in ln) + "\n",
        encoding="utf-8",
    )
    usage = tmp_path / "usage.txt"
    usage.write_text("com.clinguard.ai.MainActivity$ClinGuardBridge:\n    public final void clearTempScans()\n", encoding="utf-8")
    apk = _write_apk(tmp_path / "removed.apk", {bridge: ["showToast", "vibrateDanger", "vibrateSafe"]})
    report, failures = check.verify(mapping, apk, usage)
    assert "usage.txt: clearTempScans() is listed as removed code" in failures
    assert f"dex: {bridge} does not define clearTempScans()" in failures
    assert "mapping.txt: no line for clearTempScans(); the dex tables below decide" in report

    # Removed class.
    mapping.write_text("# compiler: R8\ncom.clinguard.ai.MainActivity -> a.a:\n", encoding="utf-8")
    apk = _write_apk(tmp_path / "noclass.apk", {"La/a;": ["onCreate"]})
    _, failures = check.verify(mapping, apk)
    assert any("R8 removed the bridge class" in f for f in failures)
    assert f"dex: class {bridge} is not defined in the APK" in failures
    usage.write_text("com.clinguard.ai.MainActivity$ClinGuardBridge\n", encoding="utf-8")
    assert check.removed_in_usage(usage.read_text(encoding="utf-8"), set(BRIDGE_METHODS)) == set(BRIDGE_METHODS)

    # A changed page in the APK, a missing mapping file and a missing APK each fail on their own.
    mapping.write_text(_mapping("com.clinguard.ai.MainActivity$ClinGuardBridge"), encoding="utf-8")
    apk = _write_apk(tmp_path / "tampered.apk", {bridge: BRIDGE_METHODS}, page=b"<html>not the page</html>")
    _, failures = check.verify(mapping, apk)
    assert failures == ["assets/index.html in the APK differs from the repository file"]
    _, failures = check.verify(tmp_path / "absent-mapping.txt", tmp_path / "absent.apk")
    assert any("R8 did not run" in f for f in failures) and any("produced no APK" in f for f in failures)


def test_formulary_stays_synced_between_python_and_the_android_asset():
    """PK_BRAND_DB in src/rewards/data/pk_brands.json and in the shipped pk_brands.js are the same brands."""
    from src.rewards.pk_brands import PK_BRAND_DB

    asset = (ASSETS / "pk_brands.js").read_text(encoding="utf-8")
    m = re.search(r"const PK_BRAND_DB = (\{.*?\});\n", asset)
    assert m
    js_db = json.loads(m.group(1))
    assert set(js_db) == set(PK_BRAND_DB) and len(js_db) == len(PK_BRAND_DB) >= 6703
    source = json.loads((ROOT / "src" / "rewards" / "data" / "pk_brands.json").read_text(encoding="utf-8"))
    assert source["meta"]["brands"] == len(PK_BRAND_DB)
