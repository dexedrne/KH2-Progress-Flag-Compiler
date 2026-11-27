#!/usr/bin/env python3
"""KH2FM Progress Flag Script compiler and decompiler.

Compiles a 'Progress Flag Script' text file into one world's progress flag
binary (a subfile of 00progress.bin), decompiles such a binary back into a
script, and extracts / rebuilds a whole 00progress.bin.

    progress-compiler.py your_text_file.txt          (drag and drop works too)
    progress-compiler.py compile   tt.txt [-o tt.bin]
    progress-compiler.py decompile tt.bin [-o tt.txt]
    progress-compiler.py extract   00progress.bin folder
    progress-compiler.py build     folder 00progress.bin

Python 3.9+, standard library only.
"""

import os
import re
import struct
import sys

# Constants for code types
CODE_END = 0x0
CODE_SET = 0x1
CODE_DSA_DISABLE = 0x2
CODE_DSA_ENABLE = 0x3
CODE_DSA_LOST = 0x4
CODE_DSA_RESET = 0x5
CODE_BGMSET = 0x6
CODE_RESET_PROGRESS = 0x7
CODE_MENUFLAG = 0x8
CODE_RESET_MENUFLAG = 0x9
CODE_WORLDSTATE2 = 0xa
CODE_SECOND = 0xb
CODE_SET_PROGRESS = 0xc
CODE_SCENARIO = 0xd

# List of all instruction markers
INSTRUCTION_MARKERS = [
    "[END]",
    "[SKIP]",
    "World Map:",
    "Raise Progress:",
    "Lower Progress:",
    "Spawn ID Change:",
    "Block:",
    "Unblock:",
    "Remove Warp:",
    "Add Warp:",
    "BGM Set:",
    "Lower Menu:",
    "Raise Menu:",
    # Additions that let any binary be written as a script
    "Raw:",
    "[SAME AS xxxx]",
    "[LABEL name]",
    "[USE name]",
    "[OFFSET xxxx]",
]

# World subfiles of 00progress.bin and the high byte of their Progress Flag IDs
WORLD_BASES = {
    "zz": 0x00, "es": 0x04, "tt": 0x08, "di": 0x0C, "hb": 0x10, "bb": 0x14,
    "he": 0x18, "al": 0x1C, "mu": 0x20, "po": 0x24, "lk": 0x28, "lm": 0x2C,
    "dc": 0x30, "wi": 0x34, "nm": 0x38, "wm": 0x3C, "ca": 0x40, "tr": 0x44,
    "eh": 0x48,
}

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DSA_PATH = os.path.join(SCRIPT_DIR, "DSA.bin")
DEFAULT_NAMES_DIR = os.path.join(SCRIPT_DIR, "00progress")
MANIFEST_NAME = "manifest.txt"

HEX_DIGITS = "0123456789ABCDEFabcdef"


class ScriptError(ValueError):
    """A problem in a Progress Flag Script, with the line it was found on."""

    def __init__(self, message, line=None, path=None):
        ValueError.__init__(self, message)
        self.message = message
        self.line = line
        self.path = path

    def __str__(self):
        where = ""
        if self.path and self.line:
            where = "%s, line %d: " % (self.path, self.line)
        elif self.line:
            where = "Line %d: " % self.line
        elif self.path:
            where = "%s: " % self.path
        return where + self.message


class FormatError(ValueError):
    """A binary file or an extracted folder that cannot be used as given."""


def is_hex(text):
    return bool(text) and all(c in HEX_DIGITS for c in text)


def read_text(path):
    """Read a script. UTF-8 (with or without BOM), falling back to Latin-1."""
    with open(path, "rb") as f:
        return decode_text(f.read(), path)


def decode_text(raw, path=None):
    """Bytes of a text file as text with plain line ends."""
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        try:
            text = raw.decode("utf-16")
        except UnicodeDecodeError:
            raise FormatError("%s: expected a text file" % (path or "input"))
    else:
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("latin-1")
    text = text.rstrip("\x1a")     # end-of-file mark left by old editors
    if "\x00" in text:
        raise FormatError("%s: expected a text file" % (path or "input"))
    return text


def split_lines(text):
    """Lines of a text, whichever line ends it uses."""
    return text.replace("\r\n", "\n").replace("\r", "\n").split("\n")


# --------------------------------------------------------------------------
# DSA table
# --------------------------------------------------------------------------

class DsaTable:
    """The DSA subfile: a 2 byte header, then one (world, room) pair per index.

    DSA index = (position of the pair in the file - 2) / 2.
    """

    def __init__(self, data):
        self.pairs = []
        self.index = {}
        pos = 2  # Skip 2 byte header
        while pos + 2 <= len(data):
            pair = (data[pos], data[pos + 1])
            # Same as the lookup always did: a repeated pair keeps its last index
            self.index[pair] = len(self.pairs)
            self.pairs.append(pair)
            pos += 2

    def find(self, world_id, room_id):
        """Index of a (world, room) pair, or None."""
        return self.index.get((world_id, room_id))

    def pair(self, index):
        """The (world, room) pair that compiles back to this index, or None."""
        if 0 <= index < len(self.pairs):
            pair = self.pairs[index]
            if self.index[pair] == index:
                return pair
        return None


def load_dsa_table(path=None):
    """Load DSA.bin (next to this script unless a path is given), or None."""
    try:
        with open(path or DEFAULT_DSA_PATH, "rb") as f:
            return DsaTable(f.read())
    except FileNotFoundError:
        return None


# --------------------------------------------------------------------------
# Compiler: script text -> world binary
# --------------------------------------------------------------------------

HEADER_RE = re.compile(r"^([0-9A-Fa-f]{4})(?![0-9A-Fa-f])(.*?:.*)\Z", re.S)
BRACKET_RE = re.compile(r"^\[\s*([^\]]*?)\s*\]$")
ROOM_RE = re.compile(r"^Room\s+(\S+)\s*:\s*(.*)$")
LABEL_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.\-]*\Z")

DSA_COMMANDS = {
    "Block": CODE_DSA_DISABLE,
    "Unblock": CODE_DSA_ENABLE,
    "Remove Warp": CODE_DSA_RESET,
    "Add Warp": CODE_DSA_LOST,
}
LIST_COMMANDS = {
    "Raise Progress": CODE_SET_PROGRESS,
    "Lower Progress": CODE_RESET_PROGRESS,
    "Raise Menu": CODE_MENUFLAG,
    "Lower Menu": CODE_RESET_MENUFLAG,
    "Spawn ID Change": CODE_SET,
}


class _Flag:
    def __init__(self, flag_id, line):
        self.flag_id = flag_id
        self.line = line
        self.header_line = line
        self.kind = "body"      # body / skip / offset / use / same
        self.value = 0          # data offset, literal offset, label or flag ID
        self.ended = False


