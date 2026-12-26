import logging

import esphome.codegen as cg
from esphome.components import uart
import esphome.config_validation as cv
from esphome.const import CONF_AP, CONF_ID, CONF_NETWORKS, CONF_WIFI
import esphome.final_validate as fv

_LOGGER = logging.getLogger(__name__)

CONF_PORTAL_TIMEOUT = "portal_timeout"

DEPENDENCIES = ["captive_portal", "uart", "wifi"]

tuya_wifi_reset_ns = cg.esphome_ns.namespace("tuya_wifi_reset")
TuyaWifiReset = tuya_wifi_reset_ns.class_("TuyaWifiReset", uart.UARTComponent, cg.Component)

CONFIG_SCHEMA = cv.Schema(
    {
        cv.GenerateID(): cv.declare_id(TuyaWifiReset),
        cv.Required(uart.CONF_UART_ID): cv.use_id(uart.UARTComponent),
        cv.Optional(CONF_PORTAL_TIMEOUT, default="5min"): cv.All(
            cv.positive_not_null_time_period, cv.positive_time_period_milliseconds
        ),
    }
).extend(cv.COMPONENT_SCHEMA)


def _final_validate(config):
    wifi = fv.full_config.get()[CONF_WIFI]
    if CONF_AP not in wifi:
        raise cv.Invalid("tuya_wifi_reset needs an access point for the setup portal, add 'ap:' to 'wifi:'")
    if wifi.get(CONF_NETWORKS):
        _LOGGER.warning(
            "WiFi networks are configured in the YAML file. They cannot be reset on the device, "
            "and the setup portal does not open while there are any."
        )
    return config


FINAL_VALIDATE_SCHEMA = _final_validate


async def to_code(config):
    var = cg.new_Pvariable(config[CONF_ID])
    await cg.register_component(var, config)
    bus = await cg.get_variable(config[uart.CONF_UART_ID])
    cg.add(var.set_bus(bus))
    cg.add(var.set_portal_timeout(config[CONF_PORTAL_TIMEOUT]))
