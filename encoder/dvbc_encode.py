#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Render an MPEG transport stream to DVB-C complex baseband using GNU Radio."""

import argparse
from pathlib import Path
import sys


def encode(args):
    if sys.byteorder != "little":
        raise ValueError("This I/Q file format requires a little-endian host.")
    if not args.input.is_file() or args.input.stat().st_size < 188 * 136:
        raise ValueError("Provide a regular MPEG-TS file of at least 136 packets.")
    with args.input.open("rb") as source:
        prefix = source.read(188 * 8)
    if args.input.stat().st_size % 188 or any(prefix[i] != 0x47 for i in range(0, len(prefix), 188)):
        raise ValueError("Expected a transport stream with 188-byte packets.")
    target = args.output
    if target.exists() or target.is_symlink():
        raise ValueError(f"Output already exists: {target}")
    if not target.parent.is_dir():
        raise ValueError(f"Output directory does not exist: {target.parent}")
    try:
        from gnuradio import blocks, dtv, dvbc, filter as gr_filter, gr
        from gnuradio.filter import firdes
    except ImportError as error:
        raise ValueError("Install GNU Radio and the matching drmpeg/gr-dvbc module.") from error
    iq_rate = args.symbol_rate * 2
    n_samples = int(iq_rate * args.seconds)
    if n_samples < 4096:
        raise ValueError("Select a longer I/Q capture (at least 4096 samples).")
    constellation = getattr(dvbc, f"MOD_{args.qam}QAM")
    graph = gr.top_block()
    source = blocks.file_source(gr.sizeof_char, str(args.input.resolve()), True)
    scrambler = dtv.dvbt_energy_dispersal(1)
    fec = dtv.dvbt_reed_solomon_enc(2, 8, 0x11d, 255, 239, 8, 51, 8)
    interleaver = dtv.dvbt_convolutional_interleaver(136, 12, 17)
    mapper = dvbc.symbolmapper_bb(constellation)
    modulator = dvbc.modulator_bc(constellation)
    taps = firdes.root_raised_cosine(0.85, iq_rate, args.symbol_rate, 0.15, 100)
    pulse_shape = gr_filter.fft_filter_ccc(1, taps)
    limit = blocks.head(gr.sizeof_gr_complex, n_samples)
    sink = blocks.file_sink(gr.sizeof_gr_complex, str(target.resolve()))
    graph.connect(source, scrambler, fec, interleaver, mapper, modulator, pulse_shape, limit, sink)
    graph.run()
    sink.close()
    if target.stat().st_size != n_samples * 8:
        raise ValueError("GNU Radio returned fewer I/Q samples than requested.")
    print(f"Wrote {n_samples:,} complex64 samples at {iq_rate:,} samples/s to {target}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--symbol-rate", type=int, default=6_890_000)
    parser.add_argument("--qam", type=int, choices=(16, 32, 64, 128, 256), default=64)
    parser.add_argument("--seconds", type=float, default=0.25)
    args = parser.parse_args()
    if args.symbol_rate < 1 or not 0 < args.seconds <= 60:
        parser.error("Use a positive symbol rate and a duration greater than 0 and at most 60 seconds.")
    if args.seconds * args.symbol_rate * 16 > 600_000_000:
        parser.error("I/Q output exceeds 600 MB. Choose a shorter duration or lower symbol rate.")
    try:
        encode(args)
    except (OSError, ValueError, RuntimeError, AttributeError) as error:
        parser.exit(1, f"{parser.prog}: {error}\n")


if __name__ == "__main__":
    main()