class _Compiler:
    def __init__(self, dsa, path, warnings):
        self.dsa = dsa
        self.path = path
        self.warnings = warnings
        self.data = bytearray()
        self.flags = []
        self.labels = {}        # name -> (data offset, line)
        self.flag = None        # the Progress Flag being written, if any
        self.fresh = False      # True right after a header, before anything else
        self.labelled = False   # a [LABEL] opened the data outside a flag
        self.pending = None     # (kind, code, line, values) of an open list
        self.block_line = None  # line of a Block: still waiting for its Text:

    def error(self, message, line):
        return ScriptError(message, line, self.path)

    def warn(self, message, line):
        if self.warnings is not None:
            self.warnings.append(str(ScriptError(message, line, self.path)))

    # -- values ------------------------------------------------------------

    def hex_value(self, text, limit, what, line):
        if not is_hex(text):
            raise self.error("%s '%s' must be in hexadecimal" % (what, text), line)
        value = int(text, 16)
        if value > limit:
            raise self.error("%s '%s' must be between 0 and %X" % (what, text, limit), line)
        return value

    def dsa_index(self, rest, line):
        parts = rest.split()
        if len(parts) < 4 or parts[0] != "World" or parts[2] != "Room":
            raise self.error("Expected 'World XX Room YY', found '%s'" % rest, line)
        if len(parts) > 4:
            self.warn("'%s' after the room is ignored (write notes after a ';')"
                      % " ".join(parts[4:]), line)
        world_id = self.hex_value(parts[1], 0xFF, "World ID", line)
        room_id = self.hex_value(parts[3], 0xFF, "Room ID", line)
        if self.dsa is None:
            raise self.error("Could not find DSA.bin, which is needed for 'World XX Room YY'", line)
        index = self.dsa.find(world_id, room_id)
        if index is None:
            raise self.error("World %02X Room %02X not found in DSA table" % (world_id, room_id), line)
        if index > 0xFFFF:
            raise self.error("World %02X Room %02X has a DSA index that does not fit 2 bytes"
                             % (world_id, room_id), line)
        return index

    # -- output ------------------------------------------------------------

    def emit(self, payload, line):
        """Add instruction bytes to the data."""
        if self.flag is None and not self.labelled:
            self.warn("Instruction is outside any Progress Flag (no header or [LABEL] before it)", line)
            self.labelled = True
        self.fresh = False
        self.data.extend(payload)

    def emit_words(self, code, words, line):
        self.emit(bytes([code, len(words)]) + struct.pack("<%dH" % len(words), *words), line)

    def finish_pending(self):
        if self.block_line is not None:
            raise self.error("Block needs a 'Text: XXXX YYYY' line right after it", self.block_line)
        if self.pending is None:
            return
        kind, code, line, values = self.pending
        self.pending = None
        if len(values) > 0xFF:
            if kind == "spawn":
                raise self.error("Too many rooms in one Spawn ID Change (63 at most), "
                                 "start a second Spawn ID Change", line)
            raise self.error("Too many values in one list (255 at most), start a second list", line)
        self.emit_words(code, values, line)

    # -- lines -------------------------------------------------------------

    def list_entry(self, text, line):
        """Take a line as an entry of the open list. False if it is not one."""
        kind, code, _, values = self.pending
        if kind == "spawn":
            if not text.startswith("Room"):
                return False
            match = ROOM_RE.match(text)
            if not match:
                raise self.error("Invalid Room instruction format. Must be 'Room XX: A B C'", line)
            room = self.hex_value(match.group(1), 0xFF, "Room ID", line)
            numbers = match.group(2).split()
            if len(numbers) != 3:
                raise self.error("Room needs exactly 3 values (Map, Battle, Event), found %d"
                                 % len(numbers), line)
            row = [room]
            for num in numbers:
                if num == "-1":
                    row.append(0xFFFF)
                elif is_hex(num) and int(num, 16) <= 0xFF:
                    row.append(int(num, 16))
                elif is_hex(num):
                    raise self.error("Spawn ID value '%s' must be an unsigned byte (00 to FF) or -1"
                                     % num, line)
                else:
                    raise self.error("Invalid spawn ID value: '%s'" % num, line)
            values.extend(row)
            return True
        if ":" in text or text.startswith("["):
            return False
        token = text.split()[0]
        if kind == "progress":
            if not is_hex(token) or len(token) > 4:
                raise self.error("Invalid Progress Flag '%s'. Must be 'XXXX NAME' with XXXX in "
                                 "hexadecimal" % token, line)
        else:
            if not is_hex(token) or int(token, 16) > 0xFF:
                raise self.error("Invalid Menu Flag '%s'. Must be 'XX NAME' with XX in "
                                 "hexadecimal (00 to FF)" % token, line)
        values.append(int(token, 16))
        return True

    def header(self, match, line):
        if not match.group(2).endswith(":"):
            raise self.error("Unexpected text after ':' (a Progress Flag header ends with ':')", line)
        if self.flag is not None and not self.flag.ended:
            self.warn("Progress Flag %04X has no [END] before the next header"
                      % self.flag.flag_id, self.flag.line)
        flag = _Flag(int(match.group(1), 16), line)
        flag.value = len(self.data)
        self.flags.append(flag)
        self.flag = flag
        self.fresh = True
        self.labelled = False

    def bracket(self, body, text, line):
        words = body.split()
        name = words[0] if words else ""
        if body == "END":
            if self.flag is not None:
                self.flag.ended = True
            self.emit(bytes([CODE_END, 0]), line)
            self.flag = None
            self.labelled = False
            return
        if name == "LABEL" and len(words) == 2:
            label = words[1]
            if not LABEL_NAME_RE.match(label):
                raise self.error("Invalid label name '%s'" % label, line)
            if label in self.labels:
                raise self.error("Label '%s' is already defined on line %d"
                                 % (label, self.labels[label][1]), line)
            self.labels[label] = (len(self.data), line)
            if self.flag is None:
                self.labelled = True
            return
        kind = None
        if body == "SKIP":
            kind, value = "skip", 0
        elif name == "SAME" and len(words) == 3 and words[1] == "AS":
            if not is_hex(words[2]) or len(words[2]) != 4:
                raise self.error("[SAME AS xxxx] needs a 4 digit Progress Flag ID, found '%s'"
                                 % words[2], line)
            kind, value = "same", int(words[2], 16)
        elif name == "USE" and len(words) == 2:
            kind, value = "use", words[1]
        elif name == "OFFSET" and len(words) == 2:
            kind, value = "offset", self.hex_value(words[1], 0xFFFF, "Offset", line)
        if kind is None:
            raise self.error("Invalid instruction '%s'." % text, line)
        if not self.fresh:
            raise self.error("%s must be the first line after a Progress Flag header" % text, line)
        self.flag.kind = kind
        self.flag.value = value
        self.flag.line = line
        self.flag.ended = True
        self.flag = None
        self.fresh = False

    def instruction(self, name, rest, text, line):
        if name in LIST_COMMANDS:
            if rest:
                raise self.error("'%s:' takes its values on the following lines" % name, line)
            kind = "spawn" if name == "Spawn ID Change" else \
                   "progress" if name.endswith("Progress") else "menu"
            self.pending = (kind, LIST_COMMANDS[name], line, [])
        elif name == "Block":
            index = self.dsa_index(rest, line)
            self.emit(bytes([CODE_DSA_DISABLE, 3]) + struct.pack("<H", index), line)
            self.block_line = line
        elif name in DSA_COMMANDS:
            self.emit_words(DSA_COMMANDS[name], [self.dsa_index(rest, line)], line)
        elif name == "World Map":
            parts = rest.split()
            if len(parts) != 2:
                raise self.error("World Map needs exactly 2 values, found %d" % len(parts), line)
            values = [self.hex_value(p, 0xFF, "World Map value", line) for p in parts]
            self.emit(bytes([CODE_SCENARIO, 1] + values), line)
        elif name == "BGM Set":
            try:
                value = int(rest)
            except ValueError:
                raise self.error("Could not parse BGM Set value '%s' (a decimal number)" % rest, line)
            if value < -0x8000 or value > 0xFFFF:
                raise self.error("BGM Set value '%s' does not fit 2 bytes" % rest, line)
            self.emit_words(CODE_BGMSET, [value & 0xFFFF], line)
        elif name == "Raw":
            parts = rest.split()
            if not parts:
                raise self.error("Raw needs at least one hexadecimal byte", line)
            for part in parts:
                if len(part) != 2 or not is_hex(part):
                    raise self.error("Raw byte '%s' must be 2 hexadecimal digits" % part, line)
            self.emit(bytes(int(part, 16) for part in parts), line)
        elif name == "Text":
            raise self.error("Text must come right after a 'Block: World XX Room YY' line", line)
        elif name == "Room" or name.startswith("Room "):
            raise self.error("Room must come after a 'Spawn ID Change:' line", line)
        else:
            raise self.error("Invalid instruction '%s'." % text, line)

    def text_line(self, text, line):
        """The line after Block: must be 'Text: XXXX YYYY'."""
        self.block_line = None
        parts = text[5:].split()
        if len(parts) != 2:
            raise self.error("Text instruction requires exactly 2 text strings, found %d"
                             % len(parts), line)
        for text_id in parts:
            if not is_hex(text_id):
                raise self.error("Text string '%s' must be in hexadecimal." % text_id, line)
            if int(text_id, 16) > 0x7FFF:
                raise self.error("Text string '%s' must fit an unsigned short (0x0000 to 0x7FFF)"
                                 % text_id, line)
            self.data.extend(struct.pack("<H", int(text_id, 16) + 0x8000))

    def feed(self, text, line):
        if self.block_line is not None:
            if not text.startswith("Text:"):
                self.finish_pending()
            self.text_line(text, line)
            return
        if self.pending is not None:
            if self.list_entry(text, line):
                return
            self.finish_pending()
        match = HEADER_RE.match(text)
        if match:
            self.header(match, line)
            return
        match = BRACKET_RE.match(text)
        if match:
            self.bracket(match.group(1), text, line)
            return
        if ":" in text:
            name, rest = text.split(":", 1)
            self.instruction(name.strip(), rest.strip(), text, line)
            return
        # Common formatting errors
        if text.startswith("Text "):
            raise self.error("Invalid Text instruction format. Must be 'Text: XXXX YYYY'", line)
        if text.startswith("Room "):
            raise self.error("Invalid Room instruction format. Must be 'Room XX: values'", line)
        if is_hex(text[0:4]):
            raise self.error("'%s' is not inside a list. A Progress Flag header must end with ':'"
                             % text, line)
        raise self.error("Invalid instruction '%s'." % text, line)

    # -- layout ------------------------------------------------------------

    def resolve(self, index, by_id, header_size):
        seen = set()
        while True:
            flag = self.flags[index]
            if flag.kind == "body":
                return header_size + flag.value
            if flag.kind == "skip":
                return 0
            if flag.kind == "offset":
                return flag.value
            if flag.kind == "use":
                if flag.value not in self.labels:
                    raise self.error("[USE %s]: there is no [LABEL %s]" % (flag.value, flag.value),
                                     flag.line)
                return header_size + self.labels[flag.value][0]
            seen.add(index)
            targets = by_id.get(flag.value, [])
            if not targets:
                raise self.error("[SAME AS %04X]: there is no Progress Flag %04X in this file"
                                 % (flag.value, flag.value), flag.line)
            if len(targets) > 1:
                raise self.error("[SAME AS %04X]: Progress Flag %04X is defined more than once"
                                 % (flag.value, flag.value), flag.line)
            if targets[0] in seen:
                raise self.error("[SAME AS %04X] refers back to itself" % flag.value, flag.line)
            index = targets[0]

    def finish(self, last_line):
        self.finish_pending()
        if self.flag is not None and not self.flag.ended:
            self.warn("Progress Flag %04X has no [END]" % self.flag.flag_id, self.flag.line)
        by_id = {}
        for index, flag in enumerate(self.flags):
            by_id.setdefault(flag.flag_id, []).append(index)
            if index and flag.flag_id != (self.flags[0].flag_id + index) & 0xFFFF:
                self.warn("Progress Flag %04X is number %04X in this file (the game goes by "
                          "position, not by the ID written here)"
                          % (flag.flag_id, (self.flags[0].flag_id + index) & 0xFFFF), flag.header_line)
        header_size = 2 * len(self.flags)
        header = bytearray()
        for index, flag in enumerate(self.flags):
            offset = self.resolve(index, by_id, header_size)
            if offset > 0xFFFF:
                raise self.error("Progress Flag %04X starts at 0x%X, past the 0xFFFF a world "
                                 "file can address" % (flag.flag_id, offset), flag.line)
            header.extend(struct.pack("<H", offset))
        return bytes(header) + bytes(self.data)


