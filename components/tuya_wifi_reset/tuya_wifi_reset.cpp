#include "tuya_wifi_reset.h"

#include <cstring>

#include "esphome/core/application.h"
#include "esphome/core/hal.h"
#include "esphome/core/log.h"
#include "setup_portal.h"

namespace esphome::tuya_wifi_reset {

static const char *const TAG = "tuya_wifi_reset";

static constexpr uint8_t CMD_CONF_QUERY = 0x02;
static constexpr uint8_t CMD_WIFI_RESET = 0x04;
static constexpr uint8_t CMD_WIFI_SELECT = 0x05;
static constexpr uint8_t CMD_WIFI_RSSI = 0x24;
static constexpr uint8_t WIFI_STATE_AP_SETUP = 0x01;
static constexpr uint8_t WIFI_STATE_NOT_CONNECTED = 0x02;
static constexpr uint8_t RSSI_UNAVAILABLE = 0x00;
static constexpr uint32_t PORTAL_TIMEOUT_ID = 1;
// Shorter than the response timeout of the tuya component
static constexpr uint32_t FRAME_TIMEOUT = 250;
// Lets the answers reach the MCU before the restart
static constexpr uint32_t RESTART_DELAY = 1000;

static bool checksum_valid(const uint8_t *frame, size_t len) {
  uint8_t checksum = 0;
  for (size_t i = 0; i < len - 1; i++)
    checksum += frame[i];
  return checksum == frame[len - 1];
}

void TuyaWifiReset::setup() {
  this->baud_rate_ = this->bus_->get_baud_rate();
  this->data_bits_ = this->bus_->get_data_bits();
  this->stop_bits_ = this->bus_->get_stop_bits();
  this->parity_ = this->bus_->get_parity();
  this->rx_buffer_size_ = this->bus_->get_rx_buffer_size();
  // The portal only ever opens at boot
  this->start_portal_timeout_();
}

void TuyaWifiReset::dump_config() {
  ESP_LOGCONFIG(TAG,
                "Tuya WiFi Reset:\n"
                "  Network known: %s\n"
                "  Portal timeout: %us",
                YESNO(has_wifi_credentials()), (unsigned) (this->portal_timeout_ / 1000));
}

void TuyaWifiReset::receive_() {
  auto handler = [this](const uint8_t *frame, size_t len) { return this->handle_frame_(frame, len); };
  uint8_t byte;
  while (this->bus_->available() != 0 && this->bus_->read_byte(&byte)) {
    this->last_rx_ = millis();
    this->reader_.feed(byte, handler);
  }
  // A corrupt length must not hold back the frames behind it
  if (this->reader_.receiving() && millis() - this->last_rx_ >= FRAME_TIMEOUT)
    this->reader_.flush(handler);
}

bool TuyaWifiReset::handle_frame_(const uint8_t *frame, size_t len) {
  if (!checksum_valid(frame, len)) {
    ESP_LOGW(TAG, "Received a frame with an invalid checksum");
    return false;
  }
  const uint8_t command = frame[3];
  if (command == CMD_WIFI_RESET || command == CMD_WIFI_SELECT) {
    this->handle_reset_(command);
  } else if (command == CMD_WIFI_RSSI && this->wifi_state_ <= WIFI_STATE_NOT_CONNECTED) {
    // The tuya component would report a very weak signal
    this->send_frame_(command, &RSSI_UNAVAILABLE, 1);
  } else {
    this->rx_.insert(this->rx_.end(), frame, frame + len);
    // The MCU answers this during its initialization. If a status was sent before, the MCU has restarted and lost it,
    // and the tuya component waits for the MCU to confirm a status that it does not send again.
    if (command == CMD_CONF_QUERY && this->wifi_state_ != WIFI_STATE_UNKNOWN)
      this->send_wifi_state_();
  }
  return true;
}

void TuyaWifiReset::handle_reset_(uint8_t command) {
  this->send_frame_(command, nullptr, 0);
  const bool known = has_wifi_credentials();
  if (known && !this->restarting_ && !erase_wifi_credentials()) {
    ESP_LOGE(TAG, "WiFi reset requested, but the saved network could not be erased");
    if (this->wifi_state_ != WIFI_STATE_UNKNOWN)
      this->send_wifi_state_();
    return;
  }
  // The MCU may ask for EZ or AP mode, the setup portal is always an access point
  this->wifi_state_ = WIFI_STATE_AP_SETUP;
  this->send_wifi_state_();
  if (this->restarting_)
    return;
  if (!known && is_setup_portal_open()) {
    ESP_LOGI(TAG, "WiFi reset requested, the setup portal is open already");
    this->start_portal_timeout_();
    return;
  }
  ESP_LOGW(TAG, "WiFi reset requested, restarting with the setup portal");
  this->restarting_ = true;
  // Without a saved network ESPHome opens the portal at boot
  this->set_timeout(RESTART_DELAY, []() { App.safe_reboot(); });
}

void TuyaWifiReset::start_portal_timeout_() {
  this->set_timeout(PORTAL_TIMEOUT_ID, this->portal_timeout_, []() {
    if (!is_setup_portal_open())
      return;
    ESP_LOGI(TAG, "Closing the setup portal, WiFi was not set up in time");
    // The tuya component reports the missing connection as soon as the portal is closed
    close_setup_portal();
  });
}

void TuyaWifiReset::send_frame_(uint8_t command, const uint8_t *payload, uint8_t len) {
  const uint8_t header[] = {0x55, 0xAA, 0x00, command, 0x00, len};
  std::vector<uint8_t> frame(header, header + sizeof(header));
  frame.insert(frame.end(), payload, payload + len);
  uint8_t checksum = 0;
  for (uint8_t byte : frame)
    checksum += byte;
  frame.push_back(checksum);
  this->bus_->write_array(frame);
}

void TuyaWifiReset::write_array(const uint8_t *data, size_t len) {
  this->bus_->write_array(data, len);
  for (size_t i = 0; i < len; i++) {
    this->tx_reader_.feed(data[i], [this](const uint8_t *frame, size_t frame_len) {
      if (!checksum_valid(frame, frame_len))
        return false;
      if (frame[3] == CMD_WIFI_STATE && frame[5] == 1)
        this->wifi_state_ = frame[6];
      return true;
    });
  }
}

size_t TuyaWifiReset::available() {
  this->receive_();
  return this->rx_.size() - this->rx_pos_;
}

bool TuyaWifiReset::peek_byte(uint8_t *data) {
  if (this->available() == 0)
    return false;
  *data = this->rx_[this->rx_pos_];
  return true;
}

bool TuyaWifiReset::read_array(uint8_t *data, size_t len) {
  if (this->available() < len)
    return false;
  std::memcpy(data, this->rx_.data() + this->rx_pos_, len);
  this->rx_pos_ += len;
  if (this->rx_pos_ == this->rx_.size()) {
    this->rx_.clear();
    this->rx_pos_ = 0;
  }
  return true;
}

}  // namespace esphome::tuya_wifi_reset
