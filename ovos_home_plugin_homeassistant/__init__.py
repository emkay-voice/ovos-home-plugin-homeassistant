"""ovos-home-plugin-homeassistant: Home Assistant as one brand of the home.

Home Assistant becomes part of the one home (ovos-PHAL-plugin-home) with
exactly what it already exposes to voice assistants (Settings → Voice
assistants → Expose), its areas as rooms and its aliases as other names. One
list, kept in Home Assistant. A device's name is one more name for its entities
("Renault 5" for the car's climate), since Home Assistant has no aliases for
devices; scenes keep their aliases too. Scripts and buttons are scenes as well – things
to set off ("start the car's air conditioner"). Names, aliases and areas changed in
Home Assistant are followed as they change – no restart.

**One login.** The brand uses the connection the device already has to Home
Assistant – nothing new to set up. It looks, in this order, in:

1. its own settings (``url`` and ``token``) – only if you want another one;
2. a ``credentials_file``: a JSON file with ``url`` and ``token``, such as
   Emkay Home's ``ha.json``;
3. ovos-phal-plugin-ha-link's settings in mycroft.conf.

It talks to Home Assistant's WebSocket API, the same way Home Assistant's own
apps do, and follows its state changes as they happen. Locks, alarm panels and
garage doors are never part of the home, even when exposed.
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any, Optional

from ovos_phal_plugin_home import BrandError, BrandHome, Device, HomeBrand, Result, Room, Scene
try:
    from ovos_phal_plugin_home import Person
except ImportError:          # a home older than 0.2.9 knows no people
    Person = None
from ovos_utils.log import LOG

#: Home Assistant's events for names, aliases and areas changing
REGISTRY_EVENTS = ("entity_registry_updated", "device_registry_updated", "area_registry_updated")
#: seconds to let a burst of registry events settle before reading the home again
REGISTRY_SETTLE = 2.0
#: device classes of covers that open the house – never controlled by voice here
UNSAFE_COVERS = {"garage", "gate", "door"}
#: domains that are never part of the home
NEVER = {"lock", "alarm_control_panel"}
#: things you set off rather than turn on and off – they become the home's scenes
#: ("start the air conditioner in the car", "play the fart sound"): domain -> service
ACTIVATE = {"scene": "turn_on", "script": "turn_on", "button": "press", "input_button": "press"}

#: binary_sensor device class -> (capability, state field, events (on, off))
BINARY = {
    "door": ("contact", "open", ("contact.opened", "contact.closed")),
    "window": ("contact", "open", ("contact.opened", "contact.closed")),
    "opening": ("contact", "open", ("contact.opened", "contact.closed")),
    "motion": ("motion", "motion", ("motion.detected", "motion.cleared")),
    "occupancy": ("motion", "motion", ("motion.detected", "motion.cleared")),
    "presence": ("motion", "motion", ("motion.detected", "motion.cleared")),
    "moisture": ("leak", "leak", ("leak.detected", "leak.cleared")),
    "smoke": ("smoke", "smoke", ("smoke.detected", "smoke.cleared")),
    # a car's (or anything's) charging: read, no events
    "battery_charging": ("charging", "charging", None),
    "plug": ("plugged", "plugged", None),
}
#: sensor device class -> capability (= state field)
SENSORS = {
    "temperature": "temperature", "humidity": "humidity", "pm25": "pm25",
    "carbon_dioxide": "co2", "illuminance": "illuminance", "battery": "battery",
    "power": "power", "energy": "energy", "distance": "range", "moisture": "soil_moisture",
}
#: Home Assistant's weather conditions -> the contract's condition
WEATHER = {"sunny": "clear", "clear-night": "clear", "partlycloudy": "partly_cloudy", "cloudy": "cloudy",
           "exceptional": "cloudy", "fog": "fog", "rainy": "rain", "pouring": "rain", "hail": "rain",
           "snowy": "snow", "snowy-rainy": "snow", "lightning": "storm", "lightning-rainy": "storm",
           "windy": "wind", "windy-variant": "wind"}
#: Home Assistant's hvac modes -> the contract's heating
HVAC = {"heat": "heat", "off": "off", "auto": "auto", "heat_cool": "auto"}
#: event types of a button -> the contract's action
BUTTON = {"initial_press": "press", "press": "press", "single": "press", "short_release": "press",
          "double": "double", "double_press": "double", "long": "long", "long_press": "long",
          "long_release": "release", "release": "release"}
COLOR_MODES = {"hs", "xy", "rgb", "rgbw", "rgbww"}


def _num(v) -> Optional[float]:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f


def _odometer(s: dict) -> bool:
    """A distance that only grows (a car's mileage) is not how far it gets."""
    a = s.get("attributes", {})
    return a.get("device_class") == "distance" and a.get("state_class") == "total_increasing"


def sensor_value(field: str, state: str, attrs: dict) -> Optional[float]:
    """A sensor's state in the contract's units."""
    v = _num(state)
    if v is None:
        return None
    unit = (attrs.get("unit_of_measurement") or "").strip()
    if field == "temperature" and unit in ("°F", "F"):
        v = (v - 32) * 5 / 9
    elif field == "power" and unit == "kW":
        v *= 1000
    elif field == "range" and unit == "mi":
        v *= 1.609344
    elif field == "range" and unit == "m":
        v /= 1000
    elif field == "energy" and unit == "Wh":
        v /= 1000
    elif field == "energy" and unit == "MWh":
        v *= 1000
    return round(v, 2)


def credentials(config: dict) -> tuple[str, str]:
    """(url, token): the brand's own, a credentials file, or ha-link's."""
    url, token = config.get("url"), config.get("token")
    if url and token:
        return url.rstrip("/"), token
    path = config.get("credentials_file")
    if path:
        try:
            data = json.loads(Path(path).expanduser().read_text())
            if data.get("url") and data.get("token"):
                return data["url"].rstrip("/"), data["token"]
        except (OSError, ValueError) as e:
            LOG.warning(f"homeassistant brand: can't read {path}: {e}")
    try:
        from ovos_config import Configuration
        link = Configuration().get("PHAL", {}).get("ovos-phal-plugin-ha-link", {})
        if link.get("url") and link.get("token"):
            return link["url"].rstrip("/"), link["token"]
    except Exception:  # noqa: BLE001 - no ovos-config, or no link
        pass
    return "", ""


class HomeAssistantBrand(HomeBrand):
    name = "homeassistant"
    display_name = "Home Assistant"

    def __init__(self, config: Optional[dict] = None, storage=None):
        super().__init__(config, storage)
        self.url, self.token = credentials(self.config)
        self._session = None
        self._ws = None
        self._id = 0
        self._waiting: dict[int, asyncio.Future] = {}
        self._reader: Optional[asyncio.Task] = None
        self.entities: dict[str, dict] = {}      # entity_id -> what we know
        self.home = BrandHome()
        self.by_entity: dict[str, str] = {}      # entity_id -> device id
        self.people_entities: set[str] = set()   # the exposed persons
        self._refresh: Optional[asyncio.TimerHandle] = None

    # ---- the connection -----------------------------------------------------

    @property
    def paired(self) -> bool:
        return bool(self.url and self.token)

    @property
    def hosts(self) -> list[str]:
        from urllib.parse import urlparse
        return [urlparse(self.url).hostname] if self.url else []

    async def start(self) -> None:
        if not self.paired:
            return
        await self._connect()

    async def _connect(self) -> None:
        import aiohttp
        if self._session is None:
            self._session = aiohttp.ClientSession()
        ws_url = self.url.replace("http://", "ws://", 1).replace("https://", "wss://", 1) + "/api/websocket"
        # no limit on a message's size: it is the user's own Home Assistant, and a big
        # one's entity registry is more than aiohttp's default 4 MB (and only grows)
        self._ws = await self._session.ws_connect(ws_url, heartbeat=30, max_msg_size=0)
        hello = await self._ws.receive_json()
        if hello.get("type") != "auth_required":
            raise BrandError("brand_error", f"unexpected first message {hello.get('type')}")
        await self._ws.send_json({"type": "auth", "access_token": self.token})
        auth = await self._ws.receive_json()
        if auth.get("type") != "auth_ok":
            raise BrandError("refused", "Home Assistant refused the token")
        self._reader = asyncio.get_running_loop().create_task(self._read())
        await self._call({"type": "subscribe_events", "event_type": "state_changed"})
        # renamed, new aliases, moved to another area: read the home again
        for event_type in REGISTRY_EVENTS:
            try:
                await self._call({"type": "subscribe_events", "event_type": event_type})
            except BrandError as e:
                LOG.info(f"homeassistant brand: can't follow {event_type}: {e}")

    async def stop(self) -> None:
        if self._reader:
            self._reader.cancel()
        if self._ws is not None:
            await self._ws.close()
        if self._session is not None:
            await self._session.close()
        self._ws = self._session = None

    async def _call(self, msg: dict) -> Any:
        self._id += 1
        msg = {**msg, "id": self._id}
        if self._ws is None or self._ws.closed:
            raise BrandError("unavailable", "not connected to Home Assistant")
        fut = asyncio.get_running_loop().create_future()
        self._waiting[self._id] = fut
        await self._ws.send_json(msg)
        reply = await asyncio.wait_for(fut, 15)
        if not reply.get("success", True):
            err = reply.get("error") or {}
            raise BrandError("brand_error", err.get("message") or str(err))
        return reply.get("result")

    async def _read(self) -> None:
        import aiohttp
        ws = self._ws
        why = ""
        try:
            async for raw in ws:
                if raw.type == aiohttp.WSMsgType.ERROR:
                    why = f"the connection failed ({ws.close_code}): {raw.data}"
                    break
                if raw.type != aiohttp.WSMsgType.TEXT:
                    continue
                msgs = json.loads(raw.data)
                for msg in msgs if isinstance(msgs, list) else [msgs]:
                    if msg.get("type") == "event":
                        self._on_ha_event(msg.get("event", {}))
                    elif msg.get("id") in self._waiting:
                        fut = self._waiting.pop(msg["id"])
                        if not fut.done():
                            fut.set_result(msg)
        except asyncio.CancelledError:
            return
        except Exception as e:  # noqa: BLE001
            why = f"the connection failed: {e!r}"
        why = why or f"Home Assistant closed the connection ({ws.close_code})"
        LOG.error(f"homeassistant brand: connection lost: {why}")
        # the calls that wait for an answer get none: they fail now, and say why
        waiting, self._waiting = self._waiting, {}
        for fut in waiting.values():
            if not fut.done():
                fut.set_exception(BrandError("unavailable", why))
        # gone: every device unavailable until it comes back
        for dev in self.home.devices:
            self.update(dev.id, available=False)
        asyncio.get_running_loop().create_task(self._reconnect())

    async def _reconnect(self) -> None:
        delay = 5
        while True:
            await asyncio.sleep(delay)
            try:
                await self._connect()
                self.home_changed()
                return
            except Exception as e:  # noqa: BLE001
                LOG.info(f"homeassistant brand: still can't reach Home Assistant: {e}")
                delay = min(delay * 2, 300)

    # ---- the home -----------------------------------------------------------

    async def get_home(self) -> BrandHome:
        if self._ws is None:
            raise BrandError("unavailable", "not connected to Home Assistant")
        states = await self._call({"type": "get_states"})
        areas = await self._call({"type": "config/area_registry/list"})
        entities = await self._call({"type": "config/entity_registry/list"})
        devices = await self._call({"type": "config/device_registry/list"})
        exposed = await self._call({"type": "homeassistant/expose_entity/list"})
        # the list leaves out the aliases: ask for the exposed entities' whole entries
        wanted = sorted(_exposed(exposed))
        if wanted:
            try:
                full = await self._call({"type": "config/entity_registry/get_entries", "entity_ids": wanted})
                entities = with_aliases(entities, full)
            except BrandError as e:
                LOG.info(f"homeassistant brand: no aliases for entities ({e})")
        self.home = build_home(states, areas, entities, devices, exposed)
        self.people_entities = {p.id for p in getattr(self.home, "people", [])}
        self.entities = {s["entity_id"]: s for s in states}
        self.by_entity = {}
        for dev in self.home.devices:
            for eid in dev.state.pop("_entities", []):
                self.by_entity[eid] = dev.id
        return self.home

    def _registry_changed(self) -> None:
        """Several registry events come at once (a rename touches the entity and
        its device): read the home again once, when they have settled."""
        loop = asyncio.get_running_loop()
        if self._refresh is not None:
            self._refresh.cancel()
        self._refresh = loop.call_later(REGISTRY_SETTLE, self.home_changed)

    def _device(self, device_id: str) -> Optional[Device]:
        return next((d for d in self.home.devices if d.id == device_id), None)

    def _on_ha_event(self, event: dict) -> None:
        if event.get("event_type") in REGISTRY_EVENTS:
            return self._registry_changed()
        if event.get("event_type") != "state_changed":
            return
        data = event.get("data", {})
        eid, new, old = data.get("entity_id"), data.get("new_state"), data.get("old_state")
        if eid in self.people_entities and new and (old or {}).get("state") != new.get("state"):
            # someone came home or left: the home reads its people again
            return self._registry_changed()
        did = self.by_entity.get(eid or "")
        if not did or not new:
            return
        self.entities[eid] = new
        dev = self._device(did)
        if dev is None:
            return
        if new.get("state") == "unavailable":
            if dev.available:
                dev.available = False
                self.update(did, available=False)
                self.event("device.unavailable", did)
            return
        was = dev.available
        changed = entity_state(eid, new)
        for k, v in changed.items():
            dev.state[k] = v
        self.update(did, changed or None, available=True if not was else None)
        if not was:
            dev.available = True
            self.event("device.available", did)
        for etype, edata in entity_events(eid, new, old):
            self.event(etype, did, edata)

    async def set(self, changes, transition_ms=None):
        results = []
        for did, values in changes.items():
            dev = self._device(did)
            if dev is None:
                results.append(Result(did, False, "unknown_device"))
                continue
            try:
                attrs = self.entities.get(did, {}).get("attributes", {})
                for call in service_calls(dev, values, transition_ms, attrs):
                    await self._call({"type": "call_service", **call})
                results.append(Result(did))
            except BrandError as e:
                results.append(Result(did, False, e.code))
            except Exception as e:  # noqa: BLE001
                LOG.error(f"homeassistant brand: {did}: {e}")
                results.append(Result(did, False, "brand_error"))
        return results

    async def activate_scene(self, scene_id: str) -> Result:
        domain = scene_id.split(".", 1)[0]
        if domain not in ACTIVATE:
            return Result(scene_id, False, "not_supported")
        try:
            await self._call({"type": "call_service", "domain": domain, "service": ACTIVATE[domain],
                              "target": {"entity_id": scene_id}})
            return Result(scene_id)
        except Exception:  # noqa: BLE001
            return Result(scene_id, False, "brand_error")


# ---- Home Assistant's data -> the contract (pure, tested on their own) ------

def _exposed(exposed: dict) -> set[str]:
    """The entities exposed to voice assistants (Assist: "conversation")."""
    table = (exposed or {}).get("exposed_entities", exposed or {})
    return {eid for eid, by in table.items() if isinstance(by, dict) and by.get("conversation")}


def entity_state(eid: str, s: dict) -> dict:
    """The contract's state fields for one Home Assistant entity."""
    domain = eid.split(".", 1)[0]
    st, a = s.get("state"), s.get("attributes", {})
    out: dict[str, Any] = {}
    if domain in ("light", "switch", "input_boolean", "fan"):
        out["on"] = st == "on"
    if domain == "light":
        if a.get("brightness") is not None:
            out["brightness"] = max(1, round(a["brightness"] / 255 * 100))
        if a.get("color_temp_kelvin"):
            out["color_temp"] = int(a["color_temp_kelvin"])
        if a.get("hs_color"):
            h, s_ = a["hs_color"]
            out["color"] = {"h": round(h), "s": round(s_)}
    elif domain == "vacuum":
        # on is cleaning; docked, idle, paused and returning are off
        out["on"] = st == "cleaning"
        if _num(a.get("battery_level")) is not None:
            out["battery"] = int(float(a["battery_level"]))
    elif domain == "cover":
        pos = a.get("current_position")
        out["position"] = int(pos) if pos is not None else (100 if st == "open" else 0)
    elif domain == "climate":
        if _num(a.get("current_temperature")) is not None:
            out["temperature"] = round(float(a["current_temperature"]), 1)
        if _num(a.get("temperature")) is not None:
            out["target_temperature"] = round(float(a["temperature"]), 1)
        if st in HVAC:
            out["heating"] = HVAC[st]
    elif domain == "plant":
        if st in ("ok", "problem"):
            out["thirsty"] = str(a.get("moisture_status", "")).lower() == "low"
    elif domain == "weather":
        if st in WEATHER:
            out["condition"] = WEATHER[st]
        if _num(a.get("temperature")) is not None:
            t = float(a["temperature"])
            if str(a.get("temperature_unit", "")).endswith("F"):
                t = (t - 32) * 5 / 9
            out["temperature"] = round(t, 1)
        if _num(a.get("humidity")) is not None:
            out["humidity"] = round(float(a["humidity"]))
    elif domain == "sensor" and price_currency(s) and _num(st) is not None:
        out["price"] = round(float(st), 2)
    elif domain == "binary_sensor":
        info = BINARY.get(a.get("device_class", ""))
        if info and st in ("on", "off"):
            out[info[1]] = st == "on"
    elif domain == "sensor":
        field = SENSORS.get(a.get("device_class", ""))
        if field and not _odometer(s):
            v = sensor_value(field, st, a)
            if v is not None:
                out[field] = v
    return out


def entity_events(eid: str, new: dict, old: Optional[dict]) -> list[tuple[str, dict]]:
    domain = eid.split(".", 1)[0]
    st, before = new.get("state"), (old or {}).get("state")
    if domain == "binary_sensor" and st != before and st in ("on", "off") and before in ("on", "off"):
        info = BINARY.get(new.get("attributes", {}).get("device_class", ""))
        if info and info[2]:
            return [(info[2][0] if st == "on" else info[2][1], {})]
    if domain == "event" and st != before and st not in ("unavailable", "unknown"):
        a = new.get("attributes", {})
        if a.get("device_class") in ("button", "doorbell", None):
            action = BUTTON.get(str(a.get("event_type", "")), "press")
            return [("button.pressed", {"button": eid, "action": action})]
    if domain == "sensor" and new.get("attributes", {}).get("device_class") == "battery":
        v, was = _num(st), _num(before)
        if v is not None and v <= 10 and (was is None or was > 10):
            return [("battery.low", {"battery": v})]
    return []


def entity_capabilities(eid: str, s: dict) -> Optional[tuple[str, dict]]:
    """(kind, capabilities) for an entity that is a device of its own, or None."""
    domain = eid.split(".", 1)[0]
    a = s.get("attributes", {})
    if domain == "light":
        caps: dict[str, dict] = {"on_off": {}}
        modes = set(a.get("supported_color_modes") or [])
        if modes - {"onoff"}:
            caps["brightness"] = {}
        if "color_temp" in modes:
            caps["color_temp"] = {"min": int(a.get("min_color_temp_kelvin") or 2000),
                                  "max": int(a.get("max_color_temp_kelvin") or 6500)}
        if modes & COLOR_MODES:
            caps["color"] = {}
        return "light", caps
    if domain in ("switch", "input_boolean"):
        return ("outlet" if a.get("device_class") == "outlet" else "switch"), {"on_off": {}}
    if domain == "fan":
        return "fan", {"on_off": {}}
    if domain == "vacuum":
        return "vacuum", {"on_off": {}}
    if domain == "cover":
        if a.get("device_class") in UNSAFE_COVERS:
            return None
        return "blind", {"position": {}}
    if domain == "climate":
        caps = {"temperature": {},
                "target_temperature": {"min": _num(a.get("min_temp")) or 5, "max": _num(a.get("max_temp")) or 30,
                                       "step": _num(a.get("target_temp_step")) or 0.5}}
        modes = [HVAC[m] for m in a.get("hvac_modes", []) if m in HVAC]
        if modes:
            caps["heating"] = {"modes": list(dict.fromkeys(modes))}
        return "climate", caps
    if domain == "event" and a.get("device_class") in ("button", "doorbell", None):
        return "button", {"button": {}}
    if domain == "plant":
        # the plant integration's plant: thirsty by its own judgement; the soil comes from its device
        return "plant", {"thirsty": {}}
    if domain == "weather":
        caps = {"condition": {}}
        if _num(a.get("temperature")) is not None:
            caps["temperature"] = {}
        if _num(a.get("humidity")) is not None:
            caps["humidity"] = {}
        return "weather", caps
    return None


def price_currency(s: dict) -> Optional[str]:
    """The currency of a price per kWh ("kr/kWh", "DKK/kWh", "€/kWh"), or None."""
    unit = str(s.get("attributes", {}).get("unit_of_measurement") or "").replace(" ", "")
    if unit.lower().endswith("/kwh") and len(unit) > 4:
        return unit[:-4]
    return None


def sensor_capability(eid: str, s: dict) -> Optional[str]:
    domain = eid.split(".", 1)[0]
    dc = s.get("attributes", {}).get("device_class", "")
    if domain == "binary_sensor" and dc in BINARY:
        return BINARY[dc][0]
    if domain == "sensor" and dc in SENSORS and not _odometer(s):
        return SENSORS[dc]
    if domain == "sensor" and price_currency(s):
        return "price"
    return None


def build_home(states, areas, entities, devices, exposed) -> BrandHome:
    """The home Home Assistant exposes to voice assistants, as the contract wants it."""
    shown = _exposed(exposed)
    reg = {e["entity_id"]: e for e in entities or []}
    devs = {d["id"]: d for d in devices or []}
    rooms = [Room(a["area_id"], a["name"], [x for x in a.get("aliases") or [] if x])
             for a in areas or []]

    def area_of(eid):
        e = reg.get(eid, {})
        return e.get("area_id") or devs.get(e.get("device_id") or "", {}).get("area_id")

    def name_of(eid, s):
        e = reg.get(eid, {})
        return e.get("name") or s.get("attributes", {}).get("friendly_name") or eid

    out: list[Device] = []
    scenes: list[Scene] = []
    people: list = []
    by_device: dict[str, list] = {}
    for s in states or []:
        did = reg.get(s["entity_id"], {}).get("device_id")
        if did and s["entity_id"].startswith("sensor."):
            by_device.setdefault(did, []).append(s)
    grouped: dict[str, Device] = {}
    for s in states or []:
        eid = s["entity_id"]
        domain = eid.split(".", 1)[0]
        if eid not in shown or domain in NEVER:
            continue
        e = reg.get(eid, {})
        if e.get("disabled_by") or e.get("hidden_by"):
            continue
        aliases = [x for x in e.get("aliases") or [] if x]
        if domain == "person":
            if Person is not None:
                people.append(person_of(eid, s, name_of(eid, s), aliases))
            continue
        if domain in ACTIVATE:
            # scenes, scripts and buttons: something to set off, by its name or its
            # aliases (not its device's name – a car has several buttons)
            scenes.append(Scene(eid, name_of(eid, s), area_of(eid), aliases))
            continue
        made = entity_capabilities(eid, s)
        if made and made[0] == "plant":
            # its soil: the moisture sensor of the plant's own device
            kind, caps = made
            state = entity_state(eid, s)
            state["_entities"] = [eid]
            for other in by_device.get(e.get("device_id") or "", []):
                if other["attributes"].get("device_class") == "moisture" and _num(other.get("state")) is not None:
                    caps["soil_moisture"] = {}
                    state.update(entity_state(other["entity_id"], other))
                    state["_entities"].append(other["entity_id"])
                    break
            out.append(Device(eid, name_of(eid, s), kind, caps, state, area_of(eid),
                              s.get("state") != "unavailable", aliases))
            continue
        if made:
            aliases += device_names(devs.get(e.get("device_id") or "", {}), [name_of(eid, s), *aliases])
            kind, caps = made
            state = entity_state(eid, s)
            state["_entities"] = [eid]
            out.append(Device(eid, name_of(eid, s), kind, caps, state, area_of(eid),
                              s.get("state") != "unavailable", aliases))
            continue
        cap = sensor_capability(eid, s)
        if not cap:
            continue
        # sensors of one Home Assistant device become one device with several readings
        dev_id = e.get("device_id")
        key = f"device:{dev_id}" if dev_id else eid
        if key not in grouped:
            d = devs.get(dev_id or "", {})
            name = (d.get("name_by_user") or d.get("name")) if dev_id else name_of(eid, s)
            grouped[key] = Device(key, name or name_of(eid, s), "sensor", {}, {"_entities": []},
                                  area_of(eid), True, [])
        g = grouped[key]
        g.capabilities[cap] = {"currency": price_currency(s)} if cap == "price" else {}
        g.state.update(entity_state(eid, s))
        g.state["_entities"].append(eid)
        g.aliases += aliases
        if s.get("state") == "unavailable":
            g.available = False
    out += list(grouped.values())
    used = {d.room for d in out} | {s.room for s in scenes}
    home = BrandHome([r for r in rooms if r.id in used], out, scenes)
    if Person is not None:
        home.people = people
    return home


def person_of(eid: str, s: dict, name: str, aliases: list):
    """A person Home Assistant exposes: home or away - never the zone or where."""
    state = s.get("state")
    home = None if state in (None, "unknown", "unavailable") else state == "home"
    since = None
    try:
        from datetime import datetime
        since = datetime.fromisoformat(str(s.get("last_changed")).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        pass
    return Person(eid, name, home, since, aliases)


def with_aliases(entities: list, full) -> list:
    """config/entity_registry/list leaves out aliases; get_entries has them
    (``{entity_id: entry or None}``). A null alias is the entity's own name."""
    full = full or {}
    out = []
    for e in entities or []:
        x = full.get(e["entity_id"]) or {}
        if "aliases" in x:
            e = {**e, "aliases": [a for a in x["aliases"] or [] if a]}
        out.append(e)
    return out


def device_names(device: dict, known: list[str]) -> list[str]:
    """The device's names (the user's, and the one it came with) as more names
    for one of its entities – "Renault 5" for the car's climate – unless the
    entity is called that already."""
    have = {k.casefold() for k in known if k}
    out = []
    for n in (device.get("name_by_user"), device.get("name")):
        if n and n.casefold() not in have:
            have.add(n.casefold())
            out.append(n)
    return out


def service_calls(dev: Device, values: dict, transition_ms: Optional[int],
                  attrs: Optional[dict] = None) -> list[dict]:
    """Home Assistant service calls for the contract's values on one device."""
    entities = [e for e in dev.state.get("_entities", [])] or [dev.id]
    eid = dev.id if "." in dev.id else entities[0]
    domain = eid.split(".", 1)[0]
    target = {"entity_id": eid}
    calls = []
    if domain == "light":
        if values.get("on") is False:
            data = {}
            if transition_ms:
                data["transition"] = round(transition_ms / 1000, 2)
            return [{"domain": "light", "service": "turn_off", "target": target, "service_data": data}]
        data: dict[str, Any] = {}
        if "brightness" in values:
            data["brightness_pct"] = values["brightness"]
        if "color_temp" in values:
            data["color_temp_kelvin"] = values["color_temp"]
        if "color" in values:
            data["hs_color"] = [values["color"]["h"], values["color"]["s"]]
        if transition_ms:
            data["transition"] = round(transition_ms / 1000, 2)
        return [{"domain": "light", "service": "turn_on", "target": target, "service_data": data}]
    if domain in ("switch", "input_boolean", "fan") and "on" in values:
        return [{"domain": domain, "service": "turn_on" if values["on"] else "turn_off", "target": target}]
    if domain == "vacuum" and "on" in values:
        # off is home: back to the dock, not just stopped in the middle of the floor
        return [{"domain": "vacuum", "service": "start" if values["on"] else "return_to_base", "target": target}]
    if domain == "cover" and "position" in values:
        p = values["position"]
        if p in (0, 100):
            return [{"domain": "cover", "service": "open_cover" if p else "close_cover", "target": target}]
        return [{"domain": "cover", "service": "set_cover_position", "target": target,
                 "service_data": {"position": p}}]
    if domain == "climate":
        if "heating" in values:
            mode = values["heating"]
            modes = (attrs or {}).get("hvac_modes") or []
            if mode == "auto" and modes and "auto" not in modes and "heat_cool" in modes:
                mode = "heat_cool"
            calls.append({"domain": "climate", "service": "set_hvac_mode", "target": target,
                          "service_data": {"hvac_mode": mode}})
        if "target_temperature" in values:
            calls.append({"domain": "climate", "service": "set_temperature", "target": target,
                          "service_data": {"temperature": values["target_temperature"]}})
        if calls:
            return calls
    raise BrandError("not_supported", f"{eid}: {sorted(values)}")
