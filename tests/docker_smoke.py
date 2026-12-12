"""End-to-end smoke test run inside the Home Assistant Docker image.

Run from the repository root with:

    docker run --rm --entrypoint python \
      -v "$PWD":/workspace -w /workspace \
      ghcr.io/home-assistant/home-assistant:stable tests/docker_smoke.py
"""

from __future__ import annotations

import asyncio
import shutil
import tempfile
from pathlib import Path
from typing import Any

from homeassistant import bootstrap, config_entries, data_entry_flow
from homeassistant.components.light.const import DATA_COMPONENT
from homeassistant.const import (
    CONF_NAME,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
)
from homeassistant.runner import RuntimeConfig

DOMAIN = "composed_light"
POWER_ENTITY = "light.power"
CAPABILITY_ENTITY = "light.bulb"


def _capability_attributes() -> dict[str, Any]:
    return {
        "brightness": 128,
        "color_mode": "hs",
        "hs_color": (30.0, 50.0),
        "min_color_temp_kelvin": 2000,
        "max_color_temp_kelvin": 6535,
        "supported_color_modes": ["hs"],
        "supported_features": 0,
    }


async def _async_wait(hass: Any) -> None:
    await hass.async_block_till_done()


async def main() -> None:
    repo = Path(__file__).resolve().parents[1]
    config_dir = Path(tempfile.mkdtemp(prefix="composed-light-ha-"))
    custom_components = config_dir / "custom_components"
    custom_components.mkdir()
    shutil.copytree(
        repo / "custom_components" / DOMAIN,
        custom_components / DOMAIN,
    )
    (config_dir / "configuration.yaml").write_text(
        "homeassistant:\nlogger:\n  default: warning\n",
        encoding="utf8",
    )

    hass = await bootstrap.async_setup_hass(
        RuntimeConfig(config_dir=str(config_dir), skip_pip=True)
    )
    assert hass is not None
    await hass.async_start()

    try:
        hass.states.async_set(POWER_ENTITY, STATE_OFF)
        hass.states.async_set(CAPABILITY_ENTITY, STATE_ON, _capability_attributes())
        await _async_wait(hass)

        bad_flow = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        assert bad_flow["type"] is data_entry_flow.FlowResultType.FORM, bad_flow
        bad_result = await hass.config_entries.flow.async_configure(
            bad_flow["flow_id"],
            {
                CONF_NAME: "Bad Light",
                "power_entity": "light.missing",
                "capability_entity": CAPABILITY_ENTITY,
                "startup_delay": 0,
                "ready_timeout": 0,
            },
        )
        assert bad_result["type"] is data_entry_flow.FlowResultType.FORM, bad_result
        assert bad_result["errors"]["power_entity"] == "entity_not_found", bad_result
        hass.config_entries.flow.async_abort(bad_flow["flow_id"])

        flow = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        assert flow["type"] is data_entry_flow.FlowResultType.FORM, flow

        result = await hass.config_entries.flow.async_configure(
            flow["flow_id"],
            {
                CONF_NAME: "Test Light",
                "power_entity": POWER_ENTITY,
                "capability_entity": CAPABILITY_ENTITY,
                "startup_delay": 0,
                "ready_timeout": 0,
            },
        )
        assert result["type"] is data_entry_flow.FlowResultType.CREATE_ENTRY, result
        await _async_wait(hass)

        duplicate_flow = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        assert duplicate_flow["type"] is data_entry_flow.FlowResultType.FORM
        duplicate_result = await hass.config_entries.flow.async_configure(
            duplicate_flow["flow_id"],
            {
                CONF_NAME: "Duplicate",
                "power_entity": POWER_ENTITY,
                "capability_entity": CAPABILITY_ENTITY,
                "startup_delay": 0,
                "ready_timeout": 0,
            },
        )
        assert duplicate_result["type"] is data_entry_flow.FlowResultType.ABORT, (
            duplicate_result
        )
        assert duplicate_result["reason"] == "already_configured", duplicate_result

        entry = result["result"]

        light_ids = [
            entity_id
            for entity_id in hass.states.async_entity_ids("light")
            if entity_id not in (POWER_ENTITY, CAPABILITY_ENTITY)
        ]
        assert len(light_ids) == 1, light_ids
        composed_entity_id = light_ids[0]

        component = hass.data[DATA_COMPONENT]
        entity = component.get_entity(composed_entity_id)
        assert entity is not None

        state = hass.states.get(composed_entity_id)
        assert state is not None
        assert state.state == STATE_OFF, state

        hass.states.async_set(POWER_ENTITY, STATE_ON)
        hass.states.async_set(CAPABILITY_ENTITY, STATE_ON, _capability_attributes())
        await _async_wait(hass)

        state = hass.states.get(composed_entity_id)
        assert state is not None
        assert state.state == STATE_ON, state
        assert state.attributes["brightness"] == 128, state.attributes
        assert state.attributes["color_mode"] == "hs", state.attributes
        assert state.attributes["hs_color"][0] == 30.0, state.attributes

        hass.states.async_set(
            CAPABILITY_ENTITY,
            STATE_ON,
            {
                "brightness": 80,
                "color_mode": "color_temp",
                "color_temp_kelvin": 3000,
                "min_color_temp_kelvin": 2200,
                "max_color_temp_kelvin": 6500,
                "supported_color_modes": ["color_temp", "hs"],
                "supported_features": 0,
            },
        )
        await _async_wait(hass)

        state = hass.states.get(composed_entity_id)
        assert state is not None
        assert state.attributes["color_mode"] == "color_temp", state.attributes
        assert state.attributes["color_temp_kelvin"] == 3000, state.attributes
        assert state.attributes["min_color_temp_kelvin"] == 2200, state.attributes
        assert state.attributes["max_color_temp_kelvin"] == 6500, state.attributes

        hass.states.async_set(CAPABILITY_ENTITY, STATE_ON, _capability_attributes())
        await _async_wait(hass)

        calls: list[tuple[str, dict[str, Any]]] = []

        async def _record(call: Any) -> None:
            calls.append((call.service, dict(call.data)))
            if call.data.get("entity_id") == POWER_ENTITY:
                hass.states.async_set(
                    POWER_ENTITY,
                    STATE_ON if call.service == "turn_on" else STATE_OFF,
                )

        hass.services.async_remove("light", "turn_on")
        hass.services.async_remove("light", "turn_off")
        hass.services.async_register("light", "turn_on", _record)
        hass.services.async_register("light", "turn_off", _record)

        hass.states.async_set(POWER_ENTITY, STATE_OFF)
        await _async_wait(hass)
        calls.clear()
        await entity.async_turn_on(brightness=200)
        assert len(calls) == 2, calls
        assert calls[0] == ("turn_on", {"entity_id": POWER_ENTITY}), calls[0]
        assert calls[1][0] == "turn_on", calls[1]
        assert calls[1][1]["entity_id"] == CAPABILITY_ENTITY, calls[1]
        assert calls[1][1]["brightness"] == 200, calls[1]

        hass.states.async_set(POWER_ENTITY, STATE_ON)
        await _async_wait(hass)
        calls.clear()
        await entity.async_turn_on(hs_color=(120.0, 60.0))
        assert len(calls) == 1, calls
        assert calls[0][1]["entity_id"] == CAPABILITY_ENTITY, calls[0]
        assert calls[0][1]["hs_color"] == (120.0, 60.0), calls[0]

        hass.states.async_set(
            CAPABILITY_ENTITY,
            STATE_ON,
            {
                **_capability_attributes(),
                "color_mode": "onoff",
                "effect": "rainbow",
                "effect_list": ["rainbow"],
                "supported_color_modes": ["hs"],
                "supported_features": 4,
            },
        )
        await _async_wait(hass)

        state = hass.states.get(composed_entity_id)
        assert state is not None
        assert state.attributes["color_mode"] == "onoff", state.attributes
        assert state.attributes["effect"] == "rainbow", state.attributes
        assert state.attributes["effect_list"] == ["rainbow"], state.attributes
        assert state.attributes["supported_features"] == 4, state.attributes

        calls.clear()
        await entity.async_turn_on(effect="rainbow")
        assert len(calls) == 1, calls
        assert calls[0][1]["effect"] == "rainbow", calls[0]

        hass.states.async_set(
            CAPABILITY_ENTITY,
            STATE_ON,
            {
                **_capability_attributes(),
                "supported_features": 32,
            },
        )
        await _async_wait(hass)

        state = hass.states.get(composed_entity_id)
        assert state is not None
        assert state.attributes["supported_features"] == 32, state.attributes

        calls.clear()
        await entity.async_turn_on(transition=1)
        assert len(calls) == 1, calls
        assert calls[0][1]["transition"] == 1, calls[0]

        hass.states.async_set(CAPABILITY_ENTITY, STATE_ON, _capability_attributes())
        await _async_wait(hass)

        calls.clear()
        await entity.async_turn_off()
        assert len(calls) == 1, calls
        assert calls[0] == ("turn_off", {"entity_id": POWER_ENTITY}), calls[0]

        hass.states.async_set(POWER_ENTITY, STATE_OFF)
        await _async_wait(hass)
        calls.clear()
        await entity.async_turn_on()
        assert len(calls) == 1, calls
        assert calls[0] == ("turn_on", {"entity_id": POWER_ENTITY}), calls[0]

        hass.states.async_set(POWER_ENTITY, STATE_ON)
        hass.states.async_set(CAPABILITY_ENTITY, STATE_ON, _capability_attributes())
        await _async_wait(hass)
        hass.states.async_set(CAPABILITY_ENTITY, STATE_UNAVAILABLE)
        await _async_wait(hass)

        state = hass.states.get(composed_entity_id)
        assert state is not None
        assert state.state == STATE_ON, state
        assert state.attributes["brightness"] == 128, state.attributes
        assert state.attributes["hs_color"][0] == 30.0, state.attributes

        options_flow = await hass.config_entries.options.async_init(entry.entry_id)
        assert options_flow["type"] is data_entry_flow.FlowResultType.FORM, options_flow
        options_result = await hass.config_entries.options.async_configure(
            options_flow["flow_id"],
            {"startup_delay": 0.5, "ready_timeout": 1.0},
        )
        assert options_result["type"] is data_entry_flow.FlowResultType.CREATE_ENTRY, (
            options_result
        )
        await _async_wait(hass)
        updated_entry = hass.config_entries.async_get_entry(entry.entry_id)
        assert updated_entry is not None
        assert updated_entry.options["startup_delay"] == 0.5, updated_entry.options
        assert updated_entry.options["ready_timeout"] == 1.0, updated_entry.options

        reloaded_state = hass.states.get(composed_entity_id)
        assert reloaded_state is not None
        assert reloaded_state.state == STATE_ON, reloaded_state
        assert reloaded_state.attributes["brightness"] == 128, reloaded_state.attributes

        reconfigure_flow = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={
                "source": config_entries.SOURCE_RECONFIGURE,
                "entry_id": entry.entry_id,
            },
        )
        assert reconfigure_flow["type"] is data_entry_flow.FlowResultType.FORM, (
            reconfigure_flow
        )
        reconfigure_result = await hass.config_entries.flow.async_configure(
            reconfigure_flow["flow_id"],
            {
                CONF_NAME: "Test Light Renamed",
                "power_entity": POWER_ENTITY,
                "capability_entity": CAPABILITY_ENTITY,
            },
        )
        assert reconfigure_result["type"] is data_entry_flow.FlowResultType.ABORT, (
            reconfigure_result
        )
        assert reconfigure_result["reason"] == "reconfigure_successful"
        await _async_wait(hass)

        updated_entry = hass.config_entries.async_get_entry(entry.entry_id)
        assert updated_entry is not None
        assert updated_entry.title == "Test Light Renamed", updated_entry.title
        assert hass.states.get(composed_entity_id) is not None

        print(f"smoke ok: {composed_entity_id}")
    finally:
        await hass.async_stop()


if __name__ == "__main__":
    asyncio.run(main())
