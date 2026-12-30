#pragma once

/* As much of ESPHome as the room grid component needs to run on a computer.
 *
 * tests/test_room_grid.py compiles the real component against this and drives
 * it through its own HTTP routes. Preferences are a map that outlives the
 * component, which is what a reboot looks like from in here. */

#include <chrono>
#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <functional>
#include <map>
#include <mutex>
#include <string>
#include <vector>

#define ARDUINOJSON_ENABLE_STD_STRING 1
#define ARDUINOJSON_USE_LONG_LONG 1
#include <ArduinoJson.h>

#ifdef _MSC_VER
/* Only `packed`, on structs that have no padding to lose. */
#define __attribute__(x)
#endif

inline void host_log(const char *level, const char *tag, const char *format, ...) {
  if (getenv("HOST_LOG") == nullptr)
    return;
  va_list args;
  va_start(args, format);
  fprintf(stderr, "[%s][%s] ", level, tag);
  vfprintf(stderr, format, args);
  fprintf(stderr, "\n");
  va_end(args);
}
#define ESP_LOGE(tag, ...) host_log("E", tag, __VA_ARGS__)
#define ESP_LOGW(tag, ...) host_log("W", tag, __VA_ARGS__)
#define ESP_LOGI(tag, ...) host_log("I", tag, __VA_ARGS__)
#define ESP_LOGD(tag, ...) host_log("D", tag, __VA_ARGS__)
#define ESP_LOGCONFIG(tag, ...) host_log("C", tag, __VA_ARGS__)

namespace esphome {

namespace setup_priority {
static const float AFTER_WIFI = 200.0f;
}

inline uint32_t millis() {
  static const auto start = std::chrono::steady_clock::now();
  return static_cast<uint32_t>(std::chrono::duration_cast<std::chrono::milliseconds>(
                                   std::chrono::steady_clock::now() - start)
                                   .count());
}

/* The FNV-1 of ESPHome, because it is the key a layout is stored under. */
inline uint32_t fnv1_hash(const char *text) {
  uint32_t hash = 2166136261UL;
  for (; *text != '\0'; text++) {
    hash *= 16777619UL;
    hash ^= static_cast<uint8_t>(*text);
  }
  return hash;
}

class Component {
 public:
  virtual ~Component() = default;
  virtual void setup() {}
  virtual void dump_config() {}
  virtual float get_setup_priority() const { return 0.0f; }

  /* What the main loop would get round to. The test decides when. */
  void run_deferred() {
    std::vector<std::function<void()>> work;
    work.swap(this->deferred_);
    for (auto &f : work)
      f();
  }

 protected:
  void defer(std::function<void()> &&f) { this->deferred_.push_back(std::move(f)); }
  std::vector<std::function<void()>> deferred_;
};

/* Not recursive, as on the device: taking it twice is a deadlock there and
 * has to be one here. */
using Mutex = std::mutex;
using LockGuard = std::lock_guard<std::mutex>;

template<class T> class RAMAllocator {
 public:
  T *allocate(size_t n) { return static_cast<T *>(malloc(n * sizeof(T))); }
  void deallocate(T *p, size_t) { free(p); }
};

class StringRef {
 public:
  explicit StringRef(const char *text) : text_(text) {}
  const char *c_str() const { return this->text_; }

 protected:
  const char *text_;
};

using PreferenceStore = std::map<uint32_t, std::vector<uint8_t>>;
extern PreferenceStore *host_flash;

class ESPPreferenceObject {
 public:
  ESPPreferenceObject() = default;
  ESPPreferenceObject(uint32_t key, size_t size) : key_(key), size_(size) {}
  template<class T> bool save(const T *src) {
    const auto *bytes = reinterpret_cast<const uint8_t *>(src);
    (*host_flash)[this->key_].assign(bytes, bytes + this->size_);
    return true;
  }
  /* A blob of another length is not found, exactly as on the device. */
  template<class T> bool load(T *dest) {
    auto found = host_flash->find(this->key_);
    if (found == host_flash->end() || found->second.size() != this->size_)
      return false;
    memcpy(dest, found->second.data(), this->size_);
    return true;
  }

 protected:
  uint32_t key_{0};
  size_t size_{0};
};

class ESPPreferences {
 public:
  template<class T> ESPPreferenceObject make_preference(uint32_t key) {
    return ESPPreferenceObject(key, sizeof(T));
  }
};
extern ESPPreferences *global_preferences;

namespace json {
inline bool parse_json(const std::string &data, const std::function<bool(JsonObject)> &f) {
  JsonDocument doc;
  if (data.empty() || deserializeJson(doc, data) != DeserializationError::Ok || doc.isNull())
    return false;
  return f(doc.as<JsonObject>());
}
}  // namespace json

namespace network {
static const size_t IP_ADDRESS_BUFFER_SIZE = 40;
struct IPAddress {
  bool is_set() const { return false; }
  bool is_ip4() const { return false; }
  void str_to(char *text) const { *text = '\0'; }
};
inline std::vector<IPAddress> get_ip_addresses() { return {}; }
}  // namespace network

}  // namespace esphome

enum http_method { HTTP_GET, HTTP_POST, HTTP_PUT };

struct AsyncWebServerResponse {
  int code;
  std::string type;
  std::string body;
  void addHeader(const char *, const char *) {}
};

class AsyncWebServerRequest {
 public:
  static const size_t URL_BUF_SIZE = 513;
  AsyncWebServerRequest(http_method method, std::string url) : method_(method), url_(std::move(url)) {}
  http_method method() const { return this->method_; }
  esphome::StringRef url_to(char *buffer) const {
    snprintf(buffer, URL_BUF_SIZE, "%s", this->url_.c_str());
    return esphome::StringRef(buffer);
  }
  void send(int code, const char *type, const char *body) { this->answer = {code, type, body}; }
  AsyncWebServerResponse *beginResponse(int code, const char *type, const uint8_t *data, size_t size) {
    this->answer = {code, type, std::string(reinterpret_cast<const char *>(data), size)};
    return &this->answer;
  }
  void send(AsyncWebServerResponse *) {}

  AsyncWebServerResponse answer{};

 protected:
  http_method method_;
  std::string url_;
};

class AsyncWebHandler {
 public:
  virtual ~AsyncWebHandler() = default;
  virtual bool canHandle(AsyncWebServerRequest *) const { return false; }
  virtual void handleRequest(AsyncWebServerRequest *) {}
  virtual void handleBody(AsyncWebServerRequest *, uint8_t *, size_t, size_t, size_t) {}
};

namespace esphome::web_server_base {
class WebServerBase {
 public:
  void set_port(uint16_t) {}
  void add_handler_without_auth(AsyncWebHandler *) {}
  void init() {}
};
}  // namespace esphome::web_server_base
