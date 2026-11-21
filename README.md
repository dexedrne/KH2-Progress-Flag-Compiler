# Introduction
This python script is designed to take a 'Progress Flag Script' text file and compile it into a hex format that be can be read by KH2FM.

You can drag and drop your text file onto the python script directly, or you can call it via Command Line. Here's an example.

>py progress-compiler.py "your_text_file.txt"

The script can also go the other way and work on a whole 00progress.bin. These are the commands, they are explained further down.

```
py progress-compiler.py compile   tt.txt
py progress-compiler.py decompile tt.bin
py progress-compiler.py extract   00progress.bin my_folder
py progress-compiler.py build     my_folder 00progress.bin
```

It needs Python 3.9 or newer and nothing else.

I would recommend using the Progress Flag Scripts in the '00progress' folder as a base. Those are Progress Flag Scripts for each world in KH2. If used with the compiler, they will create the exact same hex file as they are found in a vanilla 00progress.bin file.

Credit to Num and his 00progress-Scripts, they were the base I used to create this tool. https://github.com/1234567890num/00progress-Scripts


# Commands
Dragging a text file onto the script, or giving it one or more text files, still works the way it always did: each "name.txt" is compiled into "name.bin" next to it. Add `--cli` to never be asked to press Enter. If a script has a mistake, the error tells you the file and the line number, and nothing is written for that file.

* **compile** turns one Progress Flag Script into one world's hex file.
	```
	py progress-compiler.py compile tt.txt
	py progress-compiler.py compile tt.txt -o out/tt.bin --dsa my_DSA.bin
	```
	Without `--dsa` it uses the "DSA.bin" next to the script, like before.

* **decompile** turns one world's hex file back into a Progress Flag Script.
	```
	py progress-compiler.py decompile tt.bin
	py progress-compiler.py decompile something.bin --world tt -o tt_new.txt
	```
	The world decides how the Progress Flags are numbered (tt starts at 0800). It is taken from the file name, or from `--world`. If neither is a world, the flags are numbered from 0000 and you get a warning. Names for the flags are taken from the scripts in the '00progress' folder, or from the script or folder you give with `--names`. Names are only there for you to read, the compiler does not use them. Rooms are looked up in the "DSA.bin" next to the script, so for a world taken out of a 00progress.bin with a modified DSA give that DSA with `--dsa`. An existing text file is not replaced unless you add `--force`.

* **extract** takes a whole 00progress.bin apart into a folder.
	```
	py progress-compiler.py extract 00progress.bin my_folder
	```
	Every world becomes a Progress Flag Script ("tt.txt", "hb.txt" and so on). Every other subfile (the DSA and the rest) is saved exactly as it is ("dsa.bin", "wlds.bin" and so on). A "manifest.txt" lists the subfiles in order together with how they are laid out in the file. Rooms are looked up in the DSA of the file you are extracting, so a 00progress.bin with a modified DSA comes out right. `--names` works like it does for decompile. The folder has to be new or empty, unless you add `--force`.

* **build** makes a 00progress.bin from such a folder.
	```
	py progress-compiler.py build my_folder 00progress.bin
	```
	The scripts are compiled with the "dsa.bin" in the folder (or the file you give with `--dsa`), the other files are copied in, and the offsets and sizes are worked out again. So you can extract, edit the scripts with a text editor, and build.


# The Round-Trip Guarantee
Decompiling a file and compiling the result gives back the same file, byte for byte. Extracting a 00progress.bin and building the folder again gives back the same 00progress.bin, byte for byte. This is true for any file, not only for a vanilla one, and `decompile` and `extract` check it themselves every time before they finish.

For a vanilla file the decompiled scripts read the same as the ones in the '00progress' folder. A file that was edited by hand or by another tool can contain things the instructions below have no words for, such as several Progress Flags that share one set of instructions, or an instruction the game does not normally use. Those are written with the extra instructions at the end of the next section, so nothing is ever lost or tidied away.

To check this on your own files, see the Tests section at the bottom.


# KH2FM's Progress Flag File Structure
The "world.bin" files have a structure with a Header, then the Progress Flag instructions.

