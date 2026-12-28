"""
Profile, mod and game-launch logic. No UI code here, and nothing in this file
may lose a mod: every move is copy -> replace -> delete, what is deployed is
written down BEFORE it is touched, and only files the launcher deployed are
ever taken out of the game folder.
"""
import ctypes
import errno
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import zipfile
from datetime import datetime

import config
import game_console
import injector
from config import APP_NAME, BASE_DIR, log, read_json, write_json

try:
    import psutil
    HAS_PSUTIL = True
except ImportError:
    # Optional dependency. Without it we can only wait for the exact process
    # we started, so launcher-stub .exe files that spawn the real game and
    # exit early are not detected. `pip install psutil` to enable it.
    HAS_PSUTIL = False

PROFILE_CONFIG = "profile_config.json"
EMPTY_PROFILE = {"exe_path": "", "paks_path": ""}

# Files that belong to a .pak and must travel with it (IoStore containers,
# used by UE 4.26+/UE5 games, and signature files).
SIDECAR_EXTS = (".utoc", ".ucas", ".sig")
MOD_EXTS = (".pak",) + SIDECAR_EXTS
BACKUP_SUFFIX = ".launcher_backup"

INVALID_NAME_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
RESERVED_NAMES = {"CON", "PRN", "AUX", "NUL"} | {
    f"{dev}{n}" for dev in ("COM", "LPT") for n in range(1, 10)}

# A launched .exe that exits this soon is probably a stub (or Steam
# relaunching the game): give the real game some time to show up.
QUICK_EXIT_SECONDS = 30
STUB_GRACE_SECONDS = 20
STEAM_GRACE_SECONDS = 90      # Steam may sync or update before starting it
POLL_SECONDS = 2

# Seconds between the game showing its window and the .dll being injected.
CONSOLE_DELAY = 1
UUU_DELAY = 10      # UUU looks for an engine that is already running

CONSOLE_OFF, CONSOLE_OWN, CONSOLE_UUU = "off", "own", "uuu"


