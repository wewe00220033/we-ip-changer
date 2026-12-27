"""Names that are given on the computer and on the phone, with the router between them."""

import json
import re
from datetime import timedelta

import pytest
from fake_router import GUEST, MADE_UP, PC, PC_IP, PHONE, TV, host

from we_ip_changer import household, labels, network, paths, watcher
from we_ip_changer.control import Control
from we_ip_changer.service import Service

NAMES_API = "/api/system/HostInfo"
LONG = "أ" * 40


@pytest.fixture
def control(linked, emitted, pace, monkeypatch):
    monkeypatch.setattr(network, "own_address", lambda: PC_IP)
    return Control(Service(emitted, pace))


@pytest.fixture
def other(tmp_path):
    """Run something with the memory of another device, as the app on a phone has its own."""
    def run(action):
        mine, theirs = paths.data_dir() / "devices.json", tmp_path / "theirs.json"
        kept = mine.read_bytes() if mine.exists() else None
        mine.unlink(missing_ok=True)
        if theirs.exists():
            mine.write_bytes(theirs.read_bytes())
        try:
            return action()
        finally:
            theirs.write_bytes(mine.read_bytes())
            mine.unlink()
            if kept is not None:
                mine.write_bytes(kept)

    return run


def on_router(fake, mac):
    return next(h["ActualName"] for h in fake.hosts if h["MACAddress"] == mac)


def writes(fake):
    return sum(entry == ("POST", NAMES_API, "update") for entry in fake.log)


# The Android app has the same list in LabelsTest.kt.
WRITTEN = {
    "Sam": "Sam-weip1", "Sam Phone": "Sam-Phone-weips1", "Sam-Phone": "Sam-Phone-weip1",
    "أحمد": "ypg6hty-weipa1", "موبايل ماما سامسونج": "4ptmrr7n4eqohr7dy4qnhr7d2ptojta-weipa1",
    "Tom's TV": "krxw2j3tebkfm-weipa1", "a--b": "mews2yq-weipa1", "گوشی علی": "3kx5tcgywtnyyigyxhmyjw4m-weipu1",
    "😀 Mona": "6cpzrabajvxw4yi-weipu1", "x-weip1": "x-weip1-weip1", "أ" * 35: None, "7": "7-weip1",
}  # fmt: skip


@pytest.mark.parametrize("name, label", [(n, w) for n, w in WRITTEN.items() if w])
def test_every_name_fits_the_router_and_comes_back(name, label):
    assert labels.write(name) == label and labels.read(label) == name
    assert re.fullmatch("[A-Za-z0-9-]{1,64}", label)


def test_labels_that_mean_something_else():
    assert labels.write(LONG) is None and labels.write("س" * 35) is not None
    assert labels.write("Sam", {"sam-weip1", "sam-weip2"}) == "Sam-weip3"
    assert labels.read(labels.write_none("android_12 (x)")) == "" == labels.read(labels.write_none(""))
    for foreign in ("", "Sam", "Laptop-w10", "Sam-weip", "Sam-weip0", "Sam-weips1", "Sam-weipa1", "a b-weip1", "-weip1",
                    "Sam-weip١", "a8-weipa1", "YPG6HTY-weipa1"):  # fmt: skip
        assert labels.read(foreign) is None, foreign


def test_a_name_goes_to_the_other_program_and_back(control, fake, other):
    control.look()
    other(control.look)
    household.rename([PHONE], "أحمد")
    assert control.look().row(PHONE).name_at == "shared"
    assert on_router(fake, PHONE).isascii()
    row = other(control.look).row(PHONE)
    assert row.name == "أحمد" and row.name_at == "shared"
    other(lambda: household.rename([PHONE], "Sam Phone"))
    other(control.look)
    assert control.look().row(PHONE).name == "Sam Phone"
    assert on_router(fake, PHONE) == "Sam-Phone-weips1"
    before = writes(fake)
    control.look(), other(control.look), control.look()
    assert writes(fake) == before, "nothing is written while nothing changes"


def test_taking_a_name_away_goes_there_too(control, fake, other):
    household.rename([PHONE], "Sam")
    control.look(), other(control.look)
    household.rename([PHONE], "")
    assert control.look().row(PHONE).name == "phone"
    assert labels.read(on_router(fake, PHONE)) == ""
    row = other(control.look).row(PHONE)
    assert row.name == "phone" and not row.named and row.name_at is None
    household.rename([PHONE], "Sam")
    control.look()
    household.forget([PHONE])
    control.look()
    assert not other(control.look).row(PHONE).named


