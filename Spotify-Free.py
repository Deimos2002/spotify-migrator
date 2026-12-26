"""Windows Spotify Free helper. See Free-guide.txt. Operates the signed-in desktop app."""
import ctypes as c
import csv
import io
from ctypes import wintypes as w
import sys
import time
import hashlib
import secrets
import json
from pathlib import Path
import re
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import zipfile

BATCH = 100


def link(item):
    for sub in (item, item.get("track"), item.get("episode")):
        if not isinstance(sub, dict):
            continue
        for key in ("trackUri", "episodeUri", "uri", "spotifyUri"):
            match = re.fullmatch(r"spotify:(track|episode):([A-Za-z0-9]{22})", str(sub.get(key)))
            if match:
                return "https://open.spotify.com/" + "/".join(match.groups())


def load_export(path):
    lists = []
    likes = None
    with zipfile.ZipFile(path) as archive:
        for entry in sorted(archive.infolist(), key=lambda e: Path(e.filename).name.lower()):
            name = Path(entry.filename).name.lower()
            if not re.fullmatch(r"playlist[s]?\d*\.json|yourlibrary\.json|.+\.csv", name):
                continue
            if entry.file_size > 256 * 1024**2:
                raise ValueError("Unexpectedly large file: " + name)
            if name.endswith(".csv"):
                if name.startswith("._"):
                    continue
                with archive.open(entry) as raw, io.TextIOWrapper(raw, encoding="utf-8-sig", newline="") as stream:
                    rows = csv.DictReader(stream)
                    if "Track URI" not in (rows.fieldnames or []):
                        if "Album URI" in (rows.fieldnames or []):
                            continue
                        raise ValueError("Missing Track URI column in " + name)
                    items = [{"uri": (row["Track URI"] or "").strip()} for row in rows]
                title = Path(entry.filename).stem
                if re.fullmatch(r"(liked(?:[ _-]*songs)?|saved[ _-]*tracks|your[ _-]*library)", title, re.I):
                    if likes is not None:
                        raise ValueError("Multiple Liked Songs files. Check the ZIP.")
                    likes = items
                else:
                    lists.append((title, items, False))
                continue
            data = json.loads(archive.read(entry))
            if name == "yourlibrary.json":
                if likes is not None:
                    raise ValueError("Choose a ZIP containing just one account.")
                likes = data["tracks"]
            else:
                for p in data["playlists"]:
                    lists.append((p["name"], p["items"], False))
    if likes is not None:
        lists.insert(0, ("Transfer - Liked Songs", likes, True))
    if not lists:
        raise ValueError("Select an Exportify Export All or Spotify Account Data ZIP.")
    jobs = []
    for title, items, is_likes in lists:
        urls = [url for item in items if item and (url := link(item))]
        if is_likes:
            urls = [url for url in urls if "/track/" in url]
        for start in range(0, max(1, len(urls)), 10000):
            suffix = f" ({start // 10000 + 1})" if len(urls) > 10000 else ""
            jobs.append((title + suffix, urls[start:start+10000], len(items)-len(urls) if not start else 0, is_likes))
    return jobs


user = c.WinDLL("user32", use_last_error=True)
kernel = c.WinDLL("kernel32", use_last_error=True)
user.GetForegroundWindow.restype = w.HWND
user.GetWindowThreadProcessId.argtypes = (w.HWND, c.POINTER(w.DWORD))
kernel.OpenProcess.restype = w.HANDLE
kernel.QueryFullProcessImageNameW.argtypes = (w.HANDLE, w.DWORD, w.LPWSTR, c.POINTER(w.DWORD))
kernel.CloseHandle.argtypes = (w.HANDLE,)
user.GetAsyncKeyState.restype = c.c_short


def spotify_window():
    hwnd = user.GetForegroundWindow()
    pid = w.DWORD()
    user.GetWindowThreadProcessId(hwnd, c.byref(pid))
    handle = kernel.OpenProcess(0x1000, False, pid.value)
    if handle:
        try:
            buf = c.create_unicode_buffer(32768)
            size = w.DWORD(len(buf))
            if kernel.QueryFullProcessImageNameW(handle, 0, buf, c.byref(size)):
                if Path(buf.value).name.lower() == "spotify.exe":
                    return hwnd
        finally:
            kernel.CloseHandle(handle)


