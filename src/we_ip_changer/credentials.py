"""The saved router login. `vault` decides how it is protected."""

import json
from dataclasses import asdict, dataclass, field

from we_ip_changer import paths, vault
from we_ip_changer.errors import AppError


@dataclass(frozen=True)
class Credentials:
    model: str
    host: str
    user: str
    password: str = field(repr=False)
    fingerprint: str


def path():
    return paths.data_dir() / "router.bin"


def save(credentials):
    paths.write_atomic(path(), vault.seal(json.dumps(asdict(credentials)).encode()))


def load():
    try:
        raw = path().read_bytes()
    except FileNotFoundError:
        raise AppError("not_set_up") from None
    try:
        return Credentials(**json.loads(vault.unseal(raw)))
    except (AppError, ValueError, TypeError):
        raise AppError("credentials_unreadable") from None


def exist():
    return path().is_file()


def forget():
    existed = exist()
    path().unlink(missing_ok=True)
    return existed
