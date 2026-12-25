"""Binary sensor entities for GoodWe inverter diagnostics and faults."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from goodwe import Inverter
from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    CONF_EXPECTED_BATTERY_CLUSTERS,
    CONF_METER_HIGH_CURRENT_THRESHOLD,
    DEFAULT_EXPECTED_BATTERY_CLUSTERS,
    DEFAULT_METER_HIGH_CURRENT_THRESHOLD,
    DOMAIN,
)
from .coordinator import GoodweConfigEntry, GoodweUpdateCoordinator

_FAULT_CODE_SENSORS = (
    "error_codes",
    "error_message_extend",
    "battery_error_l",
    "battery_error_h",
)

_WARNING_CODE_SENSORS = (
    "warning_code",
    "warning_message",
    "warning_message_extend",
    "battery_warning_l",
    "battery_warning_h",
)

_METER_CURRENT_SENSORS = (
    "meter_current1",
    "meter_current2",
    "meter_current3",
)


@dataclass(frozen=True, kw_only=True)
class GoodweBinarySensorEntityDescription(BinarySensorEntityDescription):
    """Class describing Goodwe binary sensor entities."""

    required_sensors: tuple[str, ...] = ()
    any_of_sensors: tuple[str, ...] = ()
    is_on_fn: Callable[[GoodweUpdateCoordinator, GoodweConfigEntry], bool | None]
    attributes_fn: (
        Callable[[GoodweUpdateCoordinator, GoodweConfigEntry], dict[str, Any]] | None
    ) = None


def _battery_cluster_fault(
    coordinator: GoodweUpdateCoordinator, config_entry: GoodweConfigEntry
) -> bool | None:
    """Return True if any battery cluster is missing or offline."""
    cluster_count = coordinator.sensor_value("bms1_cluster_num")
    registered = coordinator.sensor_value("bms1_register_cluster")
    online = coordinator.sensor_value("bms1_online_cluster")
    if cluster_count is None or registered is None or online is None:
        return None

    expected = int(
        config_entry.options.get(
            CONF_EXPECTED_BATTERY_CLUSTERS, DEFAULT_EXPECTED_BATTERY_CLUSTERS
        )
    )
    if expected > 0 and (int(cluster_count) < expected or int(online) < expected):
        return True
    return int(online) < int(registered) or int(online) < int(cluster_count) or int(online) == 0


def _battery_cluster_fault_attrs(
    coordinator: GoodweUpdateCoordinator, config_entry: GoodweConfigEntry
) -> dict[str, Any]:
    """Return diagnostic attributes for battery cluster status."""
    return {
        "cluster_count": coordinator.sensor_value("bms1_cluster_num"),
        "registered_clusters": coordinator.sensor_value("bms1_register_cluster"),
        "online_clusters": coordinator.sensor_value("bms1_online_cluster"),
        "expected_clusters": int(
            config_entry.options.get(
                CONF_EXPECTED_BATTERY_CLUSTERS, DEFAULT_EXPECTED_BATTERY_CLUSTERS
            )
        ),
    }


def _system_fault_active(
    coordinator: GoodweUpdateCoordinator, config_entry: GoodweConfigEntry
) -> bool | None:
    """Return True if any inverter/battery fault code is active or meter comms lost."""
    if not coordinator.data:
        return None

    has_error = any(
        int(val) != 0
        for key in _FAULT_CODE_SENSORS
        if (val := coordinator.sensor_value(key)) is not None
    )
    meter_comm = coordinator.sensor_value("meter_comm_status")
    meter_comm_lost = meter_comm is not None and int(meter_comm) == 0
    return has_error or meter_comm_lost


def _system_fault_attrs(
    coordinator: GoodweUpdateCoordinator, config_entry: GoodweConfigEntry
) -> dict[str, Any]:
    """Return fault register values and decoded error messages."""
    attrs: dict[str, Any] = {}
    for key in (*_FAULT_CODE_SENSORS, "meter_comm_status"):
        val = coordinator.sensor_value(key)
        if val is not None:
            attrs[key] = val
    for text_key in ("errors", "battery_error"):
        val = coordinator.sensor_value(text_key)
        if val:
            attrs[text_key] = val
    return attrs


def _system_warning_active(
    coordinator: GoodweUpdateCoordinator, config_entry: GoodweConfigEntry
) -> bool | None:
    """Return True if any inverter or battery warning code is non-zero."""
    if not coordinator.data:
        return None

    return any(
        int(val) != 0
        for key in _WARNING_CODE_SENSORS
        if (val := coordinator.sensor_value(key)) is not None
    )


def _system_warning_attrs(
    coordinator: GoodweUpdateCoordinator, config_entry: GoodweConfigEntry
) -> dict[str, Any]:
    """Return warning register values and decoded warning messages."""
    attrs: dict[str, Any] = {}
    for key in _WARNING_CODE_SENSORS:
        val = coordinator.sensor_value(key)
        if val is not None:
            attrs[key] = val
    battery_warning = coordinator.sensor_value("battery_warning")
    if battery_warning:
        attrs["battery_warning"] = battery_warning
    return attrs


def _meter_high_current(
    coordinator: GoodweUpdateCoordinator, config_entry: GoodweConfigEntry
) -> bool | None:
    """Return True if any meter phase current exceeds the configured threshold."""
    currents = [
        float(val)
        for key in _METER_CURRENT_SENSORS
        if (val := coordinator.sensor_value(key)) is not None
    ]
    if not currents:
        return None
    threshold = float(
        config_entry.options.get(
            CONF_METER_HIGH_CURRENT_THRESHOLD, DEFAULT_METER_HIGH_CURRENT_THRESHOLD
        )
    )
    return any(current > threshold for current in currents)


def _meter_high_current_attrs(
    coordinator: GoodweUpdateCoordinator, config_entry: GoodweConfigEntry
) -> dict[str, Any]:
    """Return meter phase currents and active threshold."""
    attrs: dict[str, Any] = {
        "threshold_a": float(
            config_entry.options.get(
                CONF_METER_HIGH_CURRENT_THRESHOLD, DEFAULT_METER_HIGH_CURRENT_THRESHOLD
            )
        )
    }
    for key in _METER_CURRENT_SENSORS:
        val = coordinator.sensor_value(key)
        if val is not None:
            attrs[key] = val
    return attrs


BINARY_SENSORS: tuple[GoodweBinarySensorEntityDescription, ...] = (
    GoodweBinarySensorEntityDescription(
        key="battery_cluster_fault",
        translation_key="battery_cluster_fault",
        device_class=BinarySensorDeviceClass.PROBLEM,
        entity_category=EntityCategory.DIAGNOSTIC,
        required_sensors=(
            "bms1_cluster_num",
            "bms1_register_cluster",
            "bms1_online_cluster",
        ),
        is_on_fn=_battery_cluster_fault,
        attributes_fn=_battery_cluster_fault_attrs,
    ),
    GoodweBinarySensorEntityDescription(
        key="system_fault_active",
        translation_key="system_fault_active",
        device_class=BinarySensorDeviceClass.PROBLEM,
        entity_category=EntityCategory.DIAGNOSTIC,
        any_of_sensors=(*_FAULT_CODE_SENSORS, "meter_comm_status"),
        is_on_fn=_system_fault_active,
        attributes_fn=_system_fault_attrs,
    ),
    GoodweBinarySensorEntityDescription(
        key="system_warning_active",
        translation_key="system_warning_active",
        device_class=BinarySensorDeviceClass.PROBLEM,
        entity_category=EntityCategory.DIAGNOSTIC,
        any_of_sensors=_WARNING_CODE_SENSORS,
        is_on_fn=_system_warning_active,
        attributes_fn=_system_warning_attrs,
    ),
    GoodweBinarySensorEntityDescription(
        key="meter_high_current",
        translation_key="meter_high_current",
        device_class=BinarySensorDeviceClass.PROBLEM,
        entity_category=EntityCategory.DIAGNOSTIC,
        required_sensors=("meter_current1",),
        is_on_fn=_meter_high_current,
        attributes_fn=_meter_high_current_attrs,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: GoodweConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up GoodWe binary sensor entities from a config entry."""
    inverter = config_entry.runtime_data.inverter
    coordinator = config_entry.runtime_data.coordinator
    device_info = config_entry.runtime_data.device_info
    available_sensor_ids = {sensor.id_ for sensor in inverter.sensors()}

    entities: list[GoodweBinarySensor] = []
    for description in BINARY_SENSORS:
        if description.required_sensors and not all(
            req in available_sensor_ids for req in description.required_sensors
        ):
            continue
        if description.any_of_sensors and not any(
            req in available_sensor_ids for req in description.any_of_sensors
        ):
            continue
        entities.append(
            GoodweBinarySensor(
                coordinator,
                config_entry,
                device_info,
                inverter,
                description,
            )
        )

    async_add_entities(entities)


class GoodweBinarySensor(
    CoordinatorEntity[GoodweUpdateCoordinator], BinarySensorEntity
):
    """Entity representing a GoodWe diagnostic binary sensor."""

    _attr_has_entity_name = True
    entity_description: GoodweBinarySensorEntityDescription

    def __init__(
        self,
        coordinator: GoodweUpdateCoordinator,
        config_entry: GoodweConfigEntry,
        device_info: DeviceInfo,
        inverter: Inverter,
        description: GoodweBinarySensorEntityDescription,
    ) -> None:
        """Initialize a GoodWe binary sensor."""
        super().__init__(coordinator)
        self.entity_description = description
        self._config_entry = config_entry
        self._attr_unique_id = f"{DOMAIN}-{description.key}-{inverter.serial_number}"
        self._attr_device_info = device_info

    @property
    def is_on(self) -> bool | None:
        """Return True if the problem condition is active."""
        return self.entity_description.is_on_fn(self.coordinator, self._config_entry)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return supporting register values for troubleshooting."""
        if self.entity_description.attributes_fn is None:
            return None
        return self.entity_description.attributes_fn(
            self.coordinator, self._config_entry
        )
