#!/usr/bin/python
# coding=utf-8

import random
import select
import socket
import struct
import threading


PUBLIC_DNS_SERVERS = ("8.8.8.8", "1.1.1.1")


def encode_dns_qname(hostname):
    parts = []
    for label in str(hostname or "").rstrip(".").split("."):
        if not label:
            continue
        encoded = label.encode("idna")
        parts.append(bytes([len(encoded)]) + encoded)
    return b"".join(parts) + b"\x00"


def parse_dns_a_record(packet, expected_tid):
    if len(packet) < 12:
        return None
    tid, flags, _qd, an_count = struct.unpack(">HHHH", packet[:8])
    if tid != expected_tid or an_count == 0:
        return None

    idx = 12

    def skip_name(pos):
        while pos < len(packet):
            length = packet[pos]
            if length == 0:
                return pos + 1
            if length & 0xC0 == 0xC0:
                return pos + 2
            pos += 1 + length
        return pos

    idx = skip_name(idx) + 4
    for _ in range(an_count):
        idx = skip_name(idx)
        if idx + 10 > len(packet):
            return None
        rtype, _rclass, _ttl, rdlen = struct.unpack(">HHIH", packet[idx:idx + 10])
        idx += 10
        if rtype == 1 and rdlen == 4 and idx + 4 <= len(packet):
            return socket.inet_ntoa(packet[idx:idx + 4])
        idx += rdlen
    return None


def resolve_ipv4_public(hostname, servers=PUBLIC_DNS_SERVERS, timeout_seconds=2.0):
    qname = encode_dns_qname(hostname)
    for server in servers:
        tid = random.randint(0, 65535)
        packet = struct.pack(">HHHHHH", tid, 0x0100, 1, 0, 0, 0)
        packet += qname + struct.pack(">HH", 1, 1)
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.settimeout(timeout_seconds)
        try:
            sock.sendto(packet, (server, 53))
            data, _addr = sock.recvfrom(512)
        except OSError:
            continue
        finally:
            sock.close()
        ip_addr = parse_dns_a_record(data, tid)
        if ip_addr:
            return ip_addr
    return None


def resolve_ipv4(hostname):
    try:
        infos = socket.getaddrinfo(hostname, None, socket.AF_INET, socket.SOCK_STREAM)
        if infos:
            return infos[0][4][0], "system"
    except OSError:
        pass
    ip_addr = resolve_ipv4_public(hostname)
    if ip_addr:
        return ip_addr, "public"
    return None, "failed"


def _tunnel(left, right):
    sockets = [left, right]
    try:
        for sock in sockets:
            try:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
            except OSError:
                pass
        while True:
            readable, _w, exceptional = select.select(sockets, [], sockets, 120)
            if exceptional:
                break
            if not readable:
                # keep-alive / HLS idle: do not abort the tunnel
                continue
            for sock in readable:
                other = right if sock is left else left
                data = sock.recv(65536)
                if not data:
                    return
                other.sendall(data)
    except OSError:
        return
    finally:
        for sock in sockets:
            try:
                sock.close()
            except OSError:
                pass


class DnsFallbackProxy:
    """HTTP CONNECT proxy that resolves hosts via system DNS, then public DNS."""

    def __init__(self, connect_hook=None):
        self.connect_hook = connect_hook
        self._sock = None
        self._stop = threading.Event()
        self.port = None

    @property
    def url(self):
        if not self.port:
            return ""
        return "http://127.0.0.1:%s" % self.port

    def start(self):
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(64)
        self._sock.settimeout(1.0)
        self.port = self._sock.getsockname()[1]
        thread = threading.Thread(target=self._accept_loop, daemon=True)
        thread.start()
        return self.url

    def stop(self):
        self._stop.set()
        if self._sock:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None

    def _accept_loop(self):
        while not self._stop.is_set():
            try:
                client, _addr = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            thread = threading.Thread(target=self._handle_client, args=(client,), daemon=True)
            thread.start()

    def _handle_client(self, client):
        remote = None
        try:
            client.settimeout(15)
            request = b""
            while b"\r\n\r\n" not in request and len(request) < 8192:
                chunk = client.recv(1024)
                if not chunk:
                    return
                request += chunk
            first_line = request.split(b"\r\n", 1)[0].decode("latin1", "replace")
            parts = first_line.split()
            if len(parts) < 2 or parts[0].upper() != "CONNECT":
                client.sendall(b"HTTP/1.1 405 Method Not Allowed\r\nConnection: close\r\n\r\n")
                return
            host_port = parts[1]
            if ":" in host_port:
                host, port_text = host_port.rsplit(":", 1)
                port = int(port_text)
            else:
                host, port = host_port, 443
            ip_addr, source = resolve_ipv4(host)
            if self.connect_hook:
                try:
                    self.connect_hook(host, ip_addr, source)
                except Exception:
                    pass
            if not ip_addr:
                client.sendall(b"HTTP/1.1 502 Bad Gateway\r\nConnection: close\r\n\r\n")
                return
            remote = socket.create_connection((ip_addr, port), timeout=10)
            client.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            client.settimeout(None)
            remote.settimeout(None)
            _tunnel(client, remote)
            remote = None
            client = None
        except Exception:
            try:
                client.sendall(b"HTTP/1.1 502 Bad Gateway\r\nConnection: close\r\n\r\n")
            except OSError:
                pass
        finally:
            for sock in (client, remote):
                if sock:
                    try:
                        sock.close()
                    except OSError:
                        pass
