// The launcher's window services on macOS (platform.hpp): the file dialogs, the clipboard, the menu bar and the error
// message, in AppKit. The rest (processes, paths) is platform.cpp's POSIX part. MHForever-cli does without this file: it
// is built with MHF_NO_GTK, as on Linux, and has no dialogs. Built with ARC.

#include "platform.hpp"

#include <cstdio>
#include <functional>

#import <AppKit/AppKit.h>
#import <UniformTypeIdentifiers/UniformTypeIdentifiers.h>

// The application icon, embedded by launcher/embed.cmake from assets/branding/icon-256.png.
extern const unsigned char kAppIconPng[];
extern const std::size_t kAppIconPngSize;

namespace mhf::launcher::platform {

namespace fs = std::filesystem;

namespace {

NSString *text(const std::string &utf8) {
    NSString *s = [[NSString alloc] initWithBytes:utf8.data() length:utf8.size() encoding:NSUTF8StringEncoding];
    return s != nil ? s : @"";
}

// The extensions of "*.iso"-like patterns as content types. Empty (every file) when a pattern is not an extension.
NSArray<UTType *> *content_types(const std::vector<std::string> &patterns) {
    NSMutableArray<UTType *> *types = [NSMutableArray array];
    for (const std::string &p : patterns) {
        if (p.size() < 3 || p.compare(0, 2, "*.") != 0) return @[];
        UTType *type = [UTType typeWithFilenameExtension:text(p.substr(2))];
        if (type == nil) return @[];
        if (![types containsObject:type]) [types addObject:type];
    }
    return types;
}

// Shows a panel and gives what was chosen. The title goes in the message: an open panel has no title bar.
std::optional<fs::path> choose(NSSavePanel *panel, void *parent, const std::string &title) {
    panel.message = text(title);
    const NSModalResponse answer = [panel runModal];
    if (parent != nullptr) [(__bridge NSWindow *)parent makeKeyAndOrderFront:nil];
    if (answer != NSModalResponseOK || panel.URL == nil || !panel.URL.isFileURL) return std::nullopt;
    return fs::path(panel.URL.fileSystemRepresentation);
}

NSMenuItem *add(NSMenu *menu, NSString *title, SEL action, NSString *key,
                NSEventModifierFlags modifiers = NSEventModifierFlagCommand) {
    NSMenuItem *item = [menu addItemWithTitle:title action:action keyEquivalent:key];
    item.keyEquivalentModifierMask = modifiers;
    return item;
}

NSMenu *submenu(NSMenu *bar, NSString *title) {
    NSMenuItem *item = [bar addItemWithTitle:title action:nil keyEquivalent:@""];
    NSMenu *menu = [[NSMenu alloc] initWithTitle:title];
    item.submenu = menu;
    return menu;
}

// macOS sends Cmd+C, Cmd+V, Cmd+W and Cmd+Q through the menu bar: without one they do nothing in the page.
void make_menu_bar() {
    NSMenu *bar = [[NSMenu alloc] init];
    NSMenu *app = submenu(bar, @"MHForever");
    add(app, @"Hide MHForever", @selector(hide:), @"h");
    add(app, @"Hide Others", @selector(hideOtherApplications:), @"h", NSEventModifierFlagCommand | NSEventModifierFlagOption);
    [app addItem:[NSMenuItem separatorItem]];
    // Closing the window is how the launcher ends in order (webview_run returns); terminate: would exit at once.
    add(app, @"Quit MHForever", @selector(performClose:), @"q");
    NSMenu *edit = submenu(bar, @"Edit");
    add(edit, @"Undo", @selector(undo:), @"z");
    add(edit, @"Redo", @selector(redo:), @"z", NSEventModifierFlagCommand | NSEventModifierFlagShift);
    [edit addItem:[NSMenuItem separatorItem]];
    add(edit, @"Cut", @selector(cut:), @"x");
    add(edit, @"Copy", @selector(copy:), @"c");
    add(edit, @"Paste", @selector(paste:), @"v");
    add(edit, @"Select All", @selector(selectAll:), @"a");
    NSMenu *window = submenu(bar, @"Window");
    add(window, @"Minimize", @selector(performMiniaturize:), @"m");
    add(window, @"Close", @selector(performClose:), @"w");
    add(window, @"Enter Full Screen", @selector(toggleFullScreen:), @"f", NSEventModifierFlagCommand | NSEventModifierFlagControl);
    NSApp.mainMenu = bar;
    NSApp.windowsMenu = window;
}

} // namespace

std::optional<fs::path> open_file(void *parent, const std::string &title, const std::string &,
                                  const std::vector<std::string> &patterns) {
    @autoreleasepool {
        NSOpenPanel *panel = [NSOpenPanel openPanel];
        panel.canChooseFiles = YES;
        panel.canChooseDirectories = NO;
        panel.allowedContentTypes = content_types(patterns);
        return choose(panel, parent, title);
    }
}

std::optional<fs::path> open_folder(void *parent, const std::string &title) {
    @autoreleasepool {
        NSOpenPanel *panel = [NSOpenPanel openPanel];
        panel.canChooseFiles = NO;
        panel.canChooseDirectories = YES;
        panel.canCreateDirectories = YES;
        panel.prompt = @"Choose";
        return choose(panel, parent, title);
    }
}

std::optional<fs::path> save_file(void *parent, const std::string &title, const std::string &default_name) {
    @autoreleasepool {
        NSSavePanel *panel = [NSSavePanel savePanel];
        panel.nameFieldStringValue = text(default_name);
        return choose(panel, parent, title);
    }
}

bool copy_to_clipboard(void *, const std::string &utf8) {
    @autoreleasepool {
        NSPasteboard *board = NSPasteboard.generalPasteboard;
        [board clearContents];
        return [board setString:text(utf8) forType:NSPasteboardTypeString];
    }
}

void style_window(void *window) {
    @autoreleasepool {
        make_menu_bar();
        // A bundle has its own icon; a program run from a build folder has none.
        if (NSBundle.mainBundle.bundleIdentifier == nil) {
            NSData *png = [NSData dataWithBytes:kAppIconPng length:kAppIconPngSize];
            if (NSImage *icon = [[NSImage alloc] initWithData:png]) NSApp.applicationIconImage = icon;
        }
        if (window == nullptr) return;
        NSWindow *w = (__bridge NSWindow *)window;
        // The page is dark: the title bar too, and the ground colour shows until the page is drawn (no white flash).
        w.appearance = [NSAppearance appearanceNamed:NSAppearanceNameDarkAqua];
        w.backgroundColor = [NSColor colorWithSRGBRed:0x0B / 255.0 green:0x0C / 255.0 blue:0x10 / 255.0 alpha:1.0];
        w.collectionBehavior |= NSWindowCollectionBehaviorFullScreenPrimary;
        [w center];
    }
}

void before_quit(std::function<void()> work) {
    [NSNotificationCenter.defaultCenter addObserverForName:NSApplicationWillTerminateNotification
                                                    object:nil
                                                     queue:nil
                                                usingBlock:^(NSNotification *) { work(); }];
}

void show_window(void *window, bool shown) {
    if (window == nullptr) return;
    NSWindow *w = (__bridge NSWindow *)window;
    if (shown) [w makeKeyAndOrderFront:nil];
    else [w orderOut:nil];
}

void show_error(const std::string &title, const std::string &message) {
    std::fprintf(stderr, "%s: %s\n", title.c_str(), message.c_str());
    @autoreleasepool {
        [NSApplication sharedApplication];
        NSAlert *alert = [[NSAlert alloc] init];
        alert.alertStyle = NSAlertStyleCritical;
        alert.messageText = text(title);
        alert.informativeText = text(message);
        [alert runModal];
    }
}

} // namespace mhf::launcher::platform
