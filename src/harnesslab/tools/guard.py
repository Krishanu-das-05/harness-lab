"""Child-process guard, run as a standalone script (stdlib only).

Usage: python guard.py <root> <tmp> <module|script> <target> [args...]

Installs an audit hook that blocks writes outside <root>/<tmp>, reads outside <root>/<tmp>
and the Python installation, network connections and nested processes, then runs the
target. This is BEST-EFFORT confinement, not a security boundary (ADR-008).
"""

import os
import runpy
import sys

_BLOCKED_EVENTS = {
    "socket.connect", "socket.getaddrinfo", "socket.sendto", "socket.gethostbyname",
    "subprocess.Popen", "os.system", "os.exec", "os.posix_spawn", "os.spawn", "os.startfile",
    "os.fork", "os.forkpty",
}
_PATH_WRITE_EVENTS = {"os.remove", "os.rename", "os.mkdir", "os.rmdir", "shutil.rmtree",
                      "os.truncate", "os.chmod", "os.symlink", "os.link", "os.replace"}


def _main() -> None:
    root, tmp, kind, target, *args = sys.argv[1:]
    write_roots = [os.path.normcase(os.path.realpath(p)) for p in (root, tmp)]
    read_roots = write_roots + [
        os.path.normcase(os.path.realpath(p))
        for p in {sys.prefix, sys.base_prefix, sys.exec_prefix, sys.base_exec_prefix}
    ]
    devnull = os.path.normcase(os.path.realpath(os.devnull))

    def inside(path, roots):
        try:
            real = os.path.normcase(os.path.realpath(os.fsdecode(path)))
        except (TypeError, ValueError):
            return False
        if real == devnull:
            return True
        return any(real == r or real.startswith(r + os.sep) for r in roots)

    def hook(event, a):
        if event == "open":
            path, mode, flags = a
            if path is None or isinstance(path, int):
                return
            if isinstance(mode, str):
                writing = any(c in mode for c in "wax+")
            else:
                writing = bool((flags or 0) & (os.O_WRONLY | os.O_RDWR | os.O_CREAT
                                               | os.O_APPEND | os.O_TRUNC))
            if not inside(path, write_roots if writing else read_roots):
                raise PermissionError("guard: file access outside the sandbox is blocked")
        elif event in _PATH_WRITE_EVENTS:
            for p in a[:2]:
                if isinstance(p, (str, bytes, os.PathLike)) and not inside(p, write_roots):
                    raise PermissionError("guard: changes outside the sandbox are blocked")
        elif event in _BLOCKED_EVENTS:
            raise PermissionError(f"guard: {event} is blocked in the sandbox")

    here = os.path.dirname(os.path.abspath(__file__))
    sys.path[:] = [p for p in sys.path if os.path.abspath(p or ".") != here]
    sys.path.insert(0, os.path.realpath(root))
    sys.addaudithook(hook)
    sys.argv = [target, *args]
    if kind == "module":
        runpy.run_module(target, run_name="__main__", alter_sys=True)
    else:
        runpy.run_path(target, run_name="__main__")


if __name__ == "__main__":
    _main()
