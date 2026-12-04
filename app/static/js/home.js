// speakervps — animações da página inicial.
// Tudo é aprimoramento progressivo: sem JavaScript a página continua completa e legível.
(function () {
  "use strict";

  var doc = document.documentElement;
  doc.classList.add("js");
  var reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };
  var sleep = function (ms) { return new Promise(function (ok) { setTimeout(ok, ms); }); };
  function el(tag, cls, text) { var n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; }
  function onVisible(node, cb, opts) {
    if (!("IntersectionObserver" in window)) { cb(true); return; }
    new IntersectionObserver(function (es) { es.forEach(function (e) { cb(e.isIntersecting); }); }, opts || { threshold: 0.15 }).observe(node);
  }
  // gerador pseudoaleatório estável, para que as formas sejam sempre as mesmas
  function rng(seed) { return function () { seed = (seed * 16807) % 2147483647; return (seed - 1) / 2147483646; }; }

  /* ---------------- topo ---------------- */
  var topbar = $("[data-topbar]");
  var hero = $(".hero");
  function onScroll() {
    if (!topbar || !hero) return;
    topbar.classList.toggle("is-scrolled", window.scrollY > hero.offsetHeight - 80);
  }
  window.addEventListener("scroll", onScroll, { passive: true });
  onScroll();

  var toggle = $("[data-menu-toggle]"), menu = $("[data-menu]");
  if (toggle && menu) {
    toggle.addEventListener("click", function () {
      var open = menu.classList.toggle("is-open");
      toggle.setAttribute("aria-expanded", open ? "true" : "false");
    });
    $$("a", menu).forEach(function (a) { a.addEventListener("click", function () { menu.classList.remove("is-open"); toggle.setAttribute("aria-expanded", "false"); }); });
  }

  // link ativo conforme a seção visível
  var links = $$(".menu-link");
  links.forEach(function (a) {
    var sec = $(a.getAttribute("href"));
    if (!sec) return;
    onVisible(sec, function (vis) { if (vis) { links.forEach(function (l) { l.classList.remove("is-on"); }); a.classList.add("is-on"); } }, { rootMargin: "-45% 0px -50% 0px" });
  });

  /* ---------------- revelação ---------------- */
  $$("[data-reveal]").forEach(function (n) {
    onVisible(n, function (vis) { if (vis) n.classList.add("is-in"); }, { threshold: 0.2 });
  });

  /* ---------------- fitas de onda (canvas) ---------------- */
  function Ribbons(canvas, variant) {
    var ctx = canvas.getContext("2d");
    if (!ctx) return;
    var W = 0, H = 0, running = false, last = 0, raf = 0, t0 = performance.now();
    var footer = variant === "footer";
    function size() {
      var r = Math.min(window.devicePixelRatio || 1, 1.5) * 0.75;
      W = Math.max(1, Math.round(canvas.clientWidth * r));
      H = Math.max(1, Math.round(canvas.clientHeight * r));
      canvas.width = W; canvas.height = H;
    }
    function band(t, o) {
      // faixa preenchida que ondula como uma forma de onda
      var steps = 90, top = [], bot = [], i, x, u, env, y, th;
      for (i = 0; i <= steps; i++) {
        u = i / steps; x = -0.1 * W + u * 1.2 * W;
        env = Math.sin(Math.PI * Math.min(1, Math.max(0, (u - o.from) / (o.to - o.from))));
        y = o.y * H + Math.sin(u * o.k + t * o.s + o.p) * o.a * H * (0.35 + env) + Math.sin(u * o.k * 2.3 - t * o.s * 0.7) * o.a * 0.25 * H;
        th = o.w * H * (0.25 + 0.75 * Math.abs(Math.sin(u * o.k * 0.5 + t * o.s * 0.6 + o.p)));
        top.push([x, y]); bot.push([x, y + th]);
      }
      ctx.beginPath();
      ctx.moveTo(top[0][0], top[0][1]);
      for (i = 1; i < top.length; i++) ctx.lineTo(top[i][0], top[i][1]);
      for (i = bot.length - 1; i >= 0; i--) ctx.lineTo(bot[i][0], bot[i][1]);
      ctx.closePath();
      var g = ctx.createLinearGradient(0, (o.y - o.a) * H, 0, (o.y + o.a + o.w) * H);
      o.c.forEach(function (c, j) { g.addColorStop(j / (o.c.length - 1), c); });
      ctx.fillStyle = g;
      ctx.filter = o.blur ? "blur(" + Math.round(o.blur * W / 1000) + "px)" : "none";
      ctx.fill();
      if (o.edge) {
        ctx.filter = "none";
        ctx.beginPath(); ctx.moveTo(top[0][0], top[0][1]);
        for (i = 1; i < top.length; i++) ctx.lineTo(top[i][0], top[i][1]);
        ctx.strokeStyle = o.edge; ctx.lineWidth = Math.max(1, W / 900); ctx.stroke();
      }
    }
    function silk(t, cy, amp, n, alpha) {
      // feixe de linhas finas: a "assinatura" da voz
      ctx.filter = "none";
      for (var j = 0; j < n; j++) {
        var ph = j / n;
        ctx.beginPath();
        for (var i = 0; i <= 120; i++) {
          var u = i / 120, x = -0.05 * W + u * 1.1 * W;
          var env = Math.pow(Math.sin(Math.PI * u), 1.6);
          var y = cy * H + Math.sin(u * 7.2 + t * 0.55 + ph * 2.4) * amp * H * env * (0.55 + 0.45 * Math.sin(t * 0.3 + ph * 6.28))
                + Math.sin(u * 19 - t * 1.1 + ph * 3) * amp * 0.12 * H * env;
          if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
        }
        var a = alpha * (0.35 + 0.65 * Math.sin(Math.PI * ph));
        ctx.strokeStyle = "rgba(206,247,158," + a.toFixed(3) + ")";
        ctx.lineWidth = Math.max(0.6, W / 1600);
        ctx.stroke();
      }
    }
    function frame(now) {
      var t = (now - t0) / 1000;
      ctx.filter = "none";
      var bg = ctx.createLinearGradient(0, 0, W, H);
      if (footer) { bg.addColorStop(0, "#0b1312"); bg.addColorStop(1, "#16251f"); }
      else { bg.addColorStop(0, "#0e1a19"); bg.addColorStop(0.55, "#17302a"); bg.addColorStop(1, "#24302b"); }
      ctx.fillStyle = bg; ctx.fillRect(0, 0, W, H);

      var gl = ctx.createRadialGradient(W * 0.78, H * 0.28, 0, W * 0.78, H * 0.28, W * 0.55);
      gl.addColorStop(0, "rgba(140,190,150,.38)"); gl.addColorStop(1, "rgba(140,190,150,0)");
      ctx.fillStyle = gl; ctx.fillRect(0, 0, W, H);
      var gl2 = ctx.createRadialGradient(W * 0.18, H * 0.95, 0, W * 0.18, H * 0.95, W * 0.45);
      gl2.addColorStop(0, "rgba(206,247,158,.14)"); gl2.addColorStop(1, "rgba(206,247,158,0)");
      ctx.fillStyle = gl2; ctx.fillRect(0, 0, W, H);

      if (footer) {
        band(t, { y: 0.52, a: 0.12, k: 3.2, s: 0.18, p: 1, w: 0.16, from: 0, to: 1, blur: 26, c: ["rgba(20,40,32,0)", "rgba(70,110,85,.75)", "rgba(10,18,16,.95)", "rgba(120,90,60,.35)", "rgba(10,18,16,0)"] });
        band(t, { y: 0.62, a: 0.08, k: 4.4, s: -0.22, p: 3, w: 0.05, from: 0, to: 1, blur: 4, edge: "rgba(206,247,158,.35)", c: ["rgba(30,50,40,0)", "rgba(150,200,160,.55)", "rgba(15,25,22,.9)"] });
        silk(t, 0.58, 0.1, 22, 0.16);
      } else {
        band(t, { y: 0.18, a: 0.1, k: 3.1, s: 0.2, p: 0, w: 0.3, from: 0, to: 1, blur: 40, c: ["rgba(30,60,48,0)", "rgba(90,140,110,.65)", "rgba(16,30,26,.92)", "rgba(16,30,26,0)"] });
        band(t, { y: 0.5, a: 0.16, k: 2.6, s: -0.16, p: 2, w: 0.26, from: 0.1, to: 1, blur: 30, c: ["rgba(16,30,26,0)", "rgba(160,205,165,.55)", "rgba(12,22,20,.95)", "rgba(126,94,64,.45)", "rgba(12,22,20,0)"] });
        band(t, { y: 0.62, a: 0.12, k: 3.6, s: 0.24, p: 4, w: 0.05, from: 0, to: 1, blur: 3, edge: "rgba(220,250,190,.5)", c: ["rgba(40,70,55,0)", "rgba(190,230,180,.6)", "rgba(20,35,30,.9)"] });
        silk(t, 0.58, 0.17, 34, 0.22);
      }
    }
    function loop(now) {
      if (!running) return;
      raf = requestAnimationFrame(loop);
      if (now - last < 33) return; // ~30 fps
      last = now; frame(now);
    }
    size(); frame(performance.now());
    window.addEventListener("resize", function () { size(); frame(performance.now()); });
    if (reduce) return;
    onVisible(canvas, function (vis) {
      if (vis && !running) { running = true; raf = requestAnimationFrame(loop); }
      else if (!vis) { running = false; cancelAnimationFrame(raf); }
    }, { threshold: 0 });
  }
  $$("[data-ribbons]").forEach(function (c) { Ribbons(c, c.getAttribute("data-ribbons")); });

  /* ---------------- cartão "ao vivo" no hero ---------------- */
  (function live() {
    var box = $("[data-live]"); if (!box) return;
    var wave = $("[data-live-wave]", box), out = $("[data-live-text]", box);
    var bars = [], n = 44, i;
    for (i = 0; i < n; i++) { var b = el("i"); wave.appendChild(b); bars.push(b); }
    var phrases = [
      "Oi, tudo bem? Te mando o orçamento amanhã cedo.",
      "Pode confirmar a consulta de quinta às três da tarde?",
      "O pedido saiu hoje e chega na segunda-feira.",
      "Reunião remarcada para as dez, sala dois."
    ];
    var r = rng(7);
    function levels(active) {
      bars.forEach(function (b, k) {
        var v = active ? 0.15 + r() * 0.85 * Math.sin(Math.PI * (k + 1) / (n + 1)) : 0.08 + 0.04 * r();
        b.style.transform = "scaleY(" + v.toFixed(2) + ")";
        b.classList.toggle("on", active && v > 0.45);
      });
    }
    if (reduce) { out.textContent = phrases[0]; levels(true); return; }
    var visible = true;
    onVisible(box, function (v) { visible = v; }, { threshold: 0 });
    (async function run() {
      var p = 0;
      for (;;) {
        var text = phrases[p % phrases.length]; p++;
        out.textContent = "";
        for (var c = 0; c < text.length; c++) {
          while (!visible) await sleep(400);
          out.textContent = text.slice(0, c + 1);
          if (c % 2 === 0) levels(true);
          await sleep(text[c] === " " ? 60 : 38);
        }
        levels(false);
        await sleep(2400);
      }
    })();
  })();

  /* ---------------- ciclo da plataforma ---------------- */
  (function loop() {
    var fig = $("[data-loop]"); if (!fig) return;
    var svg = $("[data-loop-svg]", fig);
    var packet = $("[data-packet]", fig), glow = $("[data-packet-glow]", fig);
    var stages = $$(".stage", fig), steps = $$("[data-step]", fig);
    var btn = $("[data-loop-toggle]", fig);
    var NS = "http://www.w3.org/2000/svg";
    function seg(d) { var p = document.createElementNS(NS, "path"); p.setAttribute("d", d); p.setAttribute("fill", "none"); p.setAttribute("stroke", "none"); svg.appendChild(p); return p; }
    // fases: [tipo, duração(ms), etapa ou trilho]
    var A = seg("M215 170 H385"), B = seg("M515 170 H665"), C = seg("M835 170 H975"),
        Back = seg("M1060 262 V318 Q1060 330 1048 330 H162 Q150 330 150 318 V262");
    var phases = [["stage", 1700, 0], ["rail", 700, A], ["stage", 1700, 1], ["rail", 700, B], ["stage", 2100, 2], ["rail", 700, C], ["stage", 1900, 3], ["rail", 2200, Back]];
    var total = phases.reduce(function (s, p) { return s + p[1]; }, 0);
    var elapsed = 0, prev = 0, playing = !reduce, visible = false, raf = 0, current = -1;

    function setStage(k) {
      if (k === current) return;
      if (k === 0) stages.forEach(function (s) { s.classList.remove("was-active"); });
      stages.forEach(function (s, j) {
        if (s.classList.contains("is-active") && j !== k) s.classList.add("was-active");
        s.classList.toggle("is-active", j === k);
      });
      steps.forEach(function (s, j) { s.classList.toggle("is-active", j === k); });
      current = k;
    }
    function place(path, f) {
      var L = path.getTotalLength(), pt = path.getPointAtLength(L * f);
      packet.setAttribute("cx", pt.x); packet.setAttribute("cy", pt.y);
      glow.setAttribute("cx", pt.x); glow.setAttribute("cy", pt.y);
    }
    function render() {
      var t = elapsed % total, acc = 0;
      for (var i = 0; i < phases.length; i++) {
        var ph = phases[i];
        if (t < acc + ph[1]) {
          var f = (t - acc) / ph[1];
          if (ph[0] === "stage") { setStage(ph[2]); packet.setAttribute("opacity", 0); glow.setAttribute("opacity", 0); }
          else {
            var e = f < 0.5 ? 2 * f * f : 1 - Math.pow(-2 * f + 2, 2) / 2;
            place(ph[2], e); packet.setAttribute("opacity", 1); glow.setAttribute("opacity", 0.9);
            if (ph[2] === Back) setStage(-1);
          }
          return;
        }
        acc += ph[1];
      }
    }
    function tick(now) {
      if (!playing || !visible) return;
      elapsed += Math.min(64, now - prev); prev = now;
      render();
      raf = requestAnimationFrame(tick);
    }
    function start() { if (playing && visible) { cancelAnimationFrame(raf); prev = performance.now(); raf = requestAnimationFrame(tick); } }
    function apply() {
      fig.classList.toggle("is-paused", !playing);
      if (svg.pauseAnimations) { if (playing && visible) svg.unpauseAnimations(); else svg.pauseAnimations(); }
      if (btn) { btn.setAttribute("aria-pressed", playing ? "false" : "true"); btn.setAttribute("aria-label", playing ? "Pausar animação" : "Retomar animação"); }
    }
    render();
    if (reduce) { setStage(2); stages[0].classList.add("was-active"); stages[3].classList.add("was-active"); apply(); return; }
    onVisible(fig, function (v) { visible = v; apply(); start(); }, { threshold: 0.1 });
    if (btn) btn.addEventListener("click", function () { playing = !playing; apply(); start(); });
  })();

  /* ---------------- simulação de requisição ---------------- */
  (function demo() {
    var root = $("[data-demo]"); if (!root) return;
    var term = $("[data-demo-term] code", root), status = $("[data-demo-status]", root);
    var wave = $("[data-demo-wave]", root), head = $("[data-demo-playhead]", root);
    var clock = $("[data-demo-clock]", root), textBox = $("[data-demo-text]", root);
    var stagesEl = $$("[data-demo-pipeline] li", root);
    var m = {}; $$("[data-m]", root).forEach(function (n) { m[n.getAttribute("data-m")] = n; });
    var DUR = 18.2, PROC = 5.6;

    // ondas: envelope de fala com pausas
    var r = rng(11), N = 110, bars = [], i;
    for (i = 0; i < N; i++) {
      var u = i / N;
      var gap = (u > 0.22 && u < 0.26) || (u > 0.47 && u < 0.5) || (u > 0.79 && u < 0.82);
      var h = gap ? 0.06 + r() * 0.05 : 0.18 + r() * 0.8 * (0.6 + 0.4 * Math.sin(u * 23));
      var b = el("i"); b.style.height = Math.round(Math.max(6, h * 100)) + "%";
      wave.insertBefore(b, head); bars.push(b);
    }
    // palavras com o instante em que são ditas
    var words = textBox.textContent.trim().split(/\s+/);
    textBox.textContent = "";
    var spans = words.map(function (w, k) {
      var s = el("span", "w", w); textBox.appendChild(s);
      if (k < words.length - 1) textBox.appendChild(document.createTextNode(" "));
      return s;
    });
    var wordAt = spans.map(function (_, k) { return (k + 0.5) / spans.length; });

    function line(parts) {
      var row = document.createDocumentFragment();
      parts.forEach(function (p) { row.appendChild(typeof p === "string" ? document.createTextNode(p) : el("span", p[0], p[1])); });
      row.appendChild(document.createTextNode("\n"));
      term.appendChild(row);
    }
    function fmt(s) { s = Math.floor(s); return Math.floor(s / 60) + ":" + (s % 60 < 10 ? "0" : "") + (s % 60); }
    function num(v, d) { return v.toFixed(d).replace(".", ","); }
    function setStatus(txt, cls) { status.textContent = txt; status.className = "status mono" + (cls ? " " + cls : ""); }
    function stage(k, state) { stagesEl[k].classList.remove("is-run", "is-done"); if (state) stagesEl[k].classList.add(state); }
    function fill(k, ms) {
      var bar = $("b i", stagesEl[k]);
      bar.style.transition = "none"; bar.style.transform = "scaleX(0)";
      void bar.offsetWidth;
      bar.style.transition = "transform " + ms + "ms linear"; bar.style.transform = "scaleX(1)";
      stage(k, "is-run");
      return sleep(ms).then(function () { stage(k, "is-done"); });
    }
    function reset() {
      term.textContent = "";
      setStatus("aguardando");
      stagesEl.forEach(function (s) { s.classList.remove("is-run", "is-done"); var bi = $("b i", s); bi.style.transition = "none"; bi.style.transform = "scaleX(0)"; });
      spans.forEach(function (s) { s.classList.remove("on", "cur"); });
      bars.forEach(function (b) { b.classList.remove("on"); });
      wave.classList.remove("is-run"); head.style.left = "0%";
      clock.textContent = "0:00 / " + fmt(DUR);
      m.dur.textContent = "—"; m.time.textContent = "—"; m.rtf.textContent = "—"; m.queue.textContent = "—";
    }
    async function type(text, cls) {
      var s = el("span", cls || ""); term.appendChild(s);
      for (var c = 0; c < text.length; c++) { s.textContent += text[c]; if (c % 2) await sleep(14); }
      term.appendChild(document.createTextNode("\n"));
    }
    function sweep(ms) {
      return new Promise(function (done) {
        var t0 = performance.now();
        wave.classList.add("is-run");
        (function step(now) {
          var f = Math.min(1, (now - t0) / ms);
          head.style.left = (f * 100).toFixed(2) + "%";
          var lit = Math.floor(f * N);
          for (var k = 0; k < N; k++) bars[k].classList.toggle("on", k < lit);
          var cur = -1;
          spans.forEach(function (s, k) { var on = wordAt[k] <= f; s.classList.toggle("on", on); if (on) cur = k; });
          spans.forEach(function (s, k) { s.classList.toggle("cur", k === cur && f < 1); });
          clock.textContent = fmt(f * DUR) + " / " + fmt(DUR);
          m.time.textContent = num(f * PROC, 1) + " s";
          if (f < 1) requestAnimationFrame(step); else { wave.classList.remove("is-run"); done(); }
        })(t0);
      });
    }
    function finalState() {
      reset();
      line([["p", "$ "], "curl …/v1/audio/transcriptions -F file=@nota_de_voz.ogg"]);
      line([["ok", "← 200 OK"], ["d", " · 5,6 s · RTF 0,31"]]);
      stagesEl.forEach(function (s) { s.classList.add("is-done"); $("b i", s).style.transform = "scaleX(1)"; });
      spans.forEach(function (s) { s.classList.add("on"); });
      bars.forEach(function (b) { b.classList.add("on"); });
      setStatus("200 OK", "is-ok"); clock.textContent = fmt(DUR) + " / " + fmt(DUR);
      m.dur.textContent = "0:18"; m.time.textContent = "5,6 s"; m.rtf.textContent = "0,31"; m.queue.textContent = "1 / 20";
    }
    if (reduce) { finalState(); return; }

    async function run() {
      for (;;) {
        reset();
        await sleep(500);
        await type("$ curl https://stt.seudominio.com/v1/audio/transcriptions \\", "");
        await type("    -H \"Authorization: Bearer $SPEAKERVPS_API_KEY\" \\", "k");
        await type("    -F file=@nota_de_voz.ogg -F language=pt", "k");
        line([""]);
        setStatus("enviando", "is-run");
        line([["d", "→ "], "upload nota_de_voz.ogg ", ["d", "· 284 KB · audio/ogg"]]);
        await fill(0, 900);
        setStatus("validando", "is-run");
        stage(1, "is-run");
        var checks = [["chave válida ", "sk-…f3a9"], ["formato ", "ogg/opus"], ["duração ", "0:18 · limite 15:00"]];
        for (var k = 0; k < checks.length; k++) { await sleep(320); line([["ok", "✓ "], checks[k][0], ["d", checks[k][1]]]); }
        m.dur.textContent = "0:18";
        await fill(1, 260);
        setStatus("na fila", "is-run");
        line([["d", "· "], "fila ", ["d", "posição 1 de 20 · aguardando a CPU"]]);
        m.queue.textContent = "1 / 20";
        await fill(2, 700);
        setStatus("transcrevendo", "is-run");
        line([["p", "▶ "], "whisper small ", ["d", "· int8 · 3 threads · beam 5"]]);
        stage(3, "is-run");
        var bar3 = $("b i", stagesEl[3]);
        bar3.style.transition = "transform " + (PROC * 1000) + "ms linear"; bar3.style.transform = "scaleX(1)";
        await sweep(PROC * 1000);
        stage(3, "is-done");
        m.rtf.textContent = num(PROC / DUR, 2);
        await fill(4, 300);
        setStatus("200 OK", "is-ok");
        line([["ok", "← 200 OK"], ["d", " · " + num(PROC, 1) + " s · RTF " + num(PROC / DUR, 2)]]);
        line([""]);
        line(["{"]);
        line(["  ", ["k", "\"text\""], ": ", ["s", "\"" + words.join(" ") + "\""], ","]);
        line(["  ", ["k", "\"language\""], ": ", ["s", "\"pt\""], ", ", ["k", "\"duration\""], ": 18.2"]);
        line(["}"]);
        await sleep(6500);
      }
    }
    var started = false;
    onVisible(root, function (v) { if (v && !started) { started = true; run(); } }, { threshold: 0.3 });
    reset();
  })();

  /* ---------------- abas de código ---------------- */
  $$("[data-tabs]").forEach(function (box) {
    var tabs = $$("[role=tab]", box);
    function show(t, focus) {
      tabs.forEach(function (x) {
        var on = x === t, panel = document.getElementById(x.getAttribute("aria-controls"));
        x.classList.toggle("is-on", on); x.setAttribute("aria-selected", on ? "true" : "false"); x.tabIndex = on ? 0 : -1;
        panel.hidden = !on; if (on) { panel.classList.remove("is-in"); void panel.offsetWidth; panel.classList.add("is-in"); }
      });
      if (focus) t.focus();
    }
    tabs.forEach(function (t, i) {
      t.addEventListener("click", function () { show(t); });
      t.addEventListener("keydown", function (e) {
        var d = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
        if (d) { e.preventDefault(); show(tabs[(i + d + tabs.length) % tabs.length], true); }
      });
    });
  });

  /* ---------------- calculadora de economia ---------------- */
  (function calc() {
    var box = $("[data-calc]"); if (!box) return;
    var range = $("[data-calc-range]", box), outMin = $("[data-calc-min]", box);
    var a = $("[data-calc-a]", box), b = $("[data-calc-b]", box), ba = $("[data-calc-bar-a]", box), bb = $("[data-calc-bar-b]", box);
    var nf = new Intl.NumberFormat("pt-BR"), money = new Intl.NumberFormat("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    var max = parseFloat(range.max) * 0.006;
    function upd() {
      var v = parseFloat(range.value), ca = v * 0.006, cb = v * 0.003;
      outMin.textContent = nf.format(v);
      a.textContent = "US$ " + money.format(ca) + " / mês";
      b.textContent = "US$ " + money.format(cb) + " / mês";
      ba.style.width = Math.max(1.5, ca / max * 100) + "%";
      bb.style.width = Math.max(1.5, cb / max * 100) + "%";
      range.style.setProperty("--p", ((v - range.min) / (range.max - range.min) * 100) + "%");
    }
    range.addEventListener("input", upd); upd();
  })();

  /* ---------------- arte de segurança ---------------- */
  (function secure() {
    var cells = $("[data-cells]"), hash = $("[data-hash]");
    if (cells) {
      var r = rng(3), NS = "http://www.w3.org/2000/svg";
      for (var i = 0; i < 46; i++) {
        var c = document.createElementNS(NS, "circle");
        var ang = r() * Math.PI * 2, dist = 150 + r() * 160;
        c.setAttribute("cx", (260 + Math.cos(ang) * dist * 1.1).toFixed(1));
        c.setAttribute("cy", (210 + Math.sin(ang) * dist * 0.75).toFixed(1));
        c.setAttribute("r", (6 + r() * 26).toFixed(1));
        if (r() > 0.55) c.setAttribute("class", "f");
        cells.appendChild(c);
      }
    }
    if (hash && !reduce) {
      var hex = "0123456789abcdef", visible = false;
      onVisible(hash, function (v) { visible = v; }, { threshold: 0 });
      setInterval(function () {
        if (!visible) return;
        var s = "";
        for (var g = 0; g < 8; g++) { for (var j = 0; j < 4; j++) s += hex[Math.floor(Math.random() * 16)]; s += g < 7 ? " " : ""; }
        hash.textContent = s;
      }, 1400);
    }
  })();

  /* ---------------- terminal de instalação ---------------- */
  (function install() {
    var box = $("[data-install]"); if (!box || reduce) return;
    var code = $("[data-install-term] code", box), status = $("[data-install-status]", box);
    var lines = code.textContent.split("\n");
    var started = false;
    async function run() {
      for (;;) {
        code.textContent = ""; status.textContent = "instalando"; status.className = "status mono is-run";
        for (var i = 0; i < lines.length; i++) {
          var L = lines[i], cls = L[0] === "$" ? "" : L[0] === "✓" ? "ok" : L[0] === "?" ? "k" : "d";
          var s = el("span", cls); code.appendChild(s);
          if (L[0] === "$" || L[0] === "?") { for (var c = 0; c < L.length; c++) { s.textContent += L[c]; await sleep(22); } await sleep(350); }
          else { s.textContent = L; await sleep(i === 5 ? 1500 : 650); }
          code.appendChild(document.createTextNode("\n"));
        }
        status.textContent = "no ar"; status.className = "status mono is-ok";
        await sleep(6000);
      }
    }
    onVisible(box, function (v) { if (v && !started) { started = true; run(); } }, { threshold: 0.35 });
  })();
})();