def compile_script(text, dsa=None, path=None, warnings=None):
    """Compile Progress Flag Script text into a world binary.

    dsa is a DsaTable (only needed for Block / Unblock / Remove Warp / Add Warp).
    Problems raise ScriptError with the line number; things that compile but
    look like mistakes are appended to the warnings list when one is given.
    """
    compiler = _Compiler(dsa, path, warnings)
    line = 0
    for line, raw in enumerate(split_lines(text), 1):
        # Remove comments and strip whitespace
        stripped = raw.split(";")[0].strip()
        if stripped:
            compiler.feed(stripped, line)
    return compiler.finish(line)


def parse_instructions(text):
    """Compile script text using the DSA.bin next to this script."""
    return compile_script(text, load_dsa_table())


# --------------------------------------------------------------------------
# Names (only used to make decompiled scripts readable)
# --------------------------------------------------------------------------

class Names:
    """Progress Flag and Menu Flag names, collected from existing scripts."""

    def __init__(self):
        self.flags = {}
        self.menus = {}

    def add_script(self, text):
        mode = None
        for raw in split_lines(text):
            line = raw.split(";")[0].strip()
            if not line:
                continue
            match = HEADER_RE.match(line)
            if match:
                mode = None
                name = match.group(2).rstrip(":").strip() if match.group(2).endswith(":") else ""
                if name:
                    self.flags.setdefault(int(match.group(1), 16), name)
                continue
            if line in ("Raise Progress:", "Lower Progress:"):
                mode = "progress"
            elif line in ("Raise Menu:", "Lower Menu:"):
                mode = "menu"
            elif ":" in line or line.startswith("["):
                mode = None
            elif mode:
                parts = line.split(None, 1)
                if len(parts) == 2 and is_hex(parts[0]):
                    table = self.flags if mode == "progress" else self.menus
                    table.setdefault(int(parts[0], 16), parts[1].strip())

    @classmethod
    def load(cls, path=None):
        """Names from a script or a folder of scripts (default: the 00progress folder)."""
        names = cls()
        path = path or DEFAULT_NAMES_DIR
        if os.path.isdir(path):
            files = [os.path.join(path, n) for n in sorted(os.listdir(path))
                     if n.lower().endswith(".txt") and n != MANIFEST_NAME]
        elif os.path.isfile(path):
            files = [path]
        else:
            files = []
        for name in files:
            try:
                names.add_script(read_text(name))
            except OSError:
                pass
        return names


