# KH2 Progress Flag Compiler

Finished. Turn KH2FM progress flags into readable scripts. Edit the scripts and compile them back. Use Python 3.9 or newer.

## Edit a whole file

```sh
python progress-compiler.py extract 00progress.bin flags
python progress-compiler.py build flags edited.bin
```

Edit the world scripts in `flags` between those commands. Keep the manifest and the other files with them. Extract uses the room table inside the archive. It checks that the folder builds back to the exact input bytes.

## Edit one world

```sh
python progress-compiler.py decompile tt.bin -o tt.txt
python progress-compiler.py compile tt.txt -o edited.bin
```

The world name sets the flag IDs. Use `--world tt` if you renamed the binary. For a changed room table, pass the same `--dsa dsa.bin` both ways. Decompile checks that the text compiles back byte for byte. Unknown instructions show up as `Raw`.

You can also drag text files onto the compiler. Each script becomes a `.bin` beside it. Compile and build replace their output files. Decompile and extract ask for `--force` before replacing existing work.

Start with the [world scripts](00progress/) or read the [script and manifest reference](SCRIPT.md). Run `python progress-compiler.py --help` for commands. Run `python -m unittest` for tests.

Thanks to Num for the scripts I started with. [00progress-Scripts](https://github.com/1234567890num/00progress-Scripts)
