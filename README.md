# <img src='https://raw.githubusercontent.com/emkay-voice/ovos-home-plugin-homeassistant/main/icon.png' card_color='#18BCF2' width='50' height='50' style='vertical-align:bottom'/> ovos-home-plugin-homeassistant

[Home Assistant](https://www.home-assistant.io) as one brand of the one home for OpenVoiceOS, [ovos-PHAL-plugin-home](https://github.com/emkay-voice/ovos-PHAL-plugin-home).

Made for [Emkay](https://emkay.ai), and works on any OVOS with the home plugin.

## What comes along

Exactly what **your Home Assistant already exposes to voice assistants** (Settings → Voice assistants → Expose), with its **areas as rooms** and its **aliases** as other names. One list, kept in Home Assistant – nothing to choose twice.

- **Names:** the name you gave the entity, or its friendly name. *"Trappen"*, *"lamperne"* find "trappe" and "lampe" by themselves – no need for every form as an alias.
- **Aliases** on entities, areas and scenes.
- **A car's charge:** battery, charging, the cable in, and how far it gets (a distance that only grows, the mileage, is left out).
- **Plants** (the plant integration): thirsty by the plant's own judgement, and its soil. **The weather** you expose, and **the price of a kWh** (a sensor in kr/kWh, €/kWh …).
- **People** you expose (persons) are home or away – never the zone or where. Someone coming home or leaving is an event in the home (`person.arrived` / `person.left`).
- **Robot vacuums**: *"start støvsugeren"* starts it, *"sluk støvsugeren"* sends it back to its dock.
- **Scripts and buttons** are things to set off, like scenes: *"forvarm bilen"* presses the car's air-conditioner button when it has that alias, *"prut lydeffekt"* runs the script.
- **The device's name** is one more name for its entities, since Home Assistant has no aliases for devices: the car's climate answers to *"Renault 5"* even if you renamed it *"Bilvarme"*. For *"bilen"*, give the entity that alias.
- **Changes are followed:** rename something, add an alias or move it to another area in Home Assistant, and the home has it a couple of seconds later – no restart. (What is exposed is read when the brand starts.)

| Home Assistant | The home |
|---|---|
| `light` | a light: on/off, brightness, warmth and colour as the light can |
| `switch`, `input_boolean` | an outlet or a switch |
| `fan` | a fan, on/off |
| `cover` (blinds, shades, curtains) | a blind, by position |
| `climate` | heat: the temperature, what it is set to, heat/off/auto |
| `binary_sensor` (door, window, motion, moisture, smoke) | readings, and events: a door opened, water found |
| `sensor` (temperature, humidity, PM2.5, CO₂, light, battery, power, energy) | readings – one device per Home Assistant device |
| `event` (buttons, doorbells) | a button: pressed, double, long |
| `scene` | a scene |

**Never part of the home, even when exposed:** locks, alarm panels and garage doors and gates. Opening the house by voice is Home Assistant's to set up, with its own safeguards.

## One login

Nothing new to set up. The brand uses the connection the device already has:

1. in **Emkay** and **Emkay Home**: the Home Assistant connection made under "Where should Emkay think?";
2. on any OVOS: [ovos-phal-plugin-ha-link](https://github.com/emkay-voice/ovos-phal-plugin-ha-link)'s address and token in `mycroft.conf`.

Only if you want another Home Assistant than the link's, give the brand its own, below.

## Without the control panel

The settings are in `~/.config/mycroft/mycroft.conf`, under `PHAL` → `ovos-PHAL-plugin-home` → `brands` → `homeassistant`:

| Setting | Default | What it does |
|---|---|---|
| `url` | not set | Home Assistant's address |
| `token` | not set | A long-lived access token |
| `credentials_file` | not set | A JSON file with `url` and `token`, instead of the two (Emkay Home's `ha.json` is one) |
| `enabled` | `true` | The brand itself. `false` turns it off |

For example, another Home Assistant than the link's:

```json
{
  "PHAL": {
    "ovos-PHAL-plugin-home": {
      "brands": {
        "homeassistant": {
          "url": "http://homeassistant.local:8123",
          "token": "YOUR-TOKEN"
        }
      }
    }
  }
}
```

If `mycroft.conf` already has a `PHAL` part, put this inside it. Restart OpenVoiceOS afterwards.

With none of them set, the brand uses the connection the device already has.

## How it talks

Home Assistant's WebSocket API, the way Home Assistant's own apps do: the home is read once, then every change arrives as it happens. If Home Assistant restarts, the devices are unavailable for a moment and the brand connects again by itself.

## Together with Assist

With [ovos-assist-pipeline-plugin](https://github.com/emkay-voice/ovos-assist-pipeline-plugin) too, nothing is said twice: the home and its skill take what the home knows, and what it doesn't ("turn on the TV") still goes to Home Assistant's Assist.

## Tested

Against a small fake Home Assistant in the tests (its WebSocket API with a house in it). Real-world reports are very welcome in the issues.

## Questions and ideas

Ask, share an idea or show what you made in [Smart home](https://github.com/orgs/emkay-voice/discussions/categories/smart-home) in Emkay's discussions – reading needs no account. Something that doesn't work goes in this repo's [issues](https://github.com/emkay-voice/ovos-home-plugin-homeassistant/issues).

## License

Apache-2.0. Made by [emkay-voice](https://github.com/emkay-voice), maintained by Andreas Lorensen.

The Home Assistant logo is a trademark of the Open Home Foundation. It is shown only to say what this plugin works with, taken from [Home Assistant's brands](https://github.com/home-assistant/brands); this plugin is not made or endorsed by them.
