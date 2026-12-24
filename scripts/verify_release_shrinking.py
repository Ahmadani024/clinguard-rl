"""Check that the JavaScript bridge survives R8 in the Android release build.

The offline page calls four native methods by name (`window.ClinGuardNative.<method>()`).
The release build runs R8 with `minifyEnabled true`: if R8 renames or removes one of them,
the page's call fails without an error on screen. A debug build never shows this, because
it is not shrunk.

Given a release build's outputs, this confirms:
  1. every method the page calls is an `@JavascriptInterface` method in MainActivity.kt;
  2. R8's mapping.txt keeps each of those methods under its own name;
  3. R8's usage.txt (removed code) lists none of them;
  4. the APK's dex code defines each method, under its own name, in the bridge class
     (read from the dex class tables, not guessed from strings);
  5. the page and the formulary are in the APK byte for byte as in the repository.

Usage (after `gradle -p android assembleRelease`):
    python scripts/verify_release_shrinking.py \
        --mapping android/app/build/outputs/mapping/release/mapping.txt \
        --apk android/app/build/outputs/apk/release/app-release-unsigned.apk
"""

from __future__ import annotations

import argparse
import hashlib
import re
import struct
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "android" / "app" / "src" / "main" / "assets"
MAIN_ACTIVITY = ROOT / "android" / "app" / "src" / "main" / "java" / "com" / "clinguard" / "ai" / "MainActivity.kt"
BRIDGE_CLASS = "com.clinguard.ai.MainActivity$ClinGuardBridge"
BRIDGE_JS_NAME = "ClinGuardNative"
SHIPPED_ASSETS = ("index.html", "pk_brands.js")

_ANNOTATED_RX = re.compile(r"@JavascriptInterface\s+fun\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(")
_CALLED_RX = re.compile(r"window\." + BRIDGE_JS_NAME + r"\.([A-Za-z_][A-Za-z0-9_]*)\s*\(")
_MEMBER_RX = re.compile(r"^\s+(?:[0-9:]+:)?\S+\s+([A-Za-z_$<>][\w$<>]*)\([^)]*\)(?::[0-9:]+)?\s+->\s+(\S+)\s*$")


def annotated_bridge_methods(kotlin_source: str) -> set[str]:
    return set(_ANNOTATED_RX.findall(kotlin_source))


def called_bridge_methods(page_source: str) -> set[str]:
    return set(_CALLED_RX.findall(page_source))


def bridge_in_mapping(mapping_text: str, class_name: str = BRIDGE_CLASS) -> tuple[str, dict[str, set[str]]] | None:
    """(class name after R8, original method name -> names after R8) for the bridge class.

    None when mapping.txt does not list the class. An inlined callee shows up as a line of
    its own that maps to the caller's name, so one original name can have several targets.
    """
    found: tuple[str, dict[str, set[str]]] | None = None
    in_class = False
    for line in mapping_text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if not line[0].isspace():
            original, _, renamed = line.partition(" -> ")
            in_class = original.strip() == class_name
            if in_class and found is None:
                found = (renamed.strip().rstrip(":"), {})
            continue
        if in_class and found is not None:
            m = _MEMBER_RX.match(line)
            if m:
                found[1].setdefault(m.group(1), set()).add(m.group(2))
    return found


def _uleb128(data: bytes, pos: int) -> tuple[int, int]:
    value = shift = 0
    while True:
        byte = data[pos]
        pos += 1
        value |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return value, pos
        shift += 7


def defined_methods_in_dex(data: bytes) -> dict[str, set[str]]:
    """Class descriptor -> names of the methods that class defines, read from a dex file's tables."""
    if data[:4] != b"dex\n":
        raise ValueError("not a dex file")
    (_string_n, string_off, _type_n, type_off, _proto_n, _proto_off, _field_n, _field_off,
     _method_n, method_off, class_n, class_off) = struct.unpack_from("<12I", data, 0x38)

    def string(idx: int) -> str:
        (off,) = struct.unpack_from("<I", data, string_off + 4 * idx)
        _, start = _uleb128(data, off)
        return data[start : data.index(b"\x00", start)].decode("utf-8", errors="replace")

    def type_name(idx: int) -> str:
        return string(struct.unpack_from("<I", data, type_off + 4 * idx)[0])

    def method_name(idx: int) -> str:
        return string(struct.unpack_from("<I", data, method_off + 8 * idx + 4)[0])

    classes: dict[str, set[str]] = {}
    for i in range(class_n):
        class_idx, _acc, _super, _ifaces, _src, _annos, class_data_off, _statics = struct.unpack_from(
            "<8I", data, class_off + 32 * i
        )
        names: set[str] = set()
        if class_data_off:
            pos = class_data_off
            static_fields, pos = _uleb128(data, pos)
            instance_fields, pos = _uleb128(data, pos)
            direct_methods, pos = _uleb128(data, pos)
            virtual_methods, pos = _uleb128(data, pos)
            for _ in range(2 * (static_fields + instance_fields)):  # field_idx_diff, access_flags
                _, pos = _uleb128(data, pos)
            for count in (direct_methods, virtual_methods):
                method_idx = 0
                for _ in range(count):
                    diff, pos = _uleb128(data, pos)
                    _, pos = _uleb128(data, pos)  # access_flags
                    _, pos = _uleb128(data, pos)  # code_off
                    method_idx += diff
                    names.add(method_name(method_idx))
        classes[type_name(class_idx)] = names
    return classes


