function esc(s) { const el = document.createElement('span'); el.textContent = s; return el.innerHTML; }
/* 公众号排版，对齐《微信公众平台编辑器插件开发规范》：
   正文不写 font-family（用公众号默认字体，避免 iOS 上字号和字距错位）；
   宽度用 100% / max-width，不写死会在窄屏溢出或宽屏不居中的像素宽度；
   行高用大于 1 的倍数，不用 height:0、line-height:0 把字裁掉；
   普通段落不用 pre（pre 默认不换行，窄屏会把字截断）。 */
const WX_MONO = "Consolas,Menlo,'SFMono-Regular',monospace";
const WX_THEME_KEY = "studio_wx_theme";

function wxTheme(partial) {
  const t = Object.assign({
    id: "ink", name: "墨白", kind: "ink",
    size: "16px", leading: "1.85", color: "#2c2c2c",
    heading: "#161616", link: "#576b95", quoteBg: "#f7f6f3", quoteBorder: "#161616", quoteColor: "#555",
    codeBg: "#f3f2ef", preBg: "#f6f5f2", preBorder: "none", radius: "8px", tableSize: "14px",
  }, partial);
  const text = `font-size:${t.size};line-height:${t.leading};color:${t.color};text-align:left;`;
  t.text = text;
  t.p = text + "margin:10px 0;";
  t.pFirst = text + "margin:0 0 10px;";
  t.li = text + "margin:5px 0;";
  t.a = `font-size:${t.size};color:${t.link};text-decoration:none;border-bottom:1px solid rgba(87,107,149,0.45);`;
  t.strong = `font-weight:700;color:${t.heading};`;
  t.code = `font-family:${WX_MONO};font-size:14px;background:${t.codeBg};color:${t.heading};padding:1px 6px;border-radius:4px;`;
  // 代码块用 section 横向滚动，并标 data-ignore-width：这是规范允许的「有意超出、可滚动查看」
  t.pre = `margin:16px 0;padding:14px 16px;background:${t.preBg};border:${t.preBorder};border-radius:${t.radius};`
    + `overflow-x:auto;overflow-y:hidden;max-width:100%;white-space:nowrap;text-align:left;`
    + `color:${t.heading};font-size:13px;line-height:1.7;font-family:${WX_MONO};`
    + `-webkit-overflow-scrolling:touch;`;
  t.quote = `margin:14px 0;padding:2px 0 2px 14px;background:transparent;border-left:3px solid #d8d8d8;color:${t.color};font-size:${t.size};line-height:${t.leading};text-align:left;`;
  t.list = "margin:12px 0 16px;padding-left:24px;text-align:left;";
  t.h1 = `margin:4px 0 12px;padding:0 0 10px;border-bottom:1px solid ${t.heading};font-size:22px;line-height:1.35;font-weight:700;color:${t.heading};text-align:left;`;
  t.h2 = `margin:22px 0 8px;font-size:18px;line-height:1.45;font-weight:700;color:${t.heading};text-align:left;`;
  t.h3 = `margin:20px 0 8px;font-size:16px;line-height:1.5;font-weight:700;color:${t.heading};text-align:left;`;
  return t;
}

