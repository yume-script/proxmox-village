#!/usr/bin/python3 -I
"""집 PC(ComfyUI)에 그림을 맡기는 중계. 호스트 /usr/local/bin/village-draw 에 복사해 쓴다(권한 755).

  village-draw "그릴 내용" [--size square|wide|tall] [-o 파일.png] [--no-wake]
  village-draw --state
  village-draw serve            village-draw.service 가 부른다

빌리지·디스코드봇·터미널이 모두 이 서비스를 거친다. ComfyUI 는 로그인이 없어 PC 방화벽이 호스트만 받는다.
PC 가 꺼져 있으면 깨우고(wake 를 준 요청만), 그림은 한 장씩 차례로 그린다.

설정 /etc/village-draw.env
  VILLAGE_DRAW_TOKEN   필수(24자 이상)
  VILLAGE_DRAW_ALLOW   필수. 부를 수 있는 IP(쉼표로 구분)
  VILLAGE_DRAW_HOST    듣는 주소      VILLAGE_DRAW_PORT  기본 8793
  VILLAGE_DRAW_COMFY   http://PC:8188
  VILLAGE_DRAW_MAC     깨울 PC 의 MAC  VILLAGE_DRAW_BCAST  집 안 브로드캐스트 주소

API(X-Village-Token 필요)
  GET  /state · /models · /jobs · /job?id= · /image?id=
  POST /draw {prompt, size, wake, source, model?, negative?, seed?} · /delete {id}
"""
import argparse
import hmac
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlparse

ENV_FILE = "/etc/village-draw.env"
E = os.environ.get
SIZES = {"square": (1024, 1024), "wide": (1280, 720), "tall": (720, 1280)}
SOURCES = ("village", "discord", "terminal", "web")
MAX_PROMPT, MAX_QUEUE, KEEP = 2000, 10, 200
WAKE_WAIT, START_WAIT, DRAW_WAIT = 180, 20, 300      # 깨어나기 / 켜진 PC 에서 ComfyUI 기다리기 / 한 장 그리기(초)
GOING = ("queued", "waking", "running")


class DrawError(Exception):
    """code: pc_off(꺼짐) · comfy_off(PC 는 켜짐) · failed"""
    def __init__(self, code, text):
        super().__init__(text)
        self.code = code


