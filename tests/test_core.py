"""Run with:  python -m unittest discover -s tests -v"""
import io
import os
import shutil
import string
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from unittest import mock

# Never touch the real user data: point AppData at a temp folder BEFORE
# config.py is imported.
_TMP = tempfile.mkdtemp(prefix="ue4ml_test_")
os.environ["LOCALAPPDATA"] = os.environ["XDG_DATA_HOME"] = os.environ["HOME"] = _TMP
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config  # noqa: E402
import core    # noqa: E402
import game_console  # noqa: E402
import updater  # noqa: E402
from core import ModLogic, BACKUP_SUFFIX  # noqa: E402


def tearDownModule():
    for h in config.log.handlers:
        h.close()
    shutil.rmtree(_TMP, ignore_errors=True)


def write(path, text="x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    return path


def read(path):
    with open(path) as f:
        return f.read()


class Base(unittest.TestCase):
    def setUp(self):
        self.assertTrue(config.BASE_DIR.startswith(_TMP))
        config.apply_data_dir(config.BASE_DIR)
        for name in os.listdir(config.BASE_DIR):
            p = os.path.join(config.BASE_DIR, name)
            if os.path.isdir(p):
                shutil.rmtree(p)
            elif not name.endswith(".log"):
                os.remove(p)
        ModLogic.ensure_directories()
        self.dir = tempfile.mkdtemp(dir=_TMP)
        self.project = os.path.join(self.dir, "Game", "Proj")
        self.paks = os.path.join(self.project, "Content", "Paks")
        self.game_mods = os.path.join(self.paks, "~mods")
        self.exe = write(os.path.join(self.project, "Binaries", "Win64", "Game.exe"))
        os.makedirs(self.paks)
        ModLogic.create_profile("P")
        self.mods = ModLogic.get_profile_paths("P")["mods_dir"]
        ModLogic.update_profile_config("P", exe_path=self.exe, paks_path=self.paks)
        for const, value in (("STUB_GRACE_SECONDS", 0), ("POLL_SECONDS", 0)):
            p = mock.patch.object(core, const, value)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(core.time, "sleep")   # no waiting in retries
        p.start()
        self.addCleanup(p.stop)

    def play(self, during=None, **kwargs):
        """Launch with a fake game; `during` runs while it is 'open'."""
        class Proc:
            def poll(self):
                return 0

        def start(path):
            if during:
                during(path)
            return Proc()
        with mock.patch.object(ModLogic, "_start_program", start), \
                mock.patch.object(ModLogic, "_game_is_running", return_value=False):
            return ModLogic.launch_game("P", **kwargs)


class LaunchTests(Base):
    def test_round_trip(self):
        for f in ("a.pak", "a.utoc", "a.ucas", "B.PAK", "off.pak", "notes.txt"):
            write(os.path.join(self.mods, f))
        ModLogic.update_profile_config("P", disabled_mods=["off.pak"])
        seen = []
        r = self.play(lambda _: seen.extend(sorted(os.listdir(self.game_mods))))
        self.assertTrue(r["success"], r)
        self.assertEqual(seen, ["B.PAK", "a.pak", "a.ucas", "a.utoc"])
        self.assertEqual(os.listdir(self.game_mods), [])
        self.assertEqual(len(os.listdir(self.mods)), 6)
        self.assertFalse(os.path.exists(config.STATE_FILE))

    def test_users_own_mods_are_not_taken(self):
        write(os.path.join(self.game_mods, "mine.pak"), "mine")
        write(os.path.join(self.mods, "a.pak"))
        self.play()
        self.assertEqual(os.listdir(self.game_mods), ["mine.pak"])
        self.assertEqual(os.listdir(self.mods), ["a.pak"])

    def test_same_name_in_game_folder_is_preserved(self):
        write(os.path.join(self.game_mods, "a.pak"), "users")
        write(os.path.join(self.mods, "a.pak"), "profile")
        seen = []
        self.play(lambda _: seen.append(read(os.path.join(self.game_mods, "a.pak"))))
        self.assertEqual(seen, ["profile"])
        self.assertEqual(read(os.path.join(self.game_mods, "a.pak")), "users")
        self.assertEqual(read(os.path.join(self.mods, "a.pak")), "profile")
        self.assertEqual(os.listdir(self.game_mods), ["a.pak"])

    def test_failed_launch_restores(self):
        write(os.path.join(self.mods, "a.pak"))

        def boom(_):
            raise OSError("nope")
        r = self.play(boom)
        self.assertFalse(r["success"])
        self.assertIn("nope", r["error"])
        self.assertEqual(os.listdir(self.mods), ["a.pak"])

    def test_locked_mod_stays_recorded_and_is_recovered_later(self):
        write(os.path.join(self.mods, "a.pak"))
        real = ModLogic._move_atomic

        def locked(src, dst):
            if src.startswith(self.game_mods):
                raise PermissionError("in use")
            real(src, dst)
        with mock.patch.object(ModLogic, "_move_atomic", locked):
            r = self.play()
            self.assertEqual([f for f, _ in r["failed_out"]], ["a.pak"])
            self.assertTrue(os.path.exists(config.STATE_FILE))
            # Launching again must not forget about it.
            self.assertEqual(self.play()["error"], "pending_state")
            self.assertFalse(ModLogic.reset_appdata_keep_mods()["success"])
        rec = ModLogic.recover_pending_state()
        self.assertEqual(rec["recovered"], ["a.pak"])
        self.assertEqual(os.listdir(self.mods), ["a.pak"])
        self.assertFalse(os.path.exists(config.STATE_FILE))

    def test_crash_at_any_point_of_the_deployment(self):
        """Die after every single file operation: nothing may be lost."""
        class Crash(BaseException):
            pass
        for crash_at in range(1, 12):
            with self.subTest(crash_at=crash_at):
                self.setUp()
                write(os.path.join(self.game_mods, "a.pak"), "users")
                write(os.path.join(self.mods, "a.pak"), "profile")
                write(os.path.join(self.mods, "b.pak"), "b")
                count = 0

                def step(fn):
                    def wrapped(*a, **k):
                        nonlocal count
                        count += 1
                        if count == crash_at:
                            raise Crash()
                        return fn(*a, **k)
                    return wrapped
                with mock.patch.object(os, "replace", step(os.replace)), \
                        mock.patch.object(os, "rename", step(os.rename)), \
                        mock.patch.object(os, "remove", step(os.remove)):
                    try:
                        self.play()
                    except Crash:
                        pass
                ModLogic.recover_pending_state()
                self.assertEqual(read(os.path.join(self.mods, "a.pak")), "profile")
                self.assertEqual(read(os.path.join(self.mods, "b.pak")), "b")
                self.assertEqual(read(os.path.join(self.game_mods, "a.pak")), "users")
                self.assertEqual(os.listdir(self.game_mods), ["a.pak"])

    def test_move_between_drives(self):
        src, dst = write(os.path.join(self.dir, "s.pak"), "data"), os.path.join(self.dir, "d.pak")
        real, calls = os.replace, []

        def other_drive(a, b):
            calls.append(a)
            if len(calls) == 1:
                raise OSError(core.errno.EXDEV, "cross-device")
            real(a, b)
        with mock.patch.object(os, "replace", other_drive):
            ModLogic._move_atomic(src, dst)
        self.assertEqual(read(dst), "data")
        self.assertFalse(os.path.exists(src))

    def test_state_from_older_versions(self):
        write(os.path.join(self.game_mods, "a.pak"))
        config.write_json(config.STATE_FILE, {
            "profile": "P", "mods_dir": self.mods,
            "game_mods_folder": self.game_mods, "files": ["a.pak"]})
        self.assertEqual(ModLogic.recover_pending_state()["recovered"], ["a.pak"])
        self.assertEqual(os.listdir(self.mods), ["a.pak"])

    def test_corrupt_state_and_config(self):
        write(config.STATE_FILE, "{oops")
        self.assertEqual(ModLogic.recover_pending_state()["recovered"], [])
        self.assertFalse(os.path.exists(config.STATE_FILE))
        write(ModLogic.get_profile_paths("P")["cfg_file"], "[]")
        self.assertEqual(self.play()["error"], "missing_paths")

    def test_uuu_program(self):
        client = write(os.path.join(self.dir, "uuu", "UuuClient.exe"))
        ModLogic.update_profile_config("P", use_uuu=True, uuu_dll_path=client)   # as saved by V1.7
        started = []
        self.assertIsNone(self.play(started.append)["warning"])
        self.assertEqual(started, [self.exe, client])
        ModLogic.update_profile_config("P", console="off")
        started.clear()
        self.play(started.append)
        self.assertEqual(started, [self.exe])


@unittest.skipUnless(core.HAS_PSUTIL, "needs psutil")
class ConsoleTests(Base):
    def setUp(self):
        super().setUp()
        self.win64 = os.path.dirname(self.exe)

    def launch(self, inject=None, **cfg):
        """Returns (result, events, injected dlls)."""
        ModLogic.update_profile_config("P", **cfg)
        events, injected, threads = [], [], []

        def fake_inject(pid, dll):
            injected.append(dll)
            if inject:
                raise inject

        def wait_game(*_a, **_k):
            for t in threading.enumerate():
                if t.name.startswith("inject"):
                    t.join(5)
        with mock.patch.object(core.injector, "inject", fake_inject), \
                mock.patch.object(core.injector, "wait_for_game", lambda *a: 1234), \
                mock.patch.object(ModLogic, "_wait_for_game", wait_game), \
                mock.patch.object(ModLogic, "_start_program", lambda p: None):
            result = ModLogic.launch_game("P", on_event=lambda k, v: events.append((k, v)))
        return result, events, injected

    def install_fake_ue4ss(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for name in ("dwmapi.dll", "ue4ss/UE4SS.dll", "ue4ss/UE4SS-settings.ini", "ue4ss/Mods/mods.txt",
                         "ue4ss/Mods/Keybinds/Scripts/main.lua", "ue4ss/Mods/shared/UEHelpers/UEHelpers.lua"):
                z.writestr(name, name)
        game_console.install_ue4ss(buf.getvalue())

    def test_own_console_is_injected_and_cleaned(self):
        self.assertTrue(ModLogic.console_needs_download(self.exe, self.paks))
        self.install_fake_ue4ss()
        self.assertFalse(ModLogic.console_needs_download(self.exe, self.paks))
        self.assertEqual(sorted(os.listdir(os.path.join(game_console.UE4SS_DIR, "Mods"))), ["mods.txt", "shared"])
        result, events, injected = self.launch(console="own")
        self.assertIsNone(result["warning"])
        self.assertEqual(injected, [game_console.own_dll()])
        self.assertFalse(os.path.exists(dict(events)["console"].folder))
        self.assertEqual(os.listdir(self.win64), ["Game.exe"])     # nothing left in the game

    def test_existing_ue4ss_is_reused(self):
        write(os.path.join(self.win64, "dwmapi.dll"))
        write(os.path.join(self.win64, "ue4ss", "UE4SS.dll"))
        write(os.path.join(self.win64, "ue4ss", "Mods", "Mine", "enabled.txt"))
        result, events, injected = self.launch(console="own")
        self.assertIsNone(result["warning"])
        self.assertEqual(injected, [])
        self.assertTrue(dict(events)["console"].folder.startswith(self.win64))
        self.assertEqual(os.listdir(os.path.join(self.win64, "ue4ss", "Mods")), ["Mine"])

    def test_messages(self):
        self.install_fake_ue4ss()
        s = game_console.Session(self.win64, "nope", [' say "ñ"\n', ""])
        self.assertEqual(s.key, "F10")
        s.prepare()
        settings = read(os.path.join(s.folder, "Scripts", "launcher_settings.lua"))
        self.assertIn(r'"say \034\195\177\034"', settings)
        s.send("stat fps\nquit")
        self.assertEqual(read(os.path.join(s.folder, "in.txt")).splitlines(), ["stat fps quit"])
        out = os.path.join(s.folder, "out.txt")
        with open(out, "ab") as f:
            f.write("info\tready\ncmd\tñ".encode())
        self.assertEqual(s.read(), [("info", "ready")])
        with open(out, "ab") as f:
            f.write(b"x\n")
        self.assertEqual(s.read(), [("cmd", "ñx")])
        s.close()
        self.assertFalse(os.path.exists(s.folder))

    def test_wrong_download_is_rejected(self):
        with mock.patch.object(game_console, "_fetch", return_value=b"tampered"):
            with self.assertRaises(OSError):
                game_console.download_ue4ss()
        self.assertIsNone(game_console.own_dll())

    def test_anticheat_blocks_every_injection(self):
        self.install_fake_ue4ss()
        dll = write(os.path.join(self.dir, "uuu", "UniversalUE4Unlocker.dll"))
        os.makedirs(os.path.join(self.dir, "Game", "EasyAntiCheat"))
        for mode in ("own", "uuu"):
            result, _, injected = self.launch(console=mode, uuu_dll_path=dll)
            self.assertTrue(result["success"])
            self.assertEqual((result["warning"], injected), ("console_anticheat", []))

    def test_uuu_dll_and_fallback(self):
        dll = write(os.path.join(self.dir, "uuu", "UniversalUE4Unlocker.dll"))
        self.assertEqual(self.launch(console="uuu", uuu_dll_path=dll)[2], [dll])
        result, events, _ = self.launch(core.injector.InjectError("inject_denied"), console="uuu", uuu_dll_path=dll)
        self.assertIn(("inject_error", "inject_denied"), events)
        self.assertEqual(result["warning"], "uuu_not_found")   # tried to open the program instead


class WaitTests(Base):
    def test_roots_never_reach_the_steam_folder(self):
        common = os.path.join(self.dir, "Steam", "steamapps", "common")
        game = os.path.join(common, "Game")
        paks = os.path.join(game, "Proj", "Content", "Paks")
        steam = os.path.join(self.dir, "Steam", "steam.exe")
        for exe in (os.path.join(game, "Game.exe"),
                    os.path.join(game, "Proj", "Binaries", "Win64", "Game.exe"), steam):
            roots = ModLogic._game_roots(exe, paks)
            real = os.path.join(game, "Proj", "Binaries", "Win64", "Game-Win64-Shipping.exe")
            self.assertTrue(any(ModLogic._is_inside(real, r) for r in roots), exe)
            if exe != steam:
                self.assertFalse(any(ModLogic._is_inside(steam, r) for r in roots), exe)
                other = os.path.join(common, "Game 2", "x.exe")
                self.assertFalse(any(ModLogic._is_inside(other, r) for r in roots), exe)

    def _wait(self, running, stop=None):
        states = iter(running)
        with mock.patch.object(ModLogic, "_game_is_running", lambda *a: next(states)):
            ModLogic._wait_for_game(None, self.exe, self.paks, stop or threading.Event())
        return list(states)

    @unittest.skipUnless(core.HAS_PSUTIL, "needs psutil")
    def test_waits_for_the_real_game(self):
        self.assertEqual(self._wait([True, True, False, True, False, False, "unused"]), ["unused"])

    def test_user_can_stop_the_wait(self):
        stop = threading.Event()
        stop.set()
        self._wait([True] * 3, stop)

    @unittest.skipUnless(sys.platform == "win32" and core.HAS_PSUTIL, "Windows only")
    def test_real_stub_process(self):
        """A real stub .exe that starts the 'game' and exits at once."""
        base = os.path.join(self.project, "Binaries", "Win64")
        stub, game = os.path.join(self.dir, "Game", "Stub.exe"), os.path.join(base, "Real.exe")
        system = os.path.join(os.environ["SystemRoot"], "System32")
        shutil.copy(os.path.join(system, "cmd.exe"), stub)
        shutil.copy(os.path.join(system, "PING.EXE"), game)
        write(os.path.join(self.mods, "a.pak"))
        ModLogic.update_profile_config("P", exe_path=stub)

        def start(_path):
            flags = core.subprocess.CREATE_NO_WINDOW
            core.subprocess.Popen([game, "-n", "4", "127.0.0.1"], creationflags=flags,
                                  stdout=core.subprocess.DEVNULL)
            return core.subprocess.Popen([stub, "/c", "exit"], creationflags=flags)
        began = time.monotonic()
        with mock.patch.object(ModLogic, "_start_program", start), \
                mock.patch.object(core, "POLL_SECONDS", 0.2):
            r = ModLogic.launch_game("P")
        self.assertTrue(r["success"], r)
        self.assertGreater(time.monotonic() - began, 2)
        self.assertEqual(os.listdir(self.mods), ["a.pak"])


class ProfileTests(Base):
    def test_names(self):
        clean = ModLogic.clean_profile_name
        self.assertEqual(clean(' My: "Game"?. '), "My Game")
        for bad in ("", "...", "---", "con", "COM1.txt", "???"):
            self.assertIsNone(clean(bad), bad)

    def test_rename_and_delete(self):
        write(os.path.join(self.mods, "a.pak"))
        ModLogic.create_profile("Q")
        with self.assertRaises(FileExistsError):
            ModLogic.rename_profile("P", "Q")
        ModLogic.rename_profile("P", "p2")
        ModLogic.rename_profile("p2", "P2")
        self.assertEqual(ModLogic.get_profiles(), ["P2", "Q"])
        self.assertEqual(ModLogic.list_mods("P2"), [("a.pak", 1)])
        ModLogic.delete_profile("P2")
        self.assertEqual(ModLogic.get_profiles(), ["Q"])

    def test_add_and_delete_mods(self):
        src = os.path.join(self.dir, "dl")
        for f in ("m.pak", "m.ucas", "other.ucas"):
            write(os.path.join(src, f))
        z = os.path.join(src, "pack.zip")
        with zipfile.ZipFile(z, "w") as zf:
            zf.writestr("../../evil.pak", "1")
            zf.writestr("sub/dir/z.PAK", "2")
            zf.writestr("readme.txt", "3")
        bad = write(os.path.join(src, "bad.zip"))
        added, failed = ModLogic.add_mods_to_profile("P", [os.path.join(src, "m.pak"), z, bad])
        self.assertEqual(sorted(added), ["evil.pak", "m.pak", "z.PAK"])
        self.assertEqual([n for n, _ in failed], ["bad.zip"])
        self.assertEqual(sorted(os.listdir(self.mods)), ["evil.pak", "m.pak", "m.ucas", "z.PAK"])
        self.assertTrue(os.path.exists(os.path.join(src, "m.pak")))
        ModLogic.delete_mod("P", "m.pak")
        self.assertEqual(sorted(os.listdir(self.mods)), ["evil.pak", "z.PAK"])

    def test_reset_keeps_every_mod(self):
        for f in ("a.pak", "UPPER.PAK", "a.ucas"):
            write(os.path.join(self.mods, f))
        write(config.MAIN_CONFIG_FILE, "{}")
        r = ModLogic.reset_appdata_keep_mods()
        self.assertTrue(r["success"], r)
        self.assertEqual(len(os.listdir(self.mods)), 3)
        self.assertEqual(ModLogic.load_profile_config("P"), core.EMPTY_PROFILE)
        self.assertFalse(os.path.exists(config.MAIN_CONFIG_FILE))

    def test_migrate_and_back(self):
        write(os.path.join(self.mods, "a.pak"))
        root = config.location_root_for(self.dir)
        r = ModLogic.migrate_profiles(root)
        self.assertTrue(r["success"], r)
        self.assertEqual(config.read_location_pointer(), root)
        self.assertEqual(ModLogic.list_mods("P"), [("a.pak", 1)])
        self.assertFalse(os.path.exists(self.mods))
        self.assertTrue(ModLogic.migrate_profiles(config.BASE_DIR)["success"])
        self.assertIsNone(config.read_location_pointer())
        self.assertTrue(os.path.exists(os.path.join(self.mods, "a.pak")))

    def test_paks_detection(self):
        self.assertEqual(ModLogic.detect_paks_folder(self.exe), self.paks)
        stub = os.path.join(self.dir, "Game", "Game.exe")
        self.assertEqual(ModLogic.detect_paks_folder(stub), self.paks)
        self.assertIsNone(ModLogic.detect_paks_folder(os.path.join(self.dir, "x", "y.exe")))
        os.makedirs(self.game_mods)
        for p in (self.game_mods, self.project, self.paks, os.path.dirname(self.paks)):
            self.assertEqual(ModLogic.normalize_paks(p), self.paks)


class MiscTests(unittest.TestCase):
    def test_translations_match(self):
        en, es = config.LANG["en"], config.LANG["es"]
        self.assertEqual(set(en), set(es))
        fields = lambda text: {f for _, f, _, _ in string.Formatter().parse(text) if f}
        for key in en:
            self.assertEqual(fields(en[key]), fields(es[key]), key)

    def test_versions(self):
        self.assertTrue(updater.is_newer("V1.7", "1.6.1"))
        self.assertFalse(updater.is_newer("V1.7", "1.7"))
        self.assertTrue(updater.is_newer("V1.10", "1.9.9"))


if __name__ == "__main__":
    unittest.main()
