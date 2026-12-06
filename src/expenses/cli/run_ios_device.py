"""Build the native iOS app and install it on a connected device.

Wraps ``xcodebuild`` and ``devicectl`` so a fresh build can be rebuilt and
reinstalled with a single command (``uv run run-ios-device``). It uses the
Xcode project's automatic code signing, so it reuses the developer's current
certificate and provisioning profile and does not require re-trusting the
developer on the device between reinstalls.

Nothing about a specific machine, account, or device is baked in: the target
device is discovered from ``devicectl`` (or selected with ``--device``), repo
paths are derived from this file's location, and the signing team and bundle
identifier come from the developer's gitignored ``Local.xcconfig`` (see
``ios/ExpensesApp/Signing.xcconfig``). macOS with Xcode is required.
"""

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import NamedTuple

REPO_ROOT = Path(__file__).resolve().parents[3]
APP_DIR = Path("ios") / "ExpensesApp"
SCHEME = "ExpensesApp"


class Device(NamedTuple):
    udid: str
    name: str


def paired_ios_devices(payload: dict) -> list[Device]:
    """Extract usable physical iOS devices from ``devicectl list devices`` JSON.

    Simulators are listed as paired too, so only ``physical`` devices count.
    ``tunnelState`` reads ``disconnected`` even for a usable device because the
    tunnel is established on demand at install time; only ``unavailable``
    (out of reach, like an old phone) rules a device out.
    """
    devices: list[Device] = []
    for entry in payload.get("result", {}).get("devices", []):
        hardware = entry.get("hardwareProperties", {})
        connection = entry.get("connectionProperties", {})
        if hardware.get("platform") != "iOS" or hardware.get("reality") != "physical":
            continue
        if connection.get("pairingState") != "paired":
            continue
        if connection.get("tunnelState") == "unavailable":
            continue
        udid = hardware.get("udid")
        if not udid:
            continue
        name = entry.get("deviceProperties", {}).get("name") or "iOS device"
        devices.append(Device(udid=udid, name=name))
    return devices


def select_device(devices: list[Device], requested: str | None) -> Device:
    """Pick the target device, by explicit match or as the sole connected one."""
    if requested:
        needle = requested.lower()
        matches = [
            device
            for device in devices
            if device.udid == requested or needle in device.name.lower()
        ]
        if not matches:
            raise SystemExit(f"No paired iOS device matches {requested!r}.")
        if len(matches) > 1:
            listed = ", ".join(f"{d.name} ({d.udid})" for d in matches)
            raise SystemExit(f"{requested!r} matches multiple devices: {listed}")
        return matches[0]

    if not devices:
        raise SystemExit(
            "No paired iOS device found. Connect an iPhone, unlock it, and "
            "trust this computer."
        )
    if len(devices) > 1:
        listed = ", ".join(f"{d.name} ({d.udid})" for d in devices)
        raise SystemExit(
            "Multiple paired iOS devices found. Select one with --device "
            f"(name or UDID): {listed}"
        )
    return devices[0]


def _require_macos_toolchain() -> None:
    if sys.platform != "darwin" or shutil.which("xcrun") is None:
        raise SystemExit(
            "run-ios-device requires macOS with the Xcode command-line tools."
        )


