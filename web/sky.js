// 밤낮·날씨 연출 — 배경 그림 바로 위에만 그린다. 주민·이름표·현황판은 이 뒤에 그려져 밤에도 원래 밝기 그대로다.
const Sky = (() => {
  const parseTime = (t) => {
    const [h, m] = (t || "").split(":").map(Number);
    return (isNaN(h) || isNaN(m)) ? null : h * 60 + m;
  };

  const smoothstep = (min, max, val) => {
    const x = Math.max(0, Math.min(1, (val - min) / (max - min)));
    return x * x * (3 - 2 * x);
  };

  const rnd = (i, k) => { const v = Math.sin(i * 127.1 + k * 311.7) * 43758.5453; return v - Math.floor(v); };
  const wrap = (v, n) => ((v % n) + n) % n;

  return {
    // 0(낮)~1(밤), 한국 시각 기준. 해 뜨고 질 무렵 50분 동안 천천히 바뀐다.
    darkness: (nowMs, sunrise, sunset) => {
      const date = new Date(nowMs + 9 * 3600000);
      const now = date.getUTCHours() * 60 + date.getUTCMinutes();
      const rise = parseTime(sunrise) ?? 420;
      const set = parseTime(sunset) ?? 1080;
      if (now >= rise + 10 && now <= set - 10) return 0;
      if (now >= set + 40 || now <= rise - 40) return 1;
      if (now > rise - 40 && now < rise + 10) return 1 - smoothstep(rise - 40, rise + 10, now);
      return smoothstep(set - 10, set + 40, now);
    },
    kind: (w) => {
      if (!w || !w.ok || w.stale) return null;
      const t = w.text || "";
      if (/뇌우|낙뢰|번개/.test(t)) return "thunder";
      if (/눈/.test(t)) return "snow";
      if (/비|빗방울|소나기/.test(t)) return "rain";
      if (/안개|박무|연무/.test(t)) return "fog";
      return (w.rain > 0) ? "rain" : null;
    },
    draw: (ctx, W, H, now, dark, kind, calm) => {
      ctx.save();
      if (dark > 0) ctx.fillStyle = `rgba(10,18,58,${0.5 * dark})`, ctx.fillRect(0, 0, W, H);
      if (kind === "thunder" || kind === "rain" || kind === "snow") ctx.fillStyle = "rgba(40,55,80,0.14)", ctx.fillRect(0, 0, W, H);
      else if (kind === "fog") ctx.fillStyle = "rgba(225,232,238,0.28)", ctx.fillRect(0, 0, W, H);
      
      if (!calm && (kind === "rain" || kind === "thunder" || kind === "snow")) {
        const count = Math.min(160, Math.floor((W * H) / 9000)), t = now / 1000, snow = kind === "snow";
        ctx.beginPath();
        for (let i = 0; i < count; i++) {
          // 번호별 고정 난수로 위치·속도를 정하고 시간만큼 흘려 화면을 감아 돈다
          const a = rnd(i, 1), b = rnd(i, 2), c = rnd(i, 3);
          const y = wrap(b * H + t * (snow ? 35 + 35 * c : 520 + 260 * c), H + 40) - 20;
          if (snow) {
            const x = wrap(a * W + Math.sin(t * 0.8 + i) * 14, W), r = 1.2 + c * 1.8;
            ctx.moveTo(x + r, y); ctx.arc(x, y, r, 0, Math.PI * 2);
          } else {
            const x = wrap(a * W - t * 120, W + 20), len = 12 + c * 8;
            ctx.moveTo(x, y); ctx.lineTo(x - len * 0.2, y + len);
          }
        }
        if (snow) { ctx.fillStyle = "rgba(255,255,255,0.9)"; ctx.fill(); }
        else { ctx.strokeStyle = "rgba(205,225,255,0.5)"; ctx.lineWidth = 1.2; ctx.stroke(); }
      }
      const flash = now % 9000;          // 약 9초에 한 번, 약하게 번쩍
      if (!calm && kind === "thunder" && flash < 150) {
        ctx.fillStyle = `rgba(255,255,255,${0.18 * Math.sin(Math.PI * flash / 150)})`;
        ctx.fillRect(0, 0, W, H);
      }
      ctx.restore();
    }
  };
})();
