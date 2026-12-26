#!/usr/bin/env python3
import os, queue, signal, subprocess as sp, sys, threading, tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk

BG, BLUE = "#0b0b0f", "#007bff"
root = tk.Tk(); root.title("AutoDJ Video Studio"); root.configure(bg=BG); root.geometry("720x480")
q, proc, paused = queue.Queue(), None, False
height, dj = tk.StringVar(value="720"), tk.StringVar(value="DJ Uncle Cee")
recording = tk.StringVar()

def button(parent, text, cmd):
    return tk.Button(parent, text=text, command=cmd, bg=BLUE, fg="white", activebackground="#3395ff", relief="flat", padx=16, pady=8)

def label(parent, text):
    return tk.Label(parent, text=text, bg=BG, fg="white")

def start():
    global proc, paused
    if proc and proc.poll() is None: return
    folder = filedialog.askdirectory(title="Music / video folder")
    if not folder: return
    out = filedialog.asksaveasfilename(defaultextension=".mp4", initialfile="automix.mp4")
    if not out: return
    cmd = [sys.executable, "-u", str(Path(__file__).with_name("engine.py")), folder, "-o", out,
           "--height", height.get(), "--dj", dj.get()]
    if recording.get(): cmd += ["--drop", recording.get()]
    proc = sp.Popen(cmd, stdout=sp.PIPE, stderr=sp.STDOUT, text=True, start_new_session=True)
    paused = False; log.delete("1.0", "end")
    threading.Thread(target=lambda p=proc: ([q.put(l) for l in p.stdout], p.wait(), q.put(f"EXIT|{p.returncode}\n")), daemon=True).start()

def send(sig):
    if proc and proc.poll() is None: os.killpg(proc.pid, sig)

def pause():
    global paused
    paused = not paused
    send(signal.SIGSTOP if paused else signal.SIGCONT)
    status.config(text="Paused" if paused else "Resumed")

def cancel():
    send(signal.SIGTERM); send(signal.SIGCONT)

def poll():
    while not q.empty():
        line = q.get()
        if line.startswith("PROGRESS|"):
            _, pct, eta, msg = line.strip().split("|", 3)
            bar["value"] = float(pct)
            left = f" | about {int(eta)//60}m {int(eta)%60}s left" if int(eta) >= 0 else ""
            status.config(text=f"{pct}% {msg}{left}")
        elif line.startswith("EXIT|"):
            if line.strip() != "EXIT|0": status.config(text="Stopped. Run again with the same output name to resume.")
        else:
            log.insert("end", line); log.see("end")
    root.after(200, poll)

label(root, "AutoDJ Video Studio").pack(pady=10)
button(root, "ADD FOLDER & START AUTO MIX", start).pack()
row = tk.Frame(root, bg=BG); row.pack(pady=8)
label(row, "Height").pack(side="left"); ttk.Combobox(row, textvariable=height, values=["480", "720", "1080", "2160"], width=6).pack(side="left", padx=6)
label(row, "DJ name").pack(side="left"); tk.Entry(row, textvariable=dj).pack(side="left", padx=6)
button(row, "Pause / Resume", pause).pack(side="left", padx=4); button(row, "Cancel", cancel).pack(side="left")
button(root, "Choose my voice tag recording", lambda: recording.set(filedialog.askopenfilename(title="Voice tag") or "")).pack()
tk.Label(root, textvariable=recording, bg=BG, fg="white").pack()
bar = ttk.Progressbar(root, length=680); bar.pack(pady=6)
status = label(root, "Ready"); status.pack()
log = tk.Text(root, bg="#15151c", fg="#cfe4ff"); log.pack(fill="both", expand=True, padx=10, pady=10)
root.protocol("WM_DELETE_WINDOW", lambda: (cancel(), root.destroy()))
poll(); root.mainloop()
