(() => {
  "use strict";

  const TOKEN = document.querySelector('meta[name="suser-token"]')?.content || "";
  const $ = (id) => document.getElementById(id);

  const state = {
    step: 1,
    running: false,
    loggedIn: false,
    isSuperadmin: false,
    sshAllowed: false,
    telnetAllowed: false,
    jobKind: null,
    jobStartMs: 0,
    timerHandle: null,
    fwTimerHandle: null,
    preflight: null,
    logCount: 0,
    failedAuth: 0,
    sshInitial: null,
    telnetInitial: null,
    sshTouched: false,
    telnetTouched: false,
  };

  function showToast(msg) {
    const el = $("toast");
    el.textContent = msg;
    el.classList.add("show");
    clearTimeout(el._hideTimer);
    el._hideTimer = setTimeout(() => el.classList.remove("show"), 2800);
  }

  function escapeHtml(str) {
    return String(str ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;");
  }

  async function apiFetch(path, options = {}) {
    const headers = new Headers(options.headers || {});
    headers.set("X-Suser-Token", TOKEN);
    if (options.body && !headers.has("Content-Type")) {
      headers.set("Content-Type", "application/json");
    }
    const resp = await fetch(path, { ...options, headers });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      throw new Error(data.error || `HTTP ${resp.status}`);
    }
    return data;
  }

  function goToStep(stepNum) {
    if (stepNum === 2 && !state.loggedIn) {
      showToast("Önce modeme bağlanıp giriş yapın");
      return;
    }
    state.step = stepNum;
    [1, 2, 3].forEach((n) => {
      $(`pane-step-${n}`).classList.toggle("hidden", n !== stepNum);
      const nav = $(`nav-step-${n}`);
      nav.classList.toggle("active", n === stepNum);
      nav.classList.toggle("done", n < stepNum);
    });
  }

  function syncUserChips() {
    const userVal = $("input-admin-user").value.trim();
    document.querySelectorAll("[data-user]").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.user === userVal);
    });
  }

  function syncRouterUi() {
    const routerVal = $("input-router").value.trim() || "192.168.0.1";
    $("router-display").textContent = routerVal;
    document.querySelectorAll("[data-router]").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.router === routerVal);
    });
  }

  function updatePasswordRules() {
    const pw = $("input-new-password").value;
    const lenEl = $("rule-len");
    const spaceEl = $("rule-space");
    if (!pw) {
      lenEl.className = "rule-item";
      spaceEl.className = "rule-item";
      return;
    }
    const lenOk = pw.length >= 8 && pw.length <= 32;
    const spaceOk = !pw.includes(" ");
    lenEl.className = `rule-item ${lenOk ? "ok" : "bad"}`;
    spaceEl.className = `rule-item ${spaceOk ? "ok" : "bad"}`;
  }

  function updateLockoutMeter(count) {
    state.failedAuth = Number(count || 0);
    const meter = $("lockout-meter");
    const text = $("lockout-text");
    meter.classList.remove("warn", "danger");
    if (state.failedAuth >= 4) {
      meter.classList.add("danger");
      text.textContent = `Dikkat: ${state.failedAuth} / 5 hatalı deneme! Bir hata daha modemi 10 dk kilitleyebilir.`;
    } else if (state.failedAuth >= 2) {
      meter.classList.add("warn");
      text.textContent = `Güvenlik: ${state.failedAuth} / 5 hatalı deneme — şifrenizi kontrol edin.`;
    } else {
      text.textContent = `Güvenlik: 5 hatalı denemede modem girişi 10 dk kilitlenir (Hatalı: ${state.failedAuth} / 5)`;
    }
  }

  function updateRecoveryBanner(pending) {
    const banner = $("recovery-banner");
    if (!pending || !pending.found) {
      banner.classList.add("hidden");
      return;
    }
    $("recovery-detail").textContent = `Önceki adres: ${pending.previous_url}`;
    banner.classList.remove("hidden");
  }

  function updateServiceBadges(services) {
    if (!services) return;
    if (services.ssh) {
      const s = services.ssh;
      if (s.port) {
        $("input-ssh-port").value = s.port;
        $("lbl-ssh-port").textContent = String(s.port);
      }
      const badge = $("badge-ssh");
      if (s.enabled === true || s.port_open === true) {
        badge.className = "state-pill ok";
        badge.textContent = "Açık";
        if (!state.sshTouched) $("chk-ssh-toggle").checked = true;
        state.sshInitial = true;
      } else if (s.enabled === false) {
        badge.className = "state-pill off";
        badge.textContent = "Kapalı";
        if (!state.sshTouched) $("chk-ssh-toggle").checked = false;
        state.sshInitial = false;
      } else {
        badge.className = "state-pill";
        badge.textContent = s.readable === false ? "sUser Sonrası Açılır" : "Bilinmiyor";
      }
    }
    if (services.telnet) {
      const t = services.telnet;
      if (t.port) {
        $("input-telnet-port").value = t.port;
        $("lbl-telnet-port").textContent = String(t.port);
      }
      const badge = $("badge-telnet");
      if (t.enabled === true || t.port_open === true) {
        badge.className = "state-pill ok";
        badge.textContent = "Açık";
        if (!state.telnetTouched) $("chk-telnet-toggle").checked = true;
        state.telnetInitial = true;
      } else if (t.enabled === false) {
        badge.className = "state-pill off";
        badge.textContent = "Kapalı";
        if (!state.telnetTouched) $("chk-telnet-toggle").checked = false;
        state.telnetInitial = false;
      } else {
        badge.className = "state-pill";
        badge.textContent = t.readable === false ? "sUser Sonrası Açılır" : "Bilinmiyor";
      }
    }
  }

  function collectFormPayload() {
    const sshOn = state.sshAllowed && $("chk-ssh-toggle").checked;
    const telnetOn = state.telnetAllowed && $("chk-telnet-toggle").checked;
    const sshEnable = !state.sshAllowed
      ? null
      : state.sshTouched || (state.sshInitial !== null && sshOn !== state.sshInitial)
        ? sshOn
        : null;
    const telnetEnable = !state.telnetAllowed
      ? null
      : state.telnetTouched || (state.telnetInitial !== null && telnetOn !== state.telnetInitial)
        ? telnetOn
        : null;

    return {
      router: $("input-router").value.trim() || "192.168.0.1",
      admin_user: $("input-admin-user").value.trim() || "admin",
      admin_password: $("input-admin-password").value,
      target_user: $("input-target-user").value.trim() || "sUser",
      new_password: $("input-new-password").value,
      user_instance: Number($("input-instance").value || 2),
      acs_port: Number($("input-acs-port").value || 7547),
      bind_ip: $("select-bind-ip").value || null,
      inform_interval: Number($("input-inform-interval").value || 30),
      timeout: Number($("input-timeout").value || 180),
      verify: $("chk-verify").checked,
      headless: !$("chk-show-browser").checked,
      dry_run: $("chk-dry-run").checked,
      ssh_enable: sshEnable,
      ssh_port: Number($("input-ssh-port").value || 22),
      telnet_enable: telnetEnable,
      telnet_port: Number($("input-telnet-port").value || 2323),
    };
  }

  function applyPrefs(prefs) {
    if (!prefs) return;
    if (prefs.router) $("input-router").value = prefs.router;
    if (prefs.admin_user) $("input-admin-user").value = prefs.admin_user;
    if (prefs.target_user) $("input-target-user").value = prefs.target_user;
    if (prefs.user_instance) $("input-instance").value = prefs.user_instance;
    if (prefs.acs_port) $("input-acs-port").value = prefs.acs_port;
    if (prefs.inform_interval) $("input-inform-interval").value = prefs.inform_interval;
    if (prefs.timeout) $("input-timeout").value = prefs.timeout;
    if (prefs.ssh_port) {
      $("input-ssh-port").value = prefs.ssh_port;
      $("lbl-ssh-port").textContent = String(prefs.ssh_port);
    }
    if (prefs.telnet_port) {
      $("input-telnet-port").value = prefs.telnet_port;
      $("lbl-telnet-port").textContent = String(prefs.telnet_port);
    }
    if (typeof prefs.verify === "boolean") $("chk-verify").checked = prefs.verify;
    if (typeof prefs.headless === "boolean") $("chk-show-browser").checked = !prefs.headless;
    if (typeof prefs.dry_run === "boolean") $("chk-dry-run").checked = prefs.dry_run;
    syncRouterUi();
    syncUserChips();
  }

  function renderPreflight(data) {
    state.preflight = data;
    const r = data.router || {};
    const p = data.acs_port || {};
    const ipInfo = data.local_ip || {};

    // Auto-select free port quietly if 7547 is busy
    if (p && !p.available && p.suggested_port) {
      $("input-acs-port").value = p.suggested_port;
    }

    const gwChip = $("btn-gateway-chip");
    if (r.gateway && r.gateway !== "192.168.0.1" && r.gateway !== "192.168.1.1") {
      gwChip.dataset.router = r.gateway;
      gwChip.textContent = `Bulunan: ${r.gateway}`;
      gwChip.classList.remove("hidden");
    } else {
      gwChip.classList.add("hidden");
    }
    syncRouterUi();

    const dot = $("health-dot");
    const txt = $("health-text");
    if (!r.reachable) {
      dot.className = "health-dot warn";
      txt.textContent = `Modem yanıt vermiyor (${r.ip})`;
    } else {
      dot.className = "health-dot ok";
      txt.textContent = `Modem Hazır (${r.ip})`;
    }

    const select = $("select-bind-ip");
    const prev = select.value;
    select.innerHTML = "";
    const autoOpt = document.createElement("option");
    autoOpt.value = "";
    autoOpt.textContent = ipInfo.detected ? `Otomatik (${ipInfo.detected})` : "Otomatik algıla";
    select.appendChild(autoOpt);
    (ipInfo.interfaces || []).forEach((iface) => {
      const opt = document.createElement("option");
      opt.value = iface.ip;
      const tags = [];
      if (iface.recommended) tags.push("Önerilen");
      if (iface.is_virtual) tags.push("Sanal");
      opt.textContent = `${iface.ip} — ${iface.name}${tags.length ? ` (${tags.join(", ")})` : ""}`;
      select.appendChild(opt);
    });
    if (prev && [...select.options].some((o) => o.value === prev)) select.value = prev;

    const acsPort = p.suggested_port || p.port || 7547;
    const plat = data.platform || "";
    let fwCmd = `New-NetFirewallRule -DisplayName "sUser Unlock" -Direction Inbound -Protocol TCP -LocalPort ${acsPort} -Action Allow`;
    if (plat.startsWith("linux")) {
      fwCmd = `sudo ufw allow ${acsPort}/tcp  # (veya firewall-cmd --add-port=${acsPort}/tcp)`;
    } else if (plat === "darwin") {
      fwCmd = `# macOS Uygulama Güvenlik Duvarı sorarsa gelen bağlantıya "İzin Ver" deyin (Port ${acsPort})`;
    }
    $("fw-cmd").textContent = fwCmd;
    updateRecoveryBanner(data.pending_restore);
  }

  async function refreshPreflight() {
    try {
      const data = await apiFetch("/api/preflight", {
        method: "POST",
        body: JSON.stringify({
          router: $("input-router").value.trim() || "192.168.0.1",
          acs_port: Number($("input-acs-port").value || 7547),
          bind_ip: $("select-bind-ip").value || null,
        }),
      });
      renderPreflight(data);
    } catch (err) {
      showToast(`Kontrol hatası: ${err.message}`);
    }
  }

  function setBusy(running, kind = null) {
    state.running = running;
    state.jobKind = kind;
    $("btn-connect").disabled = running;
    $("btn-apply-all").disabled = running;
    $("btn-revert-defaults").disabled = running;
    $("btn-save-cwmp").disabled = running;
    $("btn-connect-suser").disabled = running;
    $("btn-verify-only").disabled = running;
    $("btn-restore-pending").disabled = running;

    clearInterval(state.timerHandle);
    clearTimeout(state.fwTimerHandle);
    if (running) {
      state.jobStartMs = Date.now();
      $("job-elapsed").textContent = "00:00";
      state.timerHandle = setInterval(() => {
        const sec = Math.floor((Date.now() - state.jobStartMs) / 1000);
        const m = String(Math.floor(sec / 60)).padStart(2, "0");
        const s = String(sec % 60).padStart(2, "0");
        $("job-elapsed").textContent = `${m}:${s}`;
      }, 1000);
    }
  }

  function resetProgress(title) {
    goToStep(3);
    $("pipeline-title").textContent = title;
    const tag = $("job-status-tag");
    tag.className = "state-pill running";
    tag.textContent = "İşlem Sürüyor";
    $("result-summary").classList.add("hidden");
    $("step3-actions").classList.add("hidden");
    $("firewall-hint").classList.add("hidden");
    document.querySelectorAll("#clean-steps .cs-item").forEach((li) => {
      li.dataset.state = "idle";
      li.querySelector(".cs-msg").textContent = "Bekleniyor";
    });
  }

  function mapBackendStep(step) {
    if (step === "preflight" || step === "login" || step === "probe") return "login";
    if (step === "backup_acs") return "backup_acs";
    if (step === "wait_inform" || step === "tr069" || step === "cwmp") return "apply";
    return "finish";
  }

  function handleStepEvent(ev) {
    const targetStep = mapBackendStep(ev.step);
    const li = document.querySelector(`#clean-steps .cs-item[data-step="${targetStep}"]`);
    if (!li) return;

    const mapped =
      ev.status === "started" || ev.status === "progress"
        ? "active"
        : ev.status === "ok"
          ? "ok"
          : ev.status === "warn"
            ? "warn"
            : ev.status === "skipped"
              ? "ok"
              : "error";

    li.dataset.state = mapped;
    li.querySelector(".cs-msg").textContent = ev.message;

    clearTimeout(state.fwTimerHandle);
    if (ev.step === "wait_inform" && mapped === "active") {
      state.fwTimerHandle = setTimeout(() => {
        const cur = document.querySelector('#clean-steps .cs-item[data-step="apply"]');
        if (cur && cur.dataset.state === "active") {
          $("firewall-hint").classList.remove("hidden");
        }
      }, 15000);
    } else if (ev.step === "wait_inform" && mapped === "ok") {
      $("firewall-hint").classList.add("hidden");
    }
  }

  function appendLog(entry) {
    const stream = $("log-stream");
    const empty = stream.querySelector(".empty-msg");
    if (empty) empty.remove();

    const row = document.createElement("div");
    row.className = "log-row";
    row.innerHTML =
      `<span class="log-t">${escapeHtml(entry.time)}</span>` +
      `<span class="log-l ${escapeHtml(entry.level)}">${escapeHtml(entry.level)}</span>` +
      `<span>${escapeHtml(entry.message)}</span>`;
    stream.appendChild(row);
    stream.scrollTop = stream.scrollHeight;

    state.logCount += 1;
    $("log-count").textContent = String(state.logCount);
  }

  function renderCaptures(captures) {
    const list = $("xml-list");
    $("xml-count").textContent = String((captures || []).length);
    if (!captures || !captures.length) {
      list.innerHTML = '<div class="empty-msg">Henüz XML paketi yok.</div>';
      return;
    }
    list.innerHTML = "";
    captures.forEach((item) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "xml-item";
      btn.textContent = item.name;
      btn.addEventListener("click", async () => {
        list.querySelectorAll(".xml-item").forEach((el) => el.classList.remove("active"));
        btn.classList.add("active");
        try {
          const resp = await fetch(`/api/captures/${encodeURIComponent(item.name)}?token=${encodeURIComponent(TOKEN)}`);
          $("xml-preview").textContent = await resp.text();
        } catch (err) {
          $("xml-preview").textContent = `Hata: ${err.message}`;
        }
      });
      list.appendChild(btn);
    });
  }

  function populateCwmpCard(cwmpFull, isSuperadmin) {
    const card = $("card-cwmp");
    if (!isSuperadmin || !cwmpFull) {
      card.classList.add("hidden");
      return;
    }
    card.classList.remove("hidden");
    $("chk-cwmp-enable").checked = cwmpFull.enable_cwmp !== false;
    $("chk-cwmp-inform").checked = Boolean(cwmpFull.periodic_inform_enable);
    $("input-cwmp-interval").value = cwmpFull.periodic_inform_interval || 3600;
    $("input-cwmp-url").value = cwmpFull.url || "";
    $("input-cwmp-user").value = cwmpFull.username || "";
    $("input-cwmp-pass").value = cwmpFull.password || "";
    $("input-cwmp-cr-url").value = cwmpFull.connection_request_url || "";
    $("input-cwmp-cr-user").value = cwmpFull.connection_request_username || "";
    $("input-cwmp-cr-pass").value = cwmpFull.connection_request_password || "";
  }

  function handleProbeFinished(outcome) {
    const info = outcome.result || {};
    $("probe-raw").innerHTML = `<pre class="raw-pre">${escapeHtml(JSON.stringify(info, null, 2))}</pre>`;
    updateServiceBadges(info.services);

    if (!outcome.ok) {
      state.loggedIn = false;
      state.isSuperadmin = false;
      state.sshAllowed = false;
      state.telnetAllowed = false;
      populateCwmpCard(null, false);
      goToStep(1);
      showToast(outcome.message || "Modem girişi başarısız. Şifreyi kontrol edin.");
      return;
    }

    const d = info.discovery || {};
    const svcs = info.services || {};
    state.loggedIn = true;
    state.isSuperadmin = Boolean(d.already_superadmin);
    state.sshAllowed = state.isSuperadmin;
    state.telnetAllowed = state.isSuperadmin;
    $("chk-ssh-toggle").disabled = !state.sshAllowed;
    $("chk-telnet-toggle").disabled = !state.telnetAllowed;
    if (!state.sshAllowed) {
      $("chk-ssh-toggle").checked = false;
      $("badge-ssh").textContent = "🔒 Süper Yönetici Gerekir";
    }
    if (!state.telnetAllowed) {
      $("chk-telnet-toggle").checked = false;
      $("badge-telnet").textContent = "🔒 Süper Yönetici Gerekir";
    }
    if (d.detected_superadmin_user) {
      $("input-target-user").value = d.detected_superadmin_user;
    }
    populateCwmpCard(info.cwmp_full, state.isSuperadmin);

    const badge = $("step2-role-badge");
    if (d.already_superadmin) {
      badge.className = "role-badge ok";
      badge.textContent = "Süper Yönetici Açık";
      $("step2-title").textContent = "Süper yönetici erişiminiz açık";
      $("pill-suser-state").className = "state-pill ok";
      $("pill-suser-state").textContent = "Zaten Açık";
      $("chk-patch-suser").checked = false;
      $("body-suser").classList.add("hidden");
    } else if (d.superadmin_exists) {
      badge.className = "role-badge warn";
      badge.textContent = `Standart Giriş · ${d.detected_superadmin_user || "sUser"} Kayıtlı`;
      $("step2-title").textContent = "Süper yönetici şifresini sıfırlayın veya servisleri açın";
      $("pill-suser-state").className = "state-pill off";
      $("pill-suser-state").textContent = "Kayıtlı · Şifre Sıfırlanabilir";
      $("chk-patch-suser").checked = true;
      $("body-suser").classList.remove("hidden");
    } else {
      badge.className = "role-badge warn";
      badge.textContent = "Standart Kullanıcı";
      $("step2-title").textContent = "Hangi özellikleri açalım?";
      $("pill-suser-state").className = "state-pill off";
      $("pill-suser-state").textContent = "Kilitli";
      $("chk-patch-suser").checked = true;
      $("body-suser").classList.remove("hidden");
    }

    $("discovery-summary-text").textContent = d.summary || "Açmak istediğiniz özellikleri seçin.";
    goToStep(2);
    showToast("Modem bağlantısı doğrulandı");
  }

  function renderFinalResult(outcome) {
    const r = outcome.result || {};
    const ok = Boolean(outcome.ok);
    const box = $("result-summary");
    box.className = `final-box ${ok ? "ok" : "err"}`;

    const tag = $("job-status-tag");
    tag.className = `state-pill ${ok ? "ok" : "err"}`;
    tag.textContent = ok ? "Tamamlandı" : "Hata";
    $("pipeline-title").textContent = ok ? "İşlem başarıyla tamamlandı" : "İşlem tamamlanamadı";

    if (ok) {
      document.querySelectorAll('#clean-steps .cs-item[data-state="idle"]').forEach((li) => {
        li.dataset.state = "ok";
        li.querySelector(".cs-msg").textContent = "Tamamlandı";
      });
    }

    const svcState = r.services?.state || r.state;
    if (svcState) updateServiceBadges(svcState);
    if (r.cwmp_full) populateCwmpCard(r.cwmp_full, true);
    const svcChanges = r.services?.changes || r.changes || [];
    const routerIp = $("input-router").value.trim() || "192.168.0.1";
    const sshPort = $("input-ssh-port").value || "22";
    const telnetPort = $("input-telnet-port").value || "2323";

    const extras = [];
    if (ok && outcome.kind === "unlock" && $("input-new-password").value) {
      extras.push(`<div class="final-kv"><div class="final-k">sUser Giriş</div><div class="final-v"><code>sUser</code> / yeni şifreniz</div></div>`);
    }
    if (ok && (svcChanges.some((c) => c.includes("SSH açıldı")) || $("chk-ssh-toggle").checked)) {
      extras.push(`<div class="final-kv"><div class="final-k">SSH Bağlantısı</div><div class="final-v"><code>ssh sUser@${escapeHtml(routerIp)} -p ${escapeHtml(sshPort)}</code></div></div>`);
    }
    if (ok && (svcChanges.some((c) => c.includes("Telnet açıldı")) || $("chk-telnet-toggle").checked)) {
      extras.push(`<div class="final-kv"><div class="final-k">Telnet Portu</div><div class="final-v"><code>${escapeHtml(routerIp)}:${escapeHtml(telnetPort)}</code></div></div>`);
    }

    box.innerHTML = `
      <strong>${ok ? "Her şey hazır!" : "Bir sorun oluştu"}</strong>
      <p style="margin: 4px 0 0; font-size: 13.5px;">${escapeHtml(outcome.message || "")}</p>
      ${extras.length ? `<div class="final-grid">${extras.join("")}</div>` : ""}
    `;
    box.classList.remove("hidden");
    $("step3-actions").classList.remove("hidden");
    const showConnectSuser = Boolean(ok && outcome.kind === "unlock" && $("input-new-password").value);
    $("btn-connect-suser").classList.toggle("hidden", !showConnectSuser);
  }

  function connectSse(since = 0) {
    const es = new EventSource(`/api/events?token=${encodeURIComponent(TOKEN)}&since=${since}`);
    es.addEventListener("job_started", (e) => {
      const job = JSON.parse(e.data);
      setBusy(true, job.kind);
      if (job.kind === "probe") {
        $("btn-connect").textContent = "Modeme bağlanılıyor…";
      } else {
        const titles = {
          unlock: "sUser ve seçili ayarlar uygulanıyor…",
          services: "SSH / Telnet ayarları uygulanıyor…",
          revert: "Varsayılan güvenli duruma dönülüyor…",
          cwmp: "CWMP ayarları güncelleniyor…",
          verify: "Giriş test ediliyor…",
          restore: "Önceki modem ayarı geri yükleniyor…",
        };
        resetProgress(titles[job.kind] || "İşlem sürüyor…");
      }
    });
    es.addEventListener("step", (e) => handleStepEvent(JSON.parse(e.data)));
    es.addEventListener("log", (e) => appendLog(JSON.parse(e.data)));
    es.addEventListener("job_done", (e) => {
      const outcome = JSON.parse(e.data);
      setBusy(false);
      $("btn-connect").textContent = "Bağlan ve sUser'ı Tespit Et →";
      updateLockoutMeter(outcome.failed_auth_count);
      updateRecoveryBanner(outcome.pending_restore);
      renderCaptures(outcome.captures || []);

      if (outcome.kind === "probe") {
        handleProbeFinished(outcome);
      } else {
        renderFinalResult(outcome);
      }
    });
  }

  function generateStrongPassword() {
    const upper = "ABCDEFGHJKLMNPQRSTUVWXYZ";
    const lower = "abcdefghijkmnopqrstuvwxyz";
    const digits = "23456789";
    const symbols = "!@#$%*-_";
    const all = upper + lower + digits + symbols;
    const pick = (pool) => {
      const buf = new Uint32Array(1);
      crypto.getRandomValues(buf);
      return pool[buf[0] % pool.length];
    };
    const chars = [pick(upper), pick(lower), pick(digits), pick(symbols)];
    while (chars.length < 14) chars.push(pick(all));
    for (let i = chars.length - 1; i > 0; i -= 1) {
      const buf = new Uint32Array(1);
      crypto.getRandomValues(buf);
      const j = buf[0] % (i + 1);
      [chars[i], chars[j]] = [chars[j], chars[i]];
    }
    return chars.join("");
  }

  async function startJob(kind, extra = {}) {
    const payload = { ...collectFormPayload(), ...extra };
    try {
      await apiFetch(`/api/${kind}`, {
        method: "POST",
        body: JSON.stringify(payload),
      });
    } catch (err) {
      showToast(err.message);
    }
  }

  function openDrawer(name) {
    $(`backdrop-${name}`).classList.remove("hidden");
    $(`drawer-${name}`).classList.remove("hidden");
  }

  function closeDrawer(name) {
    $(`backdrop-${name}`).classList.add("hidden");
    $(`drawer-${name}`).classList.add("hidden");
  }

  function syncThemeButton() {
    const isDark = document.documentElement.dataset.theme === "dark";
    const btn = $("btn-theme-toggle");
    if (btn) btn.textContent = isDark ? "Açık Mod" : "Koyu Mod";
  }

  function toggleTheme() {
    const isDark = document.documentElement.dataset.theme === "dark";
    const next = isDark ? "light" : "dark";
    if (next === "dark") {
      document.documentElement.dataset.theme = "dark";
    } else {
      delete document.documentElement.dataset.theme;
    }
    try {
      localStorage.setItem("suser-theme", next);
    } catch (e) {}
    syncThemeButton();
  }

  function wireEvents() {
    syncThemeButton();
    $("btn-theme-toggle").addEventListener("click", toggleTheme);
    $("btn-health-pill").addEventListener("click", refreshPreflight);
    $("btn-open-settings").addEventListener("click", () => openDrawer("settings"));
    $("btn-close-settings").addEventListener("click", () => closeDrawer("settings"));
    $("backdrop-settings").addEventListener("click", () => closeDrawer("settings"));

    $("btn-open-logs").addEventListener("click", () => openDrawer("logs"));
    $("btn-close-logs").addEventListener("click", () => closeDrawer("logs"));
    $("backdrop-logs").addEventListener("click", () => closeDrawer("logs"));

    document.querySelectorAll(".d-tab").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".d-tab").forEach((b) => b.classList.remove("active"));
        document.querySelectorAll(".d-pane").forEach((p) => p.classList.remove("active"));
        btn.classList.add("active");
        $(`dpane-${btn.dataset.dtab}`).classList.add("active");
      });
    });

    document.querySelectorAll("[data-goto]").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (state.running) return;
        const target = Number(btn.dataset.goto);
        if (target === 1 || target === 2) goToStep(target);
      });
    });

    $("btn-toggle-ip").addEventListener("click", () => {
      $("router-ip-editor").classList.toggle("hidden");
    });

    document.querySelectorAll("[data-router]").forEach((btn) => {
      btn.addEventListener("click", () => {
        $("input-router").value = btn.dataset.router;
        syncRouterUi();
        refreshPreflight();
      });
    });

    $("input-router").addEventListener("change", () => {
      syncRouterUi();
      refreshPreflight();
    });

    document.querySelectorAll("[data-user]").forEach((btn) => {
      btn.addEventListener("click", () => {
        $("input-admin-user").value = btn.dataset.user;
        syncUserChips();
      });
    });

    $("input-admin-user").addEventListener("input", syncUserChips);
    $("input-new-password").addEventListener("input", updatePasswordRules);

    $("input-ssh-port").addEventListener("input", () => {
      $("lbl-ssh-port").textContent = $("input-ssh-port").value || "22";
    });
    $("input-telnet-port").addEventListener("input", () => {
      $("lbl-telnet-port").textContent = $("input-telnet-port").value || "2323";
    });

    document.querySelectorAll(".toggle-vis").forEach((btn) => {
      btn.addEventListener("click", () => {
        const input = $(btn.dataset.target);
        const hidden = input.type === "password";
        input.type = hidden ? "text" : "password";
        if (btn.classList.contains("cwmp-eye")) {
          btn.textContent = hidden ? "Gizle" : "Göster";
          btn.classList.toggle("is-open", hidden);
        } else {
          btn.textContent = hidden ? "Gizle" : "Göster";
        }
      });
    });

    $("chk-patch-suser").addEventListener("change", () => {
      $("body-suser").classList.toggle("hidden", !$("chk-patch-suser").checked);
    });
    $("chk-ssh-toggle").addEventListener("change", () => {
      state.sshTouched = true;
    });
    $("chk-telnet-toggle").addEventListener("change", () => {
      state.telnetTouched = true;
    });

    $("btn-gen-password").addEventListener("click", () => {
      const pw = generateStrongPassword();
      const input = $("input-new-password");
      input.value = pw;
      input.type = "text";
      const visBtn = document.querySelector('[data-target="input-new-password"]');
      if (visBtn) visBtn.textContent = "Gizle";
      updatePasswordRules();
      showToast("Güçlü şifre oluşturuldu");
    });

    $("btn-copy-password").addEventListener("click", async () => {
      const pw = $("input-new-password").value;
      if (!pw) {
        showToast("Önce bir şifre yazın veya oluşturun");
        return;
      }
      await navigator.clipboard.writeText(pw);
      showToast("Şifre panoya kopyalandı");
    });

    $("btn-copy-fw").addEventListener("click", async () => {
      await navigator.clipboard.writeText($("fw-cmd").textContent);
      showToast("Komut panoya kopyalandı");
    });

    $("btn-connect").addEventListener("click", () => {
      if (!$("input-admin-password").value) {
        $("input-admin-password").focus();
        showToast("Lütfen modem giriş şifrenizi yazın");
        return;
      }
      startJob("probe");
    });

    const skipBtn = $("btn-skip-step2");
    if (skipBtn) skipBtn.addEventListener("click", () => goToStep(2));
    $("btn-back-step1").addEventListener("click", () => goToStep(1));

    $("btn-preset-all").addEventListener("click", () => {
      $("chk-patch-suser").checked = true;
      $("body-suser").classList.remove("hidden");
      if (state.sshAllowed) {
        $("chk-ssh-toggle").checked = true;
        state.sshTouched = true;
      }
      if (state.telnetAllowed) {
        $("chk-telnet-toggle").checked = true;
        state.telnetTouched = true;
      }
      if (!$("input-new-password").value) {
        $("btn-gen-password").click();
      } else {
        showToast(state.isSuperadmin ? "sUser + SSH 22 + Telnet 2323 seçildi" : "sUser şifre değişimi seçildi (SSH/Telnet için sUser gerekir)");
      }
    });

    $("btn-apply-all").addEventListener("click", () => {
      if (!$("input-admin-password").value) {
        goToStep(1);
        $("input-admin-password").focus();
        showToast("Önce modem giriş şifrenizi yazın");
        return;
      }

      const patchSuser = $("chk-patch-suser").checked;
      if (patchSuser) {
        const pw = $("input-new-password").value;
        if (!pw || pw.length < 8 || pw.length > 32 || pw.includes(" ")) {
          $("input-new-password").focus();
          showToast("Yeni sUser şifresi 8–32 karakter ve boşluksuz olmalıdır");
          return;
        }
        startJob("unlock");
        return;
      }

      const payload = collectFormPayload();
      if (payload.ssh_enable === null && payload.telnet_enable === null) {
        showToast("En az bir özelliği açın, kapatın veya sUser şifresi belirleyin");
        return;
      }
      startJob("services");
    });

    $("btn-revert-defaults").addEventListener("click", () => {
      if (!$("input-admin-password").value) {
        goToStep(1);
        $("input-admin-password").focus();
        showToast("Geri döndürmek için modem giriş şifrenizi yazın");
        return;
      }
      startJob("revert");
    });

    document.querySelectorAll(".copy-field-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const target = $(btn.dataset.copyFrom);
        const val = target ? target.value : "";
        if (!val) {
          showToast("Kopyalanacak değer boş");
          return;
        }
        await navigator.clipboard.writeText(val);
        showToast("Panoya kopyalandı");
      });
    });

    $("btn-copy-cwmp-all").addEventListener("click", async () => {
      const lines = [
        `CWMP Etkin: ${$("chk-cwmp-enable").checked ? "Evet" : "Hayır"}`,
        `ACS URL: ${$("input-cwmp-url").value}`,
        `ACS Kullanıcı Adı: ${$("input-cwmp-user").value}`,
        `ACS Şifresi: ${$("input-cwmp-pass").value}`,
        `Periyodik Bilgilendirme: ${$("chk-cwmp-inform").checked ? "Evet" : "Hayır"}`,
        `Bilgilendirme Süresi (sn): ${$("input-cwmp-interval").value}`,
        `CR URL: ${$("input-cwmp-cr-url").value}`,
        `CR Kullanıcı Adı: ${$("input-cwmp-cr-user").value}`,
        `CR Şifresi: ${$("input-cwmp-cr-pass").value}`,
      ];
      await navigator.clipboard.writeText(lines.join("\n"));
      showToast("Tüm CWMP bilgileri panoya kopyalandı");
    });

    $("btn-save-cwmp").addEventListener("click", () => {
      if (!$("input-admin-password").value) {
        goToStep(1);
        $("input-admin-password").focus();
        showToast("Önce Süper Yönetici şifrenizle giriş yapın");
        return;
      }
      const cwmp_updates = {
        enable_cwmp: $("chk-cwmp-enable").checked,
        periodic_inform_enable: $("chk-cwmp-inform").checked,
        periodic_inform_interval: Number($("input-cwmp-interval").value || 3600),
        url: $("input-cwmp-url").value.trim(),
        username: $("input-cwmp-user").value,
        password: $("input-cwmp-pass").value,
        connection_request_username: $("input-cwmp-cr-user").value,
        connection_request_password: $("input-cwmp-cr-pass").value,
      };
      startJob("cwmp", { cwmp_updates });
    });

    $("btn-connect-suser").addEventListener("click", () => {
      const targetUser = $("input-target-user").value.trim() || "sUser";
      const newPw = $("input-new-password").value;
      if (newPw) {
        $("input-admin-user").value = targetUser;
        $("input-admin-password").value = newPw;
        syncUserChips();
      }
      startJob("probe");
    });

    $("btn-verify-only").addEventListener("click", () => {
      closeDrawer("settings");
      const targetUser = $("input-target-user").value.trim() || "sUser";
      const password = $("input-new-password").value || $("input-admin-password").value;
      startJob("verify", { user: targetUser, password });
    });

    $("btn-restore-pending").addEventListener("click", () => {
      if (!$("input-admin-password").value) {
        goToStep(1);
        $("input-admin-password").focus();
        showToast("Geri yükleme için modem şifrenizi yazın");
        return;
      }
      startJob("restore");
    });

    $("btn-restart").addEventListener("click", () => goToStep(2));

    $("btn-download-diag").addEventListener("click", () => {
      window.location.href = `/api/diagnostics?token=${encodeURIComponent(TOKEN)}`;
    });

    window.addEventListener("beforeunload", (e) => {
      if (state.running) {
        e.preventDefault();
        e.returnValue = "";
      }
    });
  }

  async function init() {
    wireEvents();
    goToStep(1);
    try {
      const initial = await apiFetch("/api/state");
      applyPrefs(initial.prefs);
      updateLockoutMeter(initial.failed_auth_count);
      updateRecoveryBanner(initial.pending_restore);
      connectSse(initial.event_seq || 0);
      const capResp = await apiFetch("/api/captures");
      renderCaptures(capResp.captures || []);
      await refreshPreflight();
    } catch (err) {
      showToast(`Başlatma hatası: ${err.message}`);
    }
  }

  init();
})();