def test_one_person_with_two_devices(control, fake, other):
    household.rename([PHONE, TV], "Sam")
    control.look()
    assert {on_router(fake, PHONE), on_router(fake, TV)} == {"Sam-weip1", "Sam-weip2"}
    home = other(control.look)
    assert set(home.row(PHONE).mates) == {PHONE, TV} and len(home.people) == 3
    # Two that change places need each other's label.
    household.rename([PHONE], "Kim")
    control.look()
    household.rename([PHONE], "Sam")
    household.rename([TV], "Kim")
    control.look()
    home = other(control.look)
    assert (home.row(PHONE).name, home.row(TV).name) == ("Sam", "Kim")


def test_the_first_time_after_the_update(control, fake, other):
    """Both already have names, and the owner had typed some on the router's page."""
    fake.hosts[1]["ActualName"] = "Old-Name"
    fake.hosts[2]["ActualName"] = "Living-Room"
    household.rename([PHONE], "Sam")
    book = json.loads((paths.data_dir() / "devices.json").read_text(encoding="utf-8"))
    del book["heard"], book["unsent"]  # as the version before wrote it
    (paths.data_dir() / "devices.json").write_text(json.dumps(book), encoding="utf-8")
    home = control.look()
    assert home.row(PHONE).name == "Sam" and on_router(fake, PHONE) == "Sam-weip1"
    assert home.row(TV).name == "Living-Room" == on_router(fake, TV), "nobody asked to change that one"
    other(lambda: household.rename([PHONE], "Older"))
    other(lambda: household._save(household.replace(household.book(), unsent=())))
    assert other(control.look).row(PHONE).name == "Sam", "what a program wrote is newer than that"


def test_a_name_typed_on_the_routers_page_counts_too(control, fake):
    household.rename([PHONE], "Sam")
    control.look()
    fake.hosts[1]["ActualName"] = "By-Hand"
    assert control.look().row(PHONE).name == "By-Hand" == on_router(fake, PHONE)


@pytest.mark.parametrize("left", ["", "phone"])
def test_a_router_that_forgets_gets_the_names_again(control, fake, left):
    """What is left then is nothing, or what the device calls itself."""
    household.rename([PHONE], "Sam")
    control.look()
    gone = fake.hosts.pop(1)
    assert control.look().row(PHONE).name == "Sam"
    fake.hosts.append(gone | {"ActualName": left})
    assert control.look().row(PHONE).name == "Sam" and on_router(fake, PHONE) == "Sam-weip1"


def test_a_change_here_wins_until_it_is_sent(control, fake, other):
    control.look()
    other(lambda: household.rename([PHONE], "Theirs"))
    other(control.look)
    household.rename([PHONE], "Mine")
    control.look()
    assert on_router(fake, PHONE) == "Mine-weip1" and other(control.look).row(PHONE).name == "Mine"


def test_nothing_else_about_the_device_changes(control, fake):
    before = [dict(h) for h in fake.hosts]
    household.rename([PHONE], "Sam")
    control.look()
    before[1]["ActualName"] = "Sam-weip1"
    assert fake.hosts == before and fake.rules == []


@pytest.mark.parametrize("ruled", ["cut", "daily", "elsewhere", "flag"])
def test_a_device_in_a_rule_waits(control, fake, ruled):
    from we_ip_changer.daily import Daily

    if ruled == "cut":
        control.cut([PHONE], timedelta(hours=1))
    elif ruled == "daily":
        control.set_daily([PHONE], Daily(22 * 60, 6 * 60))
    elif ruled == "elsewhere":
        fake.rules.append({"ID": "x", "RuleName": "school", "Enable": False, "TimeMode": "0", "DailyFrom": "1:00",
                           "DailyTo": "2:00", "Devices": [{"MACAddress": PHONE}]})  # fmt: skip
    else:
        fake.hosts[1]["MacFilterID"] = "InternetGatewayDevice.X"
    rules = json.dumps(fake.rules)
    household.rename([PHONE], "Sam")
    row = control.look().row(PHONE)
    assert row.name == "Sam" and row.unsent and writes(fake) == 0 and json.dumps(fake.rules) == rules
    if ruled in ("cut", "daily"):
        assert row.name_at == "rule"
        control.set_daily([PHONE], None) if ruled == "daily" else control.restore([PHONE])
        assert control.look().row(PHONE).name_at == "shared"


