"""A small Home Assistant: its WebSocket API with a house in it, for the tests."""
import asyncio
import json
import threading

from aiohttp import WSMsgType, web

TOKEN = "secret-token"

STATES = [
    {"entity_id": "plant.monstera", "state": "problem", "attributes": {"friendly_name": "Monstera", "moisture_status": "Low",
                                                                       "device_class": "plant"}},
    {"entity_id": "sensor.monstera_soil", "state": "8.0", "attributes": {"device_class": "moisture", "unit_of_measurement": "%"}},
    {"entity_id": "weather.home", "state": "rainy", "attributes": {"friendly_name": "Udenfor", "temperature": 4.1,
                                                                   "temperature_unit": "°C", "humidity": 96}},
    {"entity_id": "sensor.el_pris", "state": "2.979193", "attributes": {"friendly_name": "Strømpris", "unit_of_measurement": "kr/kWh",
                                                                        "state_class": "total"}},
    {"entity_id": "sensor.bil_batteri", "state": "78", "attributes": {"device_class": "battery", "unit_of_measurement": "%"}},
    {"entity_id": "sensor.bil_raekkevidde", "state": "214", "attributes": {"device_class": "distance", "unit_of_measurement": "km", "state_class": "measurement"}},
    {"entity_id": "sensor.bil_km", "state": "12034", "attributes": {"device_class": "distance", "unit_of_measurement": "km", "state_class": "total_increasing"}},
    {"entity_id": "binary_sensor.bil_lader", "state": "on", "attributes": {"device_class": "battery_charging"}},
    {"entity_id": "binary_sensor.bil_stik", "state": "on", "attributes": {"device_class": "plug"}},
    {"entity_id": "person.mor", "state": "home", "last_changed": "2026-12-21T08:00:00+00:00",
     "attributes": {"friendly_name": "Mor", "latitude": 55.9, "longitude": 12.5}},
    {"entity_id": "person.far", "state": "Arbejde", "last_changed": "2026-12-21T07:30:00+00:00",
     "attributes": {"friendly_name": "Far"}},
    {"entity_id": "person.gaest", "state": "home", "attributes": {"friendly_name": "Gæst"}},
    {"entity_id": "light.stue_loft", "state": "on",
     "attributes": {"friendly_name": "Loftlampe", "brightness": 128, "color_temp_kelvin": 2700,
                    "supported_color_modes": ["color_temp"], "min_color_temp_kelvin": 2200, "max_color_temp_kelvin": 4000}},
    {"entity_id": "light.sofa", "state": "off",
     "attributes": {"friendly_name": "Sofa", "supported_color_modes": ["hs", "color_temp"], "hs_color": [30, 80]}},
    {"entity_id": "light.hidden", "state": "off", "attributes": {"friendly_name": "Not exposed", "supported_color_modes": ["onoff"]}},
    {"entity_id": "switch.kaffe", "state": "off", "attributes": {"friendly_name": "Kaffemaskine", "device_class": "outlet"}},
    {"entity_id": "climate.stue", "state": "heat",
     "attributes": {"friendly_name": "Radiator stue", "current_temperature": 20.5, "temperature": 21,
                    "min_temp": 7, "max_temp": 28, "target_temp_step": 0.5, "hvac_modes": ["off", "heat", "heat_cool"]}},
    {"entity_id": "cover.stue", "state": "open", "attributes": {"friendly_name": "Rullegardin", "current_position": 100,
                                                                "device_class": "blind"}},
    {"entity_id": "cover.garage", "state": "closed", "attributes": {"friendly_name": "Garageport", "device_class": "garage"}},
    {"entity_id": "lock.hoveddor", "state": "locked", "attributes": {"friendly_name": "Hoveddørslås"}},
    {"entity_id": "binary_sensor.hoveddor", "state": "off", "attributes": {"friendly_name": "Hoveddør", "device_class": "door"}},
    {"entity_id": "binary_sensor.bad_vand", "state": "off", "attributes": {"friendly_name": "Vand", "device_class": "moisture"}},
    {"entity_id": "sensor.stue_temp", "state": "21.4", "attributes": {"device_class": "temperature", "unit_of_measurement": "°C"}},
    {"entity_id": "sensor.stue_fugt", "state": "45", "attributes": {"device_class": "humidity", "unit_of_measurement": "%"}},
    {"entity_id": "sensor.stue_batt", "state": "80", "attributes": {"device_class": "battery", "unit_of_measurement": "%"}},
    {"entity_id": "event.styrbar", "state": "unknown", "attributes": {"friendly_name": "Fjernbetjening", "device_class": "button",
                                                                     "event_types": ["press", "long_press"]}},
    {"entity_id": "scene.godnat", "state": "unknown", "attributes": {"friendly_name": "Godnat"}},
    {"entity_id": "media_player.tv", "state": "off", "attributes": {"friendly_name": "TV"}},
    {"entity_id": "button.bil_klima", "state": "unknown", "attributes": {"friendly_name": "Renault 5 Start air conditioner"}},
    {"entity_id": "script.prut", "state": "off", "attributes": {"friendly_name": "Prut lydeffekt"}},
    {"entity_id": "vacuum.nede", "state": "docked", "attributes": {"friendly_name": "Mi Robot downstairs", "battery_level": 100}},
    {"entity_id": "climate.bil", "state": "off",
     "attributes": {"friendly_name": "Renault 5 Klimaanlæg", "temperature": 21, "hvac_modes": ["off", "heat_cool"]}},
]
AREAS = [{"area_id": "stue", "name": "Stue", "aliases": ["dagligstuen"]},
         {"area_id": "bad", "name": "Badeværelse", "aliases": []},
         {"area_id": "entre", "name": "Entré", "aliases": []},
         {"area_id": "kontor", "name": "Kontor", "aliases": []}]
