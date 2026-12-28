"""
The launcher's own game console.

A small Lua mod (LUA_MOD, below) runs inside the game: it switches on the
engine's console, runs the commands sent from the launcher and sends back what
they print. It runs on UE4SS (MIT license, github.com/UE4SS-RE/RE-UE4SS):

- normally the launcher keeps its own copy, outside the game, and injects it;
- if the game already has UE4SS installed, that one is used and only our mod
  folder is added to it, and removed again when the game closes.

Launcher and mod talk through two text files in the mod's folder.
"""
import hashlib
import io
import os
import re
import shutil
import subprocess
import sys
import urllib.request
import zipfile

import config
from config import log, read_json, write_json

UE4SS_VERSION = "4.0.0"
UE4SS_SIZE = 8758673
UE4SS_SHA256 = "251ad0d1381a241750e036f5918cbf2b5d7ec58ebc608cb2dd09d459d0c81e45"
UE4SS_URL = "https://api.github.com/repos/UE4SS-RE/RE-UE4SS/releases/assets/737650298"

UE4SS_DIR = os.path.join(config.BASE_DIR, "console", "ue4ss-" + UE4SS_VERSION)
STATE_FILE = os.path.join(config.BASE_DIR, "console", "state.json")
MOD_NAME = "UE4ModLauncherConsole"
CONSOLE_KEYS = ["F10", "F1", "F2", "F9", "Insert", "Tilde"]

LUA_MOD = r'''-- UE4 Mod Launcher: in-game console. Written by the launcher; edits are lost.
local settings = require("launcher_settings")
local source = debug.getinfo(1, "S").source:gsub("^@", "")
local folder = source:match("^(.*)[\\/]Scripts[\\/][^\\/]*$")
local IN, OUT = folder .. "\\in.txt", folder .. "\\out.txt"

local function send(kind, text)
    local f = io.open(OUT, "ab")
    if not f then return end
    for line in (tostring(text) .. "\n"):gmatch("(.-)\r?\n") do
        f:write(kind, "\t", line, "\n")
    end
    f:close()
end

local function valid(object)
    local ok, result = pcall(function() return object ~= nil and object:IsValid() end)
    return ok and result
end

-- ---- engine objects --------------------------------------------------------
local player, next_search = nil, 0
local function find_player()
    if valid(player) then return player end
    player = nil
    if os.clock() < next_search then return nil end   -- searching is slow
    next_search = os.clock() + 1
    for _, pc in pairs(FindAllOf("PlayerController") or {}) do
        local ok, local_player = pcall(function() return pc.Player end)
        if valid(pc) and ok and valid(local_player) then
            player = pc
            return pc
        end
    end
end

local engine
local function enable_console()
    if not valid(engine) then engine = FindFirstOf("GameEngine") end
    if not valid(engine) then return false end
    local viewport = engine.GameViewport
    if not valid(viewport) then return false end
    if not valid(viewport.ViewportConsole) then
        local class = StaticFindObject("/Script/Engine.Console")
        if not valid(class) then return false end
        local console = StaticConstructObject(class, viewport)
        if not valid(console) then return false end
        viewport.ViewportConsole = console
    end
    local input = StaticFindObject("/Script/Engine.Default__InputSettings")
    if valid(input) then
        local key, keys, present = FName(settings.key), input.ConsoleKeys, false
        for i = 1, #keys do
            if keys[i].KeyName:ToString() == settings.key then present = true end
        end
        if not present then keys[#keys + 1].KeyName = key end
    end
    return true
end

local function enable_cheats(pc)
    if valid(pc.CheatManager) then return end
    local class = pc.CheatClass
    if not valid(class) then class = StaticFindObject("/Script/Engine.CheatManager") end
    local cheats = StaticConstructObject(class, pc)
    if valid(cheats) then pc.CheatManager = cheats end
end

local function run(pc, command)
    send("cmd", command)
    local library = StaticFindObject("/Script/Engine.Default__KismetSystemLibrary")
    library:ExecuteConsoleCommand(pc, command, pc)
    -- The engine does not hand back what a command prints, but the value of a
    -- variable (r.ScreenPercentage, t.MaxFPS...) can be read.
    local name = command:match("^([%a][%w_]*%.[%w_%.]+)")
    if name then
        local ok, value = pcall(function() return library:GetConsoleVariableFloatValue(name) end)
        if ok and type(value) == "number" then
            send("value", name .. "\t" .. string.format("%.6g", value))
        end
    end
end

local function try_run(pc, command)
    local ok, err = pcall(run, pc, command)
    if not ok then send("err", err) end
end

-- ---- main loop -------------------------------------------------------------
local position, console_ready, announced, cheats_for = 0, false, false, nil

local function tick()
    if not console_ready then
        local ok, result = pcall(enable_console)
        if not ok then
            send("err", result)
            console_ready = true          -- don't repeat the same error forever
        elseif result then
            console_ready = true
            send("info", "console")
        end
    end

    local pc = find_player()
    if not pc then return end
    if cheats_for ~= pc then
        cheats_for = pc
        pcall(enable_cheats, pc)
    end
    if not announced then
        announced = true
        send("info", "ready")
        for _, command in ipairs(settings.startup) do try_run(pc, command) end
    end

    local f = io.open(IN, "rb")
    if not f then return end
    f:seek("set", position)
    local data = f:read("a") or ""
    f:close()
    local complete = data:match("^(.*)\n")   -- leave a half-written line for later
    if not complete then return end
    position = position + #complete + 1
    for command in (complete .. "\n"):gmatch("(.-)\r?\n") do
        if command ~= "" then try_run(pc, command) end
    end
end

send("info", "loaded")
if LoopInGameThreadWithDelay then
    LoopInGameThreadWithDelay(150, function() pcall(tick) end)
else
    LoopAsync(150, function()
        ExecuteInGameThread(function() pcall(tick) end)
        return false
    end)
end
'''


