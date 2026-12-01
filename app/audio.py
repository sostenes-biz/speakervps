"""Cheap pre-flight inspection of uploaded audio, before any decoding.

A small file can hold hours of audio (Opus at 6 kbit/s fits ~9 hours in
25 MB), and faster-whisper decodes the whole file into memory. Probing the
container lets us reject long or unexpected files without decoding them.
"""

from __future__ import annotations

from typing import BinaryIO

# FFmpeg demuxer names (PyAV `container.format.name` is a comma-separated list)
ALLOWED_FORMATS = {"ogg", "mp3", "wav", "mov", "mp4", "m4a", "3gp", "matroska", "webm", "flac", "aac", "amr"}


class AudioRejected(Exception):
    def __init__(self, reason: str, public_message: str):
        super().__init__(reason)
        self.reason = reason
        self.public_message = public_message


def probe_audio(audio: BinaryIO, max_seconds: int) -> float:
    """Return the audio duration in seconds, or raise AudioRejected."""
    import av

    try:
        container = av.open(audio, mode="r")
    except Exception as exc:
        raise AudioRejected(f"open failed: {type(exc).__name__}", "Could not decode the audio file") from exc

    with container:
        formats = set(container.format.name.split(","))
        if not formats & ALLOWED_FORMATS:
            raise AudioRejected(f"format {container.format.name}", "Unsupported audio format")
        if not container.streams.audio:
            raise AudioRejected("no audio stream", "File has no audio stream")

        stream = container.streams.audio[0]
        too_long = AudioRejected("too long", f"Audio longer than {max_seconds} seconds")

        # Header durations can lie, so sum packet durations (demux only, no decode).
        total = 0.0
        try:
            for packet in container.demux(stream):
                if packet.duration and packet.time_base:
                    total += float(packet.duration * packet.time_base)
                    if total > max_seconds:
                        raise too_long
        except AudioRejected:
            raise
        except Exception as exc:
            raise AudioRejected(f"demux failed: {type(exc).__name__}", "Could not decode the audio file") from exc

        if total == 0.0 and container.duration:
            total = container.duration / 1_000_000
            if total > max_seconds:
                raise too_long
        return total
