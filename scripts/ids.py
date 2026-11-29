"""
Identifier generation for the taxonomy, matching the existing NSIN contract.

app/premium-nsin.ts already defines the marketplace's identifier algorithm: nine characters from a
30-symbol alphabet (2–9 plus the 22 letters that survive removing I, L, O and U), plus a check
character computed over them with prime weights. The taxonomy uses the *same* algorithm so nobody
has to learn a second one, and so a support engineer can validate a category id with a tool they
already have.

The `NS` presentation prefix is not part of the identifier. Category ids are stored bare
(`K49D6QS46B`) and displayed with a `CP-` tag by the admin UI only.
"""

ALPHABET = "23456789ABCDEFGHJKMNPQRSTVWXYZ"
BASE = len(ALPHABET)
DATA_LENGTH = 9
CHECK_LENGTH = 1
WEIGHTS = [3, 5, 7, 11, 13, 17, 19, 23, 29]


def check_char(data: str) -> str:
    acc = 0
    for i, ch in enumerate(data):
        acc = (acc + ALPHABET.index(ch) * WEIGHTS[i]) % BASE
    return ALPHABET[acc]


def make_identifier(seed: str) -> str:
    """
    Deterministic: the same seed always produces the same identifier.

    Why deterministic rather than random: the CSVs are generated, re-generated, reviewed and
    diffed. A random id would make every regeneration a 700-line diff of ids and nothing else,
    and the reviewer would stop reading. Seeding from the canonical path means an id is stable
    across rebuilds, identical in the Postgres and D1 exports, and reviewable in a pull request.

    Collisions are detected by the validator (an id appearing on two paths), and a colliding seed
    is reported rather than silently re-rolled.
    """
    import hashlib

    digest = hashlib.sha256(seed.encode("utf-8")).digest()
    # 9 characters: 45 bits is not enough from one 32-bit word, so spread the digest bytes.
    chars = []
    acc = 0
    for i in range(DATA_LENGTH):
        acc = (acc * 256 + digest[i]) % (BASE ** 6)
        chars.append(ALPHABET[acc % BASE])
        acc //= BASE
    data = "".join(chars)
    return data + check_char(data)


def valid_identifier(value: str) -> bool:
    if len(value) != DATA_LENGTH + CHECK_LENGTH:
        return False
    if any(c not in ALPHABET for c in value):
        return False
    return check_char(value[:DATA_LENGTH]) == value[DATA_LENGTH]


if __name__ == "__main__":
    for probe in ("electronics", "electronics.phones", "electronics.phones.smartphones"):
        ident = make_identifier(probe)
        print(f"{probe:40s} {ident}  valid={valid_identifier(ident)}")
