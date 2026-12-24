"""Makes the key that signs every release: `make_key.py <new file>`, with the password on stdin.

Android only updates an app when the new copy is signed with the same key, so keep the file and
its password, and never put them in the project. Needs `pip install cryptography`.
Prints the fingerprint of the certificate, which is public.
"""

import datetime
import sys

from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import BestAvailableEncryption, pkcs12

ALIAS = b"release"  # also in app/build.gradle.kts
YEARS = 50


def make(password):
    key = rsa.generate_private_key(public_exponent=65537, key_size=4096)
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "WE IP Changer")])
    now = datetime.datetime.now(datetime.timezone.utc)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=365 * YEARS))
        .sign(key, hashes.SHA256())
    )
    data = pkcs12.serialize_key_and_certificates(ALIAS, key, certificate, None, BestAvailableEncryption(password))
    return data, certificate.fingerprint(hashes.SHA256()).hex()


if __name__ == "__main__":
    secret = sys.stdin.readline().strip().encode()
    if len(secret) < 20:
        sys.exit("give a password of 20 characters or more on stdin")
    made, fingerprint = make(secret)
    with open(sys.argv[1], "xb") as file:  # never over an existing key
        file.write(made)
    print(fingerprint)
