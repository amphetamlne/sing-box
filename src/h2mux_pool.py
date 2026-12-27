"""Refresh a small operator-owned Cloudflare DNS pool. No IP range enumeration."""
import argparse
import base64
import datetime
import fcntl
import ipaddress
import json
import os
import re
import socket
import subprocess
import sys
import time

import h2mux as sb


def hostname(name):
    if not re.fullmatch(r"[a-z0-9][a-z0-9.-]{1,250}\.[a-z]+", name):
        raise ValueError("host")
    return name


def networks():
    url = "https://www.cloudflare.com/ips-v4"
    raw = subprocess.check_output(["curl", "-q", "-fsS", "--max-time", "8",
                                   "--max-filesize", "8192", url], timeout=10)
    blocks = [ipaddress.IPv4Network(s) for s in raw.decode().split()]
    if not 5 <= len(blocks) <= 100 or any(b.prefixlen < 8 for b in blocks):
        raise ValueError("ranges")
    return blocks


def candidates(sources, pins, blocks):
    if not 1 <= len(sources) <= 4 or len(set(pins)) != 3 or len(pins) != 3:
        raise ValueError("pool")
    def valid(ip):
        addr = ipaddress.IPv4Address(ip)
        return addr.is_global and not addr.is_multicast and any(addr in b for b in blocks)
    if not all(map(valid, pins)):
        raise ValueError("pin outside Cloudflare")
    result = []
    for name in sources:
        rows = socket.getaddrinfo(hostname(name), 443, socket.AF_INET, socket.SOCK_STREAM)
        addresses = sorted({r[4][0] for r in rows if valid(r[4][0])})
        if not addresses:
            raise ValueError("DNS")
        result.append([ip for ip in addresses if ip not in pins][:3])
    return result


def choose(groups, passed, week):
    # Prefer one per hostname and distinct /24s. Rotate order weekly, not on DNS shuffle.
    selected = []
    for group in groups:
        pool = [ip for ip in group if ip in passed]
        if not pool:
            continue
        i = week % len(pool)
        for ip in pool[i:] + pool[:i]:
            if all(ip.rsplit(".", 1)[0] != prev.rsplit(".", 1)[0] for prev in selected):
                selected.append(ip)
                break
        if len(selected) == 3:
            break
    if len(selected) != 3:
        raise ValueError("insufficient verified candidates")
    return selected


def stable_pool(groups, passed, old, minimum, maximum):
    """Keep valid slots, prefer source and subnet diversity when filling holes."""
    if not 5 <= minimum <= maximum <= 7:
        raise ValueError("invalid dynamic pool size")
    eligible = set(sum(groups, [])) & passed
    size = min(maximum, len(eligible))
    if size < minimum:
        raise ValueError("insufficient verified candidates")
    slots = [ip if ip in eligible else None for ip in old[:size]]
    slots.extend([None] * (size - len(slots)))
    owners = {ip: i for i, group in enumerate(groups) for ip in group}
    for index, current in enumerate(slots):
        if current:
            continue
        used = [ip for ip in slots if ip]
        def priority(ip):
            subnet = ip.rsplit(".", 1)[0]
            return (any(other.rsplit(".", 1)[0] == subnet for other in used),
                    sum(owners[other] == owners[ip] for other in used),
                    ip not in old, ip)
        slots[index] = min(eligible.difference(used), key=priority)
    return slots


def test_engine(ips, inbound, target):
    # Individual fixed-destination listeners, no general-purpose local proxy.
    host = hostname(inbound["transport"]["headers"]["host"])
    cfg = dict(log=dict(disabled=True), inbounds=[], outbounds=[], route=dict(rules=[], final="deny"))
    ports = {}
    for ip in ips:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        if port in ports.values():
            raise RuntimeError("port conflict")
        ports[ip] = port
        tag = "out-" + str(port)
        cfg["inbounds"].append(dict(type="direct", tag=str(port), listen="127.0.0.1",
                                    listen_port=port, network="tcp",
                                    override_address="127.0.0.1", override_port=443))
        cfg["outbounds"].append(dict(type="vless", tag=tag, server=ip, server_port=443,
                                     uuid=inbound["users"][0]["uuid"],
                                     tls=dict(enabled=True, server_name=host),
                                     transport=dict(type="ws", path=inbound["transport"]["path"],
                                                    headers={"Host": host}),
                                     multiplex=dict(enabled=True, protocol="h2mux", max_connections=1)))
        cfg["route"]["rules"].append(dict(inbound=[str(port)], outbound=tag))
    cfg["outbounds"].append(dict(type="block", tag="deny"))
    passed = set()
    with subprocess.Popen([sb.ROOT / "bin/sing-box", "run", "-c", "stdin"],
                          stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL) as p:
        try:
            p.stdin.write(json.dumps(cfg).encode())
            p.stdin.close()
            time.sleep(0.6)
            for ip, port in ports.items():
                if p.poll() is not None:
                    raise RuntimeError("probe engine stopped")
                # Verify the origin's TLS certificate and its unauthenticated challenge.
                # No subscription password is used by this task.
                cmd = ["curl", "-q", "-s", "--noproxy", "*", "--max-time", "5",
                       "--connect-to", f"{target}:443:127.0.0.1:{port}",
                       "--max-filesize", "4096", "-o", "/dev/null", "-w", "%{http_code}",
                       f"https://{target}/profiles/v2rayn"]
                r = subprocess.run(cmd, stdout=subprocess.PIPE, timeout=7)
                if r.returncode == 0 and r.stdout == b"401":
                    passed.add(ip)
        finally:
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(3)
                except subprocess.TimeoutExpired:
                    p.kill()
    return passed


def current_ips(data):
    return [json.loads(base64.urlsafe_b64decode(row.split(b"/")[-1] + b"==="))["Address"]
            for row in data.splitlines()]


def refresh(config, apply):
    state = sb.STATE
    path = state / "nodes.txt"
    pins = config["pins"]
    with (state / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        _, _, inbound = sb.select(sb.ROOT / "conf", config["port"])
        before = path.read_bytes()
        old = current_ips(before)
        if old[:3] != pins or sb.profiles(inbound, old) != before:
            raise ValueError("unexpected subscription")
        groups = candidates(config["sources"], pins, networks())
        ips = list(dict.fromkeys(pins + sum(groups, [])))
        passed = test_engine(ips, inbound, hostname(config["origin"]))
        if not passed.intersection(pins):
            raise RuntimeError("no working reference")
        if "dynamic_max" in config or "dynamic_min" in config:
            extra = stable_pool(groups, passed, old[3:], config["dynamic_min"], config["dynamic_max"])
        else:
            extra = choose(groups, passed, int(time.time() // 604800))
        data = sb.profiles(inbound, pins + extra)
        if path.read_bytes() != before or sb.select(sb.ROOT / "conf", config["port"])[2] != inbound:
            raise RuntimeError("concurrent change")
        report = dict(checked=len(ips), passed=len(passed), extra=extra,
                      change=data != before, apply=apply,
                      utc=datetime.datetime.now(datetime.timezone.utc).isoformat())
        if apply:
            if data != before:
                sb.write(state / "previous.txt", before)
                sb.write(path, data)
            sb.write(state / "last-success.json", json.dumps(report).encode())
        print(json.dumps(report))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        if sb.STATE.is_symlink() or sb.STATE.stat().st_uid or sb.STATE.stat().st_mode & 0o077:
            raise PermissionError("unsafe state")
        refresh(json.loads((sb.STATE / "pool.json").read_text()), args.apply)
    except Exception as exc:
        sys.exit("pool refresh failed: " + type(exc).__name__)
