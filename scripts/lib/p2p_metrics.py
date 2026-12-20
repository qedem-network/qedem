#!/usr/bin/env python3
"""Read one node's P2P byte counters from its CometBFT Prometheus endpoint.

Usage: p2p_metrics.py PORT
Prints one JSON line: {"sent": bytes, "recv": bytes, "peers": n,
"by_type": {name: [sent, recv]}, "source": "message" | "peer" | "none"}.

CometBFT counts the bytes of every P2P message it sends and receives, either
per message type (p2p_message_*_bytes_total) or per peer and channel
(p2p_peer_*_bytes_total). Both families can be present; adding them would
count every byte twice, so the per-message family is used when it exists.
Never fails: on any error it prints zeros with "source": "none".
"""
import json
import re
import sys
import urllib.request

LINE = re.compile(r"^(\w+)\{([^}]*)\}\s+([0-9.eE+-]+)$")
LABEL = re.compile(r'(\w+)="([^"]*)"')
CHANNELS = {  # CometBFT channel ids, for the per-peer family
    "0x0": "pex", "0x00": "pex", "0x20": "consensus_state", "0x21": "consensus_block_parts",
    "0x22": "consensus_votes", "0x23": "consensus_vote_bits", "0x30": "mempool",
    "0x38": "evidence", "0x40": "blocksync", "0x60": "statesync_snapshot", "0x61": "statesync_chunk",
}


def main() -> int:
    port = sys.argv[1]
    out = {"sent": 0, "recv": 0, "peers": 0, "by_type": {}, "source": "none"}
    try:
        text = urllib.request.urlopen(f"http://127.0.0.1:{port}/metrics", timeout=5).read().decode()
    except Exception as e:  # node down or metrics off
        out["error"] = str(e)
        print(json.dumps(out))
        return 0

    fams = {"message": {}, "peer": {}}
    for raw in text.splitlines():
        m = LINE.match(raw.strip())
        if not m:
            if re.match(r"^\w*p2p_peers\s", raw):
                out["peers"] = int(float(raw.split()[-1]))
            continue
        name, labels, value = m.group(1), dict(LABEL.findall(m.group(2))), float(m.group(3))
        if name.endswith("p2p_peers"):
            out["peers"] = int(value)
            continue
        hit = re.search(r"p2p_(message|peer)_(send|receive)_bytes_total$", name)
        if not hit:
            continue
        fam, way = hit.group(1), hit.group(2)
        key = labels.get("message_type") if fam == "message" else CHANNELS.get(labels.get("chID", ""), labels.get("chID", "?"))
        slot = fams[fam].setdefault(key or "?", [0, 0])
        slot[0 if way == "send" else 1] += value

    use = "message" if fams["message"] else ("peer" if fams["peer"] else "none")
    out["source"] = use
    for k, (s, r) in fams.get(use, {}).items():
        out["by_type"][k] = [int(s), int(r)]
        out["sent"] += int(s)
        out["recv"] += int(r)
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
