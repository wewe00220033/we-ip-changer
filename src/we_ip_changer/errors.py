"""Errors that a person can act on. The text comes from the locale files."""

from we_ip_changer.i18n import text


class AppError(Exception):
    """An expected failure. `code` is a key in locales/*.json."""

    def __init__(self, code, **params):
        super().__init__(code, params)
        self.code, self.params = code, params

    def __str__(self):
        return text(self.code, **self.params)


class SessionExpired(AppError):
    """The router ignored the request because our login ended, so repeating it is safe."""


class NoReply(AppError):
    """The connection broke, so we don't know whether the router got the request."""


class LoginRefused(AppError):
    def __init__(self, code, wrong_password=False, **params):
        super().__init__(code, **params)
        self.wrong_password = wrong_password


class Cancelled(AppError):
    def __init__(self):
        super().__init__("cancelled")