def ctrl(letter):
    user.keybd_event(17, 0, 0, 0)
    user.keybd_event(ord(letter), 0, 0, 0)
    user.keybd_event(ord(letter), 0, 2, 0)
    user.keybd_event(17, 0, 2, 0)


class Stop(Exception):
    pass


class Desktop:
    def __init__(self, guard, clipboard, read_clipboard):
        sys.path.insert(0, str(Path(__file__).with_name("vendor")))
        import comtypes.client as client
        from comtypes import COMError
        self.com_error = COMError
        self.u = client.GetModule("UIAutomationCore.dll")
        self.ui = client.CreateObject(self.u.CUIAutomation, interface=self.u.IUIAutomation)
        self.guard, self.clipboard = guard, clipboard
        self.read_clipboard = read_clipboard
        self.window = self.ui.ElementFromHandle(guard())
        self.user = c.windll.user32

    def wait(self, test, reason, seconds=18):
        finish = time.monotonic() + seconds
        while time.monotonic() < finish:
            self.guard()
            try:
                result = test()
                if result:
                    return result
            except self.com_error:
                pass  # Chromium can replace the accessibility tree during navigation.
            time.sleep(.25)
        raise Stop(reason)

    def controls(self, base, **filters):
        conditions = [self.ui.CreatePropertyCondition(getattr(self.u, "UIA_"+key+"PropertyId"), val)
                      for key, val in filters.items()]
        condition = conditions[0]
        for extra in conditions[1:]:
            condition = self.ui.CreateOrCondition(condition, extra)
        nodes = base.FindAll(self.u.TreeScope_Descendants, condition)
        for i in range(nodes.Length):
            node = nodes.GetElement(i)
            if not node.CurrentIsOffscreen:
                yield node

    def main(self):
        return next(self.controls(self.window, AriaRole="main", LandmarkType=self.u.UIA_MainLandmarkTypeId), None)

    def title(self, expected):
        area = self.main()
        if area:
            for node in self.controls(area, AriaRole="heading", HeadingLevel=self.u.HeadingLevel1,
                                      ControlType=self.u.UIA_ButtonControlTypeId):
                if expected.fullmatch(node.CurrentName or ""):
                    return node

    def invoke(self, node):
        pattern = node.GetCurrentPattern(self.u.UIA_InvokePatternId)
        if not pattern:
            expand = node.GetCurrentPattern(self.u.UIA_ExpandCollapsePatternId)
            if expand:
                self.guard()
                expand.QueryInterface(self.u.IUIAutomationExpandCollapsePattern).Expand()
                return
            raise Stop("This control does not support activation.")
        action = pattern.QueryInterface(self.u.IUIAutomationInvokePattern)
        self.guard()
        action.Invoke()

    def keys(self, *codes):
        self.guard()
        for code in codes:
            self.user.keybd_event(code, 0, 0, 0)
        for code in reversed(codes):
            self.user.keybd_event(code, 0, 2, 0)
        time.sleep(.25)

    def paste(self, text):
        self.guard()
        self.clipboard(text)
        self.keys(17, 86)

    def name_field(self):
        for edit in self.controls(self.window, ControlType=self.u.UIA_EditControlTypeId):
            if re.fullmatch(r"(?:add (?:a )?|enter (?:a )?|edit )?(?:playlist )?name(?: for (?:your )?playlist)?",
                            edit.CurrentName or edit.CurrentHelpText or "", re.I):
                return edit

    def create(self, title):
        self.wait(self.main, "Open Spotify Home and check Windows accessibility.", 8)
        pattern = re.compile(r"My Playlist(?:\s*#?\d+)?", re.I)
        old = self.title(pattern)
        old_name = old.CurrentName if old else None
        self.keys(17, 78)
        def new_view():
            field = self.name_field()
            if field:
                return field
            heading = self.title(pattern)
            if heading and heading.CurrentName != old_name:
                return heading
        node = self.wait(new_view, "New playlist did not open. Check Ctrl+N and app language.")
        if node.CurrentControlType != self.u.UIA_EditControlTypeId:
            self.edit(node)
        self.rename(title)

    def edit(self, heading):
        name = heading.CurrentName
        walker = self.ui.ControlViewWalker
        node = heading
        for _ in range(4):
            if node.CurrentControlType == self.u.UIA_ButtonControlTypeId:
                self.invoke(node)
                return
            node = walker.GetParentElement(node)
            if not node:
                break
        for button in self.controls(self.main(), ControlType=self.u.UIA_ButtonControlTypeId):
            if button.CurrentName in ("Edit details", "Edit playlist details", name):
                self.invoke(button)
                return
        raise Stop("Cannot find Edit details.")

    def rename(self, title):
        field = self.wait(self.name_field, "Cannot find playlist name field.")
        self.guard()
        field.SetFocus()
        self.keys(17, 65)
        if not self.ui.CompareElements(field, self.ui.GetFocusedElement()):
            raise Stop("Playlist name field lost focus.")
        self.paste(title)
        if field.GetCurrentPropertyValue(self.u.UIA_ValueValuePropertyId) != title:
            raise Stop("Playlist name did not match.")
        def save_button():
            for node in self.controls(self.window, ControlType=self.u.UIA_ButtonControlTypeId):
                if node.CurrentName in ("Save", "Create") and node.CurrentIsEnabled:
                    parent = self.ui.ControlViewWalker.GetParentElement(field)
                    for _ in range(7):
                        if not parent or parent.CurrentAriaRole in ("main", "document", "application"):
                            break
                        if any(self.ui.CompareElements(node, n) for n in self.controls(parent, Name=node.CurrentName)):
                            return node
                        parent = self.ui.ControlViewWalker.GetParentElement(parent)
        self.invoke(self.wait(save_button, "Cannot find the playlist Save button."))
        self.wait(lambda: not self.name_field() and self.title(re.compile(re.escape(title))),
                  "Could not verify the saved title.")

    def count(self, title):
        if not self.title(re.compile(re.escape(title))):
            return None
        for node in self.controls(self.main(), ControlType=self.u.UIA_TextControlTypeId):
            value = (node.CurrentName or "").strip()
            match = re.match(r"^([0-9][0-9,]*)\s+(?:songs?|tracks?|items?|episodes?)\b", value, re.I)
            if match:
                return int(match[1].replace(",", ""))
            if re.match(r"Let.s find something for your playlist", value, re.I):
                return 0
        if any(re.match("Search for songs", box.CurrentName or "", re.I)
               for box in self.controls(self.main(), ControlType=self.u.UIA_EditControlTypeId)):
            return 0
        return None

    def append(self, title, offset, batch):
        self.wait(lambda: self.count(title) == offset, "Wrong playlist or unexpected starting count.", 8)
        if self.ui.GetFocusedElement().CurrentControlType == self.u.UIA_EditControlTypeId:
            self.keys(27)
            if self.ui.GetFocusedElement().CurrentControlType == self.u.UIA_EditControlTypeId:
                raise Stop("A text box still has focus.")
        self.paste("\n".join(batch))
        expected = offset + len(batch)
        def accepted():
            for button in self.controls(self.window, ControlType=self.u.UIA_ButtonControlTypeId):
                if button.CurrentName in ("Add anyway", "Add all") and self.title(re.compile(re.escape(title))):
                    if any(n.CurrentName == "Skip duplicates" for n in
                           self.controls(self.window, ControlType=self.u.UIA_ButtonControlTypeId)):
                        self.invoke(button)
                        return False
            return self.count(title) == expected
        self.wait(accepted, f"Could not verify {expected} items. Check for a partial paste.", 30)

    def library(self, target=None):
        grid = self.wait(lambda: next((n for n in self.controls(self.window, AriaRole="grid")
                         if n.CurrentName == "Your Library"), None), "Expand Your Library first.", 6)
        entries = self.page(grid)
        if target in entries:
            return entries
        parent = self.ui.ControlViewWalker.GetParentElement(grid)
        pattern = parent.GetCurrentPattern(self.u.UIA_ScrollPatternId)
        if not pattern:
            raise Stop("Cannot verify sidebar scrolling.")
        scroll = pattern.QueryInterface(self.u.IUIAutomationScrollPattern)
        if scroll.CurrentVerticallyScrollable:
            position = 0
            while True:
                for retry in range(4):
                    self.guard()
                    scroll.SetScrollPercent(-1, position)
                    time.sleep(.4)
                    if abs(scroll.CurrentVerticalScrollPercent-position) < 1:
                        break
                else:
                    raise Stop("Cannot verify the library scroll position.")
                page = self.page(grid)
                if target in page:
                    return page
                entries.update(page)
                if position == 100:
                    break
                step = scroll.CurrentVerticalViewSize * .8
                if step <= 0:
                    raise Stop("Cannot verify sidebar size.")
                position = min(100, position+step)
        if not entries and not any(self.controls(self.window, Name="Create your first playlist")):
            raise Stop("Cannot read the playlist list. Clear library filters and expand the sidebar.")
        return entries

    def page(self, grid):
        buttons = grid.FindAll(4, self.ui.CreatePropertyCondition(
            self.u.UIA_ControlTypePropertyId, self.u.UIA_ButtonControlTypeId))
        entries = {}
        for i in range(buttons.Length):
            button = buttons.GetElement(i)
            match = re.fullmatch(r"(.+?) (?:Pinned )?Playlist • .+", button.CurrentName or "")
            if match:
                entries.setdefault(normalize(match[1]), []).append((match[1], button))
        return entries

    def select_tracks(self, title):
        row = self.wait(lambda: next((n for n in self.controls(self.main(), AriaRole="row")
                        if any(self.controls(n, AriaRole="gridcell"))
                        and not any(self.controls(n, AriaRole="columnheader"))), None),
                        "Could not locate a track in " + title, 6)
        cells = list(self.controls(row, AriaRole="gridcell"))
        if len(cells) < 5:
            raise Stop("Widen Spotify to show the Date added column.")
        rect = cells[-2].CurrentBoundingRectangle
        self.guard()
        if not self.user.SetPhysicalCursorPos((rect.left+rect.right)//2, (rect.top+rect.bottom)//2):
            raise Stop("Could not focus the track list.")
        self.guard()
        self.user.mouse_event(2, 0, 0, 0, 0)
        self.user.mouse_event(4, 0, 0, 0, 0)
        time.sleep(.15)
        if self.count(title) is None:
            raise Stop("Playlist focus changed.")
        self.keys(17, 65)

    def matches(self, title, urls, likes):
        # Spotify replaces accessible elements while scrolling or loading art.
        for attempt in range(3):
            try:
                return self.compare_playlist(title, urls, likes)
            except self.com_error:
                if attempt == 2:
                    raise
                time.sleep(.5)
        raise Stop("Could not verify the playlist.")

    def compare_playlist(self, title, urls, likes):
        name = "Liked Songs" if likes else title
        found = self.library(normalize(name)).get(normalize(name), [])
        if not found:
            return False
        if len(found) != 1:
            raise Stop("Multiple playlist matches for " + name)
        actual, button = found[0]
        if self.count(actual) is None:
            if button.CurrentIsOffscreen:
                self.guard()
                pattern = button.GetCurrentPattern(self.u.UIA_ScrollItemPatternId)
                if not pattern:
                    raise Stop("Cannot scroll to " + actual)
                pattern.QueryInterface(self.u.IUIAutomationScrollItemPattern).ScrollIntoView()
                time.sleep(.4)
                self.wait(lambda: not button.CurrentIsOffscreen, "Playlist is offscreen: " + actual, 4)
            self.invoke(button)
        self.wait(lambda: self.count(actual) is not None, "Cannot verify " + actual, 8)
        size = self.count(actual)
        links = []
        if size:
            self.select_tracks(actual)
            seq = self.user.GetClipboardSequenceNumber()
            self.keys(17, 67)
            self.wait(lambda: seq != self.user.GetClipboardSequenceNumber(), "Cannot copy tracks.", 4)
            links = [line.split("?")[0] for line in self.read_clipboard().splitlines()]
            self.keys(27)
            if len(links) != size or not all(re.fullmatch(
                    r"https://open\.spotify\.com/(track|episode)/[a-zA-Z0-9]{22}", x) for x in links):
                raise Stop("Could not verify the full track list in " + actual)
        if likes:
            return set(urls).issubset(links)
        if links != urls:
            raise Stop("Existing playlist has different tracks or order: " + actual)
        return True

    def like(self, title, total):
        self.wait(lambda: self.count(title) == total, "Check the temporary playlist.")
        def menu():
            for node in self.controls(self.window, AriaRole="menuitem", ControlType=self.u.UIA_MenuItemControlTypeId):
                if re.fullmatch(r"(Save to|Add to|Remove from) (your )?Liked Songs", node.CurrentName or "", re.I):
                    return node
        for attempt in range(2):
            self.select_tracks(title)
            self.keys(16, 121)
            action = self.wait(menu, "Cannot find Liked Songs in the context menu.", 6)
            if action.CurrentName.lower().startswith("remove"):
                self.keys(27)
                return
            if attempt:
                self.keys(27)
                break
            if action.CurrentIsEnabled:
                self.invoke(action)
            else:
                # Spotify sometimes exposes the enabled menu item as disabled.
                self.guard()
                action.SetFocus()
                if not self.ui.CompareElements(action, self.ui.GetFocusedElement()):
                    raise Stop("Could not focus Save to your Liked Songs.")
                self.keys(13)
            time.sleep(2)
        raise Stop("Verify the Liked Songs save in Spotify.")

    def cleanup(self, title, total):
        if self.count(title) != total:
            raise Stop("Temporary playlist changed. Leaving it in place.")

        def exact(base, name, kind):
            matches = [n for n in self.controls(base, Name=name) if n.CurrentControlType == kind]
            return matches[0] if len(matches) == 1 else None

        button = self.u.UIA_ButtonControlTypeId
        options = exact(self.main(), "More options for " + title, button)
        if not options:
            raise Stop("Cannot identify the temporary playlist menu.")
        self.invoke(options)
        self.invoke(self.wait(lambda: exact(self.window, "Delete", self.u.UIA_MenuItemControlTypeId),
                              "Temporary playlist menu unavailable.", 5))
        question = f"Delete {title}?"
        def confirm():
            dialog = exact(self.window, question, self.u.UIA_WindowControlTypeId)
            if dialog and exact(dialog, title, self.u.UIA_TextControlTypeId):
                return exact(dialog, question, button)
        self.invoke(self.wait(confirm, "Wrong or ambiguous deletion prompt. Nothing confirmed.", 5))
        self.wait(lambda: not confirm() and self.main() and not self.title(re.compile(re.escape(title))),
                  "Check whether Spotify removed the temporary playlist.")


def normalize(name):
    return " ".join(name.replace("_", " ").casefold().split())


def transfer(app, desktop, verify_only=False):
    for i, (title, urls, _, likes) in enumerate(app.jobs):
        key = str(i)
        if not verify_only and app.progress.get(key) == "done":
            continue
        app.index = i
        app.show()
        if verify_only or key not in app.progress:
            matched = desktop.matches(title, urls, likes)
            if verify_only:
                if not matched:
                    raise Stop("Missing playlist or likes: " + title)
                print("Verified", title, len(urls), flush=True)
                continue
            if matched:
                app.progress[key] = "done"
                app.record()
                continue
        offset = app.progress.get(key, 0)
        if not title.strip() or any(ord(ch) < 32 for ch in title):
            raise Stop("Invalid playlist title. Handle this list manually.")
        if not (likes and not urls):
            marker = "temporary-" + key
            if likes and key not in app.progress:
                app.progress[marker] = secrets.token_hex(8)
            token = app.progress.get(marker)
            if likes and token:
                if not re.fullmatch("[0-9a-f]{16}", token):
                    raise Stop("Invalid temporary playlist identifier.")
                title += " " + token
            if key not in app.progress:
                app.progress[key] = 0
                app.record()
                desktop.create(title)
            else:
                desktop.wait(lambda: desktop.count(title) == offset,
                             f"Open '{title}' with {offset} items or reconcile progress first.", 6)
            while offset < len(urls):
                batch = urls[offset:offset+BATCH]
                desktop.append(title, offset, batch)
                offset += len(batch)
                app.progress[key] = offset
                app.record()
            if likes:
                desktop.like(title, len(urls))
                if token:
                    desktop.cleanup(title, len(urls))
                    app.progress.pop(marker)
        app.progress[key] = "done"
        app.record()

class Helper:
    def __init__(self, root, jobs, file):
        self.root, self.jobs, self.file = root, jobs, file
        self.progress = json.loads(file.read_text()) if file.exists() else {}
        self.index = next((i for i in range(len(jobs)) if self.progress.get(str(i)) != "done"), 0)
        self.sent = False
        self.down = set()
        root.title("Spotify Free transfer")
        root.attributes("-topmost", True)
        root.resizable(False, False)
        panel = ttk.Frame(root, padding=16)
        panel.pack()
        self.counter = ttk.Label(panel)
        self.counter.pack(anchor="w")
        self.choice = ttk.Combobox(panel, state="readonly", width=44,
            values=[f"{i+1}. {job[0]}" for i, job in enumerate(jobs)])
        self.choice.pack(pady=8, fill="x")
        self.choice.bind("<<ComboboxSelected>>", self.pick)
        self.count = ttk.Label(panel)
        self.count.pack(anchor="w")
        ttk.Separator(panel).pack(fill="x", pady=10)
        ttk.Label(panel, text="F9    Run all remaining lists in Spotify\nF10  Verify only (no library changes)\nHold Esc to stop. Keep Spotify focused.\n\nManual recovery on the NEW account\nF6    Create an empty playlist (once)\nF7    Paste name into selected title field\nF8    Paste links into open playlist", justify="left").pack(anchor="w")
        self.note = ttk.Label(panel, wraplength=310, foreground="#175f48")
        self.note.pack(anchor="w", pady=10)
        self.status = ttk.Label(panel, wraplength=310)
        self.status.pack(anchor="w", pady=5)
        self.confirm = ttk.Button(panel, command=self.advance)
        self.confirm.pack(fill="x", pady=4)
        ttk.Button(panel, text="Reset progress for this list", command=self.reset).pack(fill="x")
        self.show()
        self.poll()

    def pick(self, event):
        self.index = self.choice.current()
        self.show()

    def show(self):
        self.sent = False
        self.choice.current(self.index)
        title, urls, skipped, likes = self.jobs[self.index]
        self.done = self.progress.get(str(self.index)) == "done"
        self.start = len(urls) if self.done else self.progress.get(str(self.index), 0)
        self.end = min(self.start + BATCH, len(urls))
        total = list(self.progress.values()).count("done")
        self.counter.config(text=f"{total} of {len(self.jobs)} lists confirmed")
        self.count.config(text=f"{len(urls)} links   /   {skipped} unsupported in source list")
        self.note.config(text=("Temporary playlist. After the last batch, select all tracks (Ctrl+A), "
            "right-click and save to Liked Songs before confirming.") if likes else
            "Check the playlist name and privacy. New playlists may be public.")
        self.status.config(text="Confirmed" if self.done else
            f"Next: {self.start+1} to {self.end}. Check for existing items before pasting." if self.start < len(urls) else "Check final save before confirming." if urls else
            "No links. Verify the source before continuing.")
        self.confirm.config(text="Confirm batch" if self.end < len(urls) else
            "Confirm saved to Liked Songs" if likes else "Confirm playlist complete",
            state="disabled" if self.done else "normal")

    def record(self):
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.progress))
        tmp.replace(self.file)
        self.show()

    def reset(self):
        if messagebox.askyesno("Reset", "Forget this list's progress? Spotify stays unchanged.", parent=self.root):
            self.progress.pop(str(self.index), None)
            self.progress.pop("temporary-" + str(self.index), None)
            self.record()

    def advance(self):
        if self.done:
            return
        if not self.sent and not messagebox.askyesno("Verify", "Already completed this batch manually?", parent=self.root):
            return
        if self.end == len(self.jobs[self.index][1]):
            self.progress[str(self.index)] = "done"
            self.index = next((i for i in range(len(self.jobs))
                               if self.progress.get(str(i)) != "done"), self.index)
        else:
            self.progress[str(self.index)] = self.end
        self.record()

    def automatic(self, hwnd, verify_only=False):
        def guard():
            self.root.update()
            if user.GetAsyncKeyState(27) < 0 or spotify_window() != hwnd:
                raise Stop("Stopped by Esc or a change of window.")
            return hwnd

        def clipboard(value):
            self.root.clipboard_clear()
            self.root.clipboard_append(value)
            self.root.update_idletasks()

        if self.sent:
            messagebox.showwarning("Unconfirmed paste", "Resolve the current manual batch before running F9.", parent=self.root)
            return
        self.root.withdraw()
        try:
            transfer(self, Desktop(guard, clipboard, self.root.clipboard_get), verify_only)
            result = ("All exported links verified. No library changes." if verify_only else
                      "Finished. Check Liked Songs, skipped items and playlist visibility in Spotify.")
        except Exception as exc:
            result = f"Stopped at {self.jobs[self.index][0]}. {exc}\nCheck the playlist before resuming."
        finally:
            self.root.deiconify()
            self.show()
        messagebox.showinfo("Spotify transfer", result, parent=self.root)


    def action(self, key):
        hwnd = spotify_window()
        if hwnd and key in (120, 121):
            self.automatic(hwnd, verify_only=key == 121)
            return
        if not hwnd or self.done:
            return
        if key == 117:
            if not self.start and not self.sent:
                ctrl("N")
            return
        title, urls, _, _ = self.jobs[self.index]
        value = title if key == 118 else "\n".join(urls[self.start:self.end])
        if not value:
            return
        if key == 119 and self.sent:
            if not messagebox.askyesno("Repeat", "Already sent. Retry only if the paste failed. Arm F8 again?", parent=self.root):
                return
            self.sent = False
            self.status.config(text="Return to Spotify and press F8 to retry.")
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(value)
        self.root.update_idletasks()
        if spotify_window() != hwnd:
            return
        ctrl("V")
        if key == 119:
            self.sent = True
            self.status.config(text=f"Check Spotify for {self.end} items before confirming. F8 again to retry.")
        else:
            self.status.config(text="Save the title, then focus the playlist body.")

    def poll(self):
        pressed = {k for k in (117, 118, 119, 120, 121) if user.GetAsyncKeyState(k) < 0}
        fresh = pressed - self.down
        self.down = pressed
        try:
            if len(pressed) == len(fresh) == 1 and not any(
                    user.GetAsyncKeyState(k) < 0 for k in (16, 17, 18, 91, 92)):
                self.action(fresh.pop())
        except tk.TclError:
            self.status.config(text="Clipboard busy. Check Spotify and retry.")
        finally:
            self.root.after(35, self.poll)


