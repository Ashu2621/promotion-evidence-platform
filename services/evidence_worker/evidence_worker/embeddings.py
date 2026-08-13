import hashlib
import math
import re

_TOKEN_PATTERN = re.compile(r"[\w'-]+", flags=re.UNICODE)


def local_hash_embedding(text: str, dimensions: int) -> list[float]:
    """Create a deterministic local projection without an external model credential."""

    vector = [0.0] * dimensions
    for token in _TOKEN_PATTERN.findall(text.casefold()):
        digest = hashlib.blake2b(token.encode("utf-8"), digest_size=16).digest()
        index = int.from_bytes(digest[:8], "big") % dimensions
        direction = 1.0 if digest[8] & 1 else -1.0
        vector[index] += direction
    magnitude = math.sqrt(sum(component * component for component in vector))
    if magnitude == 0:
        return vector
    return [component / magnitude for component in vector]
