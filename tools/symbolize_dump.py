"""Symbolize a DowagerMod crash/hang minidump.

Reads the minidump with the standard library only, finds the CvGameCoreDLL
build that produced it in the local symbol store (written by
tools/build_civ4_dll.ps1), and resolves the faulting/stuck addresses with the
Windows dbghelp.dll that ships with every Windows install.

Usage:
    python tools/symbolize_dump.py <dump.dmp> [--symbols DIR] [--thread TID] [--max-frames N]

Output: one section per thread (exception/game thread first) with the
instruction pointer and a raw stack scan of return-address candidates inside
CvGameCoreDLL. The DLL is built with frame-pointer omission (/Oy), so the scan
can include a few stale frames; the first frames are the most reliable.
"""
from __future__ import print_function

import argparse
import ctypes
import ctypes.wintypes as wt
import os
import re
import struct
import sys

THREAD_LIST_STREAM = 3
MODULE_LIST_STREAM = 4
EXCEPTION_STREAM = 6
X86_EIP_OFFSET = 0xB8
X86_ESP_OFFSET = 0xC4
GAME_DLL_NAME = "cvgamecoredll.dll"


class Minidump(object):
    def __init__(self, path):
        with open(path, "rb") as handle:
            self.data = handle.read()
        if self.data[:4] != b"MDMP":
            raise ValueError("not a minidump: %s" % path)
        count, directory_rva = struct.unpack_from("<II", self.data, 8)
        self.streams = {}
        for index in range(count):
            stream_type, size, rva = struct.unpack_from("<III", self.data, directory_rva + index * 12)
            self.streams[stream_type] = (size, rva)
        self.modules = self._modules()
        self.threads = self._threads()
        self.exception = self._exception()

    def _string(self, rva):
        length = struct.unpack_from("<I", self.data, rva)[0]
        return self.data[rva + 4:rva + 4 + length].decode("utf-16-le", "replace")

    def _modules(self):
        modules = []
        if MODULE_LIST_STREAM not in self.streams:
            return modules
        rva = self.streams[MODULE_LIST_STREAM][1]
        count = struct.unpack_from("<I", self.data, rva)[0]
        for index in range(count):
            offset = rva + 4 + index * 108
            base, size, _checksum, timestamp, name_rva = struct.unpack_from("<QIIII", self.data, offset)
            modules.append({"base": base, "size": size, "timestamp": timestamp, "path": self._string(name_rva)})
        return modules

    def _threads(self):
        threads = []
        if THREAD_LIST_STREAM not in self.streams:
            return threads
        rva = self.streams[THREAD_LIST_STREAM][1]
        count = struct.unpack_from("<I", self.data, rva)[0]
        for index in range(count):
            offset = rva + 4 + index * 48
            thread_id = struct.unpack_from("<I", self.data, offset)[0]
            stack_start, stack_size, stack_rva = struct.unpack_from("<QII", self.data, offset + 24)
            context_size, context_rva = struct.unpack_from("<II", self.data, offset + 40)
            threads.append({
                "id": thread_id,
                "stack_start": stack_start,
                "stack": self.data[stack_rva:stack_rva + stack_size],
                "context": self.data[context_rva:context_rva + context_size],
            })
        return threads

    def _exception(self):
        if EXCEPTION_STREAM not in self.streams:
            return None
        rva = self.streams[EXCEPTION_STREAM][1]
        thread_id = struct.unpack_from("<I", self.data, rva)[0]
        code, _flags, _record, address = struct.unpack_from("<IIQQ", self.data, rva + 8)
        context_size, context_rva = struct.unpack_from("<II", self.data, rva + 8 + 152)
        return {
            "thread": thread_id,
            "code": code,
            "address": address,
            "context": self.data[context_rva:context_rva + context_size],
        }

    def module_for(self, address):
        for module in self.modules:
            if module["base"] <= address < module["base"] + module["size"]:
                return module
        return None


def pe_identity(path):
    """(TimeDateStamp, SizeOfImage) from a PE file header."""
    with open(path, "rb") as handle:
        header = handle.read(4096)
    pe_offset = struct.unpack_from("<I", header, 0x3C)[0]
    timestamp = struct.unpack_from("<I", header, pe_offset + 8)[0]
    size_of_image = struct.unpack_from("<I", header, pe_offset + 24 + 56)[0]
    return timestamp, size_of_image


def default_symbol_store():
    env = os.environ.get("DOWAGER_SYMBOL_STORE")
    if env:
        return env
    return os.path.join(os.environ.get("LOCALAPPDATA", ""), "DowagerMod", "Symbols")