# ---- PC -------------------------------------------------------------------
def comfy(path, payload=None, timeout=10, raw=False, limit=64 << 20):
    req = urllib.request.Request(E("VILLAGE_DRAW_COMFY").rstrip("/") + path,
                                 data=None if payload is None else json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = r.read(limit)
    return body if raw else json.loads(body or b"{}")


def comfy_up():
    try:
        return "system" in comfy("/system_stats", timeout=3)
    except (OSError, ValueError):
        return False


def pc_up():
    host = urlparse(E("VILLAGE_DRAW_COMFY")).hostname
    try:
        return subprocess.run(["/usr/bin/ping", "-c1", "-W1", host], stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=4).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def wake():
    mac = bytes.fromhex(E("VILLAGE_DRAW_MAC").replace(":", "").replace("-", ""))
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        for port in (9, 7):
            s.sendto(b"\xff" * 6 + mac * 16, (E("VILLAGE_DRAW_BCAST"), port))


def ready(can_wake, step):
    """ComfyUI 가 받을 때까지 기다린다. 안 되면 DrawError."""
    if comfy_up():
        return
    on = pc_up()
    if not on and not (can_wake and E("VILLAGE_DRAW_MAC") and E("VILLAGE_DRAW_BCAST")):
        raise DrawError("pc_off", "PC가 꺼져 있어요")
    step("waking")
    end, sent = time.monotonic() + (START_WAIT if on else WAKE_WAIT), 0.0
    while time.monotonic() < end:
        if not on and time.monotonic() - sent > 20:
            wake()
            sent = time.monotonic()
        time.sleep(3)
        if comfy_up():
            return
    if on or pc_up():
        raise DrawError("comfy_off", "PC는 켜져 있지만 ComfyUI가 꺼져 있어요")
    raise DrawError("pc_off", "PC를 깨웠지만 켜지지 않았어요")


# ---- 모델 --------------------------------------------------------------------
# 파일 이름이 맞고 PC 에 있는 것만 고를 수 있다. 체크포인트(SDXL·SD1.5)는 PC 의 models/checkpoints 에 넣으면 저절로 나온다.
DEFAULT_MODEL = "z_image_turbo_int8_convrot.safetensors"
# 이름 규칙, 종류, 보일 이름, 설명, 부정 프롬프트가 듣는지, 추천 부정 프롬프트
FAMILIES = (
    (re.compile(r"z[_-]?image[_-]?turbo", re.I), "zimage", "Z-Image Turbo", "사진과 글자에 강하고 빨라요", False, ""),
    (re.compile(r"^z[_-]?image(?![_-]?(turbo|edit|omni))", re.I), "zbase", "Z-Image", "Turbo보다 느리고 더 다양해요", True, "blurry, low quality, distorted, watermark"),
    (re.compile(r"flux[_.-]?2[_-]klein(?!.*base)", re.I), "klein", "FLUX.2 klein", "그림과 디자인에 강하고 빨라요", True, "blurry, text, watermark"),
    (re.compile(r"^anima[_-].*turbo", re.I), "animaturbo", "Anima Turbo", "애니 그림. 빨라요", False, ""),
    (re.compile(r"^anima[_-]", re.I), "anima", "Anima", "애니 그림. 영어 태그나 문장", True, "worst quality, low quality, blurry, jpeg artifacts, text, watermark"),
)
PHOTO = "worst quality, low quality, blurry, deformed hands, extra fingers, cartoon, text, watermark"
TAGS = "worst quality, low quality, lowres, bad anatomy, bad hands, extra digits, jpeg artifacts, signature, text, watermark"
CHECKPOINTS = (
    (re.compile(r"animagine", re.I), "Animagine XL", "애니 그림. 영어 태그로", TAGS),
    (re.compile(r"illustrious", re.I), "Illustrious XL", "애니 일러스트. 영어 태그로", TAGS),
    (re.compile(r"noob", re.I), "NoobAI XL", "애니 그림. 영어 태그로", TAGS),
    (re.compile(r"juggernaut", re.I), "Juggernaut XL", "영화 같은 사진. 영어로", PHOTO),
    (re.compile(r"realvis", re.I), "RealVisXL", "실제 같은 사진. 영어로", PHOTO),
    (re.compile(r"dreamshaper", re.I), "DreamShaper", "판타지 그림. 영어로", TAGS),
)


def find_models():
    """PC 에 있는 그림 모델. [{id, name, note, kind, negative, suggest}]"""
    out = []
    for f in comfy("/models/diffusion_models"):
        for pat, kind, name, note, neg, suggest in FAMILIES:
            if pat.search(f):
                out.append({"id": f, "name": name, "note": note, "kind": kind, "negative": neg, "suggest": suggest})
                break
    for f in comfy("/experiment/models/checkpoints"):
        name, size = f["name"], f.get("size") or 0
        kind = "sdxl" if size > 5.5e9 or re.search(r"xl|pony|illustrious|noob", name, re.I) else "sd15"
        known = next((k for k in CHECKPOINTS if k[0].search(name)), None)
        out.append({"id": name, "name": known[1] if known else re.sub(r"\.(safetensors|ckpt)$", "", name.replace("\\", "/").split("/")[-1]),
                    "note": known[2] if known else ("SDXL" if kind == "sdxl" else "SD 1.5") + " 체크포인트. 영어로", "kind": kind, "negative": True,
                    "suggest": known[3] if known else TAGS})
    names = [m["name"] for m in out]
    for m in out:                                         # 같은 이름이 둘이면 파일 이름으로 구분한다
        if names.count(m["name"]) > 1:
            m["note"] = m["id"]
    out.sort(key=lambda m: m["id"] != DEFAULT_MODEL)
    return out


def graph(job):
    w, h = SIZES[job["size"]]
    model, kind, seed = job.get("model") or DEFAULT_MODEL, job.get("kind") or "zimage", job["seed"]
    n = lambda kind, **inputs: {"class_type": kind, "inputs": inputs}      # noqa: E731
    negative = job.get("negative") or ""
    g = {"5": n("CLIPTextEncode", clip=["2", 0], text=job["prompt"]), "6": n("CLIPTextEncode", clip=["2", 0], text=negative),
         "9": n("VAEDecode", samples=["8", 0], vae=["3", 0]),
         "10": n("PreviewImage", images=["9", 0])}        # PC 에는 임시로만 남는다

    def sample(steps, cfg, sampler, scheduler, src="1"):
        g["8"] = n("KSampler", model=[src, 0], positive=["5", 0], negative=["6", 0], latent_image=["7", 0], seed=seed,
                   steps=steps, cfg=cfg, sampler_name=sampler, scheduler=scheduler, denoise=1.0)

    def load(clip, clip_type, vae):
        g.update({"1": n("UNETLoader", unet_name=model, weight_dtype="default"),
                  "2": n("CLIPLoader", clip_name=clip, type=clip_type, device="default"), "3": n("VAELoader", vae_name=vae)})

    if kind in ("sdxl", "sd15"):
        if kind == "sd15":                                # 512 로 배운 모델이라 크게 그리면 사람이 둘이 된다
            w, h = {"square": (640, 640), "wide": (832, 512), "tall": (512, 832)}[job["size"]]
        g["1"] = n("CheckpointLoaderSimple", ckpt_name=model)
        g["5"]["inputs"]["clip"] = g["6"]["inputs"]["clip"] = ["1", 1]
        g["9"]["inputs"]["vae"] = ["1", 2]
        g["7"] = n("EmptyLatentImage", width=w, height=h, batch_size=1)
        if re.search(r"turbo|lightning", model, re.I):
            sample(8, 2.0, "dpmpp_sde", "karras")
        else:
            sample(28, 5.5, "euler_ancestral", "normal")
    elif kind in ("anima", "animaturbo"):
        load("qwen_3_06b_base.safetensors", "stable_diffusion", "qwen_image_vae.safetensors")
        g["7"] = n("EmptyLatentImage", width=w, height=h, batch_size=1)
        sample(*((10, 1.0) if kind == "animaturbo" else (30, 4.0)), "euler", "simple")
    elif kind == "klein":
        load("qwen_3_4b_fp8_mixed.safetensors", "flux2", "flux2-vae.safetensors")
        if negative:                                      # cfg 1 로 배운 모델이라 NAG 로 밀어낸다(사람·차 빼기로 확인)
            g["14"] = n("NAGuidance", model=["1", 0], nag_scale=5.0, nag_alpha=0.5, nag_tau=1.5)
        else:
            g["6"] = n("ConditioningZeroOut", conditioning=["5", 0])
        g.update({"4": n("CFGGuider", model=["14" if negative else "1", 0], positive=["5", 0], negative=["6", 0], cfg=1.0),
                  "7": n("EmptyFlux2LatentImage", width=w, height=h, batch_size=1),
                  "11": n("KSamplerSelect", sampler_name="euler"), "12": n("Flux2Scheduler", steps=4, width=w, height=h),
                  "13": n("RandomNoise", noise_seed=seed),
                  "8": n("SamplerCustomAdvanced", noise=["13", 0], guider=["4", 0], sampler=["11", 0], sigmas=["12", 0], latent_image=["7", 0])})
    else:
        load("qwen_3_4b_fp8_mixed.safetensors", "lumina2", "ae.safetensors")
        g["4"] = n("ModelSamplingAuraFlow", model=["1", 0], shift=3.0)
        g["7"] = n("EmptySD3LatentImage", width=w, height=h, batch_size=1)
        if kind == "zbase":
            sample(28, 4.0, "res_multistep", "simple", "4")
        else:                                             # Turbo 는 부정 프롬프트가 듣지 않는다(NAG·cfg 모두 확인)
            g["6"] = n("ConditioningZeroOut", conditioning=["5", 0])
            sample(8, 1.0, "res_multistep", "simple", "4")
    return g


def paint(job):
    try:
        pid = comfy("/prompt", {"prompt": graph(job)}, timeout=30)["prompt_id"]
        end = time.monotonic() + DRAW_WAIT
        while time.monotonic() < end:
            time.sleep(1)
            got = comfy("/history/" + pid).get(pid)
            if not got:
                continue
            images = (got.get("outputs", {}).get("10") or {}).get("images")
            if images:
                q = urlencode({k: images[0].get(k, "") for k in ("filename", "subfolder", "type")})
                data = comfy("/view?" + q, timeout=60, raw=True)
                if not data.startswith(b"\x89PNG"):
                    raise DrawError("failed", "그림 파일이 올바르지 않아요")
                return data
            if (got.get("status") or {}).get("status_str") == "error":
                raise DrawError("failed", "PC에서 그리다가 오류가 났어요")
        for path, body in (("/queue", {"delete": [pid]}), ("/interrupt", {"prompt_id": pid})):
            comfy(path, body, raw=True)
        raise DrawError("failed", "너무 오래 걸려 멈췄어요")
    except urllib.error.HTTPError as e:
        print(f"ComfyUI {e.code}: {e.read(500)!r}", file=sys.stderr, flush=True)
        raise DrawError("failed", "ComfyUI가 요청을 받지 않았어요 (모델이나 버전이 바뀌었을 수 있어요)") from None
    except (OSError, ValueError, KeyError):
        raise DrawError("failed", "그리는 중에 PC와 연결이 끊겼어요") from None


# ---- 작업 목록 --------------------------------------------------------------
class Jobs:
    def __init__(self, folder):
        self.folder, self.cond = folder, threading.Condition()
        self.file = os.path.join(folder, "jobs.json")
        try:
            with open(self.file, encoding="utf-8") as f:
                self.jobs = json.load(f)
        except (OSError, ValueError):
            self.jobs = []
        for j in self.jobs:
            if j["state"] in GOING:
                j.update(state="failed", code="failed", error="서비스가 다시 시작돼 멈췄어요")

    def models(self):
        """PC 가 꺼져 있으면 마지막으로 본 목록."""
        cache = os.path.join(self.folder, "models.json")
        try:
            found = find_models()
            with self.cond:
                with open(cache + ".tmp", "w", encoding="utf-8") as f:
                    json.dump(found, f, ensure_ascii=False)
                os.replace(cache + ".tmp", cache)
            return found
        except (OSError, ValueError, KeyError, TypeError):
            try:
                with open(cache, encoding="utf-8") as f:
                    return json.load(f)
            except (OSError, ValueError):
                return []

    def png(self, jid):
        return os.path.join(self.folder, f"{int(jid)}.png")

    def _save(self):
        while len(self.jobs) > KEEP and self.jobs[0]["state"] not in GOING:
            self._unlink(self.jobs.pop(0)["id"])
        tmp = self.file + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.jobs, f, ensure_ascii=False)
        os.replace(tmp, self.file)

    def _unlink(self, jid):
        try:
            os.unlink(self.png(jid))
        except FileNotFoundError:
            pass

    def list(self, source=None):
        with self.cond:
            return [dict(j) for j in reversed(self.jobs) if not source or j["source"] == source]

    def get(self, jid):
        with self.cond:
            return next((dict(j) for j in self.jobs if str(j["id"]) == str(jid)), None)

    def add(self, prompt, size, can_wake, source, seed=None, **extra):
        with self.cond:
            if sum(j["state"] in GOING for j in self.jobs) >= MAX_QUEUE:
                return None
            last = max((j["id"] for j in self.jobs), default=0)
            j = {"id": max(last + 1, int(time.time())), "prompt": prompt, "size": size, "wake": can_wake, "source": source,
                 "seed": secrets.randbelow(2 ** 48) if seed is None else seed, "state": "queued", "ts": int(time.time()), **extra}
            self.jobs.append(j)
            self._save()
            self.cond.notify()
            return dict(j)

    def delete(self, jid):
        """그리는 중인 것은 지우지 않는다."""
        with self.cond:
            j = next((j for j in self.jobs if str(j["id"]) == str(jid)), None)
            if not j or j["state"] in ("waking", "running"):
                return False
            self.jobs.remove(j)
            self._unlink(j["id"])
            self._save()
            return True

    def _set(self, j, **kw):
        with self.cond:
            j.update(kw)
            self._save()

    def work(self):
        while True:
            with self.cond:
                while not (j := next((x for x in self.jobs if x["state"] == "queued"), None)):
                    self.cond.wait()
                j["state"] = "running"
            try:
                ready(j["wake"], lambda s: self._set(j, state=s))
                self._set(j, state="running")
                start = time.monotonic()
                data = paint(j)
                with open(self.png(j["id"]), "wb") as f:
                    f.write(data)
                self._set(j, state="done", secs=round(time.monotonic() - start))
            except DrawError as e:
                self._set(j, state="failed", code=e.code, error=str(e))
            except Exception as e:  # noqa: BLE001 - 일꾼이 죽으면 다음 그림도 못 그린다
                print(f"작업 {j['id']} 실패: {e!r}", file=sys.stderr, flush=True)
                self._set(j, state="failed", code="failed", error="그리지 못했어요")