@pytest.mark.parametrize("fault, times", [("refused", 1), ("mangled", 1), ("ignored", 1)])
def test_a_router_that_does_not_take_it(control, fake, fault, times):
    fake.names_fault = fault
    household.rename([PHONE], "Sam")
    for _ in range(3):
        row = control.look().row(PHONE)
    assert row.name == "Sam" and row.name_at == "refused" and writes(fake) == times, "asked once, never again"


def test_a_name_that_is_too_long_stays_here(control, fake):
    household.rename([PHONE], LONG)
    row = control.look().row(PHONE)
    assert row.name == LONG and row.name_at == "refused" and writes(fake) == 0


def test_no_answer_is_looked_at_again(control, fake):
    fake.names_fault = "no answer"
    household.rename([PHONE], "Sam")
    assert control.look().row(PHONE).name_at == "shared", "it had arrived"
    control.look()
    assert writes(fake) == 1 and household.book().unsent == ()
    old = fake.change_host
    fake.change_host = lambda data: {"errcode": 0}
    household.rename([PHONE], "Kim")
    assert control.look().row(PHONE).name_at == "soon"
    fake.change_host, fake.names_fault = old, None
    assert control.look().row(PHONE).name_at == "shared"


def test_only_a_person_sends_names(control, fake, pace, emitted):
    """The watcher and the timer of the window read them, and write nothing."""
    household.rename([PHONE], "Sam")
    fake.hosts[2]["ActualName"] = "Kim-weip1"
    home = control.look(send=False)
    assert home.row(TV).name == "Kim" and writes(fake) == 0 and home.row(PHONE).unsent
    control.cut([TV], timedelta(hours=1))
    pace.time += 3700
    assert control.is_due()
    control.catch_up()
    assert fake.rules == [] and not watcher.Watcher(control.service, emitted)._cut_from_elsewhere()
    assert writes(fake) == 0


def test_no_name_from_the_router_ends_a_protection(control, fake):
    household.rename([PHONE, TV], "Sam")
    household.protect([PHONE], True)
    assert control.look().row(TV).guarded
    fake.hosts[1]["ActualName"], fake.hosts[2]["ActualName"] = "Kim-weip1", "Kid-weip1"
    home = control.look()
    assert home.row(PHONE).guarded and home.row(TV).guarded and home.row(TV).name == "Kid"
    # The same for what shares a card with this computer.
    household.rename([PC, MADE_UP], "Me")
    control.look()
    next(h for h in fake.hosts if h["MACAddress"] == MADE_UP)["ActualName"] = "Else-weip1"
    assert control.look().row(MADE_UP).guarded


def test_a_new_device_that_was_named_on_the_phone_is_no_stranger(control, fake):
    control.look()
    fake.hosts.append(host(GUEST, "x", "192.168.1.20", actual="Aunt-weip1"))
    home = control.look()
    assert home.row(GUEST).name == "Aunt" and home.strangers == ()


def test_a_device_that_was_taken_off_the_list_comes_back_with_a_name(control, fake):
    fake.hosts[3]["HostName"] = "x"
    control.look()
    household.forget([MADE_UP])
    assert control.look().row(MADE_UP) is None
    fake.hosts[3]["ActualName"] = "Aunt-weip1"
    row = control.look().row(MADE_UP)
    assert row.name == "Aunt" and row.device.ip, "with everything that the router knows"


def test_what_a_device_calls_itself_is_never_read_as_a_name(control, fake):
    fake.hosts[1]["HostName"] = "desktop-weip1"
    row = control.look().row(PHONE)
    assert not row.named and row.name == "desktop-weip1"


def test_letters_arrive_as_letters(control, fake):
    """The router is sent the rest about the device too, so nothing there may become u0627."""
    fake.hosts[1]["HostName"] = "هاتف"
    household.rename([PHONE], "Sam")
    control.look()
    assert on_router(fake, PHONE) == "Sam-weip1" and fake.hosts[1]["HostName"] == "هاتف"
