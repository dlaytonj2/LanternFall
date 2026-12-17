// Lanternfall terminal client: WebSocket, teletype output, history, settings.
(() => {
  "use strict";

  const $ = (sel) => document.querySelector(sel);
  const screen = $("#screen");
  const input = $("#cmd");
  const form = $("#prompt");
  const dialog = $("#settings");
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  // ---------------------------------------------------------------- identity
  function playerId() {
    let id = localStorage.getItem("lf.player");
    if (!id) {
      id = (crypto.randomUUID && crypto.randomUUID()) ||
        Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, "0")).join("");
      localStorage.setItem("lf.player", id);
    }
    return id;
  }

  // ---------------------------------------------------------------- settings
  // Pixel fonts are only sharp when each font pixel covers a whole number of
  // screen pixels, so text size is a zoom step that snaps to the display.
  const FONTS = { mda: 14, vga: 16, modern: 12 };   // native cell height in px
  const ZOOMS = [1, 1.5, 2, 2.5, 3];
  const defaults = { theme: "green", font: "mda", fx: true, teletype: true, beep: false, zoom: 1, assist: true };
  const settings = Object.assign({}, defaults, JSON.parse(localStorage.getItem("lf.settings") || "{}"));
  delete settings.size;                              // replaced by zoom
  if (!(settings.font in FONTS)) settings.font = defaults.font;
  if (!(settings.zoom in ZOOMS)) settings.zoom = defaults.zoom;

  function textSize() {
    const native = FONTS[settings.font];
    const zoom = ZOOMS[settings.zoom];
    if (settings.font === "modern") return native * zoom;
    const dpr = window.devicePixelRatio || 1;
    const scale = Math.max(1, Math.round(zoom * dpr));  // whole screen pixels per font pixel
    return (native * scale) / dpr;
  }

  function applySettings() {
    document.body.className = `theme-${settings.theme} font-${settings.font}` + (settings.fx ? " fx-on" : "");
    const px = textSize();
    document.documentElement.style.setProperty("--size", `${px}px`);
    const f = dialog.querySelector("form");
    f.theme.value = settings.theme;
    f.font.value = settings.font;
    f.fx.checked = settings.fx;
    f.teletype.checked = settings.teletype;
    f.beep.checked = settings.beep;
    f.assist.checked = settings.assist;
    f.zoom.value = settings.zoom;
    $("#size-out").textContent = `${px}px`;
    localStorage.setItem("lf.settings", JSON.stringify(settings));
  }

  // Re-snap when the window moves to another screen or the browser zoom changes.
  function watchPixelRatio() {
    matchMedia(`(resolution: ${window.devicePixelRatio || 1}dppx)`)
      .addEventListener("change", () => { applySettings(); watchPixelRatio(); }, { once: true });
  }
  watchPixelRatio();

  dialog.addEventListener("input", (e) => {
    const t = e.target;
    if (t.name === "theme" || t.name === "font") settings[t.name] = t.value;
    else if (t.type === "checkbox") settings[t.name] = t.checked;
    if (t.name === "assist") send({ type: "settings", assist: settings.assist });
    else if (t.name === "zoom") settings.zoom = Number(t.value);
    applySettings();
  });
  $("#menu-btn").addEventListener("click", () => dialog.showModal());
  dialog.addEventListener("close", () => input.focus());
  $("#new-game").addEventListener("click", () => {
    if (confirmNewGame()) {
      send({ type: "new_game" });
      screen.replaceChildren();
      dialog.close();
    }
  });
  function confirmNewGame() {
    const btn = $("#new-game");
    if (btn.dataset.armed) return true;
    btn.dataset.armed = "1";
    btn.textContent = "SURE? CLICK AGAIN";
    setTimeout(() => { delete btn.dataset.armed; btn.textContent = "NEW GAME"; }, 3000);
    return false;
  }

  // ------------------------------------------------------------------ output
  const queue = [];
  let printing = false;
  let skip = false;

  function lineClass(text) {
    if (/^[A-Z'][A-Z' ]{2,40}$/.test(text) && text === text.toUpperCase()) return "room";
    if (/^\(.*\)$/.test(text)) return "system";
    return "";
  }

  function addLine(text, cls) {
    const p = document.createElement("p");
    if (cls) p.className = cls;
    p.textContent = text;
    screen.appendChild(p);
    screen.scrollTop = screen.scrollHeight;
    return p;
  }

  function enqueue(lines) {
    for (const l of lines) for (const part of String(l).split("\n")) queue.push(part);
    if (!printing) drain();
  }

  async function drain() {
    printing = true;
    while (queue.length) {
      const text = queue.shift();
      const p = addLine("", lineClass(text));
      if (!settings.teletype || reducedMotion || skip) {
        p.textContent = text;
      } else {
        for (let i = 0; i < text.length; i += 3) {
          if (skip) break;
          p.textContent = text.slice(0, i + 3);
          screen.scrollTop = screen.scrollHeight;
          await new Promise((r) => setTimeout(r, 8));
        }
        p.textContent = text;
      }
      screen.scrollTop = screen.scrollHeight;
    }
    printing = false;
    skip = false;
  }

  // Any key or tap skips the teletype for the current reply.
  document.addEventListener("keydown", () => { if (printing) skip = true; });
  screen.addEventListener("click", () => { if (printing) skip = true; input.focus(); });

  let audio;
  function beep() {
    if (!settings.beep) return;
    audio = audio || new (window.AudioContext || window.webkitAudioContext)();
    const osc = audio.createOscillator();
    const gain = audio.createGain();
    osc.type = "square";
    osc.frequency.value = 880;
    gain.gain.value = 0.04;
    osc.connect(gain).connect(audio.destination);
    osc.start();
    osc.stop(audio.currentTime + 0.08);
  }

  function showStatus(s) {
    if (!s) return;
    $("#room").textContent = s.room.toUpperCase();
    $("#score").textContent = s.score;
    $("#max").textContent = s.max_score;
    if (s.time) {
      $("#clock").textContent = s.time;
      const tide = { low: "LOW TIDE", high: "HIGH TIDE", rising: "TIDE RISING", falling: "TIDE FALLING" }[s.tide] || "";
      $("#tide").textContent = tide + (s.fog ? " / FOG" : "");
      document.body.classList.toggle("is-night", !!s.night);
    }
    if (s.map) {
      $("#map").textContent = s.map;
      centreMapOnPlayer();
    }
  }

  // On a narrow screen the map scrolls sideways; keep your own room in view.
  function centreMapOnPlayer() {
    const panel = $("#map");
    if (panel.hidden || panel.scrollWidth <= panel.clientWidth) return;
    const lines = panel.textContent.split("\n");
    const longest = Math.max(...lines.map((l) => l.length));
    const row = lines.find((l) => /[>][^<]*[<]/.test(l) && !l.startsWith(">you<"));
    if (!row || !longest) return;
    const charW = panel.scrollWidth / longest;
    const col = row.indexOf(">") + 5;
    panel.scrollLeft = Math.max(0, col * charW - panel.clientWidth / 2);
  }

  // The map panel sits above the text and remembers whether it was open.
  const mapPanel = $("#map");
  const mapBtn = $("#map-btn");
  function setMap(open) {
    mapPanel.hidden = !open;
    mapBtn.setAttribute("aria-expanded", String(open));
    localStorage.setItem("lf.map", open ? "1" : "");
    if (open) centreMapOnPlayer();
  }
  mapBtn.addEventListener("click", () => { setMap(mapPanel.hidden); input.focus(); });
  setMap(localStorage.getItem("lf.map") === "1");

  // ------------------------------------------------------------- connection
  let ws;
  let retry = 0;
  const pending = [];

  function connect() {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    ws = new WebSocket(`${proto}://${location.host}/ws?player=${encodeURIComponent(playerId())}`);
    ws.onopen = () => {
      retry = 0;
      ws.send(JSON.stringify({ type: "settings", assist: settings.assist }));
      while (pending.length) ws.send(pending.shift());
    };
    ws.onmessage = (ev) => {
      const msg = JSON.parse(ev.data);
      if (msg.type === "status") showStatus(msg.status);
      // ASSIST ON/OFF typed in the game updates the menu checkbox too.
      if (msg.type === "output" && "error" in msg && msg.status && msg.status.assist !== settings.assist) {
        settings.assist = msg.status.assist;
        applySettings();
      }
      if (msg.type === "output") {
        if (msg.error) beep();
        enqueue(msg.lines);
        showStatus(msg.status);
      }
    };
    ws.onclose = () => {
      const wait = Math.min(10000, 500 * 2 ** retry++);
      if (retry === 2) addLine("(Connection lost. Reconnecting...)", "system");
      setTimeout(connect, wait);
    };
  }

  function send(obj) {
    const data = JSON.stringify(obj);
    if (ws && ws.readyState === WebSocket.OPEN) ws.send(data);
    else pending.push(data);
  }

  // ----------------------------------------------------------------- input
  const history = JSON.parse(localStorage.getItem("lf.history") || "[]");
  let cursor = history.length;
  let draft = "";

  form.addEventListener("submit", (e) => {
    e.preventDefault();
    const text = input.value.trim();
    input.value = "";
    if (printing) { skip = true; queue.length = 0; }
    addLine(`> ${text.toUpperCase()}`, "echo");
    if (text) {
      if (history[history.length - 1] !== text) history.push(text);
      history.splice(0, Math.max(0, history.length - 100));
      localStorage.setItem("lf.history", JSON.stringify(history));
    }
    cursor = history.length;
    send({ type: "command", text });
  });

  input.addEventListener("keydown", (e) => {
    if (e.key === "ArrowUp" && cursor > 0) {
      if (cursor === history.length) draft = input.value;
      input.value = history[--cursor];
      e.preventDefault();
    } else if (e.key === "ArrowDown" && cursor < history.length) {
      cursor++;
      input.value = cursor === history.length ? draft : history[cursor];
      e.preventDefault();
    }
  });

  applySettings();
  connect();
  input.focus();
})();
