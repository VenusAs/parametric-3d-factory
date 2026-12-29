#!/usr/bin/env python3
"""Check Parametric 3D Factory routing. Only --live sends two public CAD test cases to the service."""

import argparse
import http.cookiejar
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import TextIO

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.model_checks import (  # noqa: E402
    BAD_FILLET,
    EXPECTED,
    WASHER,
    CheckFailed,
    require,
    verify_binary,
    verify_calls,
    verify_geometry,
    verify_repair,
    verify_washer,
)
from app.model_identity import issue  # noqa: E402


def check_catalog() -> None:
    """Compare the current public catalog locally, with no inference or session credentials."""
    url = "https://aihubmix.com/v1/models"
    try:
        with urllib.request.urlopen(url, timeout=20) as response:
            require(
                response.geturl() == url and response.status == 200,
                "公开目录地址或状态异常。",
            )
            data = json.loads(response.read(4_000_001))
        names = {model["id"] for model in data["data"]}
        require(all(isinstance(n, str) and n for n in names), "公开目录的型号字段无效。")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise CheckFailed("无法读取 AiHubMix 公开目录，本次未完成型号交叉检查。") from exc
    require(
        set(EXPECTED.values()) <= names,
        "公开目录中缺少指定型号，请核对 AiHubMix 目录。",
    )
    for role, expected in EXPECTED.items():
        for name in names:
            exact = name == expected
            for gateway, body in (
                (name, None),
                (None, name),
                (name, expected),
                (expected, name),
            ):
                require(
                    (issue(expected, gateway, body) is None) == exact,
                    f"{role} 型号交叉检查失败，请复核公开型号与当前识别规则。",
                )
            require(issue(expected, name, expected, True) == "fallback", "回退未被拦截。")
        print(f"{role} · {expected} · 其余 {len(names) - 1} 个公开型号及回退均已拦截")
    print(f"公开目录共 {len(names)} 个唯一型号。未发送密钥或推理请求，账户权限和模型实答仍需单独联测。")


def review_washer(plan: dict, answers: TextIO) -> dict:
    """Limit the paid CLI check to the public, dimensioned test part."""
    expected = {"outer_diameter_mm": 32, "inner_diameter_mm": 14, "thickness_mm": 4}
    spec = plan["spec"]
    require(
        plan["request"] == {"mode": "generate", "prompt": WASHER, "strengthen": False}
        and spec["concept"]["profile"] == "washer"
        and spec["params"] == expected
        and plan["mesh"]["dimensions_mm"] == [32, 32, 4]
        and all(re.fullmatch("[0-9a-f]{32}", plan[k]) for k in ("id", "version")),
        "草图与标准垫圈不符，已停止联测。",
    )
    print("请核对同心平垫圈。外径 32 mm，内径 14 mm，厚度 4 mm。")
    print("外形说明", json.dumps(spec["concept"]["shape"], ensure_ascii=False))
    print("待核对事项", json.dumps(spec["concept"]["uncertainties"], ensure_ascii=False))
    print("输入「确认」或 yes 继续付费建模和圆角修复测试，其他输入取消。", flush=True)
    require(
        answers.readline().strip().casefold() in {"确认", "yes"},
        "已取消联测，未提交建模。",
    )
    approval = {"confirmed": True, "plan_id": plan["id"], "version": plan["version"]}
    return {**plan["request"], "approval": approval}


def build(request, payload: dict, *, expect_fillet_error: bool = False) -> dict:
    planning = payload["mode"] == "generate" and "approval" not in payload
    with request("/api/plan" if planning else "/api/build", payload) as response:
        event = ""
        for raw in response:
            if raw.startswith(b"event:"):
                event = raw[6:].strip().decode()
            if not raw.startswith(b"data:"):
                continue
            body = json.loads(raw[5:])
            if event == "step" and body["status"] in ("done", "skipped"):
                print(
                    "Step",
                    body["index"],
                    body["status"],
                    body.get("model", ""),
                    flush=True,
                )
            elif event == "failure":
                if expect_fillet_error:
                    require(
                        body["index"] == 3 and "fillet" in body.get("trace", ""),
                        "未收到预期的圆角错误。",
                    )
                    return body
                raise SystemExit(body["message"])
            elif event == "plan" and planning:
                return body["plan"]
            elif event == "complete":
                require(not planning, "预览时意外创建了零件，已停止联测。")
                require(not expect_fillet_error, "错误圆角被意外发布。")
                return body["part"]
    raise SystemExit("生成中断，未收到已验证的零件。")


