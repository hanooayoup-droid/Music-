import os
import subprocess
import sys
import time

PARENT_TOKEN = os.environ.get("BOT_TOKEN_1", "").strip()
CHILD_TOKENS = [
    os.environ.get(f"BOT_TOKEN_{i}", "").strip()
    for i in range(2, 22)
]
CHILD_TOKENS = [t for t in CHILD_TOKENS if t]

BOTS = []
if PARENT_TOKEN:
    BOTS.append(("parent", 1, PARENT_TOKEN))
for offset, tok in enumerate(CHILD_TOKENS, start=2):
    BOTS.append(("child", offset, tok))

if not BOTS:
    raise RuntimeError("أضف BOT_TOKEN_1 على الأقل في Variables.")

procs = []
for role, idx, token in BOTS:
    env = os.environ.copy()
    env["DISCORD_BOT_TOKEN"] = token
    env["BOT_ROLE"] = role
    env["BOT_INDEX"] = str(idx)
    p = subprocess.Popen([sys.executable, "player_bot.py"], env=env)
    procs.append((role, idx, token, p))
    print(f"[Runner] Started {role} #{idx} (PID {p.pid})")
    time.sleep(1.0)

try:
    while True:
        for i, (role, idx, token, p) in enumerate(procs):
            if p.poll() is not None:
                env = os.environ.copy()
                env["DISCORD_BOT_TOKEN"] = token
                env["BOT_ROLE"] = role
                env["BOT_INDEX"] = str(idx)
                procs[i] = (role, idx, token, subprocess.Popen([sys.executable, "player_bot.py"], env=env))
        time.sleep(5)
except KeyboardInterrupt:
    for _, _, _, p in procs:
        p.terminate()
