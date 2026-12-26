#pragma once

namespace esphome::tuya_wifi_reset {

/// Whether a WiFi network is known, either saved through the setup portal or configured in the YAML file.
bool has_wifi_credentials();

/// Erase the network saved through the setup portal; takes effect after a restart.
bool erase_wifi_credentials();

bool is_setup_portal_open();

/// Close the setup portal and its access point; turns WiFi off if there is no network to connect to.
void close_setup_portal();

}  // namespace esphome::tuya_wifi_reset