def main():
    root = tk.Tk()
    root.withdraw()
    if sys.argv[1:] == ["--self-test"]:
        # Exercise the frozen runtime without opening or controlling Spotify.
        root.update_idletasks()
        Desktop(root.winfo_id, None, None)
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w") as sample:
            sample.writestr("liked.csv", "Track URI\nspotify:track:" + "a"*22)
        jobs = load_export(archive)
        assert jobs[0][3] and len(jobs[0][1]) == 1
        root.destroy()
        return
    path = filedialog.askopenfilename(title="Select OLD account Exportify or Spotify Account Data ZIP",
                                      filetypes=[("Spotify export", "*.zip")])
    if not path:
        return
    try:
        jobs = load_export(path)
        key = hashlib.sha256(json.dumps(jobs).encode()).hexdigest()[:16]
        # A one-file executable unpacks __file__ into a temporary directory.
        entry = sys.executable if getattr(sys, "frozen", False) else __file__
        file = Path(entry).with_name(f"free-progress-{key}.json")
        if not messagebox.askokcancel("Check Spotify first",
                f"{len(jobs)} lists including {sum(j[3] for j in jobs)} Liked Songs list(s).\n"
                "Check that Spotify desktop is on the NEW account. Disable public playlists if needed. "
                "Shortcuts replace the clipboard. Automatic mode requires English Spotify and may carry account risk.\n"
                f"{sum(job[2] for job in jobs)} unsupported entries. Press F9 in Spotify to start."):
            return
        app = Helper(root, jobs, file)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, csv.Error, zipfile.BadZipFile, RuntimeError) as err:
        messagebox.showerror("Could not load export", str(err))
        return
    root.deiconify()
    root.mainloop()


if __name__ == "__main__":
    main()

