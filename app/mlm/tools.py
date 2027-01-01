"""Run ffmpeg and ffprobe, which open files that nobody has checked, with little memory and time."""

import subprocess
import threading

MEMORY, OUTPUT = 1024 ** 3, 32 * 1024 ** 2
SAID = 8 * 1024 ** 2  # of errors: a broken file can cause more of them than the memory there is


def run(program: str, *args: str, timeout: float, output: int = OUTPUT) -> subprocess.CompletedProcess:
    # `prlimit` limits itself and becomes the program: nothing of ours runs between both.
    done = subprocess.Popen(
        ["/usr/bin/prlimit", f"--as={MEMORY}", f"--cpu={int(timeout) + 1}", f"--fsize={output}", "--core=0", "--",
         f"/usr/bin/{program}", *args],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env={"PATH": "/usr/bin", "LANG": "C.UTF-8"})
    kept = {}

    def keep(name: str, pipe, most: int) -> None:
        with pipe:
            kept[name] = pipe.read(most)
            if pipe.read(1):
                done.kill()
    readers = [threading.Thread(target=keep, args=a, daemon=True) for a in (("out", done.stdout, OUTPUT), ("err", done.stderr, SAID))]
    try:
        for r in readers:
            r.start()
        done.wait(timeout)
    finally:
        if done.poll() is None:
            done.kill()
            done.wait()
        for r in readers:
            r.join()
    return subprocess.CompletedProcess(done.args, done.returncode, kept.get("out", b""), kept.get("err", b""))
