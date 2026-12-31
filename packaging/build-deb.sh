#!/bin/bash
# Builds dist/smcexplorer_<version>_all.deb
set -euo pipefail
cd "$(dirname "$0")/.."
version=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' smcexplorer/__init__.py)
root=$(mktemp -d); trap 'rm -rf "$root"' EXIT; chmod 755 "$root"
install -d "$root"/{DEBIAN,usr/bin,usr/lib/smcexplorer/smcexplorer,usr/share/polkit-1/actions,usr/share/applications,usr/share/icons/hicolor/scalable/apps,usr/share/doc/smcexplorer,usr/share/smcexplorer}
install -m644 smcexplorer/*.py smcexplorer/smcexplorer.svg "$root/usr/lib/smcexplorer/smcexplorer/"
install -m644 smcexplorer/smcexplorer.svg "$root/usr/share/icons/hicolor/scalable/apps/"
install -m644 packaging/smcexplorer.desktop "$root/usr/share/applications/"
install -m755 packaging/smcexplorer "$root/usr/bin/smcexplorer"
install -m755 packaging/as-root "$root/usr/lib/smcexplorer/as-root"
install -m644 packaging/io.github.sclarady.smcexplorer.policy "$root/usr/share/polkit-1/actions/"
install -m644 README.md packaging/copyright "$root/usr/share/doc/smcexplorer/"
printf "smcexplorer (%s) stable; urgency=low\n\n  * Properties has Permissions, Checksums and Details, and files can be allowed to run as programs.\n\n -- Shawn M. Clarady <tuxsync@outlook.com>  Wed, 30 Dec 2026 20:30:00 -0500\n" "$version" | gzip -9n > "$root/usr/share/doc/smcexplorer/changelog.gz"
chmod 644 "$root/usr/share/doc/smcexplorer/changelog.gz"
python3 packaging/build-guide.py "$version" docs/SMC-Explorer-User-Guide.pdf
install -m644 docs/SMC-Explorer-User-Guide.pdf "$root/usr/share/smcexplorer/"
cat > "$root/DEBIAN/control" <<X
Package: smcexplorer
Version: $version
Architecture: all
Maintainer: Shawn M. Clarady <tuxsync@outlook.com>
Homepage: https://sclarady.github.io/smcexplorer/
Section: utils
Priority: optional
Installed-Size: $(du -sk "$root/usr" | cut -f1)
Depends: python3 (>= 3.11), python3-pyqt6, python3-pyqt6.qtsvg, udisks2, libglib2.0-bin, xdg-utils, 7zip, libarchive-tools
Recommends: ca-certificates, ffmpeg, poppler-utils, pkexec | policykit-1, 7zip-rar, gvfs-backends, gvfs-fuse, avahi-utils, libsecret-tools, iproute2, qt6-image-formats-plugins, qt6-wayland
Description: file manager that feels like Windows File Explorer
 Browse, copy, move and organize files with tabs, a This PC page with your
 drives, colored folders, a preview pane, search and undo. Makes ZIP files
 and extracts most archives. Opens shared folders on your network. Deleted files go to
 the same Trash other Linux apps use.
X
mkdir -p dist
dpkg-deb --root-owner-group -b "$root" "dist/smcexplorer_${version}_all.deb"