def _clean_name(name):
    """A name that is safe to write after a value (no comment or header marks)."""
    if not name:
        return ""
    name = name.strip()
    if not name or not name.isprintable() or any(c in name for c in ":;[]"):
        return ""
    try:
        name.encode("utf-8")
    except UnicodeEncodeError:
        return ""
    return name


# --------------------------------------------------------------------------
# Decompiler: world binary -> script text
# --------------------------------------------------------------------------

def _hex_bytes(payload):
    return " ".join("%02X" % b for b in payload)


def _render(payload, dsa, names):
    """Script lines (tabs included) for one instruction, or None for Raw."""
    code, count = payload[0], payload[1]
    words = struct.unpack("<%dH" % ((len(payload) - 2) // 2), payload[2:])
    if code == CODE_END:
        return ["\t[END]"] if count == 0 else None
    if code == CODE_SCENARIO and count == 1:
        return ["\tWorld Map: %02X %02X" % (payload[2], payload[3])]
    if code in (CODE_SET_PROGRESS, CODE_RESET_PROGRESS):
        lines = ["\tRaise Progress:" if code == CODE_SET_PROGRESS else "\tLower Progress:"]
        for word in words:
            name = _clean_name(names.flags.get(word))
            lines.append(("\t\t%04X %s" % (word, name)).rstrip())
        return lines
    if code in (CODE_MENUFLAG, CODE_RESET_MENUFLAG):
        if any(word > 0xFF for word in words):
            return None
        lines = ["\tRaise Menu:" if code == CODE_MENUFLAG else "\tLower Menu:"]
        for word in words:
            name = _clean_name(names.menus.get(word))
            lines.append(("\t\t%02X %s" % (word, name)).rstrip())
        return lines
    if code == CODE_SET:
        if count % 4:
            return None
        lines = ["\tSpawn ID Change:"]
        for i in range(0, count, 4):
            if words[i] > 0xFF or any(w > 0xFF and w != 0xFFFF for w in words[i + 1:i + 4]):
                return None
            values = " ".join("-1" if w == 0xFFFF else "%02X" % w for w in words[i + 1:i + 4])
            lines.append("\t\tRoom %02X: %s" % (words[i], values))
        return lines
    if code == CODE_BGMSET and count == 1:
        return ["\tBGM Set: %d" % words[0]]
    if code in (CODE_DSA_DISABLE, CODE_DSA_ENABLE, CODE_DSA_LOST, CODE_DSA_RESET):
        pair = dsa.pair(words[0]) if (dsa is not None and words) else None
        if pair is None:
            return None
        room = "World %02X Room %02X" % pair
        if code == CODE_DSA_DISABLE:
            if count != 3 or words[1] < 0x8000 or words[2] < 0x8000:
                return None
            return ["\tBlock: " + room,
                    "\t\tText: %04X %04X" % (words[1] - 0x8000, words[2] - 0x8000)]
        if count != 1:
            return None
        command = {CODE_DSA_ENABLE: "Unblock", CODE_DSA_LOST: "Add Warp",
                   CODE_DSA_RESET: "Remove Warp"}[code]
        return ["\t%s: %s" % (command, room)]
    return None


def _split_instructions(data, start):
    """Cut the data after the header into [(offset, bytes, is_end, is_complete)]."""
    items = []
    pos = start
    while pos < len(data):
        size = 2
        if pos + 2 <= len(data) and data[pos] != CODE_END:
            size = 2 + 2 * data[pos + 1]
        if pos + size > len(data):
            items.append((pos, data[pos:], False, False))   # cut short: kept as Raw
            break
        payload = data[pos:pos + size]
        items.append((pos, payload, payload == b"\x00\x00", True))
        pos += size
    return items


def _longest_increasing(values):
    """Positions of a longest strictly increasing run of the non-None values."""
    best = []       # best[k] = position ending the smallest-tailed run of length k+1
    previous = {}
    for pos, value in enumerate(values):
        if value is None:
            continue
        lo, hi = 0, len(best)
        while lo < hi:
            mid = (lo + hi) // 2
            if values[best[mid]] < value:
                lo = mid + 1
            else:
                hi = mid
        previous[pos] = best[lo - 1] if lo else None
        if lo == len(best):
            best.append(pos)
        elif values[best[lo]] != value:     # of equal values the first one stays
            best[lo] = pos
    chosen = set()
    pos = best[-1] if best else None
    while pos is not None:
        chosen.add(pos)
        pos = previous[pos]
    return chosen


def decompile_world(data, dsa=None, names=None, base=0):
    """Decompile a world binary into Progress Flag Script text.

    compile_script(decompile_world(x), dsa) == x for any x; what the plain
    instructions cannot say is written with Raw / [SAME AS] / [LABEL] / [USE]
    / [OFFSET]. base is the high byte of the Progress Flag IDs (tt = 0x08).
    """
    data = bytes(data)
    names = names or Names()
    # The header is a list of offsets with no count: it ends where the data starts
    count = len(data) // 2
    pos = 0
    while pos < count:
        offset = struct.unpack_from("<H", data, 2 * pos)[0]
        if offset:
            count = min(count, max(offset // 2, pos + 1))
        pos += 1
    offsets = list(struct.unpack_from("<%dH" % count, data, 0))
    start = 2 * count
    first_id = base << 8
    if first_id + count - 1 > 0xFFFF:
        first_id = 0

    items = _split_instructions(data, start)
    boundaries = set(item[0] for item in items)
    boundaries.add(len(data))

    # Blocks: runs of instructions up to and including an [END]
    blocks = []
    current = []
    for item in items:
        current.append(item)
        if item[2]:
            blocks.append(current)
            current = []
    if current:
        blocks.append(current)
    block_at = dict((block[0][0], index) for index, block in enumerate(blocks))

    # Flags written with their instructions under them, in file order
    owners = _longest_increasing([block_at.get(o) if o else None for o in offsets])
    owner_of = dict((offsets[i], i) for i in owners)

    unique_ids = count <= 0x10000   # past that the 4 digit IDs repeat
    labels = {}
    directives = {}
    sharers = {}
    for index, offset in enumerate(offsets):
        if index in owners:
            continue
        if offset == 0:
            directives[index] = "[SKIP]"
        elif offset in owner_of and unique_ids:
            directives[index] = "[SAME AS %04X]" % (first_id + owner_of[offset])
            sharers.setdefault(owner_of[offset], []).append("%04X" % (first_id + index))
        elif offset in boundaries:
            labels[offset] = "L_%04X" % offset
            directives[index] = "[USE L_%04X]" % offset
        else:
            directives[index] = "[OFFSET %04X]" % offset

    out = []

    def write_block(block, detached):
        if detached:
            start_offset = block[0][0]
            out.append("[LABEL %s]" % labels.pop(start_offset, "UNUSED_%04X" % start_offset))
        for offset, payload, _, complete in block:
            if offset in labels:
                out.append("\t[LABEL %s]" % labels.pop(offset))
            lines = _render(payload, dsa, names) if complete else None
            if lines is not None:
                try:
                    if compile_script("\n".join(lines), dsa) != payload:
                        lines = None
                except ScriptError:
                    lines = None
            if lines is None:
                lines = ["\tRaw: " + _hex_bytes(payload)]
            out.extend(lines)
        out.append("")

    cursor = 0
    for index, offset in enumerate(offsets):
        flag_id = (first_id + index) & 0xFFFF
        name = _clean_name(names.flags.get(flag_id)) if unique_ids else ""
        header = ("%04X %s" % (flag_id, name)).rstrip() + ":"
        if index in owners:
            while cursor < block_at[offset]:
                write_block(blocks[cursor], True)
                cursor += 1
            out.append(header)
            if index in sharers:
                out.append("\t; shared: also runs for " + " ".join(sharers[index]))
            write_block(blocks[cursor], False)
            cursor += 1
        else:
            out.append(header)
            out.append("\t" + directives[index])
            out.append("")
    while cursor < len(blocks):
        write_block(blocks[cursor], True)
        cursor += 1
    if len(data) in labels:
        out.append("[LABEL %s]" % labels.pop(len(data)))
        out.append("")
    text = "\n".join(out)
    if compile_script(text, dsa) != data:
        raise FormatError("internal error: the decompiled script does not compile back to "
                          "the same bytes, please report this file")
    return text


# --------------------------------------------------------------------------
# 00progress.bin (BAR container)
# --------------------------------------------------------------------------

BAR_MAGIC = b"BAR\x01"
ALIGNMENTS = (16, 8, 4, 2, 1)
SAFE_NAME_RE = re.compile(r"^[A-Za-z0-9_]{1,4}\Z")
SAFE_FILE_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.\-]*\Z")
# Not usable as file names on Windows
RESERVED_FILE_STEMS = (("con", "prn", "aux", "nul")
                       + tuple("com%d" % i for i in range(1, 10))
                       + tuple("lpt%d" % i for i in range(1, 10)))
INLINE_PAD_LIMIT = 32   # longer non-zero filler goes into its own file


class BarEntry:
    """One subfile of a BAR container."""

    def __init__(self, type_id, name, data, offset=None, index=None):
        self.type_id = type_id      # 4 bytes: type and its flag word
        self.name = name            # the 4 name bytes
        self.data = data
        self.offset = offset        # where the data is in the file
        self.index = index          # position in the table of contents
        self.pad = b""              # exact bytes in front of the subfile, before aligning
        self.align = None           # its own alignment; None = the default
        self.overlap = 0            # bytes back from the end of data already stored
        self.script = None
        self.file = None
        self.where = None


def _align_up(value, alignment):
    return (value + alignment - 1) // alignment * alignment


def parse_bar(data):
    """Read a BAR file: (8 reserved header bytes, [BarEntry] in table order)."""
    if len(data) < 16 or data[:4] != BAR_MAGIC:
        raise FormatError("not a BAR file (it does not start with 'BAR' 01)")
    count = struct.unpack_from("<I", data, 4)[0]
    if 16 + 16 * count > len(data):
        raise FormatError("BAR header says %d subfiles, the file is too small for that" % count)
    entries = []
    for i in range(count):
        type_id, name, offset, size = struct.unpack_from("<I4sII", data, 16 + 16 * i)
        if offset + size > len(data):
            raise FormatError("subfile %d (%s) runs past the end of the file"
                              % (i, _entry_label(name)))
        entries.append(BarEntry(type_id, name, data[offset:offset + size], offset, i))
    return data[8:16], entries


def _entry_label(name):
    text = name.rstrip(b"\x00").decode("latin-1")
    if SAFE_NAME_RE.match(text) and text.encode("latin-1").ljust(4, b"\x00") == name:
        return text
    return "#" + name.hex().upper()


def _entry_name(label):
    if label.startswith("#"):
        if len(label) != 9 or not is_hex(label[1:]):
            raise ValueError("name '%s' must be '#' and 8 hexadecimal digits" % label)
        return bytes.fromhex(label[1:])
    if not SAFE_NAME_RE.match(label):
        raise ValueError("name '%s' must be 1 to 4 letters, digits or '_'" % label)
    return label.encode("ascii").ljust(4, b"\x00")


def bar_layout(data):
    """Work out how a BAR file is laid out.

    Returns (default alignment, reserved bytes, entries in the order their data
    is stored, bytes after the last subfile). Each entry gets .pad and .align (empty
    and None when the default alignment puts it where it is).
    """
    reserved, entries = parse_bar(data)
    stored = sorted(entries, key=lambda e: (e.offset, len(e.data) != 0, e.index))
    table_end = 16 + 16 * len(entries)
    cursor = table_end
    for entry in stored:
        if entry.offset < table_end:
            raise FormatError("subfile %d (%s) overlaps the table of contents"
                              % (entry.index, _entry_label(entry.name)))
        entry.overlap = max(0, cursor - entry.offset)
        entry.gap = (cursor, data[cursor:entry.offset])
        cursor = max(cursor, entry.offset + len(entry.data))
    tail = data[cursor:]

    def fits(entry, alignment, keep=0):
        """Is the gap 'keep' bytes of filler and then padding up to this alignment?"""
        start, gap = entry.gap
        return (not any(gap[keep:])
                and _align_up(start + keep, alignment) == entry.offset)

    # The alignment most subfiles follow; the others get their own align= and pad=
    default = max(ALIGNMENTS, key=lambda a: (sum(fits(e, a) for e in stored), a))
    for entry in stored:
        if entry.overlap or fits(entry, default):
            continue
        gap = entry.gap[1]
        # As little filler as possible, with the usual padding after it
        for keep in range(len(gap.rstrip(b"\x00")), len(gap) + 1):
            choice = [a for a in (default,) + ALIGNMENTS if fits(entry, a, keep)]
            if choice:
                entry.pad = gap[:keep]
                entry.align = choice[0] if choice[0] != default else None
                break
    return default, reserved, stored, tail


def build_bar(reserved, default_align, entries, tail=b""):
    """Write a BAR file from entries in the order their data is stored.

    entry.index is the position in the table of contents. In front of each
    subfile go entry.pad and then zeros up to entry.align (or the default).
    """
    count = len(entries)
    if sorted(entry.index for entry in entries) != list(range(count)):
        raise FormatError("internal error: bad table positions")
    table = [b""] * count
    body = bytearray()
    base = 16 + 16 * count
    for entry in entries:
        if entry.overlap:
            start = len(body) - entry.overlap
            shared = min(entry.overlap, len(entry.data))
            if start < 0 or entry.pad or entry.align:
                raise FormatError("%s: invalid overlap with preceding data" % entry.where)
            if body[start:start + shared] != entry.data[:shared]:
                raise FormatError("%s: shared bytes differ; remove overlap= to store this entry separately"
                                  % entry.where)
            offset = base + start
        else:
            body.extend(entry.pad)
            position = base + len(body)
            offset = _align_up(position, entry.align or default_align)
            body.extend(b"\x00" * (offset - position))
            shared = 0
        if offset + len(entry.data) > 0xFFFFFFFF:
            raise FormatError("the file is too large for a BAR container")
        table[entry.index] = struct.pack("<I4sII", entry.type_id, entry.name,
                                         offset, len(entry.data))
        body.extend(entry.data[shared:])
    return (BAR_MAGIC + struct.pack("<I", count) + reserved
            + b"".join(table) + bytes(body) + tail)


def _fields(tokens, where):
    fields = {}
    for token in tokens:
        if "=" not in token:
            raise FormatError("%s: expected key=value, found '%s'" % (where, token))
        key, value = token.split("=", 1)
        if key in fields:
            raise FormatError("%s: '%s' is given twice" % (where, key))
        fields[key] = value
    return fields


def _field_number(fields, key, low, high, where):
    text = fields.pop(key, None)
    if text is None:
        return None
    digits = text.lstrip("0") or "0"
    if (not text.isascii() or not text.isdigit() or len(digits) > len(str(high))
            or not low <= int(digits) <= high):
        raise FormatError("%s: %s= must be a number from %d to %d, found '%s'"
                          % (where, key, low, high, text))
    return int(digits)


def _field_bytes(fields, key, folder, where):
    """A pad=N / padhex=HEX / padfile=NAME group of fields as bytes, or None."""
    given = [k for k in (key, key + "hex", key + "file") if k in fields]
    if len(given) > 1:
        raise FormatError("%s: give only one of %s" % (where, ", ".join(k + "=" for k in given)))
    if not given:
        return None
    text = fields.pop(given[0])
    if given[0] == key:
        fields[key] = text
        return b"\x00" * _field_number(fields, key, 0, 0xFFFFFFFF, where)
    if given[0] == key + "hex":
        if not is_hex(text) or len(text) % 2:
            raise FormatError("%s: %s= must be hexadecimal bytes, found '%s'"
                              % (where, given[0], text))
        return bytes.fromhex(text)
    return _read_member(folder, text, where)


def _read_member(folder, name, where):
    """Read a file of an extracted folder. Only plain names inside it are allowed."""
    if not SAFE_FILE_RE.match(name) or name == MANIFEST_NAME:
        raise FormatError("%s: '%s' is not a plain file name inside the folder" % (where, name))
    path = os.path.join(folder, name)
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError as e:
        raise FormatError("%s: cannot read %s (%s)" % (where, path, e.strerror or e))


def _pad_fields(key, gap, file_name, files):
    """Manifest field for filler bytes; long non-zero filler goes into a file."""
    if not any(gap):
        return "%s=%d" % (key, len(gap))
    if len(gap) <= INLINE_PAD_LIMIT:
        return "%shex=%s" % (key, gap.hex().upper())
    files[file_name] = gap
    return "%sfile=%s" % (key, file_name)


def extract_bar(data, folder, names=None, log=None):
    """Extract every subfile of a 00progress.bin into a folder.

    World subfiles become Progress Flag Scripts (name.txt), everything else is
    kept as it is (name.bin). manifest.txt records the order and the layout.
    The folder is checked to build back into exactly the same bytes.
    """
    data = bytes(data)
    default, reserved, stored, tail = bar_layout(data)
    names = names if names is not None else Names.load()
    dsa = None
    for entry in sorted(stored, key=lambda e: e.index):
        if entry.name == b"dsa\x00":
            dsa = DsaTable(entry.data)
    files = {}
    used = set([os.path.splitext(MANIFEST_NAME)[0]])

    def new_file(stem, extension, content):
        # No two files share a name before the extension, so compiling
        # name.txt on its own can never replace another subfile's name.bin
        unique = stem
        number = 1
        while unique.lower() in used:
            number += 1
            unique = "%s_%d" % (stem, number)
        used.add(unique.lower())
        files[unique + extension] = content
        return unique + extension

    bar_fields = ["align=%d" % default]
    if any(reserved):
        bar_fields.append("reserved=%s" % reserved.hex().upper())
    if tail:
        pad_files = {}
        bar_fields.append(_pad_fields("tailpad", tail, "tail", pad_files))
        for content in pad_files.values():
            bar_fields[-1] = "tailpadfile=%s" % new_file("tail", ".bin", content)
    lines = [
        "; Layout of a KH2FM 00progress.bin. One 'entry' per subfile, in the order they",
        "; are stored in the file.",
        ";   script=  a Progress Flag Script, compiled when the file is built",
        ";   file=    kept exactly as it is",
        "; Subfiles start on a multiple of 'align' bytes. An entry can have its own align=,",
        "; pad= / padhex= / padfile= for extra bytes in front of it (before the alignment),",
        "; and index= when its place in the table of contents is not its place in this list.",
        "bar " + " ".join(bar_fields),
    ]
    in_order = _longest_increasing([entry.index for entry in stored])
    for position, entry in enumerate(stored):
        label = _entry_label(entry.name)
        stem = label.lower()
        if label.startswith("#") or stem in RESERVED_FILE_STEMS:
            stem = "entry%02d" % entry.index
        fields = ["name=%s" % label, "type=0x%X" % entry.type_id]
        if label in WORLD_BASES:
            try:
                text = decompile_world(entry.data, dsa, names, WORLD_BASES[label])
            except (FormatError, ScriptError) as e:
                raise FormatError("world %s: %s" % (label, e)) from e
            fields.append("script=%s" % new_file(stem, ".txt", text.encode("utf-8")))
        else:
            fields.append("file=%s" % new_file(stem, ".bin", entry.data))
        if entry.pad:
            pad_files = {}
            fields.append(_pad_fields("pad", entry.pad, "pad", pad_files))
            for content in pad_files.values():
                fields[-1] = "padfile=%s" % new_file("before_" + stem, ".bin", content)
        if entry.overlap:
            fields.append("overlap=%d" % entry.overlap)
        if entry.align is not None:
            fields.append("align=%d" % entry.align)
        if position not in in_order:
            fields.append("index=%d" % entry.index)
        lines.append("entry " + " ".join(fields))
    files[MANIFEST_NAME] = ("\n".join(lines) + "\n").encode("utf-8")

    os.makedirs(folder, exist_ok=True)
    for file_name, content in files.items():
        with open(os.path.join(folder, file_name), "wb") as f:
            f.write(content)
    if build_folder(folder) != data:
        raise FormatError("internal error: the extracted folder does not build back to the "
                          "same bytes, please report this file")
    return sorted(files)


def build_folder(folder, dsa_path=None, warnings=None):
    """Build a 00progress.bin from a folder made by extract_bar."""
    manifest_path = os.path.join(folder, MANIFEST_NAME)
    if not os.path.isfile(manifest_path):
        raise FormatError("%s: no %s here (make the folder with 'extract')" % (folder, MANIFEST_NAME))
    default_align = 4
    reserved = b"\x00" * 8
    tail = b""
    seen_bar = False
    entries = []
    for number, raw in enumerate(split_lines(read_text(manifest_path)), 1):
        where = "%s, line %d" % (manifest_path, number)
        tokens = raw.split(";")[0].split()
        if not tokens:
            continue
        if tokens[0] not in ("bar", "entry"):
            raise FormatError("%s: expected 'bar' or 'entry', found '%s'" % (where, tokens[0]))
        fields = _fields(tokens[1:], where)
        if tokens[0] == "bar":
            if seen_bar:
                raise FormatError("%s: there can be only one 'bar' line" % where)
            seen_bar = True
            default_align = _field_number(fields, "align", 1, 0x10000, where) or default_align
            if "reserved" in fields:
                text = fields.pop("reserved")
                if not is_hex(text) or len(text) != 16:
                    raise FormatError("%s: reserved= must be 16 hexadecimal digits" % where)
                reserved = bytes.fromhex(text)
            tail = _field_bytes(fields, "tailpad", folder, where) or b""
        else:
            entry = BarEntry(0, b"", b"")
            for key in ("name", "type"):
                if key not in fields:
                    raise FormatError("%s: entry needs %s=" % (where, key))
            try:
                entry.name = _entry_name(fields.pop("name"))
            except ValueError as e:
                raise FormatError("%s: %s" % (where, e))
            text = fields.pop("type")
            if not re.match(r"^(0[xX][0-9A-Fa-f]{1,8}|[0-9]{1,9})\Z", text):
                raise FormatError("%s: type= must be a number like 0x2, found '%s'" % (where, text))
            entry.type_id = int(text, 16 if text[:2].lower() == "0x" else 10)
            entry.align = _field_number(fields, "align", 1, 0x10000, where)
            entry.overlap = _field_number(fields, "overlap", 1, 0xFFFFFFFF, where) or 0
            entry.pad = _field_bytes(fields, "pad", folder, where) or b""
            entry.index = _field_number(fields, "index", 0, 0xFFFFFF, where)
            entry.script = fields.pop("script", None)
            entry.file = fields.pop("file", None)
            if (entry.script is None) == (entry.file is None):
                raise FormatError("%s: entry needs either script= or file=" % where)
            entry.where = where
            entries.append(entry)
        if fields:
            raise FormatError("%s: unknown field '%s='" % (where, sorted(fields)[0]))

    if not seen_bar:
        raise FormatError("%s: there is no 'bar' line, this is not a folder made by 'extract'"
                          % manifest_path)

    # Table positions: index= where given, the rest in the order listed
    taken = {}
    for entry in entries:
        if entry.index is not None:
            if entry.index >= len(entries):
                raise FormatError("%s: index=%d, but there are only %d entries"
                                  % (entry.where, entry.index, len(entries)))
            if entry.index in taken:
                raise FormatError("%s: index=%d is already used" % (entry.where, entry.index))
            taken[entry.index] = entry
    free = (i for i in range(len(entries)) if i not in taken)
    for entry in entries:
        if entry.index is None:
            entry.index = next(free)

    for entry in entries:
        if entry.file is not None:
            entry.data = _read_member(folder, entry.file, entry.where)
    dsa = None
    if dsa_path:
        dsa = load_dsa_table(dsa_path)
        if dsa is None:
            raise FormatError("cannot read the DSA file %s" % dsa_path)
    else:
        for entry in sorted(entries, key=lambda e: e.index):
            if entry.name == b"dsa\x00" and entry.file is not None:
                dsa = DsaTable(entry.data)
        if dsa is None:
            dsa = load_dsa_table()
    for entry in entries:
        if entry.script is not None:
            raw = _read_member(folder, entry.script, entry.where)
            path = os.path.join(folder, entry.script)
            entry.data = compile_script(decode_text(raw, path), dsa, path, warnings)
    return build_bar(reserved, default_align, entries, tail)


# --------------------------------------------------------------------------
# Command line
# --------------------------------------------------------------------------

def process_file(filepath, output_path=None, dsa_path=None, warnings=None):
    """Compile one script file. The .bin is written next to it unless a path is given."""
    if output_path is None:
        output_path = os.path.splitext(filepath)[0] + ".bin"
    if _same_file(filepath, output_path):
        raise FormatError("the output would replace the script itself, give another name with -o")
    text = read_text(filepath)
    dsa = load_dsa_table(dsa_path)
    if dsa is None and dsa_path:
        raise FormatError("cannot read the DSA file %s" % dsa_path)
    binary_data = compile_script(text, dsa, filepath, warnings)

    with open(output_path, "wb") as f:
        f.write(binary_data)

    return binary_data


def _print_warnings(warnings, limit=10):
    for message in warnings[:limit]:
        print("Warning: " + message, file=sys.stderr)
    if len(warnings) > limit:
        print("Warning: ... and %d more" % (len(warnings) - limit), file=sys.stderr)


def _legacy_main(argv):
    """The original interface: script files as arguments (drag and drop)."""
    import argparse

    parser = argparse.ArgumentParser(
        description="Process KH2 progress flag files.",
        epilog="Commands: compile, decompile, extract, build "
               "(for example: %(prog)s decompile -h)")
    parser.add_argument("files", nargs="*", help="Text files to process")
    parser.add_argument("--cli", action="store_true",
                        help="Run in command line mode (no input prompts)")
    args = parser.parse_args(argv)

    interactive = not args.cli and sys.stdin is not None and sys.stdin.isatty()
    # Check if files were provided
    if not args.files:
        if not args.cli:
            print("Please drag a text file onto this script to process it.")
            if interactive:
                input("Press Enter to exit...")
        return 1

    success = True
    warned = False
    # Process each file that was provided
    for filepath in args.files:
        output_path = os.path.splitext(filepath)[0] + ".bin"
        warnings = []
        try:
            print("Processing file: %s" % filepath)
            if _is_bar(filepath):
                raise FormatError("this is a whole 00progress.bin. To turn it into scripts use: "
                                  "progress-compiler.py extract \"%s\" my_folder" % filepath)
            if filepath.lower().endswith(".bin"):
                raise FormatError("this is a binary file. To turn it into a script use: "
                                  "progress-compiler.py decompile \"%s\"" % filepath)
            process_file(filepath, output_path, warnings=warnings)
            _print_warnings(warnings)
            warned = warned or bool(warnings)
            print("Successfully processed %s" % filepath)
            print("Output saved to %s" % output_path)
        except (ScriptError, FormatError) as e:
            success = False
            print("Error processing %s: %s" % (filepath, e))
        except OSError as e:
            success = False
            print("Error processing %s: %s" % (filepath, e.strerror or e))
        except Exception as e:
            success = False
            print("Error processing %s: %s" % (filepath, e))
            print("Full error details:")
            import traceback
            traceback.print_exc()

    if not success:
        print("\nErrors occurred during processing.")
    if interactive and (warned or not success):
        # Keep a drag and drop window open long enough to read the messages
        input("Press Enter to exit...")
    return 0 if success else 1


def _same_file(one, other):
    try:
        return os.path.samefile(one, other)
    except OSError:
        return os.path.abspath(one) == os.path.abspath(other)


def _check_names_path(path):
    if path and not os.path.exists(path):
        raise FormatError("--names: there is no file or folder %s" % path)


def _is_bar(path):
    try:
        with open(path, "rb") as f:
            return f.read(4) == BAR_MAGIC
    except OSError:
        return False


def _write_new(path, content, force):
    if os.path.exists(path) and not force:
        raise FormatError("%s already exists (use --force to replace it)" % path)
    with open(path, "wb") as f:
        f.write(content)


def _command_main(argv):
    import argparse

    parser = argparse.ArgumentParser(
        prog=os.path.basename(sys.argv[0]),
        description="KH2FM Progress Flag Script compiler and decompiler.",
        epilog="Drag and drop or batch compile: %(prog)s [--cli] FILE.txt [FILE.txt ...]")
    commands = parser.add_subparsers(dest="command", metavar="command")
    commands.required = True

    p = commands.add_parser("compile", help="script (.txt) -> world binary (.bin)")
    p.add_argument("script")
    p.add_argument("-o", "--output", help="output file (default: the script's name with .bin)")
    p.add_argument("--dsa", help="DSA file to look rooms up in (default: DSA.bin next to this script)")

    p = commands.add_parser("decompile", help="world binary (.bin) -> script (.txt)")
    p.add_argument("binary")
    p.add_argument("-o", "--output", help="output file (default: the binary's name with .txt)")
    p.add_argument("--dsa", help="DSA file to look rooms up in (default: DSA.bin next to this script)")
    p.add_argument("--world", help="world of the file, for the Progress Flag IDs "
                                   "(default: taken from the file name, like tt.bin)")
    p.add_argument("--names", help="script or folder of scripts to take flag names from "
                                   "(default: the 00progress folder next to this script)")
    p.add_argument("-f", "--force", action="store_true", help="replace the output file if it exists")

    p = commands.add_parser("extract", help="00progress.bin -> folder of scripts")
    p.add_argument("bar", metavar="00progress.bin")
    p.add_argument("folder")
    p.add_argument("--names", help="script or folder of scripts to take flag names from "
                                   "(default: the 00progress folder next to this script)")
    p.add_argument("-f", "--force", action="store_true",
                   help="write into the folder even if it is not empty")

    p = commands.add_parser("build", help="folder of scripts -> 00progress.bin")
    p.add_argument("folder")
    p.add_argument("bar", metavar="00progress.bin")
    p.add_argument("--dsa", help="DSA file to look rooms up in (default: the folder's own dsa subfile)")

    args = parser.parse_args(argv)
    warnings = []
    try:
        if args.command == "compile":
            output = args.output or os.path.splitext(args.script)[0] + ".bin"
            data = process_file(args.script, output, args.dsa, warnings)
            _print_warnings(warnings)
            print("%s -> %s (%d bytes)" % (args.script, output, len(data)))
        elif args.command == "decompile":
            _check_names_path(args.names)
            with open(args.binary, "rb") as f:
                data = f.read()
            if data[:4] == BAR_MAGIC:
                raise FormatError("%s is a whole 00progress.bin, use: extract \"%s\" my_folder"
                                  % (args.binary, args.binary))
            world = (args.world or os.path.splitext(os.path.basename(args.binary))[0]).lower()
            if args.world and world not in WORLD_BASES:
                raise FormatError("unknown world '%s' (one of: %s)"
                                  % (args.world, " ".join(sorted(WORLD_BASES))))
            dsa = load_dsa_table(args.dsa)
            if dsa is None:
                if args.dsa:
                    raise FormatError("cannot read the DSA file %s" % args.dsa)
                print("Warning: could not find DSA.bin, rooms are written as Raw", file=sys.stderr)
            if world not in WORLD_BASES:
                print("Warning: '%s' is not a world name, the Progress Flags are numbered from "
                      "0000 (use --world)" % world, file=sys.stderr)
            output = args.output or os.path.splitext(args.binary)[0] + ".txt"
            if _same_file(args.binary, output):
                raise FormatError("the output would replace the binary itself, "
                                  "give another name with -o")
            text = decompile_world(data, dsa, Names.load(args.names), WORLD_BASES.get(world, 0))
            _write_new(output, text.encode("utf-8"), args.force)
            print("%s -> %s" % (args.binary, output))
        elif args.command == "extract":
            _check_names_path(args.names)
            with open(args.bar, "rb") as f:
                data = f.read()
            if os.path.exists(args.folder) and not args.force:
                if not os.path.isdir(args.folder) or os.listdir(args.folder):
                    raise FormatError("%s already exists and is not an empty folder "
                                      "(use --force to write into it)" % args.folder)
            files = extract_bar(data, args.folder, Names.load(args.names))
            print("%s -> %s (%d files, checked: builds back to the same bytes)"
                  % (args.bar, args.folder, len(files)))
        elif args.command == "build":
            if (os.path.isdir(args.folder) and os.path.exists(args.bar)
                    and any(_same_file(args.bar, os.path.join(args.folder, name))
                            for name in os.listdir(args.folder))):
                raise FormatError("the output would replace a file of the folder being built, "
                                  "write it somewhere else")
            data = build_folder(args.folder, args.dsa, warnings)
            _print_warnings(warnings)
            with open(args.bar, "wb") as f:
                f.write(data)
            print("%s -> %s (%d bytes)" % (args.folder, args.bar, len(data)))
    except (ScriptError, FormatError) as e:
        print("Error: %s" % e, file=sys.stderr)
        return 1
    except OSError as e:
        print("Error: %s: %s" % (e.filename or "file", e.strerror or e), file=sys.stderr)
        return 1
    return 0


COMMANDS = ("compile", "decompile", "extract", "build")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    for stream in (sys.stdout, sys.stderr):
        # A name the console cannot show must not stop the work
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(errors="backslashreplace")
            except (ValueError, OSError):
                pass
    if argv and (argv[0] in COMMANDS or argv in (["-h"], ["--help"])):
        return _command_main(argv)
    return _legacy_main(argv)


if __name__ == "__main__":
    sys.exit(main())