class ModLogic:

    # ---------------- profiles ----------------

    @staticmethod
    def ensure_directories():
        os.makedirs(config.PROFILES_DIR, exist_ok=True)

    @staticmethod
    def get_profiles():
        try:
            return sorted(
                (d for d in os.listdir(config.PROFILES_DIR)
                 if os.path.isdir(os.path.join(config.PROFILES_DIR, d))),
                key=str.lower)
        except OSError:
            return []

    @staticmethod
    def get_profile_paths(profile_name):
        prof_dir = os.path.join(config.PROFILES_DIR, profile_name)
        return {
            "prof_dir": prof_dir,
            "cfg_file": os.path.join(prof_dir, PROFILE_CONFIG),
            "mods_dir": os.path.join(prof_dir, "Mods"),
        }

    @staticmethod
    def clean_profile_name(raw):
        """A name that is valid as a Windows folder, or None."""
        name = INVALID_NAME_CHARS.sub('', raw).strip().rstrip('. ')
        if not name or name == "---" or name.split('.')[0].strip().upper() in RESERVED_NAMES:
            return None
        return name[:80].rstrip('. ')

    @staticmethod
    def load_profile_config(profile_name):
        return read_json(ModLogic.get_profile_paths(profile_name)["cfg_file"])

    @staticmethod
    def update_profile_config(profile_name, **values):
        """Merge `values` into the profile's config. Raises OSError."""
        cfg_file = ModLogic.get_profile_paths(profile_name)["cfg_file"]
        data = read_json(cfg_file)
        updated = {**data, **values}
        if updated != data or not os.path.exists(cfg_file):
            write_json(cfg_file, updated)

    @staticmethod
    def create_profile(name):
        """Raises FileExistsError if it exists, OSError on any other problem."""
        paths = ModLogic.get_profile_paths(name)
        os.makedirs(paths["prof_dir"])
        os.makedirs(paths["mods_dir"])
        write_json(paths["cfg_file"], EMPTY_PROFILE)

    @staticmethod
    def rename_profile(old, new):
        """Raises FileExistsError if `new` is taken, OSError on other problems."""
        src = ModLogic.get_profile_paths(old)["prof_dir"]
        dst = ModLogic.get_profile_paths(new)["prof_dir"]
        # Changing only upper/lower case is the same folder on Windows.
        if os.path.normcase(src) != os.path.normcase(dst) and os.path.exists(dst):
            raise FileExistsError(dst)
        os.rename(src, dst)

    @staticmethod
    def delete_profile(profile_name):
        """Raises OSError if something could not be deleted."""
        prof_dir = ModLogic.get_profile_paths(profile_name)["prof_dir"]
        if os.path.exists(prof_dir):
            shutil.rmtree(prof_dir)

    @staticmethod
    def reset_appdata_keep_mods():
        """
        "Factory reset": deletes the settings and every profile's
        configuration and recreates them from scratch, keeping only each
        profile's Mods/ folder.

        The mods are never moved or copied: everything AROUND them is
        deleted. (It used to back them up to a temp folder, wipe everything
        and restore, so any error in between destroyed the only copy.)

        Returns {"success": bool, "profiles": [names kept], "error": str|None}
        """
        result = {"success": False, "profiles": [], "error": None}
        if os.path.exists(config.STATE_FILE):
            # Mods still in a game folder: the state file is the only record
            # of where they are.
            result["error"] = "pending_state"
            return result
        try:
            for name in ModLogic.get_profiles():
                paths = ModLogic.get_profile_paths(name)
                for entry in os.scandir(paths["prof_dir"]):
                    if entry.name.lower() == "mods":
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        shutil.rmtree(entry.path)
                    else:
                        os.remove(entry.path)
                os.makedirs(paths["mods_dir"], exist_ok=True)
                write_json(paths["cfg_file"], EMPTY_PROFILE)
                result["profiles"].append(name)
            if os.path.exists(config.MAIN_CONFIG_FILE):
                os.remove(config.MAIN_CONFIG_FILE)
            ModLogic.ensure_directories()
            result["success"] = True
            log.info("App data reset, %d profile(s) kept", len(result["profiles"]))
        except OSError as e:
            log.exception("Reset failed")
            result["error"] = str(e)
        return result

    @staticmethod
    def open_path(path):
        """Open a file or folder with the system's default program."""
        try:
            if sys.platform == "win32":
                os.startfile(path)
            else:
                subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", path])
            return True
        except OSError as e:
            log.error("Could not open %s: %s", path, e)
            return False

    @staticmethod
    def open_profile_folder(profile_name):
        mods_dir = ModLogic.get_profile_paths(profile_name)["mods_dir"]
        try:
            os.makedirs(mods_dir, exist_ok=True)
        except OSError:
            return False
        return ModLogic.open_path(mods_dir)

    # ---------------- a profile's mods ----------------

    @staticmethod
    def _listdir(folder):
        try:
            return os.listdir(folder)
        except OSError:
            return []

    @staticmethod
    def _companions(pak_name, folder_files):
        """The .pak and the files in `folder_files` that belong to it."""
        stem = os.path.splitext(pak_name)[0].lower()
        extra = [f for f in folder_files
                 if os.path.splitext(f)[0].lower() == stem
                 and os.path.splitext(f)[1].lower() in SIDECAR_EXTS]
        return [pak_name] + sorted(extra)

    @staticmethod
    def list_mods(profile_name):
        """[(name.pak, total size in bytes)], sorted by name."""
        mods_dir = ModLogic.get_profile_paths(profile_name)["mods_dir"]
        files = ModLogic._listdir(mods_dir)
        mods = []
        for name in sorted((f for f in files if f.lower().endswith('.pak')), key=str.lower):
            size = 0
            for f in ModLogic._companions(name, files):
                try:
                    size += os.path.getsize(os.path.join(mods_dir, f))
                except OSError:
                    pass
            mods.append((name, size))
        return mods

    @staticmethod
    def delete_mod(profile_name, pak_name):
        """Deletes a mod and its companion files. Raises OSError."""
        mods_dir = ModLogic.get_profile_paths(profile_name)["mods_dir"]
        for f in ModLogic._companions(pak_name, ModLogic._listdir(mods_dir)):
            os.remove(os.path.join(mods_dir, f))

    @staticmethod
    def get_disabled_mods(profile_name):
        saved = ModLogic.load_profile_config(profile_name).get("disabled_mods")
        return {n for n in saved if isinstance(n, str)} if isinstance(saved, list) else set()

    @staticmethod
    def add_mods_to_profile(profile_name, file_paths):
        """
        Copies mods into the profile, leaving the originals untouched.
        Accepts .pak files (their .utoc/.ucas/.sig companions come along)
        and .zip files containing them.
        Returns (added .pak names, failed [(name, error)]).
        """
        mods_dir = ModLogic.get_profile_paths(profile_name)["mods_dir"]
        added, failed = [], []
        try:
            os.makedirs(mods_dir, exist_ok=True)
        except OSError as e:
            return added, [(mods_dir, str(e))]

        for src in file_paths:
            ext = os.path.splitext(src)[1].lower()
            if ext == '.zip':
                ModLogic._add_from_zip(src, mods_dir, added, failed)
            elif ext in MOD_EXTS:
                folder, name = os.path.split(os.path.abspath(src))
                group = ModLogic._companions(name, ModLogic._listdir(folder)) if ext == '.pak' else [name]
                try:
                    if os.path.normcase(folder) != os.path.normcase(os.path.abspath(mods_dir)):
                        for f in group:
                            ModLogic._copy_atomic(os.path.join(folder, f), os.path.join(mods_dir, f))
                    if ext == '.pak':
                        added.append(name)
                except OSError as e:
                    failed.append((name, str(e)))
        return added, failed

    @staticmethod
    def _add_from_zip(zip_path, mods_dir, added, failed):
        zip_name = os.path.basename(zip_path)
        try:
            with zipfile.ZipFile(zip_path) as z:
                for info in z.infolist():
                    # Only the file name is used, never the path inside the
                    # zip, so an archive can't write outside the Mods folder.
                    name = INVALID_NAME_CHARS.sub('', re.split(r'[\\/]', info.filename)[-1])
                    if info.is_dir() or os.path.splitext(name)[1].lower() not in MOD_EXTS:
                        continue
                    dst = os.path.join(mods_dir, name)
                    tmp = dst + ".part"
                    try:
                        with z.open(info) as fin, open(tmp, 'wb') as fout:
                            shutil.copyfileobj(fin, fout, 1024 * 1024)
                        os.replace(tmp, dst)
                        if name.lower().endswith('.pak'):
                            added.append(name)
                    except Exception as e:   # bad CRC, password, disk full...
                        ModLogic._remove_quietly(tmp)
                        failed.append((name, str(e)))
        except (OSError, zipfile.BadZipFile, NotImplementedError) as e:
            failed.append((zip_name, str(e)))

    # ---------------- game paths ----------------

    @staticmethod
    def detect_paks_folder(exe_path):
        """Finds <Project>/Content/Paks from the game's .exe, or None."""
        exe_dir = os.path.dirname(os.path.abspath(exe_path))
        project = ModLogic._project_from_exe(exe_path)
        candidates = [project] if project else []
        candidates.append(exe_dir)
        candidates += [os.path.join(exe_dir, d) for d in sorted(ModLogic._listdir(exe_dir))
                       if d.lower() != "engine"]
        for base in candidates:
            paks = os.path.join(base, "Content", "Paks")
            if os.path.isdir(paks):
                return os.path.normpath(paks)
        return None

    @staticmethod
    def normalize_paks(path):
        """Accept the ~mods folder itself, or a folder above Content/Paks."""
        if not path:
            return path
        path = os.path.normpath(path)
        if os.path.basename(path).lower() == "~mods":
            return os.path.dirname(path)
        if os.path.basename(path).lower() != "paks":
            for sub in (("Content", "Paks"), ("Paks",)):
                candidate = os.path.join(path, *sub)
                if os.path.isdir(candidate):
                    return candidate
        return path

    @staticmethod
    def binaries_folder(exe_path, paks_path):
        """<Project>/Binaries/Win64: where the real game .exe is, or None."""
        project = ModLogic._project_from_exe(exe_path)
        if project:
            return os.path.dirname(os.path.abspath(exe_path))
        project = os.path.dirname(os.path.dirname(os.path.abspath(paks_path or "")))
        for platform in ("Win64", "WinGDK"):
            folder = os.path.join(project, "Binaries", platform)
            if os.path.isdir(folder):
                return folder
        return None

    @staticmethod
    def anticheat(exe_path, paks_path):
        """Name of the game's anti-cheat, or None."""
        folder = ModLogic.binaries_folder(exe_path, paks_path)
        folders = {os.path.dirname(os.path.abspath(exe_path))}
        if folder:
            project = os.path.dirname(os.path.dirname(folder))
            folders |= {folder, project, os.path.dirname(project)}
        return injector.find_anticheat(*folders)

    @staticmethod
    def console_mode(cfg):
        mode = cfg.get("console")
        if mode in (CONSOLE_OFF, CONSOLE_OWN, CONSOLE_UUU):
            return mode
        return CONSOLE_UUU if cfg.get("use_uuu") else CONSOLE_OFF   # up to V1.7

    @staticmethod
    def console_needs_download(exe_path, paks_path):
        folder = ModLogic.binaries_folder(exe_path, paks_path)
        return not (game_console.own_dll() or (folder and game_console.installed_in_game(folder)))

    @staticmethod
    def _project_from_exe(exe_path):
        """<Project> for <Project>/Binaries/<Platform>/Game.exe, else None."""
        platform_dir = os.path.dirname(os.path.abspath(exe_path))
        binaries = os.path.dirname(platform_dir)
        if os.path.basename(binaries).lower() == "binaries":
            return os.path.dirname(binaries)
        return None

    # ---------------- data location (migrate profiles) ----------------

    @staticmethod
    def _norm(path):
        return os.path.normcase(os.path.abspath(path))

    @staticmethod
    def _is_inside(child, parent):
        c, p = ModLogic._norm(child), ModLogic._norm(parent)
        return c == p or c.startswith(p.rstrip("\\/") + os.sep)

    @staticmethod
    def _tree_signature(root):
        """Every folder and file (relative path, size) under `root`."""
        sig = []
        for dirpath, dirnames, filenames in os.walk(root):
            rel = os.path.relpath(dirpath, root)
            sig.append((rel, -1))
            for fn in filenames:
                try:
                    size = os.path.getsize(os.path.join(dirpath, fn))
                except OSError:
                    size = -2
                sig.append((os.path.join(rel, fn), size))
        return sorted(sig)

    @staticmethod
    def migrate_profiles(new_root):
        """
        Moves Profiles/ (with every profile's Mods and config) to
        <new_root>/Profiles and makes that the data location. `new_root` is
        the final UE4ModLauncher folder (see config.location_root_for);
        passing BASE_DIR goes back to the AppData default.

        Copy -> verify -> switch -> delete: the old data is only removed
        once the copy has been checked and the new location saved, so a
        failure at any step leaves everything exactly as it was.

        Returns {"success", "error", "detail", "root", "profiles", "leftover"}.
        error: same_location, nested, pending_state, not_writable,
        target_not_empty, copy_failed, verify_failed, pointer_failed.
        """
        result = {"success": False, "error": None, "detail": "",
                  "root": new_root, "profiles": 0, "leftover": False}
        old_root = config.DATA_DIR
        old_profiles = config.PROFILES_DIR
        new_root = os.path.abspath(new_root)
        new_profiles = os.path.join(new_root, "Profiles")
        result["root"] = new_root

        if ModLogic._norm(new_root) == ModLogic._norm(old_root):
            result["error"] = "same_location"
            return result
        if (ModLogic._is_inside(new_root, old_profiles)
                or ModLogic._is_inside(old_profiles, new_root)):
            result["error"] = "nested"
            return result
        # Mods deployed in a game folder from an unfinished session: let
        # crash recovery put them back first.
        if os.path.exists(config.STATE_FILE):
            result["error"] = "pending_state"
            return result

        root_existed = os.path.isdir(new_root)
        profiles_existed = os.path.isdir(new_profiles)
        if profiles_existed and os.listdir(new_profiles):
            result["error"] = "target_not_empty"
            return result

        def cleanup():
            # Remove only what this attempt created.
            shutil.rmtree(new_profiles, ignore_errors=True)
            if profiles_existed:   # it was there, but empty
                os.makedirs(new_profiles, exist_ok=True)
            if not root_existed:
                try:
                    os.rmdir(new_root)
                except OSError:
                    pass

        # Can we write there?
        try:
            os.makedirs(new_root, exist_ok=True)
            probe = os.path.join(new_root, ".write_test")
            with open(probe, 'w') as f:
                f.write("x")
            os.remove(probe)
        except OSError as e:
            cleanup()
            result["error"], result["detail"] = "not_writable", str(e)
            return result

        # 1) copy
        try:
            if os.path.isdir(old_profiles):
                shutil.copytree(old_profiles, new_profiles, dirs_exist_ok=True)
            else:
                os.makedirs(new_profiles, exist_ok=True)
        except (OSError, shutil.Error) as e:
            cleanup()
            result["error"], result["detail"] = "copy_failed", str(e)
            return result

        # 2) verify
        if os.path.isdir(old_profiles):
            if ModLogic._tree_signature(old_profiles) != ModLogic._tree_signature(new_profiles):
                cleanup()
                result["error"] = "verify_failed"
                return result

        # 3) switch
        if not config.write_location_pointer(new_root):
            cleanup()
            result["error"] = "pointer_failed"
            return result
        config.apply_data_dir(new_root)
        config.LOCATION_PROBLEM = None
        log.info("Profiles migrated: %s -> %s", old_root, new_root)

        # 4) delete the old copy
        shutil.rmtree(old_profiles, ignore_errors=True)
        result["leftover"] = os.path.exists(old_profiles)
        if (ModLogic._norm(old_root) != ModLogic._norm(BASE_DIR)
                and os.path.basename(old_root.rstrip("\\/")).lower() == APP_NAME.lower()):
            try:
                os.rmdir(old_root)   # only if it is now empty
            except OSError:
                pass

        result["profiles"] = len(ModLogic.get_profiles())
        result["success"] = True
        return result

    # ---------------- moving files safely ----------------

    @staticmethod
    def _remove_quietly(path):
        try:
            os.remove(path)
        except OSError:
            pass

    @staticmethod
    def _copy_atomic(src, dst):
        """Copy so that `dst` is either the complete file or not there."""
        tmp = dst + ".part"
        try:
            shutil.copy2(src, tmp)
            os.replace(tmp, dst)
        except OSError:
            ModLogic._remove_quietly(tmp)
            raise

    @staticmethod
    def _move_atomic(src, dst):
        """Move without ever leaving half a file, even between drives."""
        try:
            os.replace(src, dst)   # same drive: instant
            return
        except OSError as e:
            # Anything but "it's another drive" (e.g. file in use) is a real
            # error; copying gigabytes around would not fix it.
            if e.errno != errno.EXDEV and getattr(e, "winerror", None) != 17:
                raise
        ModLogic._copy_atomic(src, dst)
        try:
            os.remove(src)
        except OSError:
            # Source locked: undo, so there is still a single copy and a
            # retry starts from the same place.
            ModLogic._remove_quietly(dst)
            raise

    @staticmethod
    def _retry(items, action, attempts, delay):
        """
        Run action(item) on every item, retrying the failed ones. On Windows
        a file can stay locked for a moment (antivirus, delayed handle
        release) after the game has already exited.
        Returns (done, failed [(item, error)]).
        """
        done, failed, pending = [], [], list(items)
        for attempt in range(attempts):
            failed = []
            for item in pending:
                try:
                    action(item)
                    done.append(item)
                except OSError as e:
                    failed.append((item, str(e)))
            if not failed or attempt == attempts - 1:
                break
            pending = [item for item, _ in failed]
            time.sleep(delay)
        return done, failed

    # ---------------- deploy / restore ----------------

    @staticmethod
    def _deploy(profile_name, mods_dir, game_mods, files):
        """
        Moves `files` into the game folder. If the game already has a file
        with the same name (put there by hand), it is set aside and put back
        afterwards instead of being overwritten.
        Raises OSError if nothing could be prepared.
        """
        os.makedirs(game_mods, exist_ok=True)
        clashes = [f for f in files if os.path.exists(os.path.join(game_mods, f))]
        # Written before touching anything: if we die at any point from here
        # on, the next start knows exactly what to undo.
        write_json(config.STATE_FILE, {
            "profile": profile_name,
            "mods_dir": mods_dir,
            "game_mods_folder": game_mods,
            "files": files,
            "clashes": clashes,
            "timestamp": datetime.now().isoformat(),
        })

        def deploy_one(name):
            dst = os.path.join(game_mods, name)
            backup = dst + BACKUP_SUFFIX
            if name in clashes and not os.path.exists(backup):
                os.rename(dst, backup)
            ModLogic._move_atomic(os.path.join(mods_dir, name), dst)

        return ModLogic._retry(files, deploy_one, attempts=3, delay=1.0)

    @staticmethod
    def _restore(state, attempts=4, delay=1.5):
        """
        Undo a deployment described by `state`, from whatever point it was
        left at. Files the launcher did not deploy are never touched. The
        state file is only removed once nothing is left in the game folder.
        Returns (moved_back, failed [(name, error)]).
        """
        mods_dir, game_mods = state.get("mods_dir"), state.get("game_mods_folder")
        files = [f for f in state.get("files") or []
                 if isinstance(f, str) and f and os.path.basename(f) == f]
        clashes = set(state.get("clashes") or [])
        if not mods_dir or not game_mods or not files:
            ModLogic._remove_quietly(config.STATE_FILE)
            return [], []
        moved = []

        def restore_one(name):
            stored = os.path.join(mods_dir, name)
            deployed = os.path.join(game_mods, name)
            backup = deployed + BACKUP_SUFFIX
            if os.path.exists(deployed) and (name not in clashes or os.path.exists(backup)):
                # (a clash without a backup means `deployed` is still the
                # user's own file: leave it alone)
                if os.path.exists(stored):
                    os.remove(deployed)   # both copies complete: keep one
                else:
                    os.makedirs(mods_dir, exist_ok=True)
                    ModLogic._move_atomic(deployed, stored)
                moved.append(name)
            if name in clashes and os.path.exists(backup) and not os.path.exists(deployed):
                os.rename(backup, deployed)
            ModLogic._remove_quietly(deployed + ".part")

        if not os.path.isdir(game_mods):
            # Drive unplugged, or game uninstalled/moved. Keep the record only
            # if some mod is really missing and its drive is not there.
            drive = os.path.splitdrive(os.path.abspath(game_mods))[0] + os.sep
            lost = [f for f in files if not os.path.exists(os.path.join(mods_dir, f))]
            if lost and not os.path.isdir(drive):
                return [], [(f, game_mods) for f in lost]
            ModLogic._remove_quietly(config.STATE_FILE)
            return [], [(f, game_mods) for f in lost]

        _, failed = ModLogic._retry(files, restore_one, attempts, delay)
        if failed:
            log.error("Not restored: %s", failed)
        else:
            ModLogic._remove_quietly(config.STATE_FILE)
        return moved, failed

    @staticmethod
    def recover_pending_state(attempts=1):
        """
        If a previous session was interrupted (crash, power loss, force-quit)
        with mods still in the game folder, move them back. Whatever can't be
        moved (e.g. the game is still running) stays recorded for next time.

        Returns None if there was nothing to do, otherwise
        {"profile": str, "recovered": [...], "failed": [(name, error)]}
        """
        if not os.path.exists(config.STATE_FILE):
            return None
        state = read_json(config.STATE_FILE)
        # The data folder may have moved, or the profile been renamed by hand.
        profile = state.get("profile")
        if isinstance(profile, str) and profile and not os.path.isdir(state.get("mods_dir") or ""):
            paths = ModLogic.get_profile_paths(profile)
            state["mods_dir"] = paths["mods_dir"]
        moved, failed = ModLogic._restore(state, attempts=attempts)
        log.info("Recovery: %d recovered, %d failed", len(moved), len(failed))
        return {"profile": profile or "", "recovered": moved, "failed": failed}

    # ---------------- starting programs ----------------

    @staticmethod
    def _start_program(path):
        """
        Start an .exe from its own folder. Returns the Popen, or None if it
        needed administrator rights and Windows started it through UAC.
        """
        folder = os.path.dirname(os.path.abspath(path))
        if sys.platform == "win32":
            # The packaged .exe adds its temp folder to the DLL search path
            # and child processes inherit it: the game must not load our DLLs.
            ctypes.windll.kernel32.SetDllDirectoryW(None)
        try:
            return subprocess.Popen([path], cwd=folder)
        except OSError as e:
            if getattr(e, "winerror", None) != 740:   # ERROR_ELEVATION_REQUIRED
                raise
            os.startfile(path, cwd=folder)
            return None

    @staticmethod
    def find_uuu_program(path):
        """
        The UUU program to open for the path chosen by the user: the .exe
        itself, or the one next to the .dll. None if there isn't one.
        """
        if not path or not os.path.isfile(path):
            return None
        if path.lower().endswith(".exe"):
            return path
        folder = os.path.dirname(os.path.abspath(path))
        exes = [f for f in ModLogic._listdir(folder) if f.lower().endswith(".exe")]
        for wanted in ("uuuclient.exe", "uuu", "unlocker", "inject"):
            for f in exes:
                if wanted in f.lower():
                    return os.path.join(folder, f)
        return os.path.join(folder, exes[0]) if len(exes) == 1 else None

    @staticmethod
    def _find_game_pid(folder):
        """The running game: a process whose .exe is in `folder`."""
        folder = os.path.normcase(os.path.abspath(folder))
        for p in psutil.process_iter(['pid', 'exe']):
            exe = os.path.normcase(p.info.get('exe') or '')
            if os.path.dirname(exe) == folder and not os.path.basename(exe).startswith("crashreport"):
                return p.info['pid']
        return None

    @staticmethod
    def _inject_when_ready(dll, folder, delay, stop, on_event, fallback=None):
        """Thread: injects `dll` once the game has started up."""
        try:
            pid = injector.wait_for_game(lambda: ModLogic._find_game_pid(folder), stop, delay)
            if pid is None:
                return
            injector.inject(pid, dll)
            on_event("injected", os.path.basename(dll))
        except injector.InjectError as e:
            on_event("inject_error", str(e))
            if fallback:
                fallback()
        except Exception as e:
            log.exception("Injection failed")
            on_event("inject_error", "inject_failed")

    @staticmethod
    def _open_uuu_program(path, result):
        program = ModLogic.find_uuu_program(path)
        if not program:
            result["warning"] = "uuu_not_found"
            return
        try:
            ModLogic._start_program(program)
        except OSError as e:   # e.g. UAC prompt declined
            log.error("UUU not started: %s", e)
            result["warning"] = "uuu_not_started"

    # ---------------- waiting for the game to actually close ----------------

    @staticmethod
    def _game_roots(exe_path, paks_path):
        """
        Folders whose processes count as "the game". Deliberately narrow:
        guessing "three folders up" could reach the whole Steam folder, and
        then the launcher waited forever because Steam never closes.
        """
        norm = lambda p: os.path.normcase(os.path.abspath(p))
        roots = set()
        project = ModLogic._project_from_exe(exe_path)
        if project:
            roots.add(norm(project))
        paks = norm(paks_path)
        content = os.path.dirname(paks)
        if os.path.basename(paks) == "paks" and os.path.basename(content) == "content":
            roots.add(os.path.dirname(content))
        exe_dir = norm(os.path.dirname(os.path.abspath(exe_path)))
        if ModLogic._is_inside(paks, exe_dir):
            roots.add(exe_dir)     # Game.exe in the game's top folder
        # Never a whole drive.
        return [r for r in roots if len(os.path.splitdrive(r)[1].strip("\\/")) > 0]

    @staticmethod
    def _game_is_running(exe_path, roots, ignore_dir=None):
        exe_path = os.path.normcase(os.path.abspath(exe_path))
        own = {os.getpid(), os.getppid()}
        for p in psutil.process_iter(['pid', 'exe']):
            exe = p.info.get('exe')
            if not exe or p.info['pid'] in own:
                continue
            exe = os.path.normcase(exe)
            if os.path.basename(exe).startswith("crashreportclient"):
                continue           # can stay open long after a crash
            if exe == exe_path:
                return True
            if ignore_dir and ModLogic._is_inside(exe, ignore_dir):
                continue           # UUU unpacked inside the game folder
            if any(ModLogic._is_inside(exe, r) for r in roots):
                return True
        return False

    @staticmethod
    def _wait_for_game(proc, exe_path, paks_path, stop, ignore_dir=None):
        """
        Returns once the game has closed, or when `stop` is set (the user
        says it has). Popen only tells us about the process we started, but
        many games ship a small .exe that starts the real one and exits, so
        we also wait until nothing from the game's folder is running.
        """
        started = time.monotonic()
        while proc is not None and proc.poll() is None:
            if stop.wait(0.5):
                return
        if not HAS_PSUTIL:
            return

        roots = ModLogic._game_roots(exe_path, paks_path)
        quick = proc is None or time.monotonic() - started < QUICK_EXIT_SECONDS
        steam = "steamapps" in os.path.normcase(os.path.abspath(exe_path)).split(os.sep)
        grace = STEAM_GRACE_SECONDS if steam else STUB_GRACE_SECONDS
        deadline = time.monotonic() + (grace if quick else 0)
        seen, clear = False, 0
        while not stop.is_set():
            try:
                running = ModLogic._game_is_running(exe_path, roots, ignore_dir)
            except psutil.Error:
                running = False
            if running:
                seen, clear = True, 0
            else:
                clear += 1
                # Two clear checks in a row, to survive a restart of the game.
                if clear >= 2 and (seen or time.monotonic() >= deadline):
                    return
            stop.wait(POLL_SECONDS)

    @staticmethod
    def _add_playtime(profile_name, started):
        try:
            total = ModLogic.load_profile_config(profile_name).get("playtime")
            total = total if isinstance(total, (int, float)) else 0
            ModLogic.update_profile_config(
                profile_name, playtime=int(total + max(0, time.time() - started)), last_played=int(started))
        except OSError as e:
            log.error("Playtime not saved: %s", e)

    # ---------------- main entry point ----------------

    @staticmethod
    def launch_game(profile_name, stop=None, on_event=None):
        """
        Deploys the profile's mods, runs the game, waits for it to close and
        moves the mods back. The last step ALWAYS runs. Never raises.

        `stop` is an optional threading.Event: setting it ends the wait.
        `on_event(kind, value)` is called, from any thread, with
        ("console", Session), ("injected", dll) and ("inject_error", key).

        Returns {"success": bool, "error": str|None, "warning": str|None,
                 "failed_in": [(file, error)], "failed_out": [(file, error)]}
        """
        result = {"success": False, "error": None, "warning": None,
                  "failed_in": [], "failed_out": []}
        try:
            ModLogic._launch(profile_name, stop or threading.Event(), result, on_event or (lambda *a: None))
        except Exception as e:
            log.exception("Launch failed")
            result["success"] = False
            result["error"] = f"launch_failed: {e}"
        return result

    @staticmethod
    def _launch(profile_name, stop, result, on_event):
        paths = ModLogic.get_profile_paths(profile_name)
        mods_dir = paths["mods_dir"]
        cfg = ModLogic.load_profile_config(profile_name)
        exe_path = cfg.get("exe_path")
        paks_path = ModLogic.normalize_paks(cfg.get("paks_path"))

        if not exe_path or not paks_path:
            result["error"] = "missing_paths"
            return
        if not os.path.isfile(exe_path):
            result["error"] = "exe_not_found"
            return
        if not os.path.isdir(paks_path):
            result["error"] = "paks_not_found"
            return

        # Deploying on top of an unfinished session would overwrite the
        # record of which mods are still out there.
        ModLogic.recover_pending_state(attempts=2)
        if os.path.exists(config.STATE_FILE):
            result["error"] = "pending_state"
            return

        # Every mod except the ones switched off. Storing the disabled ones
        # means mods added later are active by default.
        disabled = ModLogic.get_disabled_mods(profile_name)
        folder_files = ModLogic._listdir(mods_dir)
        files = []
        for name, _ in ModLogic.list_mods(profile_name):
            if name not in disabled:
                files += ModLogic._companions(name, folder_files)

        mode = ModLogic.console_mode(cfg)
        uuu = cfg.get("uuu_dll_path") or ""
        uuu_dir = os.path.dirname(os.path.abspath(uuu)) if mode == CONSOLE_UUU and uuu else None
        binaries = ModLogic.binaries_folder(exe_path, paks_path)
        direct = mode == CONSOLE_OWN or (mode == CONSOLE_UUU and uuu.lower().endswith(".dll"))
        anticheat = ModLogic.anticheat(exe_path, paks_path) if direct else None
        if anticheat:
            result["warning"], result["warning_name"] = "console_anticheat", anticheat
            mode = CONSOLE_OFF
        elif direct and not (binaries and HAS_PSUTIL):
            result["warning"] = "console_no_binaries"
            mode = CONSOLE_OFF

        # Ends the injection thread if the game closes before it is ready.
        closed = threading.Event()
        session = None
        started = time.time()
        log.info("Launching '%s' with %d mod file(s)", profile_name, len(files))
        try:
            if files:
                _, result["failed_in"] = ModLogic._deploy(
                    profile_name, mods_dir, os.path.join(paks_path, "~mods"), files)
            if mode == CONSOLE_OWN:
                try:
                    session = game_console.Session(
                        binaries, cfg.get("console_key"), cfg.get("startup_commands") or [])
                    session.prepare()
                    on_event("console", session)
                except OSError as e:   # the game is still worth launching
                    log.error("Console not prepared: %s", e)
                    result["warning"] = "console_missing"
                    session = None

            proc = ModLogic._start_program(exe_path)

            dll, delay, fallback = None, 0, None
            if session:
                dll, delay = session.dll, CONSOLE_DELAY
            elif mode == CONSOLE_UUU and direct and os.path.isfile(uuu):
                dll, delay = uuu, UUU_DELAY
                fallback = lambda: ModLogic._open_uuu_program(uuu, result)
            elif mode == CONSOLE_UUU:
                ModLogic._open_uuu_program(uuu, result)
            if dll:
                threading.Thread(target=ModLogic._inject_when_ready, name="inject", daemon=True,
                                 args=(dll, binaries, delay, closed, on_event, fallback)).start()

            ModLogic._wait_for_game(proc, exe_path, paks_path, stop, ignore_dir=uuu_dir)
            result["success"] = True
        finally:
            closed.set()
            if session:
                session.close()
            if result["success"]:
                ModLogic._add_playtime(profile_name, started)
            if os.path.exists(config.STATE_FILE):
                _, result["failed_out"] = ModLogic._restore(read_json(config.STATE_FILE))