def find_symbols(store, module):
    if not os.path.isdir(store):
        return None
    for entry in sorted(os.listdir(store)):
        folder = os.path.join(store, entry)
        dll = os.path.join(folder, "CvGameCoreDLL.dll")
        pdb = os.path.join(folder, "CvGameCoreDLL.pdb")
        if os.path.isfile(dll) and os.path.isfile(pdb):
            if pe_identity(dll) == (module["timestamp"], module["size"]):
                return folder
    return None


class Symbolizer(object):
    SYMOPT_UNDNAME = 0x2
    SYMOPT_LOAD_LINES = 0x10
    SYMOPT_FAIL_CRITICAL_ERRORS = 0x200

    def __init__(self, dll_path, base, size):
        self.ok = False
        self.dbghelp = ctypes.WinDLL("dbghelp.dll")
        self.process = wt.HANDLE(0xD0A6E5)
        self.dbghelp.SymSetOptions(self.SYMOPT_UNDNAME | self.SYMOPT_LOAD_LINES | self.SYMOPT_FAIL_CRITICAL_ERRORS)
        search = os.path.dirname(dll_path).encode("mbcs")
        if not self.dbghelp.SymInitialize(self.process, ctypes.c_char_p(search), False):
            return
        load = self.dbghelp.SymLoadModuleEx
        load.restype = ctypes.c_uint64
        load.argtypes = [wt.HANDLE, wt.HANDLE, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint64,
                         wt.DWORD, ctypes.c_void_p, wt.DWORD]
        self.ok = load(self.process, None, dll_path.encode("mbcs"), None, base, size, None, 0) != 0

    def describe(self, address):
        if not self.ok:
            return None
        max_name = 512

        class SYMBOL_INFO(ctypes.Structure):
            _fields_ = [("SizeOfStruct", wt.ULONG), ("TypeIndex", wt.ULONG), ("Reserved", ctypes.c_uint64 * 2),
                        ("Index", wt.ULONG), ("Size", wt.ULONG), ("ModBase", ctypes.c_uint64),
                        ("Flags", wt.ULONG), ("Value", ctypes.c_uint64), ("Address", ctypes.c_uint64),
                        ("Register", wt.ULONG), ("Scope", wt.ULONG), ("Tag", wt.ULONG),
                        ("NameLen", wt.ULONG), ("MaxNameLen", wt.ULONG), ("Name", ctypes.c_char * max_name)]

        class IMAGEHLP_LINE64(ctypes.Structure):
            _fields_ = [("SizeOfStruct", wt.DWORD), ("Key", ctypes.c_void_p), ("LineNumber", wt.DWORD),
                        ("FileName", ctypes.c_char_p), ("Address", ctypes.c_uint64)]

        symbol = SYMBOL_INFO()
        symbol.SizeOfStruct = 88  # sizeof(SYMBOL_INFO) with a 1-char Name, as dbghelp expects
        symbol.MaxNameLen = max_name
        displacement = ctypes.c_uint64(0)
        if not self.dbghelp.SymFromAddr(self.process, ctypes.c_uint64(address), ctypes.byref(displacement),
                                        ctypes.byref(symbol)):
            return None
        text = "%s+0x%x" % (symbol.Name.decode("mbcs", "replace"), displacement.value)
        line = IMAGEHLP_LINE64()
        line.SizeOfStruct = ctypes.sizeof(IMAGEHLP_LINE64)
        line_displacement = wt.DWORD(0)
        if self.dbghelp.SymGetLineFromAddr64(self.process, ctypes.c_uint64(address), ctypes.byref(line_displacement),
                                             ctypes.byref(line)):
            text += "  [%s:%d]" % (os.path.basename(line.FileName.decode("mbcs", "replace")), line.LineNumber)
        return text


def label(dump, symbolizer, address):
    module = dump.module_for(address)
    if module is None:
        return "0x%08x (no module)" % address
    name = os.path.basename(module["path"])
    if name.lower() == GAME_DLL_NAME and symbolizer is not None:
        described = symbolizer.describe(address)
        if described:
            return "0x%08x %s!%s" % (address, name, described)
    return "0x%08x %s+0x%x" % (address, name, address - module["base"])


