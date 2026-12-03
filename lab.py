#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Build a two-program transport stream and a Pi GPIO QAM test waveform."""

import argparse
from fractions import Fraction
import json
from math import sqrt
from pathlib import Path
from random import Random
import shutil
import struct
import subprocess


SAMPLES_PER_SYMBOL = 2
GPIO_MAX_RATE = 200_000
QAM_ORDERS = (16, 32, 64, 128, 256)


def rates(symbol_rate, qam):
    """Nominal MPEG-TS rate after accounting for the 188/204 packet ratio."""
    ts_rate = round(Fraction(symbol_rate * (qam.bit_length() - 1) * 188, 204))
    return ts_rate, symbol_rate * SAMPLES_PER_SYMBOL


def require_tool(name):
    command = shutil.which(name)
    if command is None:
        raise ValueError(f"{name} is required and was not found on PATH.")
    return command


def new_output(path):
    if path.exists() or path.is_symlink():
        raise ValueError(f"Output already exists: {path}")
    if not path.parent.is_dir():
        raise ValueError(f"Output directory does not exist: {path.parent}")
    return path


def print_plan(args):
    ts_rate, iq_rate = rates(args.symbol_rate, args.qam)
    print(f"DVB-C: {args.qam}-QAM, {args.symbol_rate:,} symbols/s")
    print(f"Nominal MPEG-TS rate: {ts_rate:,} bits/s")
    print(f"Complex I/Q rate: {iq_rate:,} samples/s")
    print(f"complex64 output: {iq_rate * 8:,} bytes/s")
    print(f"rpitx sendiq guard: {GPIO_MAX_RATE:,} samples/s")
    result = "exceeds rate guard" if iq_rate > GPIO_MAX_RATE else "within rate guard only"
    print(f"GPIO compatibility: {result}. No DVB-C lock is implied.")


def mux(args):
    target = new_output(args.output)
    ts_rate, _ = rates(args.symbol_rate, args.qam)
    command = [require_tool("ffmpeg"), "-nostdin", "-hide_banner", "-loglevel", "warning", "-n"]
    if args.inputs:
        for source in args.inputs:
            command.extend(("-i", source))
    else:
        for pattern in ("testsrc2", "smptebars"):
            command.extend(("-f", "lavfi", "-i", f"{pattern}=size=640x360:rate=25"))
    for index in range(2):
        command.extend(("-map", f"{index}:v:0", "-map", f"{index}:a:0?"))
    command.extend(("-c:v", "mpeg2video", "-b:v", "900k", "-maxrate", "1200k",
                    "-bufsize", "1500k", "-g", "25", "-pix_fmt", "yuv420p",
                    "-c:a", "mp2", "-b:a", "128k", "-ar", "48000"))
    # An output stream can belong to a program only if its output index exists.
    output_index = 0
    for index, service in enumerate(("Local One", "Local Two")):
        program = f"program_num={index + 1}:title={service}:st={output_index}"
        output_index += 1
        if args.inputs and has_audio(args.inputs[index]):
            program += f":st={output_index}"
            output_index += 1
        command.extend(("-program", program))
    command.extend(("-metadata", "service_provider=Pi DVB Lab", "-t", str(args.seconds),
                    "-muxrate", str(ts_rate), "-f", "mpegts", str(target.resolve())))
    subprocess.run(command, check=True)
    print(f"Wrote {target}")
    inspect(target)


def has_audio(source):
    if not Path(source).is_file():
        raise ValueError(f"Input must be a local media file: {source}")
    command = [require_tool("ffprobe"), "-v", "error", "-select_streams", "a:0",
               "-show_entries", "stream=index", "-of", "csv=p=0", "-i", source]
    result = subprocess.run(command, check=True, capture_output=True, text=True)
    return bool(result.stdout.strip())


def inspect(path):
    result = subprocess.run([require_tool("ffprobe"), "-v", "error", "-show_programs",
                             "-of", "json", "-i", str(path)],
                            check=True, capture_output=True, text=True)
    programs = json.loads(result.stdout).get("programs", [])
    for program in programs:
        kinds = ", ".join(item.get("codec_type", "?") for item in program["streams"])
        name = program.get("tags", {}).get("service_name", "?")
        print(f"Program {program['program_id']}: {name} ({kinds})")
    if len(programs) != 2 or any(
        not any(stream.get("codec_type") == "video" for stream in program["streams"])
        for program in programs
    ):
        raise ValueError("Expected two programs with one or more video streams each.")


def probe(args):
    """A bounded, pulse-shaped QAM16 diagnostic for the existing sendiq path."""
    target = new_output(args.output)
    generator = Random(0)
    # Four square-wave levels per axis. Linear transitions suppress abrupt steps.
    levels = (-3, -1, 1, 3)
    samples_per_symbol = 12
    format_sample = struct.Struct("<ff")
    previous = 0j
    scale = 0.55 / sqrt(18)
    n_symbols = 4_000 * args.seconds
    with target.open("xb") as output:
        for _ in range(n_symbols):
            current = complex(generator.choice(levels), generator.choice(levels)) * scale
            for step in range(1, samples_per_symbol + 1):
                value = previous + (current - previous) * (step / samples_per_symbol)
                output.write(format_sample.pack(value.real, value.imag))
            previous = current
    print(f"Wrote {n_symbols * samples_per_symbol:,} complex64 samples at 48,000 samples/s.")
    print("GPIO waveform probe only. Contains no MPEG-TS or DVB-C framing.")


def positive_int(value):
    result = int(value)
    if result < 1:
        raise argparse.ArgumentTypeError("must be positive")
    return result


def radio_options(command):
    command.add_argument("--symbol-rate", type=positive_int, default=6_890_000)
    command.add_argument("--qam", type=int, choices=QAM_ORDERS, default=64)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    plan = commands.add_parser("plan", help="calculate TS and I/Q rates")
    radio_options(plan)
    make_ts = commands.add_parser("mux", help="build two TV services from local inputs")
    radio_options(make_ts)
    make_ts.add_argument("output", type=Path)
    make_ts.add_argument("--inputs", nargs=2, metavar=("FIRST", "SECOND"))
    make_ts.add_argument("--seconds", type=positive_int, default=4)
    check = commands.add_parser("inspect", help="verify both MPEG-TS video programs")
    check.add_argument("input", type=Path)
    make_probe = commands.add_parser("gpio-probe", help="write 48 ksample/s QAM16 test I/Q")
    make_probe.add_argument("output", type=Path)
    make_probe.add_argument("--seconds", type=int, choices=range(1, 11), default=2)
    args = parser.parse_args()
    try:
        if args.command == "plan":
            print_plan(args)
        elif args.command == "mux":
            mux(args)
        elif args.command == "inspect":
            inspect(args.input)
        else:
            probe(args)
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"{parser.prog}: {error}\n")


if __name__ == "__main__":
    main()
