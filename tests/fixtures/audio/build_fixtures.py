"""Build the synthetic audio fixture (PAR-90): rerun this, don't edit the WAV.

`two_utterances.wav` is 3 s of 8 kHz mono 16-bit PCM: a tone from 0.25 s to 1.25 s and
another from 1.75 s to 2.75 s, silence elsewhere. Unit tests pair it with a fake
transcriber; no speech, so no real model is needed or meaningful.

    uv run python tests/fixtures/audio/build_fixtures.py
"""

import math
import struct
import wave
from pathlib import Path

HERE = Path(__file__).parent
RATE = 8000
SECONDS = 3.0
TONES = ((0.25, 1.25, 440.0), (1.75, 2.75, 660.0))  # start, end, frequency


def sample(t: float) -> int:
    for start, end, frequency in TONES:
        if start <= t < end:
            return int(0.3 * 32767 * math.sin(2 * math.pi * frequency * t))
    return 0


def main() -> None:
    frames = b"".join(struct.pack("<h", sample(i / RATE)) for i in range(int(SECONDS * RATE)))
    with wave.open(str(HERE / "two_utterances.wav"), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes(frames)


if __name__ == "__main__":
    main()
