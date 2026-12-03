# Pi 3B DVB-C laboratory prototype

This prototype separates two experiments. The DVB-C path creates a two-service
MPEG transport stream and renders DVB-C complex baseband samples. The Pi GPIO
path generates a short, low-rate QAM test waveform for measurement. An RF lock
or scan on a City Digital set-top box remains unverified.

## Tools and layout

`lab.py` contains the new CLI and test waveform code. It invokes FFmpeg and FFprobe as separate commands. The standalone
`encoder/dvbc_encode.py` script uses GNU Radio with the existing gr-dvbc
module. This repository does not vendor those projects or install them
automatically.

On a Debian-based system, install the front-end dependencies:

```sh
sudo apt update
sudo apt install python3 ffmpeg
```

The standalone encoder also needs [GNU Radio](https://github.com/gnuradio/gnuradio)
and a [matching gr-dvbc build](https://github.com/drmpeg/gr-dvbc). Follow the
module's upstream build instructions using the same GNU Radio and Python
installation that the script will use. An import check is:

```sh
python3 -c 'from gnuradio import blocks, dtv, dvbc'
```

## 1. Generate and inspect two services

```sh
python3 lab.py plan
python3 lab.py mux demo.ts --seconds 2
python3 lab.py inspect demo.ts
```

The demo uses two generated video patterns. The probe checks that FFmpeg
produced two programs and that each has video. Use short, similarly long
local media files to supply your own content:

```sh
python3 lab.py mux local.ts --inputs first.mp4 second.mp4 --seconds 4
```

The first audio track of each file is included when present. The tool
does not loop the inputs. The nominal default transport bitrate is about
38.1 Mbit/s for 64-QAM at 6.89 million symbols/s. Use the same symbol rate
and QAM order for `mux` and the standalone encoder. Run the full-rate render on the
laptop to avoid storing large I/Q files on the Pi.

## 2. Render a short DVB-C baseband sample

```sh
python3 encoder/dvbc_encode.py demo.ts dvbc.cf32 --seconds 0.25
```

The output is raw interleaved little-endian float32 I and Q. The default
sample rate is 13.78 million complex samples/s. A quarter second uses
approximately 27.6 MB. The encoder reuses the scrambler, Reed–Solomon,
interleaver, QAM mapping, and pulse-shaping sequence documented by gr-dvbc.
The file has no RF carrier. The current `rpitx sendiq` GPIO path cannot
preserve this rate, so do not use the full-rate file in the GPIO step.

## 3. Generate the Pi GPIO measurement waveform

On the Pi, run:

```sh
python3 lab.py gpio-probe gpio-probe.cf32 --seconds 2
```

This produces a short 48 ksample/s QAM16 waveform, approximately 768 kB
for two seconds. It contains no DVB-C framing or video payload. With a
working [rpitx](https://github.com/F5OEO/rpitx) installation, stop any other
GPIO RF process first. Use an authorized RF bench setup with suitable
filtering and attenuation, and feed a compatible measurement receiver.
Do not connect a bare GPIO directly to the cable box or to the operator's
cable network.

For this measurement only, run the following after choosing a suitable
test frequency in Hz. Adjust `RPITX_DIR` if your installation differs.

```sh
RPITX_DIR="$HOME/rpitx"
read -r -p 'Authorized bench frequency in Hz: ' TEST_HZ
sudo "$RPITX_DIR/sendiq" -i "$PWD/gpio-probe.cf32" -s 48000 -t float \
  -f "${TEST_HZ:?Enter the bench frequency in Hz}"
```

rpitx uses BCM GPIO 4, physical pin 7. Repeat the short capture if needed.
Check for an RF signal around the configured center and measure its
spectrum. A signal in this step establishes only GPIO output of the test
waveform. It cannot establish DVB-C lock.

## 4. Run the low-symbol-rate DVB-C GPIO experiment

This path creates two small video services, uses the DVB-C encoder to
produce a framed I/Q file, then asks rpitx to play that file once on
BCM GPIO 4 (physical pin 7). It is separate from the synthetic QAM probe
above. The chosen rate is 96,000 symbols/s and 192,000 I/Q samples/s.
The generated I/Q file uses 1.54 MB per second. There is no automatic
transmission during build.

Verify GNU Radio and gr-dvbc are available, then build on a machine with
FFmpeg and Python. Copy just the I/Q file to the Pi if building elsewhere.

```sh
python3 gpio_lab.py plan
python3 gpio_lab.py build --seconds 15
python3 lab.py inspect gpio-dvbc.ts
```

The inspector should list **GPIO Test One** and **GPIO Test Two**.
On the Pi, with the GPIO RF measurement setup described above, use:

```sh
read -r -p 'Authorized bench frequency in Hz: ' TEST_HZ
sudo python3 gpio_lab.py send --sendiq "$HOME/rpitx/sendiq" \
  --frequency-hz "${TEST_HZ:?Enter the bench frequency in Hz}"
```

The send command plays the file once and exits. For a receiver experiment,
check whether the receiver allows entering 96 ksym/s and 64-QAM. Use a
filtered, attenuated RF bench connection and start the receive test during
playback. Record tuner lock, found services and decoded video as separate
results. This profile is experimental and has not been validated on a
Pi or a cable tuner.

## What is proven where

- Local Python checks verified the rate calculator and the size and numeric
  properties of the bounded GPIO probe file.
- The FFmpeg mux and GNU Radio flowgraph require their respective dependencies.
- Pi 3B RF output and City Digital scan/playback require a hardware test.
- A continuous laptop-to-Pi video ingest or a full-rate GPIO DVB-C output
  driver is outside this prototype.

## Licensing

The top-level CLIs and documentation are covered by the repository's MIT
license. The standalone encoder in `encoder/` is GPL-3.0-or-later.
See [encoder/COPYING](encoder/COPYING). External tools and libraries carry
their own licenses.

## References

- [rpidatv GPIO digital TV](https://github.com/F5OEO/rpidatv)
- [rpitx GPIO I/Q input](https://github.com/F5OEO/rpitx/blob/master/src/sendiq.cpp)
- [gr-dvbc DVB-C flowgraph](https://github.com/drmpeg/gr-dvbc/blob/master/apps/dvbc_tx.grc)
- [mptsd multi-program transport streams](https://github.com/gfto/mptsd)