The Header contains offsets to the start of each Progress Flag in the hex file. They are a ushort in length and are in little-Endian. So for example, if the offset for a progress flag is "FE 01", the start of that Progress Flag will be 0x1FE bytes into the hex file. There is no traditional "count" of Progress Flags, the Header simply has a certain amount of offsets, and that determines how many Progress Flags there are in the file.

The Progress Flag can contain any number of instructions and will stop when it reads a "00 00". The structure for the instructions is the following.
```
Offset	Size	Description
0x0	byte	Code Type
0x1	byte	Data Count
0x2	ushort	Data
```

This is the Enum for Code Types

```
typedef enum <ubyte> CODE_TYPE {
  CODE_END = 0x0,
  CODE_SET = 0x1,
  CODE_DSA_DISABLE = 0x2,
  CODE_DSA_ENABLE = 0x3,
  CODE_DSA_LOST = 0x4,
  CODE_DSA_RESET = 0x5,
  CODE_BGMSET = 0x6,
  CODE_RESET_PROGRESS = 0x7,
  CODE_MENUFLAG = 0x8,
  CODE_RESET_MENUFLAG = 0x9,
  CODE_WORLDSTATE2 = 0xa,
  CODE_SECOND = 0xb,
  CODE_SET_PROGRESS = 0xc,
  CODE_SCENARIO = 0xd,
} CODE_TYPE;
```

CODE_SECOND and CODE_WORLDSTATE2 from what I've seen are unused.

All of the Code Types that say DSA are referencing the "DSA.bin" subfile within 00progress.bin. The DSA subfile is a collection of Worlds and Rooms for the "Block, Unblock, Remove Warp, Add Warp" instructions. I've added a vanilla "DSA.bin" into the directory. This code uses that DSA.bin as a lookup table and will write the correct DSA index for those instructions. DSA index = (hex position - 2) / 2. 

So for example, for the instruction "Unblock: World 07 Room 02", the short 0702 is at hex location 0x42 in the DSA file. The index is then (0x42 - 2) / 2 = 0x20.

I put a DSA.bin file here instead of a .JSON so that you can modify the DSA.bin file for your own custom use, and the script will still function properly.


# How To Use
To write or make modifications to Progress Flags, these are the instruction sets that the compiler expects.

```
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
    "Raw:",
    "[SAME AS xxxx]",
    "[LABEL name]",
    "[USE name]",
    "[OFFSET xxxx]"
]
```

Everything after a `;` on a line is a comment. Blank lines and indentation do not matter.

Each Progress Flag starts with a header line, its ID in 4 hex digits, an optional name, and a `:`. The game finds a Progress Flag by its position in the file, not by the ID you write, so keep them in order and do not leave any out (use [SKIP] for the ones that do nothing). The compiler warns you if an ID does not match its position.

* **[END]** marks the end of a Progress Flag. It will create 2 bytes of buffer and will create an offset in the header to the beginning of the Progress Flag. This must be placed at the end of a Progress Flag for it to be valid.

* **[SKIP]** is self explanatory. The difference between [END] and [SKIP] is that [SKIP] does not create a buffer nor an offset to it's location. The offset in the header for skipped Progress Flags will always be 0x0000.

* **World Map** will set the status of the World on the World Map. This will vary from Unvisited, to Visited, to Visit X completed, and so on. I don't have full documentation on this but will fill this out when I do.
	* Example:
		```
		World Map: 00 01
  		```

* **Raise Progress** will mark another Progress Flag as complete and will activate any instructions within it's contents.
	* Example:
		```
		Raise Progress:
			0800 TT_START_1
  		```
			
* **Lower Progress** will reset the Progress Flag to an incomplete state. Note that this does not revert any instructions that were activated previously.
	* Example:
		```
		Lower Progress:
			0800 TT_START_1
  		```

* **Spawn ID Change** will modify the Map, Battle, and Event script respectively of a specified Room in the world.
	* Example:
		```
		Spawn ID Change:
			Room 24: 00 00 00
			Room 0D: 00 00 00
			Room 06: 00 00 00
  		```
		
* **Block** will make a Room unavailable for entrance. This code also references the text string that appears at the bottom of the screen when you attempt to enter that room. The code asks for 2 text strings, but really only seems to use the first one. The formatting is usually the first text string, then the second text string is the first text string +0x0001.
	* Example:
		```
		Block: World 07 Room 03
			Text: 0537 0538
  		```
			