const WX_THEMES = [
  wxTheme({ id: "ink", name: "墨白", kind: "ink" }),
  wxTheme({ id: "doc", name: "文档", kind: "doc", leading: "1.9", color: "#3a3a3a", quoteBg: "#fafafa", quoteBorder: "#d5d5d5", quoteColor: "#5c5c5c" }),
  wxTheme({ id: "repo", name: "仓库", kind: "repo", leading: "1.75", color: "#24292f", heading: "#24292f", link: "#0969da", quoteBg: "transparent", quoteBorder: "#d0d7de", quoteColor: "#57606a", codeBg: "#f6f8fa", preBg: "#f6f8fa", preBorder: "1px solid #eaeef2" }),
  wxTheme({ id: "note", name: "讲义", kind: "note", leading: "1.9", color: "#33312e", heading: "#1f1e1c", quoteBg: "#f6f5f2", quoteBorder: "#c8c2b8", quoteColor: "#5e5a54" }),
];
WX_THEMES[1].h2 = WX_THEMES[1].h2.replace("margin:22px 0 8px;", "margin:26px 0 10px;padding-bottom:8px;border-bottom:1px solid #e4e4e4;");
WX_THEMES[2].h2 = WX_THEMES[2].h2.replace("margin:22px 0 8px;", "margin:26px 0 10px;padding-bottom:6px;border-bottom:1px solid #d8dee4;");
WX_THEMES[2].h1 = WX_THEMES[2].h1.replace("border-bottom:1px solid #24292f;", "border-bottom:1px solid #d8dee4;");
WX_THEMES[3].h1 = WX_THEMES[3].h1.replace("border-bottom:1px solid #1f1e1c;", "border-bottom:1px solid #e4e0d8;");

function wxThemeById(id) {
  return WX_THEMES.find((t) => t.id === id) || WX_THEMES[0];
}

// ---------------------------------------------------------------- 公式
let _mjLoading = null;
function loadMathJax() {
  if (window.MathJax && window.MathJax.tex2svg) return Promise.resolve(true);
  if (_mjLoading) return _mjLoading;
  _mjLoading = new Promise((resolve) => {
    window.MathJax = { startup: { typeset: false }, options: { enableMenu: false }, svg: { fontCache: "none", scale: 1.05 } };
    const s = document.createElement("script");
    s.src = "/static/vendor/mathjax/tex-svg.js";
    s.onload = () => {
      try { Promise.resolve(MathJax.startup.promise).then(() => resolve(!!MathJax.tex2svg)).catch(() => resolve(false)); }
      catch (e) { resolve(false); }
    };
    s.onerror = () => resolve(false);
    document.head.appendChild(s);
  });
  return _mjLoading;
}

function mathSvgEl(tex, display) {
  try {
    const el = MathJax.tex2svg(String(tex).trim(), { display: !!display });
    const svg = (el.tagName || "").toLowerCase() === "svg" ? el : el.querySelector("svg");
    if (!svg) return null;
    svg.setAttribute("role", "img");
    svg.setAttribute("focusable", "false");
    svg.setAttribute("aria-hidden", "true");
    return svg;
  } catch (e) { return null; }
}

function latexPlain(t) {
  let s = String(t || "");
  s = s.replace(/\\frac\{([^{}]+)\}\{([^{}]+)\}/g, "($1)/($2)");
  s = s.replace(/\\(?:text|mathrm|mathbb|mathcal|mathbf|operatorname)\{([^{}]*)\}/g, "$1");
  s = s.replace(/\\sqrt\{([^{}]+)\}/g, "√($1)");
  s = s.replace(/\\le(?:q)?/g, "≤").replace(/\\ge(?:q)?/g, "≥").replace(/\\times/g, "×")
    .replace(/\\cdot/g, "·").replace(/\\cdots|\\ldots|\\dots/g, "…").replace(/\\in/g, "∈")
    .replace(/\\to/g, "→").replace(/\\approx/g, "≈").replace(/\\infty/g, "∞")
    .replace(/\\log/g, "log").replace(/\\ln/g, "ln").replace(/\\max/g, "max").replace(/\\min/g, "min")
    .replace(/\\sum/g, "Σ").replace(/\\prod/g, "Π")
    .replace(/\\lfloor/g, "⌊").replace(/\\rfloor/g, "⌋").replace(/\\lceil/g, "⌈").replace(/\\rceil/g, "⌉")
    .replace(/\\\|/g, "‖").replace(/\\left|\\right/g, "");
  s = s.replace(/\\(?:quad|qquad)\b/g, " ").replace(/\\[ ,;!]/g, " ");
  const sup = { 0: "⁰", 1: "¹", 2: "²", 3: "³", 4: "⁴", 5: "⁵", 6: "⁶", 7: "⁷", 8: "⁸", 9: "⁹", n: "ⁿ", i: "ⁱ", "+": "⁺", "-": "⁻" };
  const sub = { 0: "₀", 1: "₁", 2: "₂", 3: "₃", 4: "₄", 5: "₅", 6: "₆", 7: "₇", 8: "₈", 9: "₉", i: "ᵢ", j: "ⱼ", n: "ₙ", k: "ₖ", m: "ₘ", t: "ₜ", "+": "₊", "-": "₋" };
  const mapChars = (dict, raw) => {
    let out = "";
    for (const ch of raw) {
      if (!dict[ch]) return "";
      out += dict[ch];
    }
    return out;
  };
  s = s.replace(/\^\{([^{}]+)\}/g, (m, x) => mapChars(sup, x) || m);
  s = s.replace(/\^([0-9A-Za-z])/g, (m, x) => sup[x] || m);
  s = s.replace(/_\{([^{}]+)\}/g, (m, x) => mapChars(sub, x) || m);
  s = s.replace(/_([0-9A-Za-z])/g, (m, x) => sub[x] || m);
  s = s.replace(/\\[a-zA-Z]+/g, "").replace(/[{}]/g, "").replace(/\s+/g, " ").trim();
  return s;
}

