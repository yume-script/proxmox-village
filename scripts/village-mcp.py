#!/usr/bin/env python3
"""village-mcp — 마을의 MCP 서버 목록(mcp/servers.yaml)에 있는 stdio 서버를 이름으로 띄운다.

마을 주민 상태(status.mcp)를 stdio MCP 로 연결할 때 쓴다. 비밀값(토큰·API 키)은
/etc/village-mcp.env 에만 두고 마을 설정(apps.json)에는 남기지 않기 위한 얇은 실행기다.
(2026-12-22까지는 디스코드 봇의 yaml·.env·venv 를 빌려 썼다 — 이제 봇과 무관하다.)

    apps.json:  "status": {"mcp": {"command": "/usr/local/bin/village-mcp", "args": ["tautulli"],
                                   "tool": "tautulli_activity", "arguments": {}}}
    다른 호스트:  "command": "ssh", "args": ["-o", "BatchMode=yes", "root@192.168.0.26",
                                          "/usr/local/bin/village-mcp", "tautulli"]

admin_only 서버(파일시스템·docker·대화 DB 등 민감한 것)는 띄우지 않는다.
환경 변수: VILLAGE_MCP_YAML(기본 이 저장소의 mcp/servers.yaml),
           VILLAGE_MCP_ENV (기본 /etc/village-mcp.env — 비밀값·주소, 권한 600)
yaml 안에서 ${VILLAGE_DIR}(저장소 경로), ${VILLAGE_MCP_PYTHON}(이 스크립트를 돌리는 python)을 쓸 수 있다.
"""
import os
import re
import sys

VILLAGE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
YAML_PATH = os.getenv("VILLAGE_MCP_YAML", os.path.join(VILLAGE_DIR, "mcp", "servers.yaml"))
ENV_PATH = os.getenv("VILLAGE_MCP_ENV", "/etc/village-mcp.env")


def load_dotenv(path):
    out = {}
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    return out


def main():
    if len(sys.argv) != 2:
        sys.stderr.write("usage: village-mcp <server-name>\n")
        return 2
    name = sys.argv[1]
    try:
        import yaml
    except ImportError:
        sys.stderr.write("village-mcp: PyYAML 이 필요합니다\n")
        return 2
    with open(YAML_PATH, encoding="utf-8") as f:
        servers = yaml.safe_load(f) or {}
    cfg = servers.get(name)
    if not isinstance(cfg, dict) or cfg.get("transport") != "stdio":
        sys.stderr.write(f"village-mcp: stdio 서버 '{name}' 이 없습니다\n")
        return 2
    if cfg.get("admin_only"):
        sys.stderr.write(f"village-mcp: '{name}' 은 admin_only 라 마을에서 띄우지 않습니다\n")
        return 2
    dot = {"VILLAGE_DIR": VILLAGE_DIR, "VILLAGE_MCP_PYTHON": sys.executable}
    dot.update(load_dotenv(ENV_PATH))

    def expand(v):
        def rep(m):
            return os.environ.get(m.group(1)) or dot.get(m.group(1), "")
        return re.sub(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}", rep, str(v))

    env = dict(os.environ)
    for k, v in (cfg.get("env") or {}).items():
        env[str(k)] = expand(v)
    cmd = [expand(cfg["command"])] + [expand(a) for a in (cfg.get("args") or [])]
    os.execvpe(cmd[0], cmd, env)


if __name__ == "__main__":
    sys.exit(main() or 0)