* **Unblock** will make a Room available again after being Blocked. This code similar to Block but much simpler, all you need to do is reference the World and Room.
	* Example:
		```
		Unblock: World 07 Room 02
  		```
		
* **Remove Warp** will remove a warp-in point from the World Map of a specified room.
	* Example:
		```
		Remove Warp: World 07 Room 09
  		```
		
* **Add Warp** will add a warp-in point for use from the World Map.
	* Example:
		```
		Add Warp: World 07 Room 02
  		```
		
* **BGM Set** will set the BGM of a world. This is mostly used in Twilight Town as the BGM has to change between Roxas and Sora. There's also a portion where the BGM cuts out completely for Roxas on Day 7, this instruction handles that.
	* Example:
		```
		BGM Set: 2
  		```
		
* **Lower Menu** lowers a Menu Flag. This is mostly unused in the vanilla game.
	* Example:
		```
		Lower Menu:
			00 TEST
  		```
			
* **Raise Menu** will raise a Menu Flag. This is used to enable certain things in the Menu early on in Twilight Town, like the certain commands in the Command Menu, and things like Items, Equipment, Abilities etc. in the Camp Menu.
	* Example:
		```
		Raise Menu:
			73 CAMP_CMD_OPEN_JIMINYMEMO
			71 CAMP_CMD_OPEN_PARTY
  		```

The remaining instructions are not needed to write a normal script. They exist so that every file can be decompiled, and you will only see them in files that were edited outside of this tool.

* **Raw** writes the bytes you give it, in hex, exactly as they are. The decompiler uses it for anything it has no instruction for.
	* Example:
		```
		Raw: 0A 01 34 12
  		```

* **[SAME AS xxxx]** is used instead of instructions, as the first line after the header. The Progress Flag will point at the very same instructions as Progress Flag xxxx, nothing is written twice. Keep in mind that whatever you change under Progress Flag xxxx then changes for all of them. The decompiler leaves a comment there that lists them.
	* Example:
		```
		10C5:
			[SAME AS 1047]
  		```

* **[LABEL name]** gives a name to the spot it is written at, and **[USE name]** as the first line after a header makes that Progress Flag start at that spot. Instructions that no header points at can follow a [LABEL] on their own.
	* Example:
		```
		1001:
			[USE shared]

		[LABEL shared]
			BGM Set: 2
			[END]
  		```

* **[OFFSET xxxx]** as the first line after a header writes xxxx as the offset of that Progress Flag in the header, whatever is there.
	* Example:
		```
		1002:
			[OFFSET 01FE]
  		```


# The Extracted Folder
The "manifest.txt" written by `extract` has one line per subfile, in the order they are stored.

```
bar align=4 tailpadhex=CDCDCDCDCDCDCDCDCDCDCDCD
entry name=zz type=0x2 script=zz.txt
entry name=dsa type=0x2 file=dsa.bin
entry name=dark type=0x2C file=dark.bin align=16
```

* `script=` is a Progress Flag Script that gets compiled, `file=` is a file that is copied in as it is. To keep a world as a hex file instead, put the hex file in the folder and name it in the entry, for example change `script=tt.txt` to `file=tt.bin`.
* `name=` and `type=` are what is written in the table at the start of 00progress.bin.
* `align=` on the `bar` line is the multiple of bytes every subfile starts on. An entry can have its own `align=`.
* `tailpad=`, `tailpadhex=` or `tailpadfile=` on the `bar` line are bytes that come after the last subfile. Some versions of the game's file end with a few of these, like in the example.
* `pad=`, `padhex=` and `padfile=` are extra bytes in front of a subfile, before it is aligned, and `index=` gives the position in the table when it is not the position in the list. You will only see these in files that were put together unusually, for example by a tool that added a longer copy of a world at the end and left the old one where it was.


# Tests
```
py -m unittest
```

The tests make their own small files and contain no game data. To also check your own files, copy any 00progress.bin into the "tests/local" folder (the name does not matter, it only has to end in ".bin"). Each one is extracted and built again and has to come out byte for byte the same. If one of them is named "vanilla.bin", every script in the '00progress' folder also has to compile to exactly the matching world in it.
