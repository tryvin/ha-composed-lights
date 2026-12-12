# Composed Light

A Home Assistant custom integration for lights whose **power** and **capabilities** live on different entities.

Composed Light creates one virtual light entity that:

- takes its on/off state and power commands from a power entity;
- mirrors brightness, color temperature, color, effects, and transition support from a capability light;
- wakes the power entity before sending brightness or color commands;
- waits for the power entity and capability light to become ready;
- keeps the last known color and brightness values while the capability light is offline.

This is the reusable version of the common `template:` light pattern used for relays that switch a smart bulb.

## Requirements

- Home Assistant **2026.12.0** or newer.
- A power entity in one of these domains: `light`, `switch`, `fan`, `input_boolean`.
- A capability entity in the `light` domain.

## Install

### HACS

1. Open HACS.
2. Open the three-dot menu → **Custom repositories**.
3. Add `https://github.com/tryvin/ha-composed-lights` with category **Integration**.
4. Install **Composed Light**.
5. Restart Home Assistant.

### Manual

Copy `custom_components/composed_light` into your Home Assistant `config/custom_components` directory and restart Home Assistant.

## Configure

Go to **Settings → Devices & services → Add integration → Composed Light**.

| Field | Description |
| --- | --- |
| Name | Name of the virtual light. |
| Power entity | Entity whose on/off state is exposed and switched. |
| Capability light | Light entity that provides brightness, color, color temperature, and effects. |
| Startup delay | Minimum time to wait after power is switched on before sending a command. Default: `2s`. |
| Ready timeout | Maximum time to wait for the power entity to report on and for the capability light to become available. Default: `10s`. |

The integration can be reconfigured from the integration entry. Startup delay and ready timeout are available under **Configure**.

## Behavior

| Composed light | Source |
| --- | --- |
| `on` / `off` state | Power entity state |
| `light.turn_on` / `light.turn_off` without attributes | Power entity only |
| Brightness | Capability light `brightness` |
| Color temperature | Capability light `color_temp_kelvin` |
| HS / RGB / XY color | Capability light current color attributes |
| Effects | Capability light `effect`, `effect_list`, and `supported_features` |
| Transition | Capability light `supported_features` |
| Availability | Power entity state is known; capability light may be offline |

When a command includes brightness, color, or an effect:

1. If power is off, the power entity is turned on.
2. The integration waits for the power entity to report `on`, up to the ready timeout.
3. It waits for the capability light to become available, up to the ready timeout.
4. It waits until the startup delay has elapsed since power-on.
5. It forwards the command to the capability light.

If the power entity is already on, the command is sent immediately.

Plain `turn_on` and `turn_off` only touch the power entity. `turn_off` also cancels any pending wake-and-set sequence.

## Example

The integration replaces a template like this:

```yaml
light:
  - name: "Luz Trilhos"
    unique_id: luz_trilhos_composed
    state: "{{ is_state('light.sala_principal', 'on') }}"
    level: "{{ state_attr('light.luz_trilhos_zigbee', 'brightness') | int(0) }}"
    temperature_kelvin: "{{ state_attr('light.luz_trilhos_zigbee', 'color_temp_kelvin') | int(2700) }}"
    hs: "{{ state_attr('light.luz_trilhos_zigbee', 'hs_color') }}"
    turn_on:
      - action: light.turn_on
        target:
          entity_id: light.sala_principal
    turn_off:
      - action: light.turn_off
        target:
          entity_id: light.sala_principal
    set_level:
      - if:
          - condition: state
            entity_id: light.sala_principal
            state: "off"
        then:
          - action: light.turn_on
            target:
              entity_id: light.sala_principal
          - delay: "00:00:02"
      - action: light.turn_on
        target:
          entity_id: light.luz_trilhos_zigbee
        data:
          brightness: "{{ brightness }}"
```

Create one **Composed Light** entry:

- **Name:** `Luz Trilhos`
- **Power entity:** `light.sala_principal`
- **Capability light:** `light.luz_trilhos_zigbee`
- **Startup delay:** `2`
- **Ready timeout:** `10`

No YAML template is needed.

## Notes and limitations

- This integration uses the UI config flow. It does not support YAML configuration.
- Turning the composed light off switches the power entity off. It does not send a separate `turn_off` to the capability light.
- Transition is forwarded for turn-on/color commands. Power-off is immediate because the relay cuts power.
- If the capability light is unavailable while the power entity is known, the composed light stays available and keeps the last known brightness, color, and color temperature.
- Entity IDs stored in the config are not automatically updated if you rename the source entities. Use **Reconfigure** after renaming.

## Development

### Docker smoke test

The smoke test starts Home Assistant inside the official Docker image, creates the integration entry through the config flow, exercises commands, and checks attribute mirroring and offline fallback.

```sh
docker run --rm --entrypoint python \
  -v "$PWD":/workspace -w /workspace \
  ghcr.io/home-assistant/home-assistant:stable tests/docker_smoke.py
```

### Local Home Assistant

```sh
docker compose up -d
```

Open <http://localhost:8123>. The dev instance includes the `demo` integration. For a quick test, add a Composed Light with:

- **Power entity:** `switch.decorative_lights`
- **Capability light:** `light.bed_light`

### Lint

```sh
docker run --rm -v "$PWD":/work -w /work ghcr.io/astral-sh/ruff:latest check custom_components tests
```

## License

MIT
