"use strict";
/* 로그인 화면. 계정이 아직 없으면 '계정 만들기'(설치 코드 필요)로 바뀐다. */
(() => {
  const $ = (id) => document.getElementById(id);
  let setup = false;
  const showError = (m) => { $("error").textContent = m; $("error").hidden = !m; };
  fetch("/api/auth/state", { cache: "no-store" }).then((r) => r.json()).then((s) => {
    if (!s.login || s.user) { location.replace("/"); return; }
    setup = !!s.setup;
    if (setup) {
      $("title").textContent = "계정 만들기";
      $("submit").textContent = "계정 만들고 시작하기";
      $("note").hidden = $("code-row").hidden = $("confirm-row").hidden = false;
      $("password").autocomplete = "new-password";
    }
    $(setup ? "code" : "username").focus();
  }).catch(() => showError("서버에 연결할 수 없습니다."));
  $("form").addEventListener("submit", async (e) => {
    e.preventDefault();
    showError("");
    const body = { username: $("username").value.trim(), password: $("password").value, remember: $("remember").checked };
    if (!body.username || !body.password) { showError("아이디와 비밀번호를 넣어 주세요."); return; }
    if (setup) {
      if (body.password !== $("confirm").value) { showError("비밀번호 확인이 다릅니다."); return; }
      body.code = $("code").value;
    }
    $("submit").disabled = true;
    try {
      const r = await fetch(setup ? "/api/auth/setup" : "/api/auth/login",
        { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      const j = await r.json();
      if (j.ok) { location.replace("/"); return; }
      showError(j.error || "로그인하지 못했습니다.");
    } catch (err) { showError("서버에 연결할 수 없습니다."); }
    $("submit").disabled = false;
  });
})();
