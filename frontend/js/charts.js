/* ==========================================================================
   DATA INSIGHT AI — hand-written interactive SVG charts
   (no Chart.js / ECharts, no CDN: the demo must work with zero internet)

   Supported: line/area, grouped bar (incl. negative values), donut, sparkline.
   Every chart is responsive (re-renders on resize), animated and has tooltips.
   ========================================================================== */
(function () {
  const NS = "http://www.w3.org/2000/svg";
  const PALETTE = ["#7c5cff", "#22d3ee", "#34d399", "#fbbf24", "#fb7185", "#a78bfa", "#38bdf8"];

  let tipEl = null;
  function tip() {
    if (!tipEl) {
      tipEl = document.createElement("div");
      tipEl.className = "chart-tip";
      document.body.appendChild(tipEl);
    }
    return tipEl;
  }
  function showTip(html, x, y) {
    const t = tip();
    t.innerHTML = html;
    t.style.left = x + "px";
    t.style.top = y + "px";
    t.classList.add("show");
  }
  function hideTip() { if (tipEl) tipEl.classList.remove("show"); }

  function el(name, attrs = {}) {
    const node = document.createElementNS(NS, name);
    for (const k in attrs) node.setAttribute(k, attrs[k]);
    return node;
  }

  function num(v, lang) {
    const n = Number(v) || 0;
    return n.toLocaleString(lang === "ar" ? "en-US" : "en-US", { maximumFractionDigits: 0 });
  }
  function compact(v) {
    const n = Number(v) || 0;
    const a = Math.abs(n);
    if (a >= 1e6) return (n / 1e6).toFixed(a >= 1e7 ? 0 : 1) + "M";
    if (a >= 1e3) return (n / 1e3).toFixed(a >= 1e4 ? 0 : 1) + "k";
    return String(Math.round(n));
  }
  function money(v, opts = {}) {
    const cur = opts.currency || "SAR";
    const lang = opts.lang || "ar";
    const label = lang === "ar" ? (cur === "SAR" ? "ر.س" : cur) : cur;
    if (opts.compact) return compact(v) + " " + label;
    return num(v, lang) + " " + label;
  }
  function fmt(v, format, opts) {
    if (format === "currency" || format === "currency_signed") return money(v, opts);
    if (format === "percent") return (v === null || v === undefined ? "—" : num(v) + "%");
    if (format === "integer") return num(v, opts.lang);
    return String(v);
  }

  function niceMax(max) {
    if (max <= 0) return 10;
    const exp = Math.pow(10, Math.floor(Math.log10(max)));
    const f = max / exp;
    const step = f <= 1.2 ? 1.2 : f <= 2 ? 2 : f <= 2.5 ? 2.5 : f <= 5 ? 5 : 10;
    return step * exp;
  }

  function smoothPath(pts, tension = 0.22) {
    if (pts.length < 2) return pts.length ? `M${pts[0][0]},${pts[0][1]}` : "";
    let d = `M${pts[0][0]},${pts[0][1]}`;
    for (let i = 0; i < pts.length - 1; i++) {
      const p0 = pts[i - 1] || pts[i];
      const p1 = pts[i];
      const p2 = pts[i + 1];
      const p3 = pts[i + 2] || p2;
      const c1x = p1[0] + (p2[0] - p0[0]) * tension;
      const c1y = p1[1] + (p2[1] - p0[1]) * tension;
      const c2x = p2[0] - (p3[0] - p1[0]) * tension;
      const c2y = p2[1] - (p3[1] - p1[1]) * tension;
      d += ` C${c1x},${c1y} ${c2x},${c2y} ${p2[0]},${p2[1]}`;
    }
    return d;
  }

  /* ------------------------------------------------------------------ LINE */
  function line(container, chart, opts = {}) {
    render(container, () => {
      const W = Math.max(container.clientWidth, 260);
      const H = opts.height || 268;
      const pad = { t: 16, r: 16, b: 34, l: 52 };
      const innerW = W - pad.l - pad.r;
      const innerH = H - pad.t - pad.b;
      const cats = chart.categories || [];
      const series = chart.series || [];
      const all = series.flatMap((s) => s.data.map(Number));
      const maxV = niceMax(Math.max(...all, 1));
      const minV = Math.min(0, Math.min(...all));
      const span = maxV - minV || 1;

      const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, height: H, role: "img" });
      const defs = el("defs");
      const lg = el("linearGradient", { id: "lineFill", x1: "0", y1: "0", x2: "0", y2: "1" });
      lg.appendChild(el("stop", { offset: "0", "stop-color": PALETTE[0], "stop-opacity": "0.42" }));
      lg.appendChild(el("stop", { offset: "1", "stop-color": PALETTE[0], "stop-opacity": "0" }));
      defs.appendChild(lg);
      svg.appendChild(defs);

      // grid + y labels
      const ticks = 4;
      for (let i = 0; i <= ticks; i++) {
        const y = pad.t + (innerH * i) / ticks;
        const v = maxV - (span * i) / ticks;
        svg.appendChild(el("line", {
          x1: pad.l, x2: W - pad.r, y1: y, y2: y,
          stroke: "rgba(139,148,200,.12)", "stroke-dasharray": i === ticks ? "0" : "3 6",
        }));
        const label = el("text", {
          x: pad.l - 9, y: y + 4, "text-anchor": "end", direction: "ltr",
          "unicode-bidi": "plaintext", style: "direction:ltr",
          fill: "#6f7896", "font-size": "10", "font-family": "inherit",
        });
        label.textContent = compact(v);
        svg.appendChild(label);
      }

      const stepX = cats.length > 1 ? innerW / (cats.length - 1) : 0;
      const yFor = (v) => pad.t + innerH - ((Number(v) - minV) / span) * innerH;
      const xFor = (i) => pad.l + stepX * i;

      // x labels: thin them out when crowded, but ALWAYS label the newest point
      const maxLabels = Math.max(3, Math.floor(innerW / 92));
      const every = Math.max(1, Math.ceil(cats.length / maxLabels));
      const labelIdx = [];
      for (let i = 0; i < cats.length; i += every) labelIdx.push(i);
      const lastIdx = cats.length - 1;
      if (!labelIdx.includes(lastIdx)) {
        while (labelIdx.length && (lastIdx - labelIdx[labelIdx.length - 1]) * stepX < 64) labelIdx.pop();
        labelIdx.push(lastIdx);
      }
      cats.forEach((c, i) => {
        if (!labelIdx.includes(i)) return;
        const t = el("text", {
          x: xFor(i), y: H - 12, "text-anchor": "middle",
          fill: "#6f7896", "font-size": "10", "font-family": "inherit",
        });
        t.textContent = (c && (c[opts.lang || "ar"] || c.ar || c)) || "";
        svg.appendChild(t);
      });

      series.forEach((s, si) => {
        const pts = s.data.map((v, i) => [xFor(i), yFor(v)]);
        const color = s.color && s.color !== "delta" ? s.color : PALETTE[si % PALETTE.length];
        const area = `${smoothPath(pts)} L${xFor(pts.length - 1)},${pad.t + innerH} L${xFor(0)},${pad.t + innerH} Z`;
        const fill = el("path", { d: area, fill: `url(#lineFill)`, opacity: "0.9" });
        svg.appendChild(fill);
        const path = el("path", {
          d: smoothPath(pts), fill: "none", stroke: color, "stroke-width": "2.6",
          "stroke-linecap": "round", "stroke-linejoin": "round",
          "stroke-dasharray": "3000", "stroke-dashoffset": "3000",
        });
        path.style.transition = "stroke-dashoffset 1.1s cubic-bezier(.4,0,.2,1)";
        svg.appendChild(path);
        requestAnimationFrame(() => { path.style.strokeDashoffset = "0"; });

        const last = pts[pts.length - 1];
        if (last) {
          svg.appendChild(el("circle", { cx: last[0], cy: last[1], r: 7, fill: color, opacity: ".18" }));
          svg.appendChild(el("circle", { cx: last[0], cy: last[1], r: 3.6, fill: color }));
        }
      });

      // hover layer
      const hoverLine = el("line", {
        y1: pad.t, y2: pad.t + innerH, stroke: "rgba(160,140,255,.55)",
        "stroke-dasharray": "3 4", opacity: "0",
      });
      svg.appendChild(hoverLine);
      const dot = el("circle", { r: 4.5, fill: "#fff", stroke: PALETTE[0], "stroke-width": 2.5, opacity: "0" });
      svg.appendChild(dot);

      const hit = el("rect", { x: pad.l, y: pad.t, width: Math.max(innerW, 1), height: innerH, fill: "transparent" });
      svg.appendChild(hit);

      hit.addEventListener("mousemove", (ev) => {
        const rect = svg.getBoundingClientRect();
        const scale = W / rect.width;
        const x = (ev.clientX - rect.left) * scale;
        const i = Math.max(0, Math.min(cats.length - 1, Math.round((x - pad.l) / (stepX || 1))));
        hoverLine.setAttribute("x1", xFor(i));
        hoverLine.setAttribute("x2", xFor(i));
        hoverLine.setAttribute("opacity", "1");
        dot.setAttribute("cx", xFor(i));
        dot.setAttribute("cy", yFor(series[0].data[i]));
        dot.setAttribute("opacity", "1");
        const cat = cats[i];
        const label = (cat && (cat[opts.lang || "ar"] || cat.ar || cat)) || "";
        const rows = series
          .map((s) => `${s.name_ar && opts.lang === "ar" ? s.name_ar : s.name_en}: <b>${fmt(s.data[i], chart.value_format, opts)}</b>`)
          .join("<br>");
        showTip(`${label}<br>${rows}`, ev.clientX, ev.clientY);
      });

      container.innerHTML = "";
      container.appendChild(svg);
      container.appendChild(legend(series, opts));
    });
  }

  /* -------------------------------------------------------------- BAR */
  function bar(container, chart, opts = {}) {
    render(container, () => {
      const W = Math.max(container.clientWidth, 280);
      const H = opts.height || 268;
      const catsCount = (chart.categories || []).length || 1;
      const narrow = (W - 68) / catsCount < 82;          // long names -> rotate
      const pad = { t: 18, r: 14, b: narrow ? 56 : 46, l: 54 };
      const innerW = W - pad.l - pad.r;
      const innerH = H - pad.t - pad.b;
      const cats = chart.categories || [];
      const series = chart.series || [];
      const all = series.flatMap((s) => s.data.map(Number));
      const maxV = niceMax(Math.max(...all, 1));
      const minV = Math.min(0, Math.min(...all));
      const span = maxV - minV || 1;

      const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, height: H, role: "img" });

      const ticks = 4;
      for (let i = 0; i <= ticks; i++) {
        const y = pad.t + (innerH * i) / ticks;
        const v = maxV - (span * i) / ticks;
        svg.appendChild(el("line", { x1: pad.l, x2: W - pad.r, y1: y, y2: y, stroke: "rgba(139,148,200,.12)", "stroke-dasharray": "3 6" }));
        const label = el("text", { x: pad.l - 9, y: y + 4, "text-anchor": "end", direction: "ltr", style: "direction:ltr", fill: "#6f7896", "font-size": "10", "font-family": "inherit" });
        label.textContent = compact(v);
        svg.appendChild(label);
      }
      const zeroY = pad.t + innerH - ((0 - minV) / span) * innerH;
      if (minV < 0) {
        svg.appendChild(el("line", { x1: pad.l, x2: W - pad.r, y1: zeroY, y2: zeroY, stroke: "rgba(139,148,200,.35)" }));
      }

      const groupW = innerW / Math.max(cats.length, 1);
      const barW = Math.min(28, (groupW * 0.62) / Math.max(series.length, 1));

      cats.forEach((c, i) => {
        const gx = pad.l + groupW * i + groupW / 2;
        series.forEach((s, si) => {
          const v = Number(s.data[i]) || 0;
          const h = Math.abs((v / span) * innerH);
          const x = gx - (barW * series.length) / 2 + si * barW;
          const y = v >= 0 ? zeroY - h : zeroY;
          let color = PALETTE[si % PALETTE.length];
          if (s.color === "delta") color = v >= 0 ? "#34d399" : "#fb7185";
          const rect = el("rect", {
            x, y: zeroY, width: Math.max(barW - 3, 3), height: 0, rx: 5,
            fill: color, opacity: "0.9",
          });
          rect.style.transition = "y .7s cubic-bezier(.4,0,.2,1), height .7s cubic-bezier(.4,0,.2,1)";
          svg.appendChild(rect);
          setTimeout(() => {
            rect.setAttribute("y", y);
            rect.setAttribute("height", Math.max(h, 1));
          }, 40 + i * 28);
          rect.addEventListener("mousemove", (ev) => {
            const name = opts.lang === "ar" ? s.name_ar : s.name_en;
            const label = c[opts.lang || "ar"] || c.ar || c;
            showTip(`${label}<br>${name}: <b>${fmt(v, chart.value_format, opts)}</b>`, ev.clientX, ev.clientY);
          });
          rect.addEventListener("mouseleave", hideTip);
        });
        // x label: wrapped into at most two short lines (narrow cards get 9 chars)
        const raw = String(c[opts.lang || "ar"] || c.ar || c);
        const maxChars = narrow ? 9 : 13;
        const words = raw.split(" ");
        const lines = [];
        let cur = "";
        words.forEach((w) => {
          if ((cur + " " + w).trim().length > maxChars) { if (cur) lines.push(cur); cur = w; }
          else cur = (cur + " " + w).trim();
        });
        if (cur) lines.push(cur);
        const shown = lines.slice(0, 2).map((ln, i) =>
          i === 1 && lines.length > 2 ? ln.slice(0, maxChars - 1) + "…" : ln);
        shown.forEach((ln, li) => {
          const t = el("text", {
            x: gx, y: H - 30 + li * 12, "text-anchor": "middle",
            fill: "#6f7896", "font-size": narrow ? "9" : "10", "font-family": "inherit",
          });
          t.textContent = ln;
          svg.appendChild(t);
        });
      });

      container.innerHTML = "";
      container.appendChild(svg);
      container.appendChild(legend(series, opts));
    });
  }

  /* ------------------------------------------------------------ DONUT */
  function donut(container, chart, opts = {}) {
    render(container, () => {
      const W = Math.max(container.clientWidth, 220);
      const H = opts.height || 268;
      const size = Math.min(W, H);
      const cx = W / 2, cy = H / 2;
      const rOuter = size / 2 - 12;
      const rInner = rOuter * 0.62;
      const data = (chart.series && chart.series[0] && chart.series[0].data) || [];
      const cats = chart.categories || [];
      const total = data.reduce((a, b) => a + (Number(b) || 0), 0) || 1;

      const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, height: H, role: "img" });
      let angle = -Math.PI / 2;

      const arc = (a0, a1, r1, r2) => {
        const p = (a, r) => [cx + r * Math.cos(a), cy + r * Math.sin(a)];
        const [x0, y0] = p(a0, r2);
        const [x1, y1] = p(a1, r2);
        const [x2, y2] = p(a1, r1);
        const [x3, y3] = p(a0, r1);
        const large = a1 - a0 > Math.PI ? 1 : 0;
        return `M${x0},${y0} A${r2},${r2} 0 ${large} 1 ${x1},${y1} L${x2},${y2} A${r1},${r1} 0 ${large} 0 ${x3},${y3} Z`;
      };

      data.forEach((v, i) => {
        const frac = (Number(v) || 0) / total;
        const start = angle;
        const end = angle + frac * Math.PI * 2;
        angle = end;
        if (frac <= 0) return;
        const color = PALETTE[i % PALETTE.length];
        const path = el("path", { d: arc(start, end - 0.012, rInner, rOuter), fill: color, opacity: "0.92" });
        path.style.transformOrigin = `${cx}px ${cy}px`;
        path.style.transition = "transform .25s ease, opacity .25s ease";
        path.addEventListener("mousemove", (ev) => {
          path.style.transform = "scale(1.035)";
          path.style.opacity = "1";
          const name = cats[i] ? (cats[i][opts.lang || "ar"] || cats[i].ar) : "";
          const pct = ((frac * 100) || 0).toFixed(1);
          showTip(`${name}<br><b>${fmt(v, chart.value_format, opts)}</b> · ${pct}%`, ev.clientX, ev.clientY);
        });
        path.addEventListener("mouseleave", () => {
          path.style.transform = "scale(1)";
          path.style.opacity = ".92";
          hideTip();
        });
        svg.appendChild(path);
      });

      const t1 = el("text", {
        x: cx, y: cy - 2, "text-anchor": "middle", fill: "#e9edff",
        "font-size": "17", "font-weight": "700", "font-family": "inherit",
      });
      t1.textContent = compact(total);
      const t2 = el("text", {
        x: cx, y: cy + 16, "text-anchor": "middle", fill: "#6f7896",
        "font-size": "10", "font-family": "inherit",
      });
      t2.textContent = opts.currency || "SAR";
      svg.appendChild(t1);
      svg.appendChild(t2);

      container.innerHTML = "";
      container.appendChild(svg);

      // legend with values
      const box = document.createElement("div");
      box.className = "donut-legend";
      cats.forEach((c, i) => {
        const row = document.createElement("div");
        row.className = "row";
        const pct = (((Number(data[i]) || 0) / total) * 100).toFixed(1);
        row.innerHTML = `<span class="swatch" style="background:${PALETTE[i % PALETTE.length]}"></span>
          <span class="name">${c[opts.lang || "ar"] || c.ar}</span>
          <span class="val">${compact(data[i])} · ${pct}%</span>`;
        box.appendChild(row);
      });
      container.appendChild(box);
    });
  }

  /* ---------------------------------------------------------- SPARKLINE */
  function sparkline(container, values, opts = {}) {
    const W = Math.max(container.clientWidth || 120, 60);
    const H = opts.height || 34;
    const vals = (values || []).map(Number);
    if (vals.length < 2) { container.innerHTML = ""; return; }
    const max = Math.max(...vals), min = Math.min(...vals);
    const span = max - min || 1;
    const pts = vals.map((v, i) => [(W / (vals.length - 1)) * i, H - 3 - ((v - min) / span) * (H - 8)]);
    const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, height: H });
    const color = opts.color || "#7c5cff";
    const gid = "spark" + Math.random().toString(36).slice(2, 8);
    const defs = el("defs");
    const lg = el("linearGradient", { id: gid, x1: "0", y1: "0", x2: "0", y2: "1" });
    lg.appendChild(el("stop", { offset: "0", "stop-color": color, "stop-opacity": ".45" }));
    lg.appendChild(el("stop", { offset: "1", "stop-color": color, "stop-opacity": "0" }));
    defs.appendChild(lg);
    svg.appendChild(defs);
    svg.appendChild(el("path", {
      d: `${smoothPath(pts)} L${W},${H} L0,${H} Z`, fill: `url(#${gid})`,
    }));
    svg.appendChild(el("path", {
      d: smoothPath(pts), fill: "none", stroke: color, "stroke-width": "2", "stroke-linecap": "round",
    }));
    container.innerHTML = "";
    container.appendChild(svg);
  }

  function legend(series, opts) {
    const box = document.createElement("div");
    box.className = "chart-legend";
    series.forEach((s, i) => {
      const span = document.createElement("span");
      let color = PALETTE[i % PALETTE.length];
      if (s.color === "delta") color = "#34d399";
      else if (s.color) color = s.color;
      span.innerHTML = `<i style="background:${color}"></i>${opts.lang === "ar" ? s.name_ar : s.name_en}`;
      box.appendChild(span);
    });
    return box;
  }

  /* re-render on container resize */
  function render(container, draw) {
    if (!container) return;
    draw();
    if (container.__dia_ro) container.__dia_ro.disconnect();
    let last = container.clientWidth;
    if (typeof ResizeObserver !== "undefined") {
      const ro = new ResizeObserver(() => {
        const w = container.clientWidth;
        if (Math.abs(w - last) > 12) { last = w; draw(); }
      });
      ro.observe(container);
      container.__dia_ro = ro;
    }
  }

  window.DIACharts = { line, bar, donut, sparkline, money, fmt, compact, PALETTE };
})();
