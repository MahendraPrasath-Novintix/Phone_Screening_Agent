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


def exotel_audio(payload: str) -> bytes:
    return base64.b64decode(payload, validate=True)


def b64(audio: bytes) -> str:
    return base64.b64encode(audio).decode("ascii")


def packetize(audio: bytes, minimum_bytes: int = 3200) -> list[bytes]:
    """Return PCM chunks that honor Exotel's 320-byte boundary requirement."""
    chunk_size = max(320, minimum_bytes - (minimum_bytes % 320))
    packets = [audio[i:i + chunk_size] for i in range(0, len(audio), chunk_size)]
    if packets and len(packets[-1]) % 320:
        pad = 320 - len(packets[-1]) % 320
        packets[-1] += b"\x00" * pad
    return packets
