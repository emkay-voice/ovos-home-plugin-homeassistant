"""Home Assistant as a brand: against a small fake Home Assistant, through the real manager."""
import json
import threading
import time

import pytest
from ovos_bus_client.message import Message

from fake_ha import TOKEN, FakeHA
from ovos_home_plugin_homeassistant import (HomeAssistantBrand, build_home, credentials, entity_state,
                                            service_calls)
from ovos_phal_plugin_home import HomePlugin
import fake_ha


class FakeBus:
    def __init__(self):
        self.handlers, self.emitted, self.lock = {}, [], threading.Lock()

    def on(self, t, h):
        self.handlers.setdefault(t, []).append(h)

    def once(self, t, h):
        self.on(t, h)

    def remove(self, t, h):
        pass

    def emit(self, m):
        json.dumps(m.data)
        with self.lock:
            self.emitted.append(m)
        for h in list(self.handlers.get(m.msg_type, [])):
            h(m)

    def last(self, t):
        with self.lock:
            return next((m for m in reversed(self.emitted) if m.msg_type == t), None)

    def all(self, t):
        with self.lock:
            return [m for m in self.emitted if m.msg_type == t]


def ask(bus, t, data=None):
    bus.emit(Message(t, data or {}))
    return bus.last(t + ".response").data


def wait(cond, timeout=5):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


@pytest.fixture(scope="module")
def ha():
    return FakeHA()


@pytest.fixture
def home(ha, tmp_path):
    bus = FakeBus()
    brand = HomeAssistantBrand({"url": ha.url, "token": TOKEN})
    p = HomePlugin(bus=bus, config={"data_dir": str(tmp_path)}, brands={"homeassistant": brand})
    assert wait(lambda: p.status.get("homeassistant") == "ok"), p.status
    yield bus, brand, ha
    p.shutdown()


# ---- the mapping, without a connection ------------------------------------------

def test_only_what_is_exposed_and_safe():
    h = build_home(fake_ha.STATES, fake_ha.AREAS, fake_ha.ENTITIES, fake_ha.DEVICES, fake_ha.EXPOSED)
    ids = {d.id for d in h.devices}
    assert "light.hidden" not in ids, "not exposed to voice assistants"
    assert "lock.hoveddor" not in ids and "cover.garage" not in ids, "never the locks and the garage"
    assert "media_player.tv" not in ids, "not a kind of the contract"
    assert {r.id for r in h.rooms} == {"stue", "bad", "entre"}, "only rooms with something in them"
    assert [s.id for s in h.scenes] == ["scene.godnat", "button.bil_klima", "script.prut"]


def test_names_aliases_and_rooms_come_from_home_assistant():
    h = build_home(fake_ha.STATES, fake_ha.AREAS, fake_ha.ENTITIES, fake_ha.DEVICES, fake_ha.EXPOSED)
    d = {x.id: x for x in h.devices}
    assert d["light.stue_loft"].aliases == ["lampen over bordet"] and d["light.stue_loft"].room == "stue"
    assert d["light.sofa"].name == "Sofalampe", "the entity registry's name wins"
    stue = next(r for r in h.rooms if r.id == "stue")
    assert stue.aliases == ["dagligstuen"]
    air = d["device:d-luft"]
    assert (air.name, air.room, air.kind) == ("Klimamåler", "stue", "sensor")
    assert set(air.capabilities) == {"temperature", "humidity", "battery"}
    assert (air.state["temperature"], air.state["humidity"]) == (21.4, 45.0)


def test_states_in_the_contracts_units():
    assert entity_state("light.x", {"state": "on", "attributes": {"brightness": 255}}) == {"on": True, "brightness": 100}
    assert entity_state("sensor.t", {"state": "70", "attributes": {"device_class": "temperature",
                                                                    "unit_of_measurement": "°F"}}) == {"temperature": 21.11}
    assert entity_state("sensor.p", {"state": "1.2", "attributes": {"device_class": "power",
                                                                     "unit_of_measurement": "kW"}}) == {"power": 1200.0}
    assert entity_state("climate.x", {"state": "heat_cool", "attributes": {"temperature": 20}})["heating"] == "auto"


def test_service_calls():
    h = build_home(fake_ha.STATES, fake_ha.AREAS, fake_ha.ENTITIES, fake_ha.DEVICES, fake_ha.EXPOSED)
    d = {x.id: x for x in h.devices}
    assert service_calls(d["light.sofa"], {"on": True, "brightness": 40, "color": {"h": 230, "s": 100}}, 400) == [
        {"domain": "light", "service": "turn_on", "target": {"entity_id": "light.sofa"},
         "service_data": {"brightness_pct": 40, "hs_color": [230, 100], "transition": 0.4}}]
    assert service_calls(d["cover.stue"], {"position": 0}, None)[0]["service"] == "close_cover"
    assert service_calls(d["cover.stue"], {"position": 40}, None)[0]["service_data"] == {"position": 40}
    calls = service_calls(d["climate.stue"], {"heating": "auto", "target_temperature": 22},
                          None, {"hvac_modes": ["off", "heat", "heat_cool"]})
    assert [c["service_data"] for c in calls] == [{"hvac_mode": "heat_cool"}, {"temperature": 22}]