def _lua_string(text):
    """`text` as a Lua string literal, whatever characters it has."""
    return '"' + "".join(
        chr(b) if 32 <= b < 127 and b not in b'"\\' else f"\\{b:03d}"
        for b in text.encode("utf-8")) + '"'


def clean_command(text):
    return re.sub(r"[\x00-\x1f\x7f]+", " ", text).strip()


# ---------------- the launcher's own copy of UE4SS ----------------

def own_dll():
    """Path of our UE4SS.dll, or None if it has not been downloaded yet."""
    path = os.path.join(UE4SS_DIR, "UE4SS.dll")
    return path if os.path.isfile(path) else None


def _fetch():
    headers = {"Accept": "application/octet-stream", "User-Agent": config.APP_NAME}
    try:
        with urllib.request.urlopen(urllib.request.Request(UE4SS_URL, headers=headers), timeout=30) as r:
            return r.read(UE4SS_SIZE + 1)
    except OSError as e:
        # Python can trip over an expired certificate in the Windows store
        # that Windows itself ignores: let Windows' own curl try.
        curl = os.path.join(os.environ.get("SystemRoot", ""), "System32", "curl.exe")
        if sys.platform != "win32" or not os.path.isfile(curl):
            raise
        log.warning("Download failed (%s), trying curl", e)
        done = subprocess.run(
            [curl, "-sSfL", "--proto", "=https", "--max-time", "300", "-H", "Accept: application/octet-stream", UE4SS_URL],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW)
        if done.returncode:
            raise OSError(done.stderr.decode(errors="replace").strip() or str(e))
        return done.stdout


def download_ue4ss():
    """Downloads and prepares our copy. Raises OSError."""
    data = _fetch()
    if hashlib.sha256(data).hexdigest() != UE4SS_SHA256:
        raise OSError("SHA-256 mismatch")
    install_ue4ss(data)