function mathNode(tk, t) {
  const svg = mathSvgEl(tk.tex, tk.display);
  if (!svg) return document.createTextNode(latexPlain(tk.tex));
  svg.style.color = "inherit";
  const span = document.createElement("span");
  span.setAttribute("data-math", "1");
  span.setAttribute("data-tex", tk.tex);
  if (tk.display) span.setAttribute("data-display", "1");
  span.setAttribute("style", tk.display ? "display:block;margin:14px auto;text-align:center;" : "white-space:nowrap;");
  span.appendChild(svg);
  return span;
}

// 公众号会删掉 SVG 里的 id。MathJax 的字形写在 <use href="#id"> 上，id 一删，数字 1 这种细笔画就没了。
// 复制前把字形路径直接写进 SVG，不再画成图片，也不加粗。
function wxInlineSvg(svg, color) {
  const clone = svg.cloneNode(true);
  clone.querySelectorAll("use").forEach((use) => {
    const href = use.getAttribute("href") || use.getAttribute("xlink:href") || "";
    const id = href.charAt(0) === "#" ? href.slice(1) : "";
    const ref = id ? svg.querySelector("[id='" + id.replace(/'/g, "") + "']") : null;
    if (!ref) return;
    const node = ref.cloneNode(true);
    node.removeAttribute("id");
    const x = use.getAttribute("x");
    const y = use.getAttribute("y");
    if ((x && x !== "0") || (y && y !== "0")) {
      const g = document.createElementNS("http://www.w3.org/2000/svg", "g");
      g.setAttribute("transform", "translate(" + (x || 0) + "," + (y || 0) + ")");
      g.appendChild(node);
      use.replaceWith(g);
    } else {
      use.replaceWith(node);
    }
  });
  clone.querySelectorAll("[id]").forEach((el) => el.removeAttribute("id"));
  clone.setAttribute("xmlns", "http://www.w3.org/2000/svg");
  clone.querySelectorAll("path,rect,text,g,svg").forEach((el) => {
    const fill = el.getAttribute("fill");
    if (!fill || fill === "currentColor") el.setAttribute("fill", color);
  });
  return clone;
}

async function bakeMath(root) {
  const nodes = [...root.querySelectorAll("[data-math]")];
  for (const node of nodes) {
    const svg = node.querySelector("svg");
    if (!svg) continue;
    const rect = svg.getBoundingClientRect();
    const w = Math.max(1, Math.round(rect.width));
    const h = Math.max(1, Math.round(rect.height));
    if (rect.width < 1 || rect.height < 1) continue;
    const va = getComputedStyle(svg).verticalAlign || "0px";
    const color = getComputedStyle(svg).color || "#2c2c2c";
    const clean = wxInlineSvg(svg, color);
    const display = node.getAttribute("data-display") === "1";
    clean.setAttribute("width", String(w));
    clean.setAttribute("height", String(h));
    clean.setAttribute("style", display
      ? `display:block;margin:14px auto;width:${w}px;max-width:100%;height:auto;`
      : `display:inline-block;vertical-align:${va};width:${w}px;height:${h}px;`);
    node.replaceWith(clean);
  }
}

// ---------------------------------------------------------------- 代码高亮（白底深色 token）
const HLJS_COLORS = {
  keyword: "#d73a49", "selector-tag": "#d73a49", doctag: "#d73a49",
  name: "#22863a", tag: "#22863a", addition: "#22863a",
  string: "#032f62", regexp: "#032f62", "meta-string": "#032f62",
  number: "#005cc5", literal: "#005cc5", built_in: "#005cc5", "builtin-name": "#005cc5", meta: "#005cc5",
  title: "#6f42c1", section: "#6f42c1", "selector-id": "#6f42c1", "selector-class": "#6f42c1",
  comment: "#6a737d", quote: "#6a737d",
  attribute: "#005cc5", attr: "#005cc5", symbol: "#005cc5", bullet: "#005cc5", link: "#005cc5",
  variable: "#e36209", "template-variable": "#e36209", type: "#d73a49", params: "#24292e",
  deletion: "#b31d28",
};
let _hljsLoading = null;
function loadHljs() {
  if (window.hljs) return Promise.resolve(true);
  if (_hljsLoading) return _hljsLoading;
  _hljsLoading = new Promise((resolve) => {
    const s = document.createElement("script");
    s.src = "/static/vendor/highlight/highlight.min.js";
    s.onload = () => resolve(!!window.hljs);
    s.onerror = () => resolve(false);
    document.head.appendChild(s);
  });
  return _hljsLoading;
}

function codeToWechatPre(html) {
  // 微信会删空格、忽略 white-space：空格写成 &nbsp;，换行写成 <br/>，
  // 再配合 <pre style="overflow-x:auto"> + <code style="white-space:nowrap"> 横向滚动。
  const box = document.createElement("div");
  box.innerHTML = html;
  const out = [];
  const walk = (node) => {
    if (node.nodeType === 3) {
      out.push(node.nodeValue
        .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
        .replace(/\u00a0/g, " ")
        .replace(/\t/g, "    ")
        .replace(/ /g, "&nbsp;")
        .replace(/\n/g, "<br/>"));
      return;
    }
    if (node.nodeType !== 1) return;
    const tag = node.tagName.toLowerCase();
    if (tag === "br") { out.push("<br/>"); return; }
    if (tag !== "span") { node.childNodes.forEach(walk); return; }
    out.push(`<span style="${node.getAttribute("style") || ""}">`);
    node.childNodes.forEach(walk);
    out.push("</span>");
  };
  box.childNodes.forEach(walk);
  return out.join("");
}

function codeToImage(html, theme) {
  // 把代码画成图片：微信会清掉 white-space / overflow 等样式，只有图片能保证
  // 「同一行代码不被折断」。行宽按原样保留，图片可点开缩放查看。
  const box = document.createElement("div");
  box.innerHTML = html;
  const lines = [[]];
  let color = theme.heading || "#24292f";
  const walk = (node, cur) => {
    if (node.nodeType === 3) {
      const parts = node.nodeValue.split("\n");
      parts.forEach((part, i) => {
        if (i) lines.push([]);
        if (part) lines[lines.length - 1].push({ text: part, color: cur });
      });
      return;
    }
    if (node.nodeType !== 1) return;
    const tag = node.tagName.toLowerCase();
    if (tag === "br") { lines.push([]); return; }
    let c = cur;
    if (tag === "span") {
      const st = node.getAttribute("style") || "";
      const m = st.match(/color:\s*([^;]+)/);
      if (m) c = m[1].trim();
    }
    node.childNodes.forEach((n) => walk(n, c));
  };
  box.childNodes.forEach((n) => walk(n, color));

  const FS = 14, LH = 22, PAD = 16, DPR = 2;
  const font = `${FS}px Consolas, Menlo, "Courier New", monospace`;
  const cv = document.createElement("canvas");
  const ctx = cv.getContext("2d");
  ctx.font = font;
  const measure = (txt) => ctx.measureText(txt).width;
  const textW = Math.max(1, ...lines.map((runs) => runs.reduce((w, r) => w + measure(r.text), 0)));
  const W = Math.ceil(textW + PAD * 2);
  const H = Math.ceil(lines.length * LH + PAD * 2);
  cv.width = W * DPR;
  cv.height = H * DPR;
  ctx.scale(DPR, DPR);
  ctx.fillStyle = theme.preBg || "#f6f5f2";
  ctx.fillRect(0, 0, W, H);
  ctx.font = font;
  ctx.textBaseline = "middle";
  lines.forEach((runs, i) => {
    let x = PAD;
    const y = PAD + i * LH + LH / 2;
    runs.forEach((r) => {
      ctx.fillStyle = r.color || theme.heading || "#24292f";
      ctx.fillText(r.text, x, y);
      x += measure(r.text);
    });
  });
  return { url: cv.toDataURL("image/png"), width: W };
}

function highlightCode(code, lang) {
  let html;
  if (window.hljs) {
    try { html = hljs.highlight(code, { language: lang || "plaintext", ignoreIllegals: true }).value; }
    catch (e) { try { html = hljs.highlightAuto(code).value; } catch (e2) { html = esc(code); } }
  } else {
    html = esc(code);
  }
  const tpl = document.createElement("template");
  tpl.innerHTML = html;
  tpl.content.querySelectorAll("span").forEach((s) => {
    const cls = [...s.classList].map((c) => c.replace(/^hljs-/, ""));
    const color = cls.map((c) => HLJS_COLORS[c]).find(Boolean);
    const style = [];
    if (color) style.push(`color:${color}`);
    if (cls.includes("comment") || cls.includes("quote")) style.push("font-style:italic");
    if (style.length) s.setAttribute("style", style.join(";") + ";");
  });
  const walker = document.createTreeWalker(tpl.content, NodeFilter.SHOW_TEXT);
  const nodes = [];
  // 空格和换行交给 codeToWechatHtml 处理（微信只认 &nbsp; 和 <br>）
  return tpl.innerHTML;
}

// ---------------------------------------------------------------- 渲染
function fillTokens(root, tokens) {
  const re = /@@WXTOK(\d+)@@/;
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const nodes = [];
  while (walker.nextNode()) nodes.push(walker.currentNode);
  nodes.forEach((node) => {
    let text = node.nodeValue;
    if (!re.test(text)) return;
    const frag = document.createDocumentFragment();
    while (text.length) {
      const m = text.match(re);
      if (!m) { frag.appendChild(document.createTextNode(text)); break; }
      if (m.index > 0) frag.appendChild(document.createTextNode(text.slice(0, m.index)));
      const idx = Number(m[1]);
      frag.appendChild(tokens[idx] ? mathNode(tokens[idx]) : document.createTextNode(""));
      text = text.slice(m.index + m[0].length);
    }
    node.parentNode.replaceChild(frag, node);
  });
}

function decorateHeading(h, t, n) {
  const level = Number(h.tagName[1]);
  if (level === 1) { h.setAttribute("style", t.h1); return; }
  if (level === 2) { h.setAttribute("style", t.h2); return; }
  h.setAttribute("style", t.h3);
}

function decorateArticle(root, t) {
  const border = "1px solid #e6e2dc";
  const cell = `border:${border};padding:8px 10px;vertical-align:top;font-size:${t.tableSize};line-height:1.65;color:${t.color};text-align:left;word-break:break-word;`;
  const headCell = cell + `font-weight:700;color:${t.heading};background:#f7f6f3;`;
  let h2n = 0;
  root.querySelectorAll("h1,h2,h3,h4").forEach((h) => {
    if (h.tagName === "H2") h2n += 1;
    decorateHeading(h, t, h2n);
  });
  root.querySelectorAll("p").forEach((p, i) => p.setAttribute("style", i === 0 ? t.pFirst : t.p));
  root.querySelectorAll("blockquote").forEach((b) => b.setAttribute("style", t.quote));
  root.querySelectorAll("ul").forEach((u) => u.setAttribute("style", t.list + "list-style:disc;"));
  root.querySelectorAll("ol").forEach((o) => o.setAttribute("style", t.list + "list-style:decimal;"));
  root.querySelectorAll("li").forEach((li) => li.setAttribute("style", t.li));
  root.querySelectorAll("a").forEach((a) => {
    a.setAttribute("style", t.a);
    // 公众号正文里的外链会被去掉（点不开，颜色也丢），换成带样式的 span 保住颜色
    const href = a.getAttribute("href") || "";
    if (href && !/^https?:\/\/mp\.weixin\.qq\.com/.test(href)) {
      const span = document.createElement("span");
      span.setAttribute("style", t.a);
      while (a.firstChild) span.appendChild(a.firstChild);
      a.replaceWith(span);
    }
  });
  root.querySelectorAll("strong").forEach((s) => s.setAttribute("style", t.strong));
  root.querySelectorAll("em").forEach((e) => e.setAttribute("style", "font-style:italic;"));
  root.querySelectorAll("code").forEach((c) => {
    if (!c.closest("pre")) c.setAttribute("style", t.code);
  });
  root.querySelectorAll("pre").forEach((pre) => {
    const c = pre.querySelector("code");
    const lang = (c && c.className.match(/language-([\w+#.-]+)/) || [])[1] || "";
    const body = highlightCode(c ? c.textContent : pre.textContent, lang);
    const tpl = document.createElement("template");
    tpl.innerHTML = `<section data-ignore-width="" class="wx-code" style="${t.pre}">${codeToWechatPre(body)}</section>`;
    pre.replaceWith(tpl.content.firstElementChild);
  });
  root.querySelectorAll("hr").forEach((hr) => {
    const sec = document.createElement("section");
    sec.setAttribute("style", "margin:22px 0;border-top:1px solid #e6e6e6;text-align:left;");
    hr.replaceWith(sec);
  });
  root.querySelectorAll("table").forEach((table) => {
    table.setAttribute("border", "1");
    table.setAttribute("cellspacing", "0");
    table.setAttribute("cellpadding", "8");
    table.setAttribute("style", `width:100%;max-width:100%;margin:16px 0;border-collapse:collapse;border-spacing:0;border:${border};font-size:${t.tableSize};line-height:1.65;color:${t.color};text-align:left;table-layout:fixed;`);
    table.querySelectorAll("th").forEach((th) => {
      const align = ["left", "center", "right"].includes(th.style.textAlign) ? th.style.textAlign : "left";
      th.setAttribute("style", headCell + `text-align:${align};`);
    });
    table.querySelectorAll("td").forEach((td) => td.setAttribute("style", cell));
    // 不套 overflow 容器：微信会把这种空壳 section 渲染成上下各一大段空白

  });
  root.querySelectorAll("img").forEach((img) => {
    const w = img.dataset.w;
    img.setAttribute("style", img.classList.contains("wx-code-img")
      ? "display:block;width:100%;max-width:100%;height:auto;margin:16px 0;border-radius:8px;"
      : "max-width:100%;height:auto;");
    if (w && !img.getAttribute("data-w")) img.setAttribute("data-w", String(w));
  });
  // 「阅读原文」四个字标蓝（不挂链接，纯视觉）
  (function paintOrigin() {
    const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    const list = [];
    while (w.nextNode()) list.push(w.currentNode);
    list.forEach((n) => {
      if (!n.nodeValue.includes("阅读原文")) return;
      if (n.parentElement.closest("pre, code, .wx-code, a")) return;
      const parts = n.nodeValue.split("阅读原文");
      const frag = document.createDocumentFragment();
      parts.forEach((p, i) => {
        if (i) {
          const s = document.createElement("span");
          s.setAttribute("style", "color:#576b95;");
          s.textContent = "阅读原文";
          frag.appendChild(s);
        }
        if (p) frag.appendChild(document.createTextNode(p));
      });
      n.parentNode.replaceChild(frag, n);
    });
  })();
  // 去掉块之间的纯空白文本节点：微信有时会把换行/缩进当成空行
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const blanks = [];
  while (walker.nextNode()) {
    const n = walker.currentNode;
    if (n.nodeValue && !n.nodeValue.trim() && !n.parentElement.closest("pre, code, .wx-code")) blanks.push(n);
  }
  blanks.forEach((n) => n.remove());
}

async function renderWechat(md, themeId, footer) {
  const t = wxThemeById(themeId);
  await Promise.all([loadMathJax(), loadHljs()]);
  const tokens = [];
  const parts = String(md || "").split(/(```[\s\S]*?```)/g);
  const text = parts.map((part, i) => {
    if (i % 2 === 1) return part;
    return part
      .replace(/\$\$([\s\S]+?)\$\$/g, (_, x) => { tokens.push({ tex: x, display: true }); return `@@WXTOK${tokens.length - 1}@@`; })
      .replace(/\$([^$\n]+?)\$/g, (_, x) => { tokens.push({ tex: x, display: false }); return `@@WXTOK${tokens.length - 1}@@`; });
  }).join("");
  const wrap = document.createElement("div");
  wrap.className = "wx-article";
  wrap.setAttribute("style", t.text + "word-wrap:break-word;overflow-wrap:break-word;");
  const renderer = new marked.Renderer();
  renderer.html = (h) => esc(typeof h === "string" ? h : h.text || "");
  wrap.innerHTML = marked.parse(text, { renderer, gfm: true, breaks: false });
  fillTokens(wrap, tokens);
  decorateArticle(wrap, t);
  if (footer) appendFooter(wrap, t, footer);
  return wrap;
}

// 文末：PC 端超链接 + 手机端小程序卡片（微信只保留公众号文章链接，外链一般会退化成蓝色文字）
function appendFooter(wrap, t, cfg) {
  const box = document.createElement("section");
  box.setAttribute("style", "margin:26px 0 0;padding:14px 0 0;border-top:1px solid #e6e6e6;");
  const line = (label, node) => {
    const p = document.createElement("p");
    p.setAttribute("style", t.p);
    const b = document.createElement("strong");
    b.setAttribute("style", "font-weight:bold;color:#000000;");
    b.textContent = (cfg && cfg.link_label) || label;
    p.appendChild(b);
    p.appendChild(node);
    return p;
  };
  const pc = document.createElement("span");
  if (cfg.pc_url) {
    // 微信会把外链 <a> 去掉、颜色一起丢，这里直接用带样式的 span（反正也点不开）
    const a = document.createElement("span");
    a.textContent = cfg.pc_text || cfg.pc_url;
    a.setAttribute("style", "color:#0b57d0;text-decoration:underline;");
    pc.appendChild(a);
  } else {
    pc.textContent = cfg.pc_text || "CodeFun2000.com";
  }
  box.appendChild(line("PC端刷题：", pc));
  wrap.appendChild(box);
}