def test_one_login(tmp_path, monkeypatch):
    f = tmp_path / "ha.json"
    f.write_text(json.dumps({"url": "http://ha.local:8123/", "token": "t", "device_id": "x"}))
    assert credentials({"credentials_file": str(f)}) == ("http://ha.local:8123", "t")
    assert credentials({"url": "http://a", "token": "b", "credentials_file": str(f)}) == ("http://a", "b")
    import ovos_config
    monkeypatch.setattr(ovos_config, "Configuration",
                        lambda: {"PHAL": {"ovos-phal-plugin-ha-link": {"url": "http://link:8123", "token": "L"}}})
    assert credentials({}) == ("http://link:8123", "L")


def test_no_login_is_not_paired(tmp_path, monkeypatch):
    import ovos_config
    monkeypatch.setattr(ovos_config, "Configuration", lambda: {})
    b = HomeAssistantBrand({})
    assert not b.paired


def test_the_device_name_is_one_more_name_and_scenes_keep_aliases():
    h = build_home(fake_ha.STATES, fake_ha.AREAS, fake_ha.ENTITIES, fake_ha.DEVICES, fake_ha.EXPOSED)
    d = {x.id: x for x in h.devices}
    assert d["climate.bil"].name == "Bilvarme" and d["climate.bil"].aliases == ["bilen", "Renault 5"]
    assert d["light.sofa"].aliases == [], "no device, no extra name"
    scenes = {x.id: x for x in h.scenes}
    assert scenes["scene.godnat"].aliases == ["sengetid"]
    assert scenes["button.bil_klima"].aliases == ["varmen i bilen", "forvarm bilen"]
    assert scenes["script.prut"].name == "Prut lydeffekt"


# ---- live, through the manager -------------------------------------------------

def test_the_home_from_home_assistant(home):
    bus, brand, ha = home
    got = ask(bus, "ovos.home.get")
    names = {d["name"] for d in got["devices"]}
    assert {"Loftlampe", "Sofalampe", "Kaffemaskine", "Radiator stue", "Rullegardin", "Hoveddør", "Klimamåler"} <= names
    assert ask(bus, "ovos.home.find", {"text": "lampen over bordet"})["match"] == "homeassistant:light.stue_loft"
    assert ask(bus, "ovos.home.find", {"text": "dagligstuen", "kind": "light"})["match"] == "home:stue"


def test_set_calls_home_assistant(home):
    bus, brand, ha = home
    ha.calls.clear()
    r = ask(bus, "ovos.home.set", {"target": {"rooms": ["home:stue"], "kind": "light"}, "set": {"on": False}})
    assert r["ok"] and len(r["results"]) == 2
    assert sorted(c["target"]["entity_id"] for c in ha.calls) == ["light.sofa", "light.stue_loft"]
    assert all(c["service"] == "turn_off" for c in ha.calls)
    ha.calls.clear()
    ask(bus, "ovos.home.set", {"target": {"devices": ["homeassistant:climate.stue"]}, "change": {"target_temperature": 1}})
    assert ha.calls[0]["service_data"] == {"temperature": 22.0}


def test_changes_and_events_from_home_assistant(home):
    bus, brand, ha = home
    ha.push("binary_sensor.bad_vand",
            {"entity_id": "binary_sensor.bad_vand", "state": "on", "attributes": {"device_class": "moisture"}},
            {"entity_id": "binary_sensor.bad_vand", "state": "off", "attributes": {"device_class": "moisture"}})
    assert wait(lambda: bus.last("ovos.home.event") is not None)
    ev = bus.last("ovos.home.event").data
    assert (ev["type"], ev["severity"], ev["announce"], ev["room"]) == ("leak.detected", "alarm", True, "home:badeværelse")
    ha.push("light.sofa", {"entity_id": "light.sofa", "state": "on", "attributes": {"brightness": 51}}, None)
    assert wait(lambda: ask(bus, "ovos.home.device.get", {"id": "homeassistant:light.sofa"})["device"]["state"].get("on"))
    assert ask(bus, "ovos.home.device.get", {"id": "homeassistant:light.sofa"})["device"]["state"]["brightness"] == 20
    ha.push("event.styrbar", {"entity_id": "event.styrbar", "state": "2026-11-30T22:00:00",
                              "attributes": {"device_class": "button", "event_type": "long_press"}},
            {"entity_id": "event.styrbar", "state": "unknown", "attributes": {}})
    assert wait(lambda: bus.last("ovos.home.event").data["type"] == "button.pressed")
    assert bus.last("ovos.home.event").data["data"]["action"] == "long"


