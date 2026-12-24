"""Ways to make the router dial a new session. Add a function here to add a method.

A method receives (session, wan_id, settings, emit, pace) and returns once the router has
been told to go down and come back. Waiting for the result is not its job.
"""

from we_ip_changer.errors import AppError, NoReply

CONNECT_TRIES = 5


def ppp_reset(session, wan_id, settings, emit, pace):
    """The PPP reset button: the router drops the session and redials immediately."""
    try:
        session.do(lambda router: router.ppp_reset(wan_id))
    except NoReply:
        emit("no_reply_checking")  # it may have worked, and a repeat could drop the new session


def redial(session, wan_id, settings, emit, pace):
    """Disconnect, stay offline for a while, then connect. The connect is always sent."""
    try:
        session.do(lambda router: router.disconnect(wan_id))
    except NoReply:
        emit("no_reply_checking")
    try:
        emit("staying_offline", seconds=settings.offline_seconds)
        pace.sleep(settings.offline_seconds)
    finally:
        connect(session, wan_id, pace)


def connect(session, wan_id, pace):
    """Tried several times: the internet stays off until the router accepts it."""
    for attempt in range(CONNECT_TRIES):
        try:
            return session.do(lambda router: router.connect(wan_id))
        except AppError as e:
            if attempt == CONNECT_TRIES - 1:
                raise AppError("connect_failed", reason=e) from None
            pace.sleep_through(3)


METHODS = {"ppp_reset": ppp_reset, "redial": redial}