def scan_stack(dump, thread, game_module, max_frames):
    """Return-address candidates in CvGameCoreDLL from ESP upward."""
    stack = thread["stack"]
    esp = None
    if len(thread["context"]) >= X86_ESP_OFFSET + 4:
        esp = struct.unpack_from("<I", thread["context"], X86_ESP_OFFSET)[0]
    start = 0
    if esp is not None and thread["stack_start"] <= esp < thread["stack_start"] + len(stack):
        start = esp - thread["stack_start"]
    start -= start % 4
    found = []
    for offset in range(start, len(stack) - 3, 4):
        value = struct.unpack_from("<I", stack, offset)[0]
        if game_module["base"] <= value < game_module["base"] + game_module["size"]:
            if not found or found[-1] != value:
                found.append(value)
                if len(found) >= max_frames:
                    break
    return found


def find_flight_report(dump_path):
    """The flight-recorder report whose 'dump:' line names this dump."""
    folder = os.path.dirname(os.path.abspath(dump_path))
    name = os.path.basename(dump_path).lower()
    for entry in sorted(os.listdir(folder)):
        if not entry.lower().endswith("-flight.txt"):
            continue
        path = os.path.join(folder, entry)
        with open(path, "r") as handle:
            text = handle.read()
        match = re.search(r"^dump:\s*(.+?)\s*$", text, re.MULTILINE)
        if match and os.path.basename(match.group(1)).lower() == name:
            return path, text
    return None, None


def flight_game_thread(dump_path):
    _path, text = find_flight_report(dump_path)
    if text:
        match = re.search(r"^game_thread_id:\s*(\d+)", text, re.MULTILINE)
        if match:
            return int(match.group(1))
    return None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("dump")
    parser.add_argument("--symbols", default=default_symbol_store(),
                        help="symbol store root or a folder holding CvGameCoreDLL.dll + .pdb")
    parser.add_argument("--thread", type=int, help="only this thread id")
    parser.add_argument("--max-frames", type=int, default=25)
    args = parser.parse_args(argv)

    dump = Minidump(args.dump)
    game_module = None
    for module in dump.modules:
        if os.path.basename(module["path"]).lower() == GAME_DLL_NAME:
            game_module = module
    print("dump: %s" % args.dump)
    if game_module is None:
        print("CvGameCoreDLL.dll is not loaded in this dump.")
        return 2
    print("CvGameCoreDLL: base=0x%08x size=0x%x timestamp=0x%08x path=%s"
          % (game_module["base"], game_module["size"], game_module["timestamp"], game_module["path"]))

    folder = args.symbols
    if not os.path.isfile(os.path.join(folder, "CvGameCoreDLL.pdb")):
        folder = find_symbols(args.symbols, game_module)
    symbolizer = None
    if folder:
        dll = os.path.join(folder, "CvGameCoreDLL.dll")
        if pe_identity(dll) != (game_module["timestamp"], game_module["size"]):
            print("WARNING: %s does not match the dump's DLL; names may be wrong." % dll)
        symbolizer = Symbolizer(dll, game_module["base"], game_module["size"])
        print("symbols: %s (%s)" % (folder, "loaded" if symbolizer.ok else "FAILED to load"))
    else:
        print("symbols: NOT FOUND in %s (showing module offsets only)" % args.symbols)

    focus = []
    if dump.exception is not None:
        focus.append(dump.exception["thread"])
        print("exception: code=0x%08x at %s on thread %d"
              % (dump.exception["code"], label(dump, symbolizer, dump.exception["address"]), dump.exception["thread"]))
    game_thread = flight_game_thread(args.dump)
    if game_thread is not None:
        focus.append(game_thread)
        print("game thread (from flight report): %d" % game_thread)

    threads = sorted(dump.threads, key=lambda t: (t["id"] not in focus, focus.index(t["id"]) if t["id"] in focus else 0))
    if args.thread is not None:
        threads = [t for t in threads if t["id"] == args.thread]

    for thread in threads:
        context = thread["context"]
        if dump.exception is not None and thread["id"] == dump.exception["thread"] and dump.exception["context"]:
            context = dump.exception["context"]
            thread = dict(thread, context=context)
        eip = struct.unpack_from("<I", context, X86_EIP_OFFSET)[0] if len(context) >= X86_EIP_OFFSET + 4 else 0
        frames = scan_stack(dump, thread, game_module, args.max_frames)
        if thread["id"] not in focus and not frames and dump.module_for(eip) is not game_module:
            continue
        marker = " <== focus" if thread["id"] in focus else ""
        print("")
        print("thread %d%s" % (thread["id"], marker))
        print("  eip: %s" % label(dump, symbolizer, eip))
        for address in frames:
            print("  ... %s" % label(dump, symbolizer, address))
    return 0


if __name__ == "__main__":
    sys.exit(main())