# ---- HTTP -----------------------------------------------------------------
class Handler(BaseHTTPRequestHandler):
    server_version, timeout = "VillageDraw", 30
    jobs = allow = token = None

    def log_message(self, *a):
        pass

    def reply(self, code, body, ctype="application/json; charset=utf-8"):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def fail(self, code, text):
        self.reply(code, {"ok": False, "error": text})

    def denied(self):
        if self.client_address[0] in self.allow and \
                hmac.compare_digest((self.headers.get("X-Village-Token") or "").encode(), self.token.encode()):
            return False
        self.fail(403, "forbidden")
        return True

    def do_GET(self):
        if self.denied():
            return
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        if url.path == "/state":
            up = comfy_up()
            return self.reply(200, {"ok": True, "comfy": up, "pc": up or pc_up()})
        if url.path == "/models":
            return self.reply(200, {"ok": True, "models": self.jobs.models()})
        if url.path == "/jobs":
            return self.reply(200, {"ok": True, "jobs": self.jobs.list(q.get("source"))[:60]})
        job = self.jobs.get(q.get("id")) if url.path in ("/job", "/image") else None
        if not job:
            return self.fail(404, "그림을 찾지 못했어요")
        if url.path == "/job":
            return self.reply(200, {"ok": True, "job": job})
        try:
            with open(self.jobs.png(job["id"]), "rb") as f:
                self.reply(200, f.read(), "image/png")
        except FileNotFoundError:
            self.fail(404, "그림을 찾지 못했어요")

    def do_POST(self):
        if self.denied():
            return
        try:
            size = int(self.headers.get("Content-Length") or 0)
            d = json.loads(self.rfile.read(size)) if 0 < size <= 32768 else None
        except ValueError:
            d = None
        if not isinstance(d, dict):
            return self.fail(400, "bad request")
        if self.path == "/delete":
            ok = self.jobs.delete(d.get("id"))
            return self.reply(200, {"ok": ok} if ok else {"ok": False, "error": "지우지 못했어요 (그리는 중일 수 있어요)"})
        if self.path != "/draw":
            return self.fail(404, "not found")
        prompt = d.get("prompt").strip() if isinstance(d.get("prompt"), str) else ""
        if not prompt or len(prompt) > MAX_PROMPT:
            return self.fail(400, f"그릴 내용을 {MAX_PROMPT}자 안으로 적어 주세요")
        if d.get("size", "square") not in SIZES or d.get("source") not in SOURCES:
            return self.fail(400, "bad size or source")
        extra, seed = {}, d.get("seed")
        if seed is not None and (type(seed) is not int or not 0 <= seed < 2 ** 48):
            return self.fail(400, "시드는 0 이상의 숫자로 적어 주세요")
        if d.get("model"):
            m = next((m for m in self.jobs.models() if m["id"] == d["model"]), None)
            if not m:
                return self.fail(400, "PC에 없는 모델이에요")
            extra = {"model": m["id"], "model_name": m["name"], "kind": m["kind"]}
            if m["negative"] and isinstance(d.get("negative"), str) and d["negative"].strip():
                extra["negative"] = d["negative"].strip()[:MAX_PROMPT]
        job = self.jobs.add(prompt, d.get("size", "square"), d.get("wake") is True, d["source"], seed, **extra)
        return self.reply(200, {"ok": True, "job": job}) if job else self.fail(429, "기다리는 그림이 많아요. 잠시 뒤에 해 주세요")


