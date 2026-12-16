#!/usr/bin/env python3
"""
One-command Wi-Fi / SSH deployer from PC (Windows/Linux/macOS) to Steam Deck.

Workflow:
1. Builds the Rollup frontend (`npm run build`), bundles Linux `bin/7zz`, and packages
   `out/DeckMod-vX.Y.Z.zip` with Unix permissions preserved.
2. Uploads the package via `scp` to `/tmp/deckmod_deploy.zip` on the Steam Deck.
3. Unpacks directly into `/home/deck/homebrew/plugins/DeckMod` and restarts
   `plugin_loader.service` so Decky Loader reloads DeckMod in Gaming Mode immediately.

Local connection settings can be saved to `.deck-deploy.json` (gitignored).
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from package_decky_zip import build_decky_plugin_zip, download_static_linux_7zz


PROJECT_ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = PROJECT_ROOT / ".deck-deploy.json"
DEFAULT_KEY_PATH = Path.home() / ".ssh" / "deckmod_ed25519"


def load_saved_config() -> dict[str, object]:
    if CONFIG_PATH.exists():
        try:
            return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
    return {}


def save_local_config(host: str, user: str, port: int) -> None:
    CONFIG_PATH.write_text(
        json.dumps({"host": host, "user": user, "port": port}, indent=2) + "\n",
        encoding="utf-8",
    )


def ensure_frontend_built(skip_build: bool = False) -> None:
    npm_cmd = shutil.which("npm.cmd") or shutil.which("npm")
    if not npm_cmd:
        raise RuntimeError("npm was not found in PATH. Install Node.js to build the frontend locally.")

    node_modules = PROJECT_ROOT / "node_modules"
    if not node_modules.exists():
        print("[1/4] Installing frontend dependencies (npm install)...")
        subprocess.run([npm_cmd, "install"], cwd=str(PROJECT_ROOT), check=True)

    if not skip_build or not (PROJECT_ROOT / "dist" / "index.js").exists():
        print("[1/4] Building Decky frontend bundle (npm run build)...")
        subprocess.run([npm_cmd, "run", "build"], cwd=str(PROJECT_ROOT), check=True)


def ssh_base_args(port: int, key_path: Path | None) -> list[str]:
    args = [
        "-o",
        "StrictHostKeyChecking=accept-new",
        "-o",
        "ConnectTimeout=8",
        "-p",
        str(port),
    ]
    if key_path and key_path.exists():
        args.extend(["-i", str(key_path)])
    return args


def scp_base_args(port: int, key_path: Path | None) -> list[str]:
    args = [
        "-o",
        "StrictHostKeyChecking=accept-new",
        "-o",
        "ConnectTimeout=8",
        "-P",
        str(port),
    ]
    if key_path and key_path.exists():
        args.extend(["-i", str(key_path)])
    return args


def setup_passwordless_ssh_and_sudo(host: str, user: str, port: int) -> None:
    """
    One-time setup over SSH:
    1. Generates ~/.ssh/deckmod_ed25519 if not present.
    2. Installs the public key in Steam Deck's ~/.ssh/authorized_keys.
    3. Configures /etc/sudoers.d/deckmod-dev so future deploys never ask for a password.
    """
    DEFAULT_KEY_PATH.parent.mkdir(parents=True, exist_ok=True)
    if not DEFAULT_KEY_PATH.exists():
        print(f"Generating dedicated SSH key at {DEFAULT_KEY_PATH}...")
        subprocess.run(
            ["ssh-keygen", "-t", "ed25519", "-f", str(DEFAULT_KEY_PATH), "-N", ""],
            check=True,
        )

    pub_key = DEFAULT_KEY_PATH.with_suffix(".pub").read_text(encoding="utf-8").strip()
    sudo_pass = os.environ.get("DECK_PASS", "")

    sudo_cmd = "sudo -S" if sudo_pass else "sudo"
    remote_script = (
        "mkdir -p ~/.ssh && chmod 700 ~/.ssh && "
        f"grep -qxF '{pub_key}' ~/.ssh/authorized_keys 2>/dev/null || echo '{pub_key}' >> ~/.ssh/authorized_keys && "
        "chmod 600 ~/.ssh/authorized_keys && "
        "SUDOERS_TMP=/tmp/deckmod-dev-sudoers && "
        f"printf '{user} ALL=(ALL) NOPASSWD: /usr/bin/systemctl restart plugin_loader.service, /usr/bin/systemctl restart plugin_loader, /usr/bin/rm -rf /home/{user}/homebrew/plugins/DeckMod, /usr/bin/unzip -q -o /tmp/deckmod_deploy.zip -d /home/{user}/homebrew/plugins, /usr/bin/chmod -R 755 /home/{user}/homebrew/plugins/DeckMod\\n' > $SUDOERS_TMP && "
        f"{sudo_cmd} rm -f /etc/sudoers.d/deckmod-dev && "
        f"{sudo_cmd} install -m 0440 $SUDOERS_TMP /etc/sudoers.d/zz-deckmod-dev && "
        "rm -f $SUDOERS_TMP"
    )

    print(f"Configuring passwordless SSH + Decky reload on {user}@{host}...")
    tty_flag = [] if sudo_pass else ["-t"]
    cmd = ["ssh", *tty_flag, *ssh_base_args(port, DEFAULT_KEY_PATH), f"{user}@{host}", remote_script]
    if sudo_pass:
        subprocess.run(cmd, input=(sudo_pass + "\n").encode("utf-8"), check=True)
    else:
        subprocess.run(cmd, check=True)

    save_local_config(host, user, port)
    print("One-time Steam Deck SSH setup complete! Future deploys are 100% passwordless.")


def deploy_zip_to_deck(zip_path: Path, host: str, user: str, port: int) -> None:
    key = DEFAULT_KEY_PATH if DEFAULT_KEY_PATH.exists() else None
    sudo_pass = os.environ.get("DECK_PASS", "")

    print(f"[3/4] Uploading {zip_path.name} to {user}@{host}:/tmp/deckmod_deploy.zip...")
    subprocess.run(
        [
            "scp",
            *scp_base_args(port, key),
            str(zip_path),
            f"{user}@{host}:/tmp/deckmod_deploy.zip",
        ],
        check=True,
    )

    sudo_cmd = "sudo -S" if sudo_pass else "sudo -n"
    remote_install = (
        f"{sudo_cmd} rm -rf /home/{user}/homebrew/plugins/DeckMod && "
        f"{sudo_cmd} unzip -q -o /tmp/deckmod_deploy.zip -d /home/{user}/homebrew/plugins && "
        f"{sudo_cmd} chmod -R 755 /home/{user}/homebrew/plugins/DeckMod && "
        "rm -f /tmp/deckmod_deploy.zip && "
        f"{sudo_cmd} systemctl restart plugin_loader.service"
    )

    print("[4/4] Installing into ~/homebrew/plugins/DeckMod & restarting Decky Loader...")
    ssh_cmd = ["ssh", *ssh_base_args(port, key), f"{user}@{host}", remote_install]
    if sudo_pass:
        subprocess.run(ssh_cmd, input=(sudo_pass + "\n").encode("utf-8"), check=True)
    else:
        subprocess.run(ssh_cmd, check=True)

    print("Done! DeckMod is live and reloaded on your Steam Deck.")


def main() -> None:
    saved = load_saved_config()
    parser = argparse.ArgumentParser(description="Build and deploy DeckMod to Steam Deck over Wi-Fi (SSH)")
    parser.add_argument(
        "--host",
        default=os.environ.get("DECK_IP") or str(saved.get("host") or ""),
        help="Steam Deck LAN IP address or hostname (e.g. 192.168.1.50 or steamdeck.local)",
    )
    parser.add_argument(
        "--user",
        default=str(saved.get("user") or "deck"),
        help="SteamOS SSH user (default: deck)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(saved.get("port") or 22),
        help="SteamOS SSH port (default: 22)",
    )
    parser.add_argument(
        "--save",
        action="store_true",
        help="Save --host/--user/--port to gitignored .deck-deploy.json for future runs",
    )
    parser.add_argument(
        "--setup-ssh",
        action="store_true",
        help="Run one-time SSH key & passwordless Decky reload setup on the Steam Deck",
    )
    parser.add_argument(
        "--skip-build",
        action="store_true",
        help="Reuse existing dist/index.js without re-running npm run build",
    )
    args = parser.parse_args()

    if not args.host:
        sys.stderr.write(
            "Error: Steam Deck IP/host not configured.\n"
            "Pass --host <DECK_IP> (add --save to remember it in .deck-deploy.json).\n"
        )
        sys.exit(1)

    if args.save:
        save_local_config(args.host, args.user, args.port)

    if args.setup_ssh:
        setup_passwordless_ssh_and_sudo(args.host, args.user, args.port)
        return

    ensure_frontend_built(skip_build=args.skip_build)
    print("[2/4] Packaging DeckMod ZIP with static Linux 7zz...")
    download_static_linux_7zz(PROJECT_ROOT / "bin")
    zip_file = build_decky_plugin_zip(PROJECT_ROOT)
    deploy_zip_to_deck(zip_file, args.host, args.user, args.port)


if __name__ == "__main__":
    main()
