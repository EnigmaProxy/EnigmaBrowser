"""Write and verify signed checksums for release artifacts.

    python scripts/release/checksums.py sign DIR             # writes DIR/SHA256SUMS and DIR/SHA256SUMS.sig
    python scripts/release/checksums.py verify DIR --public-key BASE64

SHA256SUMS uses the coreutils format (`<hex>  <name>`), so `sha256sum -c SHA256SUMS` also works.
SHA256SUMS.sig is a base64 Ed25519 signature over the exact bytes of SHA256SUMS. The private
key (base64 of the 32-byte raw key) is read from the environment variable named by
--key-env (default EB_RELEASE_SIGNING_KEY) and is never accepted as an argument.

To create a key pair:  python scripts/release/checksums.py keygen
(prints the PRIVATE key once for your secret store, and the public key to publish).
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import os
import sys
from pathlib import Path

SUMS = "SHA256SUMS"
SIG = "SHA256SUMS.sig"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_sums(directory: Path) -> bytes:
    files = sorted(p for p in directory.iterdir() if p.is_file() and p.name not in (SUMS, SIG))
    if not files:
        raise SystemExit(f"no artifacts in {directory}")
    text = "".join(f"{_sha256(p)}  {p.name}\n" for p in files).encode("utf-8")
    (directory / SUMS).write_bytes(text)
    return text


def sign(directory: Path, key_env: str) -> None:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    raw = os.environ.get(key_env)
    if not raw:
        raise SystemExit(f"{key_env} is not set")
    key = Ed25519PrivateKey.from_private_bytes(base64.b64decode(raw))
    sums = write_sums(directory)
    (directory / SIG).write_text(base64.b64encode(key.sign(sums)).decode() + "\n", encoding="ascii")
    print(f"signed {len(sums.splitlines())} artifacts in {directory}")


def verify(directory: Path, public_key_b64: str) -> None:
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    sums = (directory / SUMS).read_bytes()
    signature = base64.b64decode((directory / SIG).read_text(encoding="ascii").strip())
    try:
        Ed25519PublicKey.from_public_bytes(base64.b64decode(public_key_b64)).verify(signature, sums)
    except InvalidSignature:
        raise SystemExit("SIGNATURE INVALID") from None
    bad = []
    for line in sums.decode("utf-8").splitlines():
        digest, name = line.split("  ", 1)
        if "/" in name or "\\" in name or name.startswith("."):
            raise SystemExit(f"unsafe file name in {SUMS}: {name!r}")
        path = directory / name
        if not path.is_file() or _sha256(path) != digest:
            bad.append(name)
    if bad:
        raise SystemExit(f"checksum mismatch: {', '.join(bad)}")
    print(f"signature valid; {len(sums.splitlines())} artifacts verified")


def keygen() -> None:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat, PublicFormat

    key = Ed25519PrivateKey.generate()
    priv = base64.b64encode(key.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())).decode()
    pub = base64.b64encode(key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode()
    print(f"PRIVATE (store as a CI secret, then clear your terminal): {priv}")
    print(f"PUBLIC  (publish; pin in SDK config as manifest_public_key): {pub}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("sign")
    p.add_argument("directory", type=Path)
    p.add_argument("--key-env", default="EB_RELEASE_SIGNING_KEY")
    p = sub.add_parser("verify")
    p.add_argument("directory", type=Path)
    p.add_argument("--public-key", required=True)
    sub.add_parser("keygen")
    args = parser.parse_args(argv)
    if args.cmd == "sign":
        sign(args.directory, args.key_env)
    elif args.cmd == "verify":
        verify(args.directory, args.public_key)
    else:
        keygen()


if __name__ == "__main__":
    sys.exit(main())