def install_ue4ss(data):
    tmp = UE4SS_DIR + ".tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        z.extractall(tmp)           # (extractall never writes outside `tmp`)
    root = os.path.join(tmp, "ue4ss")
    if not os.path.isfile(os.path.join(root, "UE4SS.dll")):
        shutil.rmtree(tmp, ignore_errors=True)
        raise OSError("UE4SS.dll not found")
    # Only our mod: UE4SS' sample mods and key shortcuts are not needed.
    mods = os.path.join(root, "Mods")
    for name in os.listdir(mods):
        path = os.path.join(mods, name)
        if name != "shared":
            shutil.rmtree(path) if os.path.isdir(path) else os.remove(path)
    with open(os.path.join(mods, "mods.txt"), "w") as f:
        f.write("; Managed by UE4 Mod Launcher\n")
    shutil.rmtree(UE4SS_DIR, ignore_errors=True)
    os.replace(root, UE4SS_DIR)
    shutil.rmtree(tmp, ignore_errors=True)
    log.info("UE4SS %s installed", UE4SS_VERSION)


def installed_in_game(win64):
    """Mods folder of a UE4SS that the game loads by itself, or None."""
    names = {n.lower() for n in os.listdir(win64)} if os.path.isdir(win64) else set()
    if not names & {"dwmapi.dll", "xinput1_3.dll"}:
        return None
    for root in (os.path.join(win64, "ue4ss"), win64):
        if os.path.isfile(os.path.join(root, "UE4SS.dll")) and os.path.isdir(os.path.join(root, "Mods")):
            return os.path.join(root, "Mods")
    return None


# ---------------- one game session ----------------

class Session:
    """Console of one launch: prepare() -> send()/read() -> close()."""

    def __init__(self, win64, key="F10", startup=()):
        mods = installed_in_game(win64)
        self.dll = None if mods else own_dll()     # what to inject, if anything
        if not mods and not self.dll:
            raise FileNotFoundError("console_missing")
        self.folder = os.path.join(mods or os.path.join(UE4SS_DIR, "Mods"), MOD_NAME)
        self._in = os.path.join(self.folder, "in.txt")
        self._out = os.path.join(self.folder, "out.txt")
        self._read_pos = 0
        self._partial = b""
        self.key = key if key in CONSOLE_KEYS else CONSOLE_KEYS[0]
        self.startup = [c for c in map(clean_command, startup) if c]

    def prepare(self):
        """Raises OSError."""
        os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
        write_json(STATE_FILE, {"folder": self.folder})
        shutil.rmtree(self.folder, ignore_errors=True)
        scripts = os.path.join(self.folder, "Scripts")
        os.makedirs(scripts)
        for path, text in (
            (os.path.join(scripts, "main.lua"), LUA_MOD),
            (os.path.join(scripts, "launcher_settings.lua"),
             "return { key = %s, startup = { %s } }\n" % (
                 _lua_string(self.key), ", ".join(map(_lua_string, self.startup)))),
            (os.path.join(self.folder, "enabled.txt"), ""),   # loads it without touching mods.txt
            (self._in, ""), (self._out, ""),
        ):
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)

    def send(self, command):
        command = clean_command(command)
        if command:
            with open(self._in, "ab") as f:
                f.write(command.encode("utf-8") + b"\n")

    def read(self):
        """New messages from the game: [(kind, text)]."""
        try:
            with open(self._out, "rb") as f:
                f.seek(self._read_pos)
                data = f.read()
        except OSError:
            return []
        self._read_pos += len(data)
        *lines, self._partial = (self._partial + data).split(b"\n")
        return [tuple(line.decode("utf-8", "replace").split("\t", 1)) for line in lines if b"\t" in line]

    def close(self):
        cleanup()


def cleanup():
    """Removes our mod from wherever the last session left it."""
    folder = read_json(STATE_FILE).get("folder")
    if not isinstance(folder, str) or os.path.basename(folder) != MOD_NAME:
        return
    for _ in range(3):
        shutil.rmtree(folder, ignore_errors=True)
        if not os.path.exists(folder):
            try:
                os.remove(STATE_FILE)
            except OSError:
                pass
            return
    log.warning("Console mod still in use: %s", folder)   # retried next time
