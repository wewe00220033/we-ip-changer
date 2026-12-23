"""Supported routers.

To support another model, subclass `Router` in a module here and add it to `_BUILT_IN`,
or publish a package with an entry point in the group `we_ip_changer.routers`.
"""

import functools
from importlib.metadata import entry_points

from we_ip_changer import network
from we_ip_changer.errors import AppError
from we_ip_changer.routers.huawei_hg630 import HuaweiHG630

_BUILT_IN = (HuaweiHG630,)
DEFAULT = HuaweiHG630.model


@functools.cache
def available():
    found = {cls.model: cls for cls in _BUILT_IN}
    for entry in entry_points(group="we_ip_changer.routers"):
        try:
            cls = entry.load()
            found.setdefault(cls.model, cls)
        except Exception:  # a broken add-on must not take the program down
            continue
    return found


def address(cls):
    """Where to look for the router: what the system says, else the usual address."""
    return network.gateway() or cls.default_host


def get(model):
    try:
        return available()[model]
    except KeyError:
        raise AppError("router_unknown", model=model, models=", ".join(available())) from None