def test_a_scene(home):
    bus, brand, ha = home
    ha.calls.clear()
    assert ask(bus, "ovos.home.scene.activate", {"id": "homeassistant:scene.godnat"})["ok"]
    assert ha.calls[0]["domain"] == "scene" and ha.calls[0]["target"] == {"entity_id": "scene.godnat"}


def test_a_wrong_token(ha, tmp_path):
    bus = FakeBus()
    brand = HomeAssistantBrand({"url": ha.url, "token": "nope"})
    p = HomePlugin(bus=bus, config={"data_dir": str(tmp_path)}, brands={"homeassistant": brand})
    assert wait(lambda: p.status.get("homeassistant") == "error")
    p.shutdown()



def test_the_car_by_its_names(home):
    bus, brand, ha = home
    for said in ("bilen", "bilvarme"):
        assert ask(bus, "ovos.home.find", {"text": said})["match"] == "homeassistant:climate.bil", said
    # the car's readings are "Renault 5" too: its heat is the one with heat
    found = ask(bus, "ovos.home.find", {"text": "renault 5", "kind": "climate"})
    assert found["match"] == "homeassistant:climate.bil"
    assert ask(bus, "ovos.home.find", {"text": "sengetid"})["match"] == "homeassistant:scene.godnat"


def test_a_new_alias_in_home_assistant_is_followed(home, monkeypatch):
    import ovos_home_plugin_homeassistant as brand_module
    monkeypatch.setattr(brand_module, "REGISTRY_SETTLE", 0.05)
    bus, brand, ha = home
    assert ask(bus, "ovos.home.find", {"text": "trappen"})["match"] is None
    entity = next(e for e in fake_ha.ENTITIES if e["entity_id"] == "light.stue_loft")
    monkeypatch.setitem(entity, "aliases", ["lampen over bordet", "trappe"])
    ha.push_event("entity_registry_updated", {"action": "update", "entity_id": "light.stue_loft"})
    assert wait(lambda: ask(bus, "ovos.home.find", {"text": "trappen"})["match"] == "homeassistant:light.stue_loft")


def test_buttons_and_scripts_are_set_off(home):
    bus, brand, ha = home
    found = ask(bus, "ovos.home.find", {"text": "varmen i bilen"})
    assert (found["match"], found["type"]) == ("homeassistant:button.bil_klima", "scene")
    ha.calls.clear()
    assert ask(bus, "ovos.home.scene.activate", {"id": "homeassistant:button.bil_klima"})["ok"]
    assert (ha.calls[0]["domain"], ha.calls[0]["service"]) == ("button", "press")
    assert ask(bus, "ovos.home.scene.activate", {"id": "homeassistant:script.prut"})["ok"]
    assert (ha.calls[1]["domain"], ha.calls[1]["service"]) == ("script", "turn_on")


def test_a_robot_vacuum_starts_and_goes_home(home):
    bus, brand, ha = home
    dev = ask(bus, "ovos.home.device.get", {"id": "homeassistant:vacuum.nede"})["device"]
    assert (dev["kind"], dev["state"]["on"], dev["state"]["battery"]) == ("vacuum", False, 100)
    assert ask(bus, "ovos.home.find", {"text": "støvsugeren"})["match"] == "homeassistant:vacuum.nede"
    ha.calls.clear()
    ask(bus, "ovos.home.set", {"target": {"devices": ["homeassistant:vacuum.nede"]}, "set": {"on": True}})
    ask(bus, "ovos.home.set", {"target": {"devices": ["homeassistant:vacuum.nede"]}, "set": {"on": False}})
    assert [(c["domain"], c["service"]) for c in ha.calls] == [("vacuum", "start"), ("vacuum", "return_to_base")]


def test_people_are_home_or_away_never_where():
    h = build_home(fake_ha.STATES, fake_ha.AREAS, fake_ha.ENTITIES, fake_ha.DEVICES, fake_ha.EXPOSED)
    people = {p.id: p for p in h.people}
    assert set(people) == {"person.mor", "person.far"}           # only the exposed ones
    assert people["person.mor"].name == "Mor" and people["person.mor"].home is True
    assert people["person.mor"].since == 1797840000.0
    assert people["person.far"].home is False                      # a zone is just away
    assert not any(p.id.startswith("person.") for p in h.devices)
    assert "Arbejde" not in repr(people["person.far"]) and "55.9" not in repr(people["person.mor"])


