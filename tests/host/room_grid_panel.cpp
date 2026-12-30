/* A panel with nothing in it but the room grid, driven over standard input.
 *
 * One command per line, and every command ends in a line saying `done`. What
 * the component asks of the firmware comes out as lines of its own: `redraw`,
 * `card <change>`, `backup <document>`, `restore`. See PanelProcess in
 * test_room_grid.py. */

#include "media_controller_grid.h"

#include <iostream>
#include <memory>

namespace esphome {
static PreferenceStore flash;
PreferenceStore *host_flash = &flash;
static ESPPreferences preferences;
ESPPreferences *global_preferences = &preferences;
}  // namespace esphome

using namespace esphome;
using media_controller_grid::MediaControllerGrid;

static web_server_base::WebServerBase base;
static std::unique_ptr<MediaControllerGrid> grid;

/* A main loop that does nothing until it is told to, for what happens when the
 * panel is turned between a request and the work it left behind. */
static bool holding_loop = false;

static void boot() {
  grid = std::make_unique<MediaControllerGrid>(&base);
#ifdef HOST_PORTRAIT
  grid->set_grid(HOST_COLUMNS, HOST_ROWS);
  grid->set_portrait_grid(HOST_PORTRAIT);
  grid->set_cell(HOST_CELL);
  grid->set_text_sizes(20, 38, 46);
#endif
  grid->add_skin("classic");
  grid->add_skin("minimal_ring");
  grid->add_skin("cover_card");
  grid->setup();
}

static void listen() {
  grid->set_redraw_listener([]() { std::cout << "redraw\n"; });
  grid->set_backup_writer([](std::string document) { std::cout << "backup " << document << "\n"; });
  grid->set_restore_requester([]() { std::cout << "restore\n"; });
  grid->set_skin_writer([](std::string skin) { grid->set_skin(skin); });
  grid->set_card_writer([](std::string change) {
    std::cout << "card " << change << "\n";
    grid->card_write_finished(true, "");
  });
}

static void http(http_method method, const std::string &rest) {
  const size_t space = rest.find(' ');
  AsyncWebServerRequest request(method, rest.substr(0, space));
  std::string body = space == std::string::npos ? std::string() : rest.substr(space + 1);
  if (!grid->canHandle(&request)) {
    std::cout << "404 {}\n";
    return;
  }
  if (method == HTTP_POST) {
    grid->handleBody(&request, reinterpret_cast<uint8_t *>(&body[0]), body.size(), 0, body.size());
  }
  grid->handleRequest(&request);
  std::cout << request.answer.code << " " << request.answer.body << "\n";
}

int main() {
  boot();
  std::string line;
  while (std::getline(std::cin, line)) {
    if (!line.empty() && line.back() == '\r')
      line.pop_back();
    const size_t space = line.find(' ');
    const std::string command = line.substr(0, space);
    const std::string rest = space == std::string::npos ? std::string() : line.substr(space + 1);

    if (command == "boot") {
      boot();
    } else if (command == "listen") {
      listen();
    } else if (command == "registry") {
      std::cout << (grid->ingest_entities(rest) ? "changed\n" : "unchanged\n");
    } else if (command == "catalog") {
      grid->ingest_icon_catalog(rest);
    } else if (command == "skin") {
      grid->set_skin(rest);
      grid->set_skin_writable(true);
    } else if (command == "get") {
      http(HTTP_GET, rest);
    } else if (command == "post") {
      http(HTTP_POST, rest);
    } else if (command == "restored") {
      grid->restore_finished(true, rest, "");
#ifdef HOST_PORTRAIT
    } else if (command == "turn") {
      std::cout << (grid->set_portrait(rest == "portrait") ? "changed\n" : "unchanged\n");
#endif
    } else if (command == "hold") {
      holding_loop = rest == "on";
    } else if (command == "flash") {
      for (const auto &entry : *host_flash) {
        printf("%08x ", static_cast<unsigned>(entry.first));
        for (uint8_t byte : entry.second)
          printf("%02x", byte);
        printf("\n");
      }
      fflush(stdout);
    }
    if (!holding_loop)
      grid->run_deferred();
    std::cout << "done" << std::endl;
  }
  return 0;
}
