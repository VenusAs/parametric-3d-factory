"""CPU-limited, networkless CAD service with one clean process per request."""

from __future__ import annotations

import json
import os
import re
import socketserver
import struct
import sys
import traceback
from pathlib import Path

import cadquery as cq
import trimesh
from OCP.OSD import OSD_Parallel, OSD_ThreadPool

from . import geometry, inspection, sandbox, stress, wire


def clean_trace(text: str) -> str:
    text = re.sub(r'File "(?:[^"]*/)([^/"]+)"', r'File "\1"', text)
    text = re.sub(r" object at 0x[0-9a-fA-F]+>", ">", text)
    return text[-4200:]


class CADHandler(socketserver.StreamRequestHandler):
    def handle(self):
        info = {}
        self.request.settimeout(35)
        try:
            meta = self.rfile.read(4)
            if not meta:
                return
            msg = json.loads(self.rfile.read(wire.size(meta, 192 << 10)))
            if msg["op"] == "ping":
                self.send(event="result", cadquery=cq.__version__, trimesh=trimesh.__version__)
                return
            sandbox.limits(65, 2700, 85)
            if msg["op"] == "sketch":
                self.send(event="result", mesh=geometry.sketch_mesh(msg["shapes"]))
                return
            if msg["op"] == "stress":
                # Import the shared FEM libraries during single-threaded startup.
                # Only the disposable child initializes/finalizes Gmsh.
                stl = self.read_file()
                step = self.read_file()
                output = stress.solve(stl, step, msg["settings"])
                self.send(event="result", **output)
                return
            if msg["op"] != "compile":
                raise ValueError("Unknown CAD request")
            info, brep = sandbox.run_isolated(msg)
            OSD_Parallel.SetUseOcctThreads_s(True)
            OSD_ThreadPool.DefaultPool_s(1).SetNbDefaultThreadsToLaunch(1)
            solid = geometry.get_solid(brep, on_bed=False)
            self.send(event="compiled", **info)
            plan = inspection.criteria(msg.get("intent", {}), info["params"])
            report, stl, step = geometry.export_checked(
                geometry.place_on_bed(solid),
                plan,
                progress=lambda detail: self.send(event="progress", detail=detail),
            )
            # Verify an explicit subtraction switch by compiling the *same*
            # parameterized script without that cut in a fresh evaluator.
            if msg.get("intent", {}).get("orthogonal_grip") and info["params"].get("cable_slot") is True:
                controls = {**info["params"], "cable_slot": False}
                _, plain = sandbox.run_isolated({**msg, "params": controls})
                # Comparing the two independently centred solids would make
                # an asymmetric cut look like an unrelated translation.
                original = geometry.get_solid(plain, on_bed=False)
                report["inspection"].update(geometry.check_cut(original, solid, plan))
            self.send(event="result", dfm=report, files=["stl", "step"])
            for file in (stl, step):
                self.wfile.write(struct.pack("!I", len(file)))
                self.wfile.write(file)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:
            msg = (
                str(exc)
                if isinstance(exc, sandbox.GeometryFailure) and "Traceback" in str(exc)
                else traceback.format_exc(limit=9)
            )
            try:
                # Preserve the primary compilation context even when a
                # secondary inspection (e.g. disabling a cut) fails.
                params = info.get("params")
                source = info.get("code")
                if not info and isinstance(exc, sandbox.GeometryFailure):
                    params, source = exc.params, exc.source
                self.send(event="error", detail=clean_trace(msg), params=params, source=source)
            except OSError:
                pass

    def read_file(self):
        n = wire.size(self.rfile.read(4), wire.MAX_BLOB)
        data = self.rfile.read(n)
        if len(data) != n:
            raise ValueError("Truncated CAD file")
        return data

    def send(self, **kw):
        self.wfile.write(wire.encode(kw))


class Server(socketserver.ForkingMixIn, socketserver.UnixStreamServer):
    # Two API slots + lightweight health probes during simultaneous solves.
    max_children = 4
    request_queue_size = 10


def main():
    path = Path(os.environ.get("KERNEL_SOCKET", "/tmp/factory-cad.sock"))
    if path.is_socket():
        path.unlink()
    # Children have no need to inherit the service's configuration.
    for key in list(os.environ):
        if key not in {
            "PATH",
            "HOME",
            "LANG",
            "LD_LIBRARY_PATH",
            "OPENBLAS_NUM_THREADS",
            "MKL_NUM_THREADS",
            "OMP_NUM_THREADS",
            "IGL_NUM_THREADS",
            "TMPDIR",
            "MPLCONFIGDIR",
            "XDG_CACHE_HOME",
        }:
            del os.environ[key]
    if len(list(Path("/proc/self/task").iterdir())) != 1:
        sys.exit("Refusing a multithreaded fork server. Set OPENBLAS_NUM_THREADS=1 and OMP_NUM_THREADS=1.")
    os.umask(0o077)
    with Server(str(path), CADHandler) as server:
        print(f"Ready: CadQuery {cq.__version__}, trimesh {trimesh.__version__} at {path}", flush=True)
        server.serve_forever(poll_interval=0.1)


if __name__ == "__main__":
    main()
