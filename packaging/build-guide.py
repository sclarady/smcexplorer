#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Builds the SMC Explorer User Guide PDF. Usage: build-guide.py <version> <output.pdf>
Needs python3-reportlab and the DejaVu fonts. Pictures come from docs/guide/."""
import sys
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Image, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

PICS = Path(__file__).resolve().parents[1] / "docs" / "guide"
FONTS = Path("/usr/share/fonts/truetype/dejavu")
pdfmetrics.registerFont(TTFont("Body", str(FONTS / "DejaVuSans.ttf")))
pdfmetrics.registerFont(TTFont("Body-Bold", str(FONTS / "DejaVuSans-Bold.ttf")))
pdfmetrics.registerFontFamily("Body", normal="Body", bold="Body-Bold")
VERSION, OUT = sys.argv[1], sys.argv[2]
BLUE, INK, SOFT = (colors.HexColor(c) for c in ("#0b62b8", "#1b1c1f", "#5b5e66"))

body = ParagraphStyle("body", fontName="Body", fontSize=11, leading=16, textColor=INK, spaceAfter=7)
soft = ParagraphStyle("soft", parent=body, fontSize=9.5, leading=13, textColor=SOFT, spaceAfter=12)
h1 = ParagraphStyle("h1", parent=body, fontName="Body-Bold", fontSize=19, leading=24, spaceAfter=9, keepWithNext=1)
h2 = ParagraphStyle("h2", parent=body, fontName="Body-Bold", fontSize=13, leading=18, textColor=BLUE, spaceBefore=9,
                    spaceAfter=4, keepWithNext=1)
item = ParagraphStyle("item", parent=body, leftIndent=16, bulletIndent=3, spaceAfter=4)
cell = ParagraphStyle("cell", parent=body, fontSize=10, leading=14, spaceAfter=0)
story = []


def p(text, style=body):
    story.append(Paragraph(text, style))


def points(*rows):
    for text in rows:
        story.append(Paragraph(text, item, bulletText="•"))
    story.append(Spacer(1, 6))


def picture(name, wide, words):
    w, h = ImageReader(str(PICS / name)).getSize()
    img = Image(str(PICS / name), wide * inch, wide * inch * h / w)
    img.hAlign = "LEFT"
    story.append(KeepTogether([Spacer(1, 4), img, Spacer(1, 4), Paragraph(words, soft)]))


def table(rows, widths):
    t = Table([[Paragraph(c, cell) for c in r] for r in rows], colWidths=[w * inch for w in widths], hAlign="LEFT")
    t.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), .5, colors.HexColor("#d3d5da")), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                           ("LEFTPADDING", (0, 0), (-1, -1), 2), ("TOPPADDING", (0, 0), (-1, -1), 4),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
    story.append(t)
    story.append(Spacer(1, 10))


p("SMC Explorer User Guide", ParagraphStyle("t", parent=h1, fontSize=25, leading=32, spaceAfter=2))
p(f"Version {VERSION}. This is a test version, so keep a backup of anything important.", soft)
p("SMC Explorer is a file manager for Linux that works like Windows File Explorer. If you know that one, you already know "
  "most of this one.")
picture("home.png", 6.9, "Places on the left, your files in the middle, and a preview of what you picked on the right.")
p("Install it", h2)
p("Double-click <b>smcexplorer_" + VERSION + "_all.deb</b> and choose Install. If nothing opens, type this in a terminal in the "
  "folder where the file is: <b>sudo apt install ./smcexplorer_" + VERSION + "_all.deb</b>")
p("Then open <b>SMC Explorer</b> from your app menu. Your current file manager stays installed and keeps working.")
story.append(PageBreak())

p("Getting around", h1)
points("<b>Double-click</b> a folder to open it, or a file to open it in its usual app. Right-click a file and use <b>Open "
       "with</b> to pick another app.",
       "<b>Back, Forward and Up</b> are at the top left. The side buttons on a mouse work too.",
       "Click any folder name in the <b>address bar</b> to jump to it. Click the empty part to type a path.",
       "The <b>+</b> next to the tabs opens a new tab. Middle-click a tab to close it. <b>Ctrl+Shift+T</b> brings back a tab you closed.",
       "Type in the <b>search box</b> to look for names in this folder and everything inside it. Press Esc to go back.",
       "Right-click a folder and choose <b>Pin to sidebar</b> to keep it on the left.")
p("This PC and drives", h2)
p("<b>This PC</b> shows every drive and how full it is. A drive that isn't open yet, such as a Windows drive, says “click to "
  "open”. Linux may ask for your password.")
picture("this-pc.png", 6.2, "A red bar means a drive is nearly full. Drive letters can be turned on in the View menu.")
p("Right-click a drive for a new window, its icon or its <b>Properties</b>. Before you unplug a USB drive, choose <b>Safely remove</b> there "
  "and wait until it says you can unplug it.")
story.append(PageBreak())

p("Working with files", h1)
points("<b>New</b> makes a folder, a text file or a document.",
       "<b>Cut, copy and paste</b> work as you'd expect, and also between SMC Explorer and other file managers.",
       "<b>Drag</b> files onto a folder. On the same drive this moves them, and to another drive it copies them. Hold <b>Ctrl</b> "
       "to always copy or <b>Shift</b> to always move.",
       "<b>Undo</b> with Ctrl+Z. It takes back your last 30 changes, one at a time, until you close the window.")
p("Open a file in another app", h2)
p("Right-click the file and choose <b>Open with</b>. If the app isn't listed, choose <b>Find another app</b> and type its name. That "
  "searches every program on your computer. You can also type a command, or press <b>Browse</b> to pick a program's own file, such as an "
  "AppImage. The app you choose is listed first next time.")
p("To make double-click open that kind of file in an app from now on, use <b>Open with</b>, then <b>Always open with</b>. Or tick <b>Always use "
  "it for this kind of file</b> in the Find another app window. This changes it for your whole desktop.")
p("If a file with that name is already there", h2)
picture("clash.png", 3.9, "<b>Keep both</b> gives the new one a number. <b>Replace</b> puts the old one in the Trash.")
p("How your files are kept safe", h2)
points("Nothing is ever simply overwritten.",
       "If you stop a copy, no half-finished file is left behind.",
       "When you move files to another drive, the originals are removed only after the copies have been checked.")
p("Deleting", h2)
p("Delete moves things to the <b>Trash</b>, the same one your other apps use. Open Trash in the sidebar to <b>Restore</b> "
  "something. Only <b>Empty Trash</b> and <b>Delete for good</b>, on the Trash page, remove files permanently. They ask first, and "
  "they can't be undone.")
p("Open as root", h2)
p("System files belong to root, the administrator. Right-click a folder and choose <b>Open as root</b>, and type your password. A new window "
  "opens with a red bar, and it can change anything on the computer, so close it when you have finished.")
p("<b>Open as root</b> on a file lets you edit it in your usual app. Each time you save, the real file is changed. Press <b>Done</b> in the bar at "
  "the bottom when you have finished.")
story.append(PageBreak())

p("Rename many files at once", h1)
p("Select the files, then press <b>F2</b> or right-click and choose <b>Rename them all</b>. You can give them one name and a number, replace "
  "words in their names, or add words at the front or end.")
picture("rename.png", 4.6, "The new names are shown before anything changes.")
p("The numbers follow the order in the window, so sort the files first if the order matters. If a name can't be used, it turns red and nothing "
  "is renamed. Ctrl+Z puts all the old names back.")
story.append(PageBreak())

p("Two folders side by side", h1)
p("Press <b>Side by side</b> at the top right, or right-click a folder and choose <b>Open side by side</b>. Drag files from one side to the other, "
  "or right-click them and choose <b>Copy to the other side</b> or <b>Move to the other side</b>.")
picture("sides.png", 5.6, "The side with the blue line is the one the buttons and the address bar work on. Click a side, or press F6, to switch.")
p("Open a terminal in a folder", h1)
p("Right-click a folder, or an empty part of the window, and choose <b>Open terminal here</b>. <b>Shift+F4</b> does the same.")
story.append(PageBreak())

p("Properties", h1)
p("Right-click a file or folder and choose <b>Properties</b>, or press <b>Alt+Enter</b>. It has these pages:")
points("<b>General</b>: type, size and dates. For a folder you can change its icon and color here.",
       "<b>Permissions</b>: who can open and change it. For a folder you can change everything inside at the same time. Ctrl+Z takes it back.",
       "<b>Checksums</b>: checks that a download arrived complete. Folders don't have this page.",
       "<b>Details</b>: the camera and date of a photo, the length and artist of a song, the pages of a PDF, and more.")
p("Run a file as a program", h2)
picture("permissions.png", 3.5, "AppImages and scripts can't run until you allow it.")
p("Tick <b>Allow executing file as a program</b> and press <b>OK</b>. Then double-click the file and choose <b>Run</b>. Only do this for files "
  "you trust, because a program can do anything you can do on this computer.")
story.append(PageBreak())
p("Check a download", h2)
p("Many download pages show a long code called a checksum, often SHA-256. Copy it, open <b>Checksums</b> in Properties and paste it in.")
picture("checksums.png", 3.7, "Green means the file is exactly the one the code belongs to. Red means you should download it again.")
story.append(PageBreak())

p("Find what's filling a drive", h1)
p("Right-click a drive or a folder and choose <b>What's using space</b>. It is also in the <b>…</b> menu. Adding up a full drive can take a few minutes.")
picture("space.png", 4.7, "Double-click a folder to look inside it. Biggest files lists single files from the whole drive or folder.")
points("Select something and press <b>Show in its folder</b> to look at it first.",
       "<b>Move to Trash</b> doesn't free any space until you empty the Trash.",
       "Leave folders such as <b>/usr</b>, <b>/var</b> and <b>/lib</b> alone. Linux needs them.")
story.append(PageBreak())

p("ZIP files and other archives", h1)
p("Make a ZIP", h2)
p("Select files or folders, right-click and choose <b>Compress to ZIP</b>. The ZIP appears next to them, ready for you to type a name. "
  "The originals aren't changed. The ZIP opens on Windows and Mac too.")
p("<b>Compress to ZIP with a password</b> locks it. Windows needs a free program such as 7-Zip to open it, unless you tick the box for the "
  "older, weaker lock. The names of the files can still be seen. If you forget the password, the files in the ZIP can't be recovered.")
p("Extract", h2)
p("Click an archive and press <b>Extract</b> at the top, or right-click it and choose <b>Extract here</b> or <b>Extract to</b>. If it "
  "holds several things, they go in a new folder with the archive's name. If it needs a password, you'll be asked for it.")
picture("extract.png", 5.4, "The Extract button appears when you select an archive.")
points("Works with ZIP, 7z, RAR, ISO, CAB, and Linux archives such as tar.gz, tar.xz and tar.zst.",
       "Nothing is overwritten, and Ctrl+Z puts what was extracted in the Trash.",
       "If an archive is damaged, you'll be told and nothing is extracted.",
       "RAR files with a password need the free <b>7zip-rar</b> package, which is normally installed along with SMC Explorer.")
p("Double-clicking an archive still opens it in your usual app.")
story.append(PageBreak())

p("Shared folders on your network", h1)
p("Choose <b>Network</b> on the left. Computers that announce themselves appear after a few seconds. Click one to see what it "
  "shares, pick a folder and press <b>Connect</b>. If it needs a name and password, you'll be asked for them.")
picture("network.png", 5.6, "Connected and saved folders also appear on this page.")
p("If a computer isn't listed", h2)
points("Press <b>Connect to a shared folder</b> and type its address, such as <b>\\\\computer\\folder</b>. Its number, such as "
       "<b>\\\\192.168.1.20\\folder</b>, works too.",
       "On a Windows PC, the network should be set to <b>Private</b>, with <b>File and printer sharing</b> turned on. Use the name and "
       "password of an account on that PC. A Windows PIN won't work.",
       "For a Linux computer or a Raspberry Pi with SSH, type <b>sftp://name@computer</b>.")
p("Good to know", h2)
points("Tick <b>Remember this password</b> to store it in your system's wallet, not in SMC Explorer.",
       "Right-click a connected folder and choose <b>Disconnect</b> when you're done.",
       "Deleted files go to a hidden folder on the shared folder itself, so you can restore them from the Trash. They take up space there "
       "until you empty the Trash.")
story.append(PageBreak())

p("Options", h1)
p("Choose <b>Options</b> in the <b>…</b> menu.")
points("<b>Open SMC Explorer to</b> sets where a new window starts: Home, This PC, Network, the last folder you were in, the tabs you had open last time, or a "
       "folder you choose. If that place isn't there, it opens to Home.",
       "<b>Open each folder in a new tab</b> makes double-clicking a folder open a new tab. To stay in the same tab once, right-click the "
       "folder and choose <b>Open in this tab</b>.")
picture("options.png", 3.6, "The … menu also has Select all, Select none, Invert selection and Properties.")
story.append(PageBreak())

p("Make it yours", h1)
p("Folder colors", h2)
p("Click a folder, then pick a color in the preview on the right, or press <b>Folder color</b>. You can select several folders "
  "and color them together. The color stays when you rename or move the folder on your Linux drive. Other file managers don't show "
  "these colors.")
p("Folder icons", h2)
p("Right-click a folder, choose <b>Properties</b>, then click its icon. Pick one of the ready-made symbols, or press <b>Use my own "
  "picture</b> for any PNG, JPG, SVG or ICO file. SMC Explorer keeps its own copy, so you can move or delete the original. <b>Back "
  "to normal</b> removes it. You can also select several folders and use <b>Change icon</b> in the right-click menu.")
picture("chooser.png", 4.3, "Symbols use the folder's color. Picking a new color replaces a picture with a colored folder.")
story.append(PageBreak())
p("Drive icons", h2)
p("Right-click a drive and choose <b>Change drive icon</b>. Pick a color and click an icon, or use your own picture. A USB stick keeps its "
  "icon when you plug it in again.")
p("Views and themes", h2)
p("The <b>View</b> menu has eight ways to show files. It also turns hidden files, file name extensions and drive letters on or "
  "off. The light and dark themes are in <b>Options</b>.")
picture("dark-icons.png", 5.9, "Large icons in the dark theme.")
p("Background picture", h2)
p("Choose <b>Options</b> in the <b>…</b> menu, then <b>Choose</b> under Background picture. The <b>Opacity</b> slider sets how strongly it shows "
  "behind your files. You can also right-click a picture and choose <b>Use as background</b>.")
p("If the window won't resize or move the way you're used to, tick <b>Standard window title bar</b> in <b>Options</b>.")
story.append(PageBreak())

p("Keyboard shortcuts", h1)
table([["Ctrl+C, Ctrl+X, Ctrl+V", "Copy, cut, paste"], ["Ctrl+Z", "Undo"], ["Delete", "Move to Trash"], ["F2", "Rename"],
       ["Ctrl+Shift+N", "New folder"], ["Ctrl+A, Ctrl+Shift+A", "Select all, invert selection"], ["Alt+Left, Alt+Right, Alt+Up", "Back, forward, up one folder"],
       ["Ctrl+T, Ctrl+W, Ctrl+Tab", "New tab, close tab, next tab"], ["Ctrl+Shift+T", "Bring back a closed tab"], ["Ctrl+Shift+S, F6", "Side by side, other side"], ["Shift+F4", "Open terminal here"], ["Ctrl+N", "New window"], ["Ctrl+L", "Type an address"],
       ["Ctrl+F", "Search"], ["Ctrl+H", "Show or hide hidden files"], ["Alt+P", "Show or hide the preview"],
       ["Alt+Enter", "Properties"], ["F5, F1", "Refresh, this guide"]], [2.8, 4.0])
story.append(PageBreak())

p("Updates", h1)
p("Once a day SMC Explorer looks online for a newer version and shows a bar at the bottom if there is one. Click <b>Update now</b> "
  "and it downloads the new version, checks it, asks for your password to install it, and offers to restart. It sends nothing about "
  "you or your files. To look now, choose <b>Check for updates</b> in the <b>…</b> menu. To turn the daily look off, untick <b>Tell "
  "me about new versions</b> in <b>Options</b>.")
p("If something goes wrong", h1)
p("Details of unexpected problems are saved in <b>.config/smc-explorer/errors.log</b> in your home folder. Send that file with a "
  "short note about what you were doing to tuxsync@outlook.com. It can contain names of your files and folders, so look it over "
  "first.")
p("SMC Explorer is free software under the GNU GPL, version 3 or later, and comes with no warranty. Developed by Shawn M. Clarady. "
  "Folder icons are adapted from the Papirus icon theme by the Papirus Development Team, GPL 3.", soft)


def foot(c, doc):
    c.setFont("Body", 8.5)
    c.setFillColor(SOFT)
    c.drawString(.75 * inch, .5 * inch, f"SMC Explorer {VERSION} User Guide")
    c.drawRightString(7.75 * inch, .5 * inch, str(doc.page))


SimpleDocTemplate(OUT, pagesize=letter, leftMargin=.75 * inch, rightMargin=.75 * inch, topMargin=.7 * inch,
                  bottomMargin=.85 * inch, title="SMC Explorer User Guide", author="Shawn M. Clarady").build(
    story, onFirstPage=foot, onLaterPages=foot)