def verify_files(request, part: dict, out: Path | None) -> None:
    verify_geometry(part)
    uid = part["id"]
    files = {}
    for ext in ("stl", "step"):
        with request(f"/api/parts/{uid}/file/{ext}") as response:
            content = response.read()
        verify_binary(part, ext, content)
        files[ext] = content
    if out:
        folder = out / uid
        folder.mkdir(parents=True, exist_ok=False)
        files["py"] = part["code"].encode()
        files["json"] = json.dumps(part, ensure_ascii=False, indent=2).encode()
        for ext, content in files.items():
            (folder / f"{uid}.{ext}").write_bytes(content)
        print("已保存", folder)


def check_local(request, out: Path | None) -> None:
    source = (Path(__file__).resolve().parents[1] / "examples" / "washer.py").read_text("utf-8")
    washer = build(request, {"mode": "code", "code": source, "auto_repair": False})
    require(
        washer["llm_calls"] == 0 and washer["model_calls"] == [],
        "本地编译意外调用了模型。",
    )
    verify_washer(washer)
    build(
        request,
        {"mode": "code", "code": BAD_FILLET, "auto_repair": False},
        expect_fillet_error=True,
    )
    with request("/api/bootstrap") as response:
        info = json.load(response)
    require(
        [item["id"] for item in info["history"]] == [washer["id"]],
        "错误版本污染了历史。",
    )
    verify_files(request, washer, out)
    print("本地编译、错误拦截、历史和 STL / STEP 下载通过。云端调用 0 次。")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origin", default=os.getenv("FACTORY_ORIGIN", "http://127.0.0.1:3210"))
    parser.add_argument("--password-stdin", action="store_true")
    choices = parser.add_mutually_exclusive_group()
    choices.add_argument("--live", action="store_true", help="执行会计费的真实生成和 Traceback 修复")
    choices.add_argument("--local", action="store_true", help="仅编译垫圈和验证圆角错误，不调用模型")
    choices.add_argument("--catalog", action="store_true", help="只读取 AiHubMix 公开目录并交叉核对型号")
    parser.add_argument("--out", type=Path, help="按版本保存已核验的文件")
    args = parser.parse_args()
    if args.out and not (args.local or args.live):
        parser.error("--out 需与 --local 或 --live 一起使用。")
    if args.catalog:
        if args.password_stdin:
            parser.error("--catalog 不使用工作台密码。")
        check_catalog()
        return
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
    )

    def request(path: str, body: dict | None = None):
        data = json.dumps(body, ensure_ascii=False).encode() if body is not None else None
        req = urllib.request.Request(
            args.origin.rstrip("/") + path,
            data=data,
            headers={"Content-Type": "application/json"},
        )
        return opener.open(req, timeout=3600 if path in {"/api/plan", "/api/build"} else 30)

    if args.password_stdin:
        with request("/api/login", {"password": sys.stdin.readline().rstrip()}):
            pass
    with request("/api/bootstrap") as response:
        info = json.load(response)
    routes = info.get("routing") or {}
    require(info["kernel"]["ready"], "几何服务未就绪。")
    require(
        routes.get("mode") == "aihubmix",
        "工作台未使用 AiHubMix 双模型配置，请核对地址和 API 部署版本。",
    )
    require(
        {r["role"]: r["model"] for r in routes["targets"]} == EXPECTED,
        "实际配置与预期型号不符。",
    )
    print("接入服务 AiHubMix")
    for target in routes["targets"]:
        print(
            target["role"],
            target["model"],
            "已配置" if target["configured"] else "缺少密钥",
        )
    if args.local:
        check_local(request, args.out)
        return
    require(
        all(t["configured"] for t in routes["targets"]),
        "命令行新会话没有服务器默认密钥，未调用云模型。使用个人密钥时，请在原浏览器的「工作台与引擎」中联测。",
    )
    if not args.live:
        print("只检查了服务端配置。加 --live 可进行真实授权、建模、导出和修复检查。")
        return
    print("开始真实双模型联测，可能产生费用。", flush=True)
    plan = build(request, {"mode": "generate", "prompt": WASHER})
    washer = build(request, review_washer(plan, sys.stdin))
    require(washer["spec"]["concept"]["version"] == plan["version"], "成品的草图版本不符。")
    print("生成模型", *verify_calls(washer, repair=False))
    verify_washer(washer)
    verify_files(request, washer, args.out)
    repaired = build(request, {"mode": "code", "code": BAD_FILLET, "auto_repair": True})
    print(
        "自愈模型",
        *verify_calls(repaired, repair=True),
        "修复轮次",
        len(repaired["repairs"]),
    )
    verify_repair(repaired)
    verify_files(request, repaired, args.out)
    print("双模型联测通过。版本", washer["id"], repaired["id"])


if __name__ == "__main__":
    try:
        main()
    except CheckFailed as exc:
        sys.exit(str(exc))
    except urllib.error.HTTPError as exc:
        sys.exit(f"工作台 HTTP {exc.code}。请核对地址、工作台密码和服务状态。")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        sys.exit("连接失败或服务响应不完整，未通过核验 · " + type(exc).__name__)