def test_someone_coming_home_is_heard(home):
    bus, brand, ha = home
    assert {p["name"]: p["home"] for p in ask(bus, "ovos.home.get")["people"]} == {"Mor": True, "Far": False}
    far = next(s for s in fake_ha.STATES if s["entity_id"] == "person.far")
    old = dict(far)
    far.update(state="home", last_changed="2026-12-21T16:40:00+00:00")
    try:
        ha.push("person.far", dict(far), old)
        assert wait(lambda: (bus.last("ovos.home.event") or type("m", (), {"data": {}})).data.get("type")
                    == "person.arrived", 10)
        assert bus.last("ovos.home.event").data["data"]["name"] == "Far"
    finally:
        far.clear()
        far.update(old)


def test_a_car_s_charge():
    h = build_home(fake_ha.STATES, fake_ha.AREAS, fake_ha.ENTITIES, fake_ha.DEVICES, fake_ha.EXPOSED)
    car = next(d for d in h.devices if d.id == "device:d-bil")
    assert car.name == "Renault 5" and car.kind == "sensor"
    assert set(car.capabilities) == {"battery", "range", "charging", "plugged"}   # not the mileage
    assert (car.state["battery"], car.state["range"], car.state["charging"], car.state["plugged"]) == (78, 214, True, True)


def test_a_plant_its_soil_and_whether_it_is_thirsty():
    h = build_home(fake_ha.STATES, fake_ha.AREAS, fake_ha.ENTITIES, fake_ha.DEVICES, fake_ha.EXPOSED)
    plant = next(d for d in h.devices if d.id == "plant.monstera")
    assert plant.kind == "plant" and set(plant.capabilities) == {"thirsty", "soil_moisture"}
    assert plant.state["thirsty"] is True and plant.state["soil_moisture"] == 8.0
    assert plant.room == "stue"


def test_the_weather_and_the_price():
    h = build_home(fake_ha.STATES, fake_ha.AREAS, fake_ha.ENTITIES, fake_ha.DEVICES, fake_ha.EXPOSED)
    weather = next(d for d in h.devices if d.id == "weather.home")
    assert weather.kind == "weather"
    assert (weather.state["condition"], weather.state["temperature"], weather.state["humidity"]) == ("rain", 4.1, 96)
    price = next(d for d in h.devices if d.id == "sensor.el_pris")
    assert price.kind == "sensor" and price.capabilities == {"price": {"currency": "kr"}}
    assert price.state["price"] == 2.98


# ---- a big Home Assistant, and a connection that goes ---------------------------

def test_a_registry_over_4_mb_is_still_read(tmp_path):
    big = FakeHA(extra_entities=fake_ha.big_registry())
    assert len(json.dumps(big.extra_entities)) > 4 * 1024 * 1024, "aiohttp's default limit is 4 MB a message"
    bus = FakeBus()
    brand = HomeAssistantBrand({"url": big.url, "token": TOKEN})
    p = HomePlugin(bus=bus, config={"data_dir": str(tmp_path)}, brands={"homeassistant": brand})
    try:
        assert wait(lambda: p.status.get("homeassistant") == "ok", 10), p.status
        assert "Loftlampe" in {d["name"] for d in ask(bus, "ovos.home.get")["devices"]}
    finally:
        p.shutdown()


def test_a_connection_closed_in_a_call_says_why():
    import asyncio
    from ovos_phal_plugin_home.brand import BrandError
    closing = FakeHA(close_on="config/device_registry/list")

    async def run():
        brand = HomeAssistantBrand({"url": closing.url, "token": TOKEN})
        await brand.start()
        start = time.monotonic()
        try:
            with pytest.raises(BrandError) as e:
                await brand.get_home()
        finally:
            await brand.stop()
        return e.value, time.monotonic() - start

    err, took = asyncio.run(run())
    assert took < 3, "the call fails when the connection goes, not 15 seconds later"
    assert "Home Assistant closed the connection" in str(err) and "1011" in str(err), str(err)


def test_an_error_from_aiohttp_is_logged_and_given(monkeypatch):
    import asyncio
    import ovos_home_plugin_homeassistant as plugin
    from ovos_phal_plugin_home.brand import BrandError
    logged = []
    monkeypatch.setattr(plugin.LOG, "error", lambda m, *a: logged.append(m))
    garbled = FakeHA(garble_on="config/device_registry/list")

    async def run():
        brand = HomeAssistantBrand({"url": garbled.url, "token": TOKEN})
        await brand.start()
        try:
            with pytest.raises(BrandError) as e:
                await brand.get_home()
        finally:
            await brand.stop()
        return e.value

    err = asyncio.run(run())
    assert "the connection failed (1007)" in str(err), str(err)
    assert any("connection lost: the connection failed (1007)" in m for m in logged), logged
