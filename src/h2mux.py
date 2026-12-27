"""233boy systemd: enable native WS multiplexing and publish v2rayN profiles."""
import argparse
import base64
import fcntl
import ipaddress
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

ROOT = Path("/etc/sing-box")
STATE = ROOT / "h2mux"


def select(directory, port):
    matches = []
    for file in directory.glob("*.json"):
        doc = json.loads(file.read_text())
        for inbound in doc.get("inbounds", []):
            if inbound.get("listen_port") == port:
                matches.append((file, doc, inbound))
    if len(matches) != 1:
        raise ValueError("Expected exactly one listener")
    file, doc, inbound = matches[0]
    if (file.is_symlink() or inbound.get("listen") != "127.0.0.1"
            or inbound["type"] != "vless" or inbound.get("transport", {}).get("type") != "ws"):
        raise ValueError("Only loopback VLESS-WS supported")
    return file, doc, inbound


def write(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(data)
        tmp.flush()
        os.fsync(tmp.fileno())
    os.replace(tmp.name, path)


def check(directory):
    subprocess.run([ROOT / "bin/sing-box", "check", "-c", ROOT / "config.json",
                    "-C", directory], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def enable(port):
    directory = ROOT / "conf"
    file, doc, inbound = select(directory, port)
    if inbound.get("multiplex", {}).get("enabled"):
        check(directory)
        return
    before = file.read_bytes()
    inbound.setdefault("multiplex", {})["enabled"] = True
    updated = json.dumps(doc, indent=2).encode() + b"\n"
    with tempfile.TemporaryDirectory(dir=STATE) as temp:
        stage = Path(temp) / "conf"
        shutil.copytree(directory, stage)
        write(stage / file.name, updated)
        check(stage)
    if file.read_bytes() != before:
        raise RuntimeError("configuration changed")
    write(STATE / ("backup-%d-%d" % (port, time.time_ns())), before)
    write(file, updated)
    try:
        check(directory)
    except Exception:
        write(file, before)
        raise
    print("Validated. Restart sing-box separately in a maintenance window.")


def profiles(inbound, ips):
    if not inbound.get("multiplex", {}).get("enabled") or len(inbound["users"]) != 1:
        raise ValueError("Expected one user and multiplex enabled")
    host = inbound["transport"]["headers"]["host"]
    if not isinstance(host, str) or not host or not inbound["transport"]["path"].startswith("/"):
        raise ValueError("Invalid WS host/path")
    if not 2 <= len(ips) <= 12 or len(set(ips)) != len(ips):
        raise ValueError("Expected 2-12 unique IPs")
    result = []
    for index, ip in enumerate(ips, 1):
        addr = ipaddress.IPv4Address(ip)
        if not addr.is_global or addr.is_multicast:
            raise ValueError("Expected public IPv4")
        item = dict(ConfigVersion=4, ConfigType=5, CoreType=24, Network="ws",
                    Address=ip, Port=443, Password=inbound["users"][0]["uuid"],
                    Remarks="LA-H2Mux-%02d" % index, StreamSecurity="tls", Sni=host,
                    AllowInsecure="false", Fingerprint="edge", MuxEnabled=True,
                    ProtoExtraObj=dict(Flow="", VlessEncryption="none"),
                    TransportExtraObj=dict(Host=host, Path=inbound["transport"]["path"]))
        encoded = base64.urlsafe_b64encode(json.dumps(item).encode()).rstrip(b"=")
        result.append(b"v2rayn://vless/" + encoded)
    return b"\n".join(result) + b"\n"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["enable", "status", "publish"])
    parser.add_argument("port", type=int)
    parser.add_argument("ips", nargs="*")
    args = parser.parse_args()
    os.umask(0o077)
    STATE.mkdir(mode=0o700, exist_ok=True)
    if STATE.is_symlink() or STATE.stat().st_uid != 0 or STATE.stat().st_mode & 0o077:
        raise PermissionError("Require root-only state directory")
    with (STATE / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if args.action == "enable":
            enable(args.port)
        _, _, inbound = select(ROOT / "conf", args.port)
        if args.action == "publish":
            data = profiles(inbound, args.ips)
            write(STATE / "nodes.txt", data)
            print("Published", len(args.ips), "profiles")
        print("multiplex:", inbound.get("multiplex", {}).get("enabled", False))


if __name__ == "__main__":
    main()