DEVICES = [{"id": "d-luft", "name": "Luftmåler", "name_by_user": "Klimamåler", "area_id": "stue"},
           {"id": "d-bil", "name": "Renault 5", "name_by_user": None, "area_id": None}]
ENTITIES = [
    {"entity_id": "light.stue_loft", "area_id": "stue", "aliases": ["lampen over bordet"]},
    {"entity_id": "light.sofa", "area_id": "stue", "name": "Sofalampe"},
    {"entity_id": "switch.kaffe", "area_id": None, "device_id": None},
    {"entity_id": "climate.stue", "area_id": "stue"},
    {"entity_id": "cover.stue", "area_id": "stue"},
    {"entity_id": "binary_sensor.hoveddor", "area_id": "entre"},
    {"entity_id": "binary_sensor.bad_vand", "area_id": "bad"},
    {"entity_id": "sensor.stue_temp", "device_id": "d-luft"},
    {"entity_id": "sensor.stue_fugt", "device_id": "d-luft"},
    {"entity_id": "sensor.stue_batt", "device_id": "d-luft"},
    {"entity_id": "event.styrbar", "area_id": "stue"},
    {"entity_id": "scene.godnat", "aliases": ["sengetid"]},
    {"entity_id": "climate.bil", "device_id": "d-bil", "name": "Bilvarme", "aliases": ["bilen"]},
    {"entity_id": "button.bil_klima", "device_id": "d-bil", "aliases": ["varmen i bilen", "forvarm bilen"]},
    {"entity_id": "plant.monstera", "device_id": "d-plant", "area_id": "stue"},
    {"entity_id": "sensor.monstera_soil", "device_id": "d-plant"},
    {"entity_id": "sensor.bil_batteri", "device_id": "d-bil"},
    {"entity_id": "sensor.bil_raekkevidde", "device_id": "d-bil"},
    {"entity_id": "sensor.bil_km", "device_id": "d-bil"},
    {"entity_id": "binary_sensor.bil_lader", "device_id": "d-bil"},
    {"entity_id": "binary_sensor.bil_stik", "device_id": "d-bil"},
    {"entity_id": "script.prut"},
    {"entity_id": "vacuum.nede", "area_id": "stue", "aliases": ["støvsugeren"]},
]
EXPOSED = {"exposed_entities": {eid: {"conversation": True} for eid in [
    "light.stue_loft", "light.sofa", "switch.kaffe", "climate.stue", "cover.stue", "cover.garage", "lock.hoveddor",
    "binary_sensor.hoveddor", "binary_sensor.bad_vand", "sensor.stue_temp", "sensor.stue_fugt", "sensor.stue_batt",
    "event.styrbar", "scene.godnat", "media_player.tv", "climate.bil", "button.bil_klima", "script.prut", "vacuum.nede", "person.mor", "person.far", "plant.monstera", "weather.home", "sensor.el_pris", "sensor.bil_batteri", "sensor.bil_raekkevidde", "sensor.bil_km", "binary_sensor.bil_lader", "binary_sensor.bil_stik"]} | {"light.hidden": {"conversation": False}}}


