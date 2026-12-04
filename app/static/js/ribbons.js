// speakervps — fundo animado de ondas, usado na home e nas telas de acesso do console.
// Desenha em <canvas data-ribbons="hero|footer|auth">. Sem JavaScript, o CSS mostra um gradiente.
(function () {
  "use strict";
  var reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  function onVisible(node, cb, opts) {
    if (!("IntersectionObserver" in window)) { cb(true); return; }
    new IntersectionObserver(function (es) { es.forEach(function (e) { cb(e.isIntersecting); }); }, opts || { threshold: 0.15 }).observe(node);
  }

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
  Array.prototype.forEach.call(document.querySelectorAll("[data-ribbons]"), function (c) { Ribbons(c, c.getAttribute("data-ribbons")); });

})();