def serve():
    Handler.token = E("VILLAGE_DRAW_TOKEN", "")
    Handler.allow = frozenset(x.strip() for x in E("VILLAGE_DRAW_ALLOW", "").split(",") if x.strip())
    if len(Handler.token) < 24 or not Handler.allow or not E("VILLAGE_DRAW_COMFY"):
        sys.exit("VILLAGE_DRAW_TOKEN(24자 이상)·VILLAGE_DRAW_ALLOW·VILLAGE_DRAW_COMFY 가 필요합니다")
    Handler.jobs = Jobs(E("STATE_DIRECTORY") or sys.exit("STATE_DIRECTORY 가 없습니다"))
    threading.Thread(target=Handler.jobs.work, daemon=True).start()
    ThreadingHTTPServer((E("VILLAGE_DRAW_HOST", "127.0.0.1"), int(E("VILLAGE_DRAW_PORT", "8793"))), Handler).serve_forever()


# ---- 터미널 -----------------------------------------------------------------
def cli(argv):
    p = argparse.ArgumentParser(prog="village-draw", description="집 PC로 그림 그리기")
    p.add_argument("prompt", nargs="*", help="그릴 내용")
    p.add_argument("--size", choices=SIZES, default="square")
    p.add_argument("--model", help="모델(이름 일부만 적어도 된다. 목록은 --models)")
    p.add_argument("--negative", help="빼고 싶은 것(Turbo 모델은 듣지 않는다)")
    p.add_argument("--seed", type=int, help="같은 그림을 다시 그릴 때")
    p.add_argument("--models", action="store_true", help="고를 수 있는 모델을 본다")
    p.add_argument("-o", "--out", help="저장할 파일(기본: 지금 폴더의 draw-번호.png)")
    p.add_argument("--no-wake", action="store_true", help="PC가 꺼져 있으면 깨우지 않는다")
    p.add_argument("--state", action="store_true", help="PC 상태만 본다")
    a = p.parse_args(argv)
    if not (a.state or a.models or a.prompt):
        p.error("그릴 내용을 적어 주세요")
    try:
        with open(ENV_FILE, encoding="utf-8") as f:
            env = dict(line.strip().split("=", 1) for line in f if "=" in line and not line.startswith("#"))
    except OSError as e:
        sys.exit(f"설정을 읽지 못했어요: {e}")

    def call(path, payload=None, raw=False):
        req = urllib.request.Request(f"http://{env['VILLAGE_DRAW_HOST']}:{env.get('VILLAGE_DRAW_PORT', '8793')}{path}",
                                     data=None if payload is None else json.dumps(payload).encode(),
                                     headers={"Content-Type": "application/json", "X-Village-Token": env["VILLAGE_DRAW_TOKEN"]})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read() if raw else json.load(r)
        except urllib.error.HTTPError as e:
            sys.exit(json.load(e).get("error", str(e)))
        except OSError as e:
            sys.exit(f"village-draw 서비스에 연결하지 못했어요: {e}")

    if a.state:
        s = call("/state")
        print("그릴 수 있어요" if s["comfy"] else "PC는 켜져 있고 ComfyUI가 꺼져 있어요" if s["pc"] else "PC가 꺼져 있어요")
        return
    want = {}
    if a.models or a.model:
        have = call("/models")["models"]
        if a.models:
            return print("\n".join(f"{m['name']}  ({m['id']})" for m in have) or "아직 본 모델이 없어요. PC를 켜 주세요")
        hit = [m for m in have if a.model.lower() in (m["name"] + " " + m["id"]).lower()]
        if len(hit) != 1:
            sys.exit("모델을 하나로 고르지 못했어요: " + (", ".join(m["name"] for m in hit or have) or "목록이 비었어요"))
        want["model"] = hit[0]["id"]
    if a.seed is not None:
        want["seed"] = a.seed
    job = call("/draw", {"prompt": " ".join(a.prompt), "size": a.size, "wake": not a.no_wake, "source": "terminal", "negative": a.negative, **want})["job"]
    shown = ""
    while job["state"] in GOING:
        if job["state"] != shown:
            shown = job["state"]
            print({"queued": "차례를 기다려요", "waking": "PC를 깨우는 중(최대 3분)", "running": "그리는 중"}[shown], file=sys.stderr)
        time.sleep(1)
        job = call(f"/job?id={job['id']}")["job"]
    if job["state"] != "done":
        sys.exit(job.get("error") or "그리지 못했어요")
    out = os.path.abspath(a.out or f"draw-{job['id']}.png")
    data = call(f"/image?id={job['id']}", raw=True)
    with open(out, "wb") as f:
        f.write(data)
    print(out)


if __name__ == "__main__":
    serve() if sys.argv[1:] == ["serve"] else cli(sys.argv[1:])