def big_registry(n=6905):
    """Entities enough to pass aiohttp's 4 MB a message, as in a big Home Assistant."""
    return [{"entity_id": f"sensor.big_{i}", "platform": "big", "original_name": f"Big sensor {i}",
             "options": {"big": {"note": "x" * 600}}} for i in range(n)]


class FakeHA:
    def __init__(self, extra_entities=(), close_on=None, garble_on=None):
        self.extra_entities = list(extra_entities)
        self.close_on = close_on   # a message type: Home Assistant closes the connection when asked for it
        self.garble_on = garble_on  # a message type: the answer is text that isn't UTF-8, which aiohttp refuses
        self.calls = []
        self.sockets = []
        self.loop = asyncio.new_event_loop()
        self.started = threading.Event()
        threading.Thread(target=self._run, daemon=True).start()
        self.started.wait(5)

    def _run(self):
        asyncio.set_event_loop(self.loop)
        app = web.Application()
        app.router.add_get("/api/websocket", self.ws)
        self.runner = web.AppRunner(app)
        self.loop.run_until_complete(self.runner.setup())
        site = web.TCPSite(self.runner, "127.0.0.1", 0)
        self.loop.run_until_complete(site.start())
        self.port = site._server.sockets[0].getsockname()[1]
        self.started.set()
        self.loop.run_forever()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}"

    async def ws(self, request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        await ws.send_json({"type": "auth_required"})
        auth = await ws.receive_json()
        if auth.get("access_token") != TOKEN:
            await ws.send_json({"type": "auth_invalid"})
            return ws
        await ws.send_json({"type": "auth_ok"})
        self.sockets.append(ws)
        async for raw in ws:
            msg = json.loads(raw.data)
            t, i = msg["type"], msg["id"]
            # like Home Assistant: the list leaves out aliases, get_entries has them
            if t == self.close_on:
                await ws.close(code=1011, message=b"going away")
                break
            if t == self.garble_on:
                await ws._writer.send_frame(b"\xff\xfe", WSMsgType.TEXT)
                continue
            listed = [{k: v for k, v in e.items() if k != "aliases"} for e in ENTITIES] + self.extra_entities
            by_id = {e["entity_id"]: e for e in ENTITIES}
            entries = {eid: by_id.get(eid) for eid in msg.get("entity_ids", [])}
            result = {"get_states": STATES, "config/area_registry/list": AREAS,
                      "config/entity_registry/list": listed, "config/entity_registry/get_entries": entries,
                      "config/device_registry/list": DEVICES,
                      "homeassistant/expose_entity/list": EXPOSED}.get(t)
            if t == "call_service":
                self.calls.append(msg)
            await ws.send_json({"id": i, "type": "result", "success": True, "result": result})
        return ws

    def push_event(self, event_type, data=None):
        async def send():
            for ws in [w for w in self.sockets if not w.closed]:
                await ws.send_json({"id": 1, "type": "event", "event": {"event_type": event_type, "data": data or {}}})
        asyncio.run_coroutine_threadsafe(send(), self.loop).result(5)

    def push(self, entity_id, new_state, old_state):
        async def send():
            for ws in [w for w in self.sockets if not w.closed]:
                await ws.send_json({"id": 1, "type": "event", "event": {"event_type": "state_changed", "data": {
                    "entity_id": entity_id, "new_state": new_state, "old_state": old_state}}})
        asyncio.run_coroutine_threadsafe(send(), self.loop).result(5)
