#!/usr/bin/env python3
"""
Scan a Modbus RTU bus behind an RTU-over-TCP gateway (e.g. Waveshare).

For every address it reads the module serial number (input registers
0x00BB..0x00BF, function 0x04) several times and classifies the address:

  OK       - every reply was a valid frame (CRC ok)
  GARBLED  - replies arrived but some were corrupted: typically two modules
             sharing one address, or noise / wiring problems on the line
  FLAKY    - some requests got a clean reply, others none (gateway in
             Modbus TCP mode drops corrupted frames, so garbage shows up
             as missing replies)
  -        - no reply at all (not shown unless --verbose)

Gateway modes (--framer): "rtu" = transparent RTU-over-TCP, "socket" =
Modbus TCP <-> RTU conversion. Default "auto" detects it on the first reply.

Only the Python standard library is used, so it runs anywhere with python3.

Tip: disable the smart_ion integration (or stop HA) while scanning. A
transparent gateway copies every reply to every TCP client, so HA's own
polling would otherwise show up as noise here.

Every address gets all --tries requests, so an empty address costs
tries x timeout: a full 1-247 scan with the defaults takes 13 minutes or
more. Narrow it with --start / --end, or lower --timeout, when you know
roughly where the boards are.

Usage:
    python3 scan_bus.py 192.168.88.15
    python3 scan_bus.py 192.168.88.15 --start 100 --end 110 --tries 5
"""

from __future__ import annotations

import argparse
import socket
import time

FC_READ_INPUT = 0x04
SERIAL_REG = 0x00BB
SERIAL_COUNT = 5


