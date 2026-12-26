#pragma once

#include <vector>

#include "esphome/components/uart/uart_component.h"
#include "esphome/core/component.h"
#include "esphome/core/defines.h"
#include "esphome/core/frame_reader.h"

namespace esphome::tuya_wifi_reset {

static constexpr uint8_t CMD_WIFI_STATE = 0x03;
static constexpr uint8_t WIFI_STATE_UNKNOWN = 0xFF;

/// Sits between the hardware UART and the tuya component and handles the WiFi reset commands of the MCU, which the
/// tuya component would only answer with a simulated successful connection. Everything else is passed through.
/// It also closes the setup portal after a while and repeats the network status after a restart of the MCU, which the
/// tuya component only sends on changes.
class TuyaWifiReset final : public uart::UARTComponent, public Component {
 public:
  void set_bus(uart::UARTComponent *bus) { this->bus_ = bus; }
  void set_portal_timeout(uint32_t timeout) { this->portal_timeout_ = timeout; }

  void setup() override;
  void dump_config() override;
  float get_setup_priority() const override { return setup_priority::DATA; }

  // UART side, used by the tuya component
  void write_array(const uint8_t *data, size_t len) override;
  bool peek_byte(uint8_t *data) override;
  bool read_array(uint8_t *data, size_t len) override;
  size_t available() override;
  uart::UARTFlushResult flush() override { return this->bus_->flush(); }
#ifdef USE_UART_LOAD_SETTINGS
  using uart::UARTComponent::load_settings;
  void load_settings(bool dump_config) override { this->bus_->load_settings(dump_config); }
#endif

 protected:
  void check_logger_conflict() override {}
  /// Moves everything the MCU has sent to rx_, except for the reset commands.
  void receive_();
  bool handle_frame_(const uint8_t *frame, size_t len);
  void handle_reset_(uint8_t command);
  void start_portal_timeout_();
  void send_wifi_state_() { this->send_frame_(CMD_WIFI_STATE, &this->wifi_state_, 1); }
  void send_frame_(uint8_t command, const uint8_t *payload, uint8_t len);

  // 55 AA, version, command, payload length (2, BE), payload, checksum
  using McuFrame = FrameFormat<FrameHeader<0x55, 0xAA>, PayloadLengthU16BE<LengthField{.offset = 4, .trailer = 1}>>;
  // The tuya component does not accept longer frames either
  LengthFrameReader<255, McuFrame> reader_;
  // Finds the network status in what the tuya component sends, longer frames are of no interest
  LengthFrameReader<16, McuFrame> tx_reader_;
  std::vector<uint8_t> rx_;
  size_t rx_pos_{0};
  uint32_t last_rx_{0};
  uart::UARTComponent *bus_{nullptr};
  uint8_t wifi_state_{WIFI_STATE_UNKNOWN};
  uint32_t portal_timeout_{0};
  bool restarting_{false};
};

}  // namespace esphome::tuya_wifi_reset
