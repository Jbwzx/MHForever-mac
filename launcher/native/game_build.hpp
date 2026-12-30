#pragma once

#include "launcher.hpp"

#include <filesystem>
#include <string>

// A release without any game's code (the Mac one): it carries a "game kit" instead (scripts/release_macos.py), with
// which the player's own copy is recompiled and compiled on their machine, once per copy and release. Releases that
// carry the games' programs have no kit, and nothing here acts.
namespace mhf::launcher::game_build {

// What the kit beside the launcher (<programs>/gamekit) builds `disc_id` with: its id, empty when it cannot.
std::string kit_id(const std::filesystem::path &programs, const std::string &disc_id);

// The folder the program is built into, with its fonts, and whether this kit made what is there.
std::filesystem::path program_dir(const std::filesystem::path &data_dir, const std::string &disc_id);
bool is_current(const std::filesystem::path &programs, const std::filesystem::path &data_dir, const std::string &disc_id,
                const std::string &program);

// Builds it: a minute or so, with "building" reported from 0 to 1. An error message, else empty.
std::string build(const std::filesystem::path &programs, const std::filesystem::path &data_dir, const std::string &disc_id,
                  const std::string &program, const std::filesystem::path &image, const std::filesystem::path &executable,
                  const Progress &progress);

} // namespace mhf::launcher::game_build
