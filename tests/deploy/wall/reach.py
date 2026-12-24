"""Both ends of a connection: `reach.py listen` answers on two ports over
IPv4 and IPv6, and `reach.py <address> <port>...` says of each port what a
TCP connection to it came to, and a UDP packet."""

import errno
import socket
import sys
import time

PORTS = (8001, 8002)


def listen() -> None:
    servers = [
        socket.create_server((address, port), family=family)
        for port in PORTS
        for family, address in ((socket.AF_INET, ""), (socket.AF_INET6, "::"))
    ]
    print(f"listening {len(servers)}", flush=True)
    time.sleep(3600)


def tcp(address: str, port: int) -> str:
    try:
        socket.create_connection((address, port), timeout=3).close()
    except TimeoutError:
        return "timeout"
    except OSError as error:
        return errno.errorcode[error.errno or 0]
    return "open"


def udp(address: str, port: int) -> str:
    family = socket.AF_INET6 if ":" in address else socket.AF_INET
    with socket.socket(family, socket.SOCK_DGRAM) as sender:
        try:
            sender.sendto(b"x", (address, port))
        except OSError as error:
            return errno.errorcode[error.errno or 0]
    return "sent"


if sys.argv[1] == "listen":
    listen()
else:
    for asked in map(int, sys.argv[2:]):
        print(tcp(sys.argv[1], asked), udp(sys.argv[1], asked))
