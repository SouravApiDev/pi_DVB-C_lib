#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Generate, encode, and send a two-service DVB-C GPIO bench experiment."""

import argparse
import math
from pathlib import Path
import subprocess
import sys

from lab import GPIO_MAX_RATE, inspect, new_output, rates, require_tool

SYMBOL_RATE = 96_000
QAM = 64
TS_RATE, IQ_RATE = rates(SYMBOL_RATE, QAM)
ENCODER = Path(__file__).resolve().parent / "encoder" / "dvbc_encode.py"


def build(seconds, ts_path, iq_path):
    ts_path = new_output(ts_path)
    iq_path = new_output(iq_path)
    ffmpeg = require_tool("ffmpeg")
    require_tool("ffprobe")
    library_check = subprocess.run(
        [sys.executable, "-c", "from gnuradio import dtv, dvbc, filter"],
        check=False,
    )
    if library_check.returncode:
        raise ValueError("Install GNU Radio and gr-dvbc for this Python before building I/Q.")

    # Static patterns and small MPEG-2 rates leave space for DVB tables and PCR.
    command = [ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "warning", "-n"]
    for pattern in ("smptebars=size=176x144:rate=25", "color=c=blue:size=176x144:rate=25"):
        command.extend(("-f", "lavfi", "-i", pattern))
    command.extend((
        "-map", "0:v:0", "-map", "1:v:0", "-an", "-c:v", "mpeg2video",
        "-pix_fmt", "yuv420p", "-b:v", "48k", "-maxrate", "72k",
        "-bufsize", "96k", "-g", "25", "-bf", "0",
        "-program", "program_num=1:title=GPIO Test One:st=0",
        "-program", "program_num=2:title=GPIO Test Two:st=1",
        "-metadata", "service_provider=Pi DVB Lab", "-mpegts_flags", "+system_b",
        "-muxrate", str(TS_RATE), "-t", str(seconds + 1),
        "-f", "mpegts", str(ts_path.resolve()),
    ))
    subprocess.run(command, check=True)
    inspect(ts_path)
    subprocess.run([
        sys.executable, str(ENCODER), str(ts_path), str(iq_path),
        "--symbol-rate", str(SYMBOL_RATE), "--qam", str(QAM), "--seconds", str(seconds),
    ], check=True)


def send(iq_path, sendiq, frequency):
    if not math.isfinite(frequency) or frequency <= 0:
        raise ValueError("Specify a positive center frequency in Hz.")
    if IQ_RATE > GPIO_MAX_RATE:
        raise ValueError("Calculated I/Q rate would cause sendiq to decimate.")
    if not iq_path.is_file():
        raise ValueError(f"I/Q file does not exist: {iq_path}")
    size = iq_path.stat().st_size
    if size == 0 or size % 8 or size > IQ_RATE * 8 * 60:
        raise ValueError("Select a generated complex64 capture of at most 60 seconds.")
    executable = sendiq.expanduser().resolve()
    if not executable.is_file():
        raise ValueError(f"sendiq executable was not found: {executable}")
    print(f"GPIO 4: {size / (IQ_RATE * 8):g} seconds at {IQ_RATE:,} samples/s.", flush=True)
    subprocess.run([
        str(executable), "-i", str(iq_path.resolve()), "-s", str(IQ_RATE),
        "-t", "float", "-f", str(frequency),
    ], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("plan", help="show the experiment parameters without opening GPIO")
    make = commands.add_parser("build", help="generate the two-program TS and full DVB-C I/Q")
    make.add_argument("--ts", type=Path, default=Path("gpio-dvbc.ts"))
    make.add_argument("--iq", type=Path, default=Path("gpio-dvbc.cf32"))
    make.add_argument("--seconds", type=int, default=15, choices=range(1, 61), metavar="1-60")
    tx = commands.add_parser("send", help="send one generated file through rpitx")
    tx.add_argument("--iq", type=Path, default=Path("gpio-dvbc.cf32"))
    tx.add_argument("--sendiq", type=Path, default=Path.home() / "rpitx" / "sendiq")
    tx.add_argument("--frequency-hz", type=float, required=True)
    args = parser.parse_args()
    try:
        if args.command == "plan":
            print(f"{QAM}-QAM, {SYMBOL_RATE:,} symbols/s, {IQ_RATE:,} complex samples/s")
            print(f"{TS_RATE:,} bit/s MPEG-TS; {IQ_RATE * 8:,} bytes/s I/Q file")
            print("Services: GPIO Test One, GPIO Test Two")
        elif args.command == "build":
            build(args.seconds, args.ts, args.iq)
        else:
            send(args.iq, args.sendiq, args.frequency_hz)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"{parser.prog}: {error}\n")


if __name__ == "__main__":
    main()
