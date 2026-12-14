import array
import base64
import struct


def resample_pcm16le(audio: bytes, source_rate: int, target_rate: int) -> bytes:
    """Resample mono signed PCM16 using linear interpolation (no codec conversion)."""
    usable = len(audio) - (len(audio) % 2)
    samples = array.array("h")
    samples.frombytes(audio[:usable])
    if struct.pack("=H", 1) != struct.pack("<H", 1):
        samples.byteswap()
    if source_rate == target_rate or len(samples) < 2:
        return audio[:usable]
    count = max(1, round(len(samples) * target_rate / source_rate))
    out = array.array("h")
    last = len(samples) - 1
    for index in range(count):
        position = index * source_rate / target_rate
        left = min(int(position), last)
        right = min(left + 1, last)
        fraction = position - left
        out.append(max(-32768, min(32767, round(samples[left] * (1 - fraction) + samples[right] * fraction))))
    if struct.pack("=H", 1) != struct.pack("<H", 1):
        out.byteswap()
    return out.tobytes()


def _mulaw_to_pcm(value: int) -> int:
    value = ~value & 0xFF
    magnitude = (((value & 0x0F) << 3) + 0x84) << ((value & 0x70) >> 4)
    magnitude -= 0x84
    return -magnitude if value & 0x80 else magnitude


_MULAW_DECODE = array.array("h", (_mulaw_to_pcm(v) for v in range(256)))


def mulaw_decode(data: bytes) -> bytes:
    """Convert G.711 mu-law bytes to mono signed PCM16 little-endian."""
    out = array.array("h", (_MULAW_DECODE[b] for b in data))
    if struct.pack("=H", 1) != struct.pack("<H", 1):
        out.byteswap()
    return out.tobytes()


def mulaw_encode(audio: bytes) -> bytes:
    """Convert mono signed PCM16 little-endian to G.711 mu-law bytes."""
    usable = len(audio) - (len(audio) % 2)
    samples = array.array("h")
    samples.frombytes(audio[:usable])
    if struct.pack("=H", 1) != struct.pack("<H", 1):
        samples.byteswap()
    out = bytearray()
    for sample in samples:
        sign = 0x80 if sample < 0 else 0
        magnitude = min(-sample if sample < 0 else sample, 32635) + 0x84
        exponent = magnitude.bit_length() - 8
        mantissa = (magnitude >> (exponent + 3)) & 0x0F
        out.append(~(sign | (exponent << 4) | mantissa) & 0xFF)
    return bytes(out)


def twilio_audio(payload: str) -> bytes:
    """Decode a Twilio Media Streams payload (base64 mu-law 8 kHz) to PCM16."""
    return mulaw_decode(base64.b64decode(payload, validate=True))


def b64(audio: bytes) -> str:
    return base64.b64encode(audio).decode("ascii")
