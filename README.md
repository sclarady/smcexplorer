# SMC Explorer

A Linux file manager that feels at home if you know Windows File Explorer: tabs, a This PC page with your drives, colored folders with custom icons, a preview pane, ZIP and other archives, shared folders on your network, search, drag and drop, and undo.

**[Website and download](https://sclarady.github.io/smcexplorer/)** · **[User guide (PDF)](docs/SMC-Explorer-User-Guide.pdf)**

**This is a preview.** It has been used on Kubuntu with Linux, Windows and USB drives. Keep a backup of anything important.

![The SMC Explorer window](docs/assets/light.webp)

## Install

1. Download [smcexplorer_0.9.0_all.deb](docs/downloads/smcexplorer_0.9.0_all.deb).
2. Double-click it and choose Install, or run this in the folder that holds it:

   ```sh
   sudo apt install ./smcexplorer_0.9.0_all.deb
   ```

It needs Ubuntu or Kubuntu 24.04 or newer, or Linux Mint 22 or newer. Your current file manager stays installed.

## How it treats your files

- Nothing is overwritten. If you choose Replace, the old file goes to the Trash first.
- A copy gets its real name only once it is complete, so stopping never leaves a half file.
- A move to another drive deletes the original only after the copy has been checked.
- An archive is extracted out of sight first, so a damaged one leaves nothing behind.
- Delete means the Trash, shared with Dolphin and other apps. Only the Trash page can delete for good, and it asks first.

## Good to know

- **Open as root** (right-click a file or folder) asks for your password each time. A folder opens in a window with a red bar. A file opens in your usual app, which doesn't run as root: a small helper saves your changes to the real file.
- **ZIP files with a password** use AES-256. Windows needs a program such as 7-Zip to open them, unless you choose the older, weaker lock.
- **Rename many files** by selecting them and pressing F2. The new names are shown first, and either all of them change or none do.
- **Side by side** shows two folders in one tab.
- **What's using space** lists the biggest folders and files on a drive. It only reads names and sizes.
- **Always open with** sets the default program for a kind of file for the whole desktop, not only here.
- Closed tabs come back with Ctrl+Shift+T. To start with the tabs from last time, choose that in Options.
- **Properties** (Alt+Enter) has General, Permissions, Checksums and Details. Changing permissions can be undone.
- **Running programs:** a script, program or AppImage runs only if you tick "Allow executing file as a program" under Permissions. Opening it then asks first.
- **Drive icons:** right-click a drive and choose Change drive icon. A USB stick keeps its icon in any port. Only SMC Explorer shows it.
- **Background picture:** right-click a picture and choose Use as background, or set it and its opacity in Options.
- **Open with → Find another app** searches every program on the computer, takes a typed command, and remembers what you chose for that kind of file.
- Folder colors and icons show only in SMC Explorer.
- It asks GitHub about once a day if there is a new version. The check adds nothing about you or your files. Nothing is installed until you click **Update now** and type your password, and the download is checked first. Turn the daily check off in Options.
- Shared folders use GVfs. Passwords are kept only if you ask, in your system's own wallet.
- Deleting on a network folder moves things to a hidden `.Trash` folder on that share, so they can be restored. Emptying the Trash removes them.

## Working on it

```sh
python3 -m smcexplorer                 # run without installing
python3 -m unittest discover tests     # test the file handling
python3 tests/dialogs.py               # check that no window cuts off its text
python3 tests/shots.py /tmp/shots      # drive the real window and take pictures (uses throwaway files)
python3 tests/features.py /tmp/more   # the same for renaming, tabs, side by side and what's using space
python3 tests/properties.py /tmp/p     # permissions, checksums, details and running programs
python3 tests/drives.py /tmp/d         # right-clicking drives: Properties, icons and new windows
python3 tests/drag.py                  # drag files with a real mouse pointer in every view (needs xdotool)
python3 tests/network_window.py /tmp/n # the window on real shares; see the top of the file
packaging/build-deb.sh                 # needs python3-reportlab and fonts-dejavu
```

`ops.py` is everything that changes files, `archives.py` compresses and extracts, `network.py` finds computers and connects to them, `core.py` reads folders and drives, `files.py` is the file list, `parts.py` the pieces around it, `extras.py` renaming many and what's using space, `props.py` the Properties window, `facts.py` permissions, checksums and details, and `gui.py` the window.

### Releasing a new version

Change the number in `smcexplorer/__init__.py`, `docs/index.html` and this file, run `packaging/build-deb.sh`, and put the new .deb in `docs/downloads/`. Then publish a GitHub release with a tag like `0.9.0` and the .deb attached under its own name; **Update now** in the app needs that file. Everyone is told once the release is out. The tests check that the numbers match.

## Contact

Report problems in [Issues](https://github.com/sclarady/smcexplorer/issues) or email tuxsync@outlook.com.

## Support

If this app helped you, you can [buy me a coffee on Ko-fi](https://ko-fi.com/sclarady).

## License

Copyright 2026 Shawn M. Clarady. [GPL 3 or later](LICENSE), with no warranty. Folder icons are adapted from the [Papirus icon theme](https://github.com/PapirusDevelopmentTeam/papirus-icon-theme) by the Papirus Development Team (GPL 3). The website uses the [Figtree](docs/assets/figtree-LICENSE.txt) font.

Not connected with Microsoft. Windows is a trademark of Microsoft.