def removed_in_usage(usage_text: str, methods: set[str], class_name: str = BRIDGE_CLASS) -> set[str]:
    """Bridge methods that R8's usage.txt reports as removed."""
    removed: set[str] = set()
    in_class = False
    for line in usage_text.splitlines():
        if not line.strip():
            continue
        if not line[0].isspace():
            head = line.strip().rstrip(":")
            in_class = head == class_name
            if in_class and not line.rstrip().endswith(":"):
                removed |= methods  # the whole class was removed
            continue
        if in_class:
            removed |= {m for m in methods if re.search(rf"\b{re.escape(m)}\(", line)}
    return removed


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def verify(mapping_path: Path | None, apk_path: Path | None, usage_path: Path | None = None) -> tuple[list[str], list[str]]:
    """Returns (report lines, failures). An empty failure list means the bridge survived."""
    report: list[str] = []
    failures: list[str] = []

    annotated = annotated_bridge_methods(MAIN_ACTIVITY.read_text(encoding="utf-8"))
    called = called_bridge_methods((ASSETS / "index.html").read_text(encoding="utf-8"))
    report.append(f"Page calls: {sorted(called)}")
    report.append(f"@JavascriptInterface methods: {sorted(annotated)}")
    if not called:
        failures.append("the page calls no bridge method; the check would prove nothing")
    for name in sorted(called - annotated):
        failures.append(f"the page calls {name}(), which is not an @JavascriptInterface method")

    bridge_after = BRIDGE_CLASS
    if mapping_path is not None:
        if not mapping_path.exists():
            failures.append(f"{mapping_path} is missing: R8 did not run (is minifyEnabled still true?)")
        else:
            found = bridge_in_mapping(mapping_path.read_text(encoding="utf-8", errors="replace"))
            if found is None:
                failures.append(f"{BRIDGE_CLASS} is not in mapping.txt: R8 removed the bridge class")
            else:
                bridge_after, members = found
                report.append(f"mapping.txt: bridge class is {bridge_after} after R8")
                for name in sorted(called):
                    targets = members.get(name)
                    if targets is None:
                        report.append(f"mapping.txt: no line for {name}(); the dex tables below decide")
                    elif targets != {name}:
                        failures.append(f"mapping.txt: {name}() maps to {sorted(targets)}, not to its own name")
                    else:
                        report.append(f"mapping.txt: {name}() kept under its own name")
        if usage_path is not None and usage_path.exists():
            gone = removed_in_usage(usage_path.read_text(encoding="utf-8", errors="replace"), called)
            for name in sorted(gone):
                failures.append(f"usage.txt: {name}() is listed as removed code")
            if not gone:
                report.append("usage.txt: no bridge method is listed as removed")

    if apk_path is not None:
        if not apk_path.exists():
            failures.append(f"{apk_path} is missing: the release build produced no APK")
        else:
            with zipfile.ZipFile(apk_path) as apk:
                names = apk.namelist()
                dex_names = sorted(n for n in names if re.fullmatch(r"classes\d*\.dex", n))
                report.append(f"APK: {apk_path.name}, {apk_path.stat().st_size:,} bytes, dex files: {dex_names}")
                defined: dict[str, set[str]] = {}
                for dex_name in dex_names:
                    for cls, methods in defined_methods_in_dex(apk.read(dex_name)).items():
                        defined.setdefault(cls, set()).update(methods)
                if not dex_names:
                    failures.append("the APK holds no classes.dex")
                descriptor = "L" + bridge_after.replace(".", "/") + ";"
                if dex_names and descriptor not in defined:
                    failures.append(f"dex: class {descriptor} is not defined in the APK")
                for name in sorted(called):
                    if name in defined.get(descriptor, set()):
                        report.append(f"dex: {descriptor} defines {name}()")
                    elif descriptor in defined:
                        failures.append(f"dex: {descriptor} does not define {name}()")
                for asset in SHIPPED_ASSETS:
                    entry = f"assets/{asset}"
                    if entry not in names:
                        failures.append(f"{entry} is not in the APK")
                    elif _sha256(apk.read(entry)) != _sha256((ASSETS / asset).read_bytes()):
                        failures.append(f"{entry} in the APK differs from the repository file")
                    else:
                        report.append(f"{entry}: identical to the repository file")
    return report, failures


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check that the WebView bridge survives R8 in a release build")
    parser.add_argument("--mapping", type=Path, default=None, help="R8 mapping.txt of the release build")
    parser.add_argument("--usage", type=Path, default=None, help="R8 usage.txt (defaults to the file beside mapping.txt)")
    parser.add_argument("--apk", type=Path, default=None, help="the release APK")
    args = parser.parse_args(argv)
    usage = args.usage or (args.mapping.with_name("usage.txt") if args.mapping else None)

    report, failures = verify(args.mapping, args.apk, usage)
    for line in report:
        print(f"  ok  {line}" if not line.startswith(("Page calls", "@Javascript", "APK:")) else f"      {line}")
    for line in failures:
        print(f"FAIL  {line}")
    print("Release shrinking check:", "FAILED" if failures else "passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
