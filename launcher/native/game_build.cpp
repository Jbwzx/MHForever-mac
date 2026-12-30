#include "game_build.hpp"

#include "install/data_dir.hpp"
#include "platform.hpp"

#include <chrono>
#include <cstdlib>
#include <fstream>
#include <system_error>
#include <thread>

namespace mhf::launcher::game_build {

namespace fs = std::filesystem;

namespace {

std::string first_line(const fs::path &file) {
    std::ifstream in(file);
    std::string line;
    std::getline(in, line);
    return line;
}

// Apple's compiler and Python come with the Command Line Tools (or Xcode). Without them /usr/bin/python3 only offers to
// install them, so they are looked for first.
std::string missing_tools([[maybe_unused]] const fs::path &log) {
#if defined(__APPLE__)
    std::string error;
    const auto runs = [&](const std::vector<std::string> &args) {
        auto process = platform::Process::start("/usr/bin/xcrun", args, "/", log, error);
        return process && process->wait() == 0;
    };
    // Not run, only found: `xcode-select -p` first, since xcrun would open the installer itself.
    auto selected = platform::Process::start("/usr/bin/xcode-select", {"-p"}, "/", log, error);
    if (!selected || selected->wait() != 0) {
        if (auto install = platform::Process::start("/usr/bin/xcode-select", {"--install"}, "/", log, error)) install->wait();
        return "The game is made on your Mac from your own copy, which needs Apple's free Command Line Tools. macOS is "
               "offering to install them now. When it has finished, press Play.\n\n"
               "If no window appeared, run this in Terminal: xcode-select --install";
    }
    if (!runs({"clang++", "--version"}) || !runs({"python3", "--version"})) {
        return "Apple's developer tools are installed but do not run yet. If you have Xcode, open it once and accept its "
               "license, then press Play.\n\n" + first_line(log);
    }
#endif
    return {};
}

} // namespace

std::string kit_id(const fs::path &programs, const std::string &disc_id) {
    return first_line(programs / "gamekit" / "discs" / disc_id);
}

fs::path program_dir(const fs::path &data_dir, const std::string &disc_id) { return install::game_dir(data_dir, disc_id) / "program"; }

bool is_current(const fs::path &programs, const fs::path &data_dir, const std::string &disc_id, const std::string &program) {
    const fs::path dir = program_dir(data_dir, disc_id);
    const std::string kit = kit_id(programs, disc_id);
    std::error_code ec;
    return !kit.empty() && fs::is_regular_file(dir / program, ec) && first_line(dir / "kit") == kit;
}

std::string build(const fs::path &programs, const fs::path &data_dir, const std::string &disc_id, const std::string &program,
                  const fs::path &image, const fs::path &executable, const Progress &progress) {
    const auto report = [&](double done) {
        if (progress.report) progress.report("building", done);
    };
    report(0);
    const fs::path game = install::game_dir(data_dir, disc_id);
    const fs::path log = game / "build.log", state = game / "build.progress";
    std::error_code ec;
    fs::create_directories(game, ec);
    if (std::string error = missing_tools(log); !error.empty()) return error;
    fs::remove(state, ec);
    std::string error;
    // -I and -B: nothing of the player's own Python setup, and nothing written into the app.
    auto process = platform::Process::start(
        "/usr/bin/python3",
        {"-I", "-B", platform::to_utf8(programs / "gamekit" / "build_game.py"), "--disc", disc_id, "--program", program, "--iso",
         platform::to_utf8(image), "--exe", platform::to_utf8(executable), "--out", platform::to_utf8(program_dir(data_dir, disc_id)),
         "--progress", platform::to_utf8(state)},
        game, log, error);
    if (!process) return error;
    std::optional<int> code;
    while (!(code = process->poll())) {
        std::this_thread::sleep_for(std::chrono::milliseconds(150));
        if (const std::string done = first_line(state); !done.empty()) report(std::strtod(done.c_str(), nullptr));
    }
    fs::remove(state, ec);
    if (*code == 0 && is_current(programs, data_dir, disc_id, program)) {
        report(1);
        return {};
    }
    // The script's last line says why.
    std::ifstream in(log);
    std::string line, last;
    while (std::getline(in, line)) {
        if (!line.empty()) last = line;
    }
    return "The game could not be made from your copy.\n\n" + last + "\n\nThe full log is " + platform::to_utf8(log);
}

} // namespace mhf::launcher::game_build
