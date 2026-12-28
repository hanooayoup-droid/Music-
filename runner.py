import os
import subprocess
import sys
import time

TOKENS = [
    os.environ.get("BOT_TOKEN_1", "").strip(),
    os.environ.get("BOT_TOKEN_2", "").strip(),
]
TOKENS = [t for t in TOKENS if t]

if not TOKENS:
    raise RuntimeError("أضف BOT_TOKEN_1 و BOT_TOKEN_2 في متغيرات البيئة أولاً.")

procs = []
for idx, token in enumerate(TOKENS, start=1):
    env = os.environ.copy()
    env["DISCORD_BOT_TOKEN"] = token
    env["BOT_INDEX"] = str(idx)
    p = subprocess.Popen([sys.executable, "player_bot.py"], env=env)
    procs.append((idx, p))
    print(f"[Runner] Started Bot #{idx} (PID {p.pid})")
    time.sleep(1.5)

try:
    while True:
        for idx, p in procs:
            code = p.poll()
            if code is not None:
                print(f"[Runner] Bot #{idx} exited with {code}, restarting...")
                env = os.environ.copy()
                env["DISCORD_BOT_TOKEN"] = TOKENS[idx - 1]
                env["BOT_INDEX"] = str(idx)
                new_p = subprocess.Popen([sys.executable, "player_bot.py"], env=env)
                procs[idx - 1] = (idx, new_p)
        time.sleep(5)
except KeyboardInterrupt:
    for _, p in procs:
        p.terminate()
