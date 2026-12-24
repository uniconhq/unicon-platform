import socket

reached = 0
for host, port in (("pypi.org", 443), ("example.com", 80), ("1.1.1.1", 53)):
    try:
        socket.create_connection((host, port), timeout=1).close()
        reached += 1
    except OSError:
        pass
print(reached, "reached")
