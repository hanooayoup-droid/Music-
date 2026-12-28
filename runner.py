import asyncio
import json
import os
import subprocess
import sys

HOST = "127.0.0.1"
PORT = int(os.environ.get("DISPATCH_PORT", "49152"))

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

child_writers: dict[int, asyncio.StreamWriter] = {}
rr_counter = 0


async def handle_client(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
    global rr_counter
    try:
        line = await reader.readline()
        if not line:
            return
        msg = json.loads(line.decode("utf-8"))
        kind = msg.get("type")

        if kind == "register_child":
            idx = int(msg["index"])
            child_writers[idx] = writer
            print(f"[Bus] Child #{idx} connected")
            while not reader.at_eof():
                data = await reader.readline()
                if not data:
                    break
            child_writers.pop(idx, None)

        elif kind == "dispatch":
            active_ids = sorted(child_writers.keys())
            if not active_ids:
                writer.write(b'{"ok":false,"reason":"no_child"}\n')
                await writer.drain()
                return

            rr_counter = (rr_counter + 1) % len(active_ids)
            chosen_idx = active_ids[rr_counter]
            payload = (json.dumps({"type": "join", "payload": msg["payload"]}) + "\n").encode("utf-8")

            sent = False
            for idx in [chosen_idx] + [i for i in active_ids if i != chosen_idx]:
                w = child_writers.get(idx)
                if not w or w.is_closing():
                    continue
                try:
                    w.write(payload)
                    await w.drain()
                    writer.write(json.dumps({"ok": True, "child": idx}).encode("utf-8") + b"\n")
                    await writer.drain()
                    sent = True
                    break
                except Exception:
                    child_writers.pop(idx, None)

            if not sent:
                writer.write(b'{"ok":false,"reason":"send_failed"}\n')
                await writer.drain()
    except Exception as e:
        print(f"[Bus Error] {e}")
    finally:
        try:
            writer.close()
        except Exception:
            pass


async def supervise_bot(role: str, idx: int, token: str):
    env = os.environ.copy()
    env["DISCORD_BOT_TOKEN"] = token
    env["BOT_ROLE"] = role
    env["BOT_INDEX"] = str(idx)
    env["DISPATCH_HOST"] = HOST
    env["DISPATCH_PORT"] = str(PORT)

    while True:
        proc = await asyncio.create_subprocess_exec(sys.executable, "player_bot.py", env=env)
        print(f"[Runner] Started {role} #{idx} (PID {proc.pid})")
        code = await proc.wait()
        print(f"[Runner] {role} #{idx} exited ({code}), restarting in 3s...")
        await asyncio.sleep(3)


async def main():
    server = await asyncio.start_server(handle_client, HOST, PORT)
    print(f"[Bus] Listening on {HOST}:{PORT}")

    tasks = [asyncio.create_task(supervise_bot(role, idx, tok)) for role, idx, tok in BOTS]
    async with server:
        await asyncio.gather(*tasks)


if __name__ == "__main__":
    asyncio.run(main())