def crc16(data: bytes) -> bytes:
    """Return the Modbus RTU CRC (little-endian) of ``data``."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return bytes([crc & 0xFF, crc >> 8])


def build_request(unit: int, framer: str = "rtu") -> bytes:
    """Build a read-input-registers request for the serial number."""
    pdu = bytes(
        [
            unit,
            FC_READ_INPUT,
            SERIAL_REG >> 8,
            SERIAL_REG & 0xFF,
            SERIAL_COUNT >> 8,
            SERIAL_COUNT & 0xFF,
        ]
    )
    if framer == "socket":
        tid = next_tid()
        return bytes([tid >> 8, tid & 0xFF, 0, 0, 0, len(pdu)]) + pdu
    return pdu + crc16(pdu)


_tid = 0


def next_tid() -> int:
    """Return a new Modbus TCP transaction id (to match replies to requests)."""
    global _tid  # noqa: PLW0603
    _tid = (_tid + 1) & 0xFFFF
    return _tid


# Gateway exception codes meaning "the target module did not answer".
GATEWAY_NO_ANSWER = (0x0A, 0x0B)


def parse_reply_socket(unit: int, buf: bytes) -> tuple[str, bytes | None]:
    """Like parse_reply, for Modbus TCP (MBAP) replies from the gateway."""
    if not buf:
        return "none", None
    size = 6 + 3 + 2 * SERIAL_COUNT
    for i in range(len(buf)):
        frame = buf[i : i + size]
        if (
            len(frame) == size
            and frame[0:2] == _tid.to_bytes(2, "big")
            and frame[2:4] == b"\0\0"
            and frame[6] == unit
            and frame[7] == FC_READ_INPUT
            and frame[8] == 2 * SERIAL_COUNT
        ):
            return "ok", frame[9:]
        exc = buf[i : i + 9]
        if (
            len(exc) == 9  # noqa: PLR2004
            and exc[0:2] == _tid.to_bytes(2, "big")
            and exc[2:4] == b"\0\0"
            and exc[6] == unit
            and exc[7] == FC_READ_INPUT | 0x80
        ):
            if exc[8] in GATEWAY_NO_ANSWER:
                return "none", None
            return "exception", None
    return "none", None  # only stale replies to earlier requests


def parse_any(unit: int, buf: bytes, framer: str) -> tuple[str, bytes | None]:
    """Parse ``buf`` with the parser for ``framer``."""
    if framer == "socket":
        return parse_reply_socket(unit, buf)
    return parse_reply(unit, buf)


def parse_reply(unit: int, buf: bytes) -> tuple[str, bytes | None]:
    """
    Look for this unit's reply in ``buf``.

    Returns ("ok", serial), ("exception", None), ("garbled", None) or
    ("none", None).
    """
    if not buf:
        return "none", None
    size = 3 + 2 * SERIAL_COUNT + 2
    for i in range(len(buf)):
        # Normal reply: unit, 0x04, byte count, data, CRC
        frame = buf[i : i + size]
        if (
            len(frame) == size
            and frame[0] == unit
            and frame[1] == FC_READ_INPUT
            and frame[2] == 2 * SERIAL_COUNT
            and crc16(frame[:-2]) == frame[-2:]
        ):
            return "ok", frame[3:-2]
        # Exception reply: unit, 0x84, code, CRC - the module exists
        exc = buf[i : i + 5]
        if (
            len(exc) == 5  # noqa: PLR2004
            and exc[0] == unit
            and exc[1] == FC_READ_INPUT | 0x80
            and crc16(exc[:-2]) == exc[-2:]
        ):
            return "exception", None
    return "garbled", None


def drain(sock: socket.socket) -> None:
    """Throw away anything already waiting on the socket."""
    sock.setblocking(False)  # noqa: FBT003
    try:
        while sock.recv(4096):
            pass
    except (BlockingIOError, OSError):
        pass
    finally:
        sock.setblocking(True)  # noqa: FBT003


def query(
    sock: socket.socket, unit: int, timeout: float, framer: str = "rtu"
) -> bytes:
    """Send one request and collect whatever arrives within ``timeout``."""
    drain(sock)
    sock.sendall(build_request(unit, framer))
    buf = b""
    deadline = time.monotonic() + timeout
    while (left := deadline - time.monotonic()) > 0:
        sock.settimeout(left)
        try:
            chunk = sock.recv(256)
        except TimeoutError:
            break
        if not chunk:
            msg = "gateway closed the connection"
            raise ConnectionError(msg)
        buf += chunk
        if parse_any(unit, buf, framer)[0] in ("ok", "exception"):
            break
    return buf


def main() -> None:
    """Run the scan."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("host", help="gateway IP address")
    parser.add_argument("--port", type=int, default=502)
    parser.add_argument("--start", type=int, default=1)
    parser.add_argument("--end", type=int, default=247)
    parser.add_argument(
        "--tries", type=int, default=3, help="requests per address (default 3)"
    )
    parser.add_argument(
        "--timeout", type=float, default=1.0, help="seconds to wait for a reply"
    )
    parser.add_argument(
        "--gap", type=float, default=0.05, help="pause between requests (s)"
    )
    parser.add_argument(
        "--framer",
        choices=["auto", "rtu", "socket"],
        default="auto",
        help="gateway mode: rtu (transparent) or socket (Modbus TCP)",
    )
    parser.add_argument(
        "-v", "--verbose", action="store_true", help="print raw bytes"
    )
    args = parser.parse_args()

    print(f"Scanning {args.host}:{args.port}, addresses {args.start}-{args.end}")
    found: list[tuple[int, str, str]] = []
    framer = args.framer
    with socket.create_connection((args.host, args.port), timeout=5) as sock:
        for unit in range(args.start, args.end + 1):
            results: list[str] = []
            serials: set[str] = set()
            for _ in range(args.tries):
                if framer == "auto":
                    for candidate in ("socket", "rtu"):
                        raw = query(sock, unit, args.timeout, candidate)
                        status, serial = parse_any(unit, raw, candidate)
                        if status in ("ok", "exception"):
                            framer = candidate
                            print(f"\r  gateway mode detected: {framer}")
                            break
                else:
                    raw = query(sock, unit, args.timeout, framer)
                    status, serial = parse_any(unit, raw, framer)
                results.append(status)
                if serial:
                    serials.add(serial.hex("-"))
                if args.verbose and raw:
                    print(f"  {unit:3d} {status:9s} {raw.hex(' ')}")
                # No early exit on a missing reply: a board that drops its
                # first request but answers the next ones is exactly the
                # FLAKY case this scan exists to find.
                time.sleep(args.gap)
            print(f"\r  ... {unit:3d}", end="", flush=True)

            good = results.count("ok") + results.count("exception")
            if good == len(results):
                verdict = "OK"
            elif "garbled" in results:
                verdict = "GARBLED"
            elif good:
                verdict = "FLAKY"
            else:
                continue
            note = f"{good}/{len(results)} clean replies"
            if serials:
                note += f", s/n {', '.join(sorted(serials))}"
            if len(serials) > 1:
                note += "  <-- different serials: DUPLICATE ADDRESS"
            found.append((unit, verdict, note))
            print(f"\r  {unit:3d}  {verdict:8s} {note}")

    print("\r" + " " * 20)
    print(f"Done: {len(found)} address(es) answered.")
    for unit, verdict, note in found:
        print(f"  {unit:3d}  {verdict:8s} {note}")
    if any(v in ("GARBLED", "FLAKY") for _, v, _ in found):
        print(
            "\nGARBLED/FLAKY = corrupted or missing replies: likely two modules"
            " on the same address, or a wiring/noise problem near that module."
        )
    if not found and framer == "auto":
        print("\nNothing answered in either gateway mode (rtu / socket).")


if __name__ == "__main__":
    main()