def _local_signing_config() -> Path:
    """Find ``Local.xcconfig`` in this checkout, else in the main checkout.

    Git worktrees do not carry the gitignored file, so they fall back to the
    one next to the shared ``.git`` directory.
    """
    common_dir = subprocess.run(
        ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    for root in (REPO_ROOT, Path(common_dir).parent):
        config = root / APP_DIR / "Local.xcconfig"
        if config.is_file():
            return config
    raise SystemExit(
        f"Missing {APP_DIR / 'Local.xcconfig'}. Create it with your signing team "
        "and a bundle identifier of your own:\n\n"
        "  DEVELOPMENT_TEAM = ABCDE12345\n"
        "  PRODUCT_BUNDLE_IDENTIFIER = com.yourname.expenses\n\n"
        "Find your team ID in Xcode under Settings > Accounts."
    )


def _mac_is_locked() -> bool:
    result = subprocess.run(
        ["ioreg", "-n", "Root", "-d1"], capture_output=True, text=True, check=True
    )
    return '"CGSSessionScreenIsLocked"=Yes' in result.stdout


def _discover_devices() -> list[Device]:
    tmp_dir = Path(tempfile.mkdtemp())
    try:
        out = tmp_dir / "devices.json"
        subprocess.run(
            ["xcrun", "devicectl", "list", "devices", "--json-output", str(out)],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return paired_ios_devices(json.loads(out.read_text(encoding="utf-8")))
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def _build_settings(xcodebuild_args: list[str]) -> dict[str, str]:
    result = subprocess.run(
        ["xcodebuild", *xcodebuild_args, "-showBuildSettings", "-json"],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise SystemExit(
            f"Could not read build settings (xcodebuild exited {result.returncode}).\n"
            f"{result.stderr.strip()}"
        )
    for entry in json.loads(result.stdout):
        settings = entry.get("buildSettings", {})
        if "WRAPPER_NAME" in settings and "TARGET_BUILD_DIR" in settings:
            return settings
    raise SystemExit("Could not resolve build settings for the app target.")


def _run(label: str, command: list[str], failure_hint: str = "") -> None:
    print(f"\n→ {label}")
    if subprocess.run(command).returncode != 0:
        raise SystemExit(f"{label} failed.{failure_hint}")


def _install(
    checkout: Path,
    derived_data: Path | None,
    configuration: str,
    device: Device,
    launch: bool,
) -> None:
    xcodebuild_args = [
        "-project",
        str(checkout / APP_DIR / "ExpensesApp.xcodeproj"),
        "-scheme",
        SCHEME,
        "-configuration",
        configuration,
        # Generic destination keeps the build independent of the live device
        # tunnel; devicectl below is the only step that touches the device.
        "-destination",
        "generic/platform=iOS",
        "-xcconfig",
        str(_local_signing_config()),
    ]
    if derived_data is not None:
        xcodebuild_args += ["-derivedDataPath", str(derived_data)]

    settings = _build_settings(xcodebuild_args)
    app_path = Path(settings["TARGET_BUILD_DIR"]) / settings["WRAPPER_NAME"]
    bundle_id = settings["PRODUCT_BUNDLE_IDENTIFIER"]

    # While the Mac is locked, Xcode cannot read the Apple ID from the keychain
    # and signs the account out instead of refreshing the profile, so a locked
    # Mac builds with the cached profile only.
    locked = _mac_is_locked()
    build_command = ["xcodebuild", "build", *xcodebuild_args]
    hint = ""
    if locked:
        print("The Mac is locked, so the build uses the cached provisioning profile.")
        hint = (
            " If the provisioning profile expired, unlock the Mac and run this "
            "again so Xcode can renew it."
        )
    else:
        build_command.append("-allowProvisioningUpdates")
    _run("Building", build_command, hint)
    _run(
        "Installing",
        [
            "xcrun",
            "devicectl",
            "device",
            "install",
            "app",
            "--device",
            device.udid,
            str(app_path),
        ],
    )
    if launch:
        _run(
            "Launching",
            [
                "xcrun",
                "devicectl",
                "device",
                "process",
                "launch",
                "--device",
                device.udid,
                bundle_id,
            ],
        )

    print(f"\nInstalled {bundle_id} on {device.name}.")


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Build the iOS app and install it on a connected device, reusing the "
            "project's existing code-signing so the developer stays trusted."
        )
    )
    parser.add_argument(
        "--device",
        help="Target device name or UDID. Defaults to the only connected device.",
    )
    parser.add_argument(
        "--configuration",
        default="Release",
        help="Build configuration (default: Release).",
    )
    parser.add_argument(
        "--main",
        action="store_true",
        help="Build the latest origin/main instead of this checkout.",
    )
    parser.add_argument(
        "--no-launch",
        action="store_true",
        help="Install without launching the app afterwards.",
    )
    args = parser.parse_args()

    _require_macos_toolchain()
    device = select_device(_discover_devices(), args.device)
    print(f"Target device: {device.name} ({device.udid})")

    if not args.main:
        _install(REPO_ROOT, None, args.configuration, device, not args.no_launch)
        return 0

    _run(
        "Fetching origin/main", ["git", "-C", str(REPO_ROOT), "fetch", "origin", "main"]
    )
    tmp_dir = Path(tempfile.mkdtemp(prefix="expenses-ios-"))
    checkout = tmp_dir / "checkout"
    _run(
        "Checking out origin/main",
        [
            "git",
            "-C",
            str(REPO_ROOT),
            "worktree",
            "add",
            "--detach",
            "--quiet",
            str(checkout),
            "origin/main",
        ],
    )
    try:
        _install(
            checkout,
            tmp_dir / "DerivedData",
            args.configuration,
            device,
            not args.no_launch,
        )
    finally:
        subprocess.run(
            [
                "git",
                "-C",
                str(REPO_ROOT),
                "worktree",
                "remove",
                "--force",
                str(checkout),
            ]
        )
        shutil.rmtree(tmp_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
