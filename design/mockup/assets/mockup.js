/* ==========================================================================
   Gamas — "The Study Shelf" design mockup
   A shelf of study packs. One pack is pulled out of the row and turned in 3D
   so its booklet cover faces the reader; clicking it opens the booklet.
   Motion engine: one requestAnimationFrame loop + the Web Animations API.
   ========================================================================== */
(() => {
  "use strict";

  /* ---------------------------------------------------------------- data -- */

  const SUBJECTS = [
    { id: "all", fa: "همه", en: "All" },
    { id: "bio", fa: "زیست‌شناسی", en: "Biology" },
    { id: "chem", fa: "شیمی", en: "Chemistry" },
    { id: "phys", fa: "فیزیک", en: "Physics" },
    { id: "math", fa: "ریاضی", en: "Math" },
    { id: "lit", fa: "ادبیات", en: "Literature" },
  ];

  const SPINES = {
    paper: { bg: "#e9dfd0", ink: "#1a0e08" },
    bone: { bg: "#ddcdb7", ink: "#1a0e08" },
    grey: { bg: "#c9bcae", ink: "#1a0e08" },
    ink: { bg: "#1a0e08", ink: "#f6f0e7" },
    accent: { bg: "#b8400c", ink: "#fff6f0" },
  };

  const ITEMS = [
    {
      id: "blood",
      subject: "bio",
      emblem: "heart",
      spine: "paper",
      pages: 42,
      questions: 18,
      source: { fa: "ویدیوی کلاس", en: "class recording" },
      title: { fa: "گردش خون و فشار خون", en: "Blood circulation" },
      lines: {
        fa: ["گردش خون و", "فشار خون"],
        en: ["Blood", "circulation"],
      },
      desc: {
        fa: "دو جلسهٔ ویدیویی درس گردش خون با ۴۲ اسلاید و نمودارهای فشار؛ هر گزارهٔ جزوه به شمارهٔ اسلاید خودش ارجاع می‌دهد.",
        en: "Two recorded lectures on circulation with 42 slides and pressure curves; every claim in the booklet cites its own slide.",
      },
    },
    {
      id: "bond",
      subject: "chem",
      emblem: "network",
      spine: "ink",
      pages: 36,
      questions: 15,
      source: { fa: "فایل PDF", en: "PDF file" },
      title: { fa: "پیوند شیمیایی و ساختار مولکول", en: "Chemical bonding" },
      lines: {
        fa: ["پیوند شیمیایی و", "ساختار مولکول"],
        en: ["Chemical bonding", "and structure"],
      },
      desc: {
        fa: "اسلایدهای درس پیوند شیمیایی، از پیوند یونی تا ساختار هیبرید؛ با شکل‌هایی که در متن توضیح داده شده‌اند.",
        en: "Lecture slides from ionic bonds to hybridisation, with every diagram described in the running text.",
      },
    },
    {
      id: "kinetics",
      subject: "phys",
      emblem: "cross",
      spine: "grey",
      pages: 28,
      questions: 12,
      source: { fa: "اسلاید", en: "slides" },
      title: { fa: "حرکت‌شناسی و دینامیک", en: "Kinematics and dynamics" },
      lines: {
        fa: ["حرکت‌شناسی و", "دینامیک"],
        en: ["Kinematics and", "dynamics"],
      },
      desc: {
        fa: "یک ارائهٔ ۲۸ صفحه‌ای از کلاس فیزیک، با نمودار سرعت-زمان و حل‌های عددی مرحله‌به‌مرحله.",
        en: "A 28-slide class deck with speed–time graphs and worked numerical solutions, step by step.",
      },
    },
    {
      id: "functions",
      subject: "math",
      emblem: "chart",
      spine: "paper",
      pages: 31,
      questions: 14,
      source: { fa: "فایل PDF", en: "PDF file" },
      title: { fa: "توابع و نمودارها", en: "Functions and graphs" },
      lines: {
        fa: ["توابع و", "نمودارها"],
        en: ["Functions", "and graphs"],
      },
      desc: {
        fa: "جزوهٔ خودآموز توابع؛ دامنه، برد و نمودار هر تابع با مثال‌های حل‌شده در متن.",
        en: "A self-study booklet on functions: domain, range and the graph of each one, with worked examples.",
      },
    },
    {
      id: "poetics",
      subject: "lit",
      emblem: "book",
      spine: "paper",
      pages: 24,
      questions: 10,
      source: { fa: "اسلاید", en: "slides" },
      title: { fa: "آرایه‌های ادبی", en: "Figures of speech" },
      lines: {
        fa: ["آرایه‌های", "ادبی"],
        en: ["Figures of", "speech"],
      },
      desc: {
        fa: "هر آرایه با تعریف، نمونه و شمارهٔ اسلاید؛ همان چیزی که سر کلاس می‌نویسی، اینجا مرتب شده است.",
        en: "Each figure with its definition, an example and its slide number — the notes you take in class, tidied.",
      },
    },
    {
      id: "cell",
      subject: "bio",
      emblem: "leaf",
      spine: "bone",
      pages: 33,
      questions: 13,
      source: { fa: "ویدیوی کلاس", en: "class recording" },
      title: { fa: "تنفس سلولی و میتوکندری", en: "Cellular respiration" },
      lines: {
        fa: ["تنفس سلولی و", "میتوکندری"],
        en: ["Cellular", "respiration"],
      },
      desc: {
        fa: "مراحل گلیکولیز تا زنجیرهٔ انتقال الکترون، با جدول مواد اولیه و انرژی هر مرحله.",
        en: "From glycolysis to the electron transport chain, with a table of inputs and energy at every step.",
      },
    },
    {
      id: "thermo",
      subject: "chem",
      emblem: "flask",
      spine: "paper",
      pages: 27,
      questions: 11,
      source: { fa: "فایل PDF", en: "PDF file" },
      title: { fa: "ترموشیمی و تعادل", en: "Thermodynamics" },
      lines: {
        fa: ["ترموشیمی و", "تعادل"],
        en: ["Thermochemistry", "and equilibrium"],
      },
      desc: {
        fa: "آنتالپی واکنش‌ها، قانون هس و جابه‌جایی تعادل با مثال‌های محاسباتی از کتاب درس.",
        en: "Reaction enthalpies, Hess's law and equilibrium shifts with the worked numbers from the textbook.",
      },
    },
    {
      id: "waves",
      subject: "phys",
      emblem: "cross",
      spine: "paper",
      pages: 22,
      questions: 9,
      source: { fa: "اسلاید", en: "slides" },
      title: { fa: "نوسان و موج", en: "Oscillation and waves" },
      lines: {
        fa: ["نوسان و", "موج"],
        en: ["Oscillation", "and waves"],
      },
      desc: {
        fa: "نوسان ساده، موج مکانیکی و موج صوتی؛ با شکل‌هایی که در همان اسلاید توضیح داده شده‌اند.",
        en: "Simple harmonic motion, mechanical and sound waves, with the diagrams explained on the very same slide.",
      },
    },
    {
      id: "calculus",
      subject: "math",
      emblem: "chart",
      spine: "ink",
      pages: 38,
      questions: 16,
      source: { fa: "فایل PDF", en: "PDF file" },
      title: { fa: "حساب دیفرانسیل", en: "Differential calculus" },
      lines: {
        fa: ["حساب", "دیفرانسیل"],
        en: ["Differential", "calculus"],
      },
      desc: {
        fa: "مشتق، قاعدهٔ زنجیره و کاربرد در بهینه‌سازی؛ هر قاعده با یک تمرین حل‌شده همراه است.",
        en: "Derivatives, the chain rule and optimisation — every rule followed by one solved exercise.",
      },
    },
    {
      id: "prose",
      subject: "lit",
      emblem: "book",
      spine: "bone",
      pages: 21,
      questions: 9,
      source: { fa: "صدای درس", en: "lecture audio" },
      title: { fa: "نثر معاصر", en: "Modern prose" },
      lines: {
        fa: ["نثر", "معاصر"],
        en: ["Modern", "prose"],
      },
      desc: {
        fa: "یک جلسهٔ گفتاری دربارهٔ نثر دههٔ هفتاد؛ متن پیاده‌شده با زمان‌بندی هر بخش.",
        en: "One recorded lecture on seventies prose, transcribed with the timing of each passage.",
      },
    },
    {
      id: "genetics",
      subject: "bio",
      emblem: "network",
      spine: "paper",
      pages: 29,
      questions: 12,
      source: { fa: "ویدیوی کلاس", en: "class recording" },
      title: { fa: "ژنتیک و وراثت", en: "Genetics and heredity" },
      lines: {
        fa: ["ژنتیک و", "وراثت"],
        en: ["Genetics and", "heredity"],
      },
      desc: {
        fa: "میوز، ژنوتیپ و صفات وابسته؛ با جدول‌های تلاقی که مستقیم از جزوهٔ کلاس برداشته شده‌اند.",
        en: "Meiosis, genotypes and linked traits, with the crossing tables lifted straight from the class handout.",
      },
    },
    {
      id: "grammar",
      subject: "lit",
      emblem: "book",
      spine: "accent",
      pages: 18,
      questions: 8,
      source: { fa: "اسلاید", en: "slides" },
      title: { fa: "دستور زبان", en: "Grammar" },
      lines: {
        fa: ["دستور", "زبان"],
        en: ["Persian", "grammar"],
      },
      desc: {
        fa: "نهاد و گزاره، فعل‌های ساختی و نیم‌فاصله؛ با یک نمونهٔ جمله برای هر قاعده.",
        en: "Subject and predicate, auxiliary verbs and the ZWNJ rule — one example sentence for each.",
      },
    },
  ];

  const ECG_PATH =
    "M0 6 H70 l5 -5 4 9 4 -9 5 5 H140 l5 -5 4 9 4 -9 5 5 H210 l5 -5 4 9 4 -9 5 5 H280 l5 -5 4 9 4 -9 5 5 H350 l5 -5 4 9 4 -9 5 5 H420 l5 -5 4 9 4 -9 5 5 H480";

  const EMBLEM_DIR = "../../web/src/assets/emblems/";

  /* --------------------------------------------------------------- state -- */

  const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const finePointer = window.matchMedia("(pointer: fine)").matches;

  const el = {
    stage: document.getElementById("stage"),
    shelf: document.getElementById("shelf"),
    tabs: document.getElementById("tabs"),
    tabIndicator: document.getElementById("tabIndicator"),
    caption: document.getElementById("caption"),
    capTitle: document.getElementById("capTitle"),
    capSub: document.getElementById("capSub"),
    capMeta: document.getElementById("capMeta"),
    prev: document.getElementById("prevBtn"),
    next: document.getElementById("nextBtn"),
    play: document.getElementById("playBtn"),
    cursor: document.getElementById("cursor"),
    curLabel: document.getElementById("curLabel"),
    detail: document.getElementById("detail"),
    detailClose: document.getElementById("detailClose"),
    detailLabel: document.querySelector("#detailLabel span"),
    detailTitle: document.querySelector("#detailTitle span"),
    detailMeta: document.querySelector("#detailMeta span"),
    detailText: document.querySelector("#detailText span"),
    detailPoster: document.getElementById("detailPoster"),
    langToggle: document.getElementById("langToggle"),
  };

  let lang = "fa";
  let filter = "all";
  let list = ITEMS.slice();
  let tapes = [];
  let s = 0;
  let T = 0;
  let hoverIndex = -1;
  let dragging = false;
  let dragDistance = 0;
  let dragStart = 0;
  let dragOrigin = 0;
  let last = performance.now();
  let tiltX = 0;
  let tiltY = 0;
  let mx = -9999;
  let my = -9999;
  let pointerInside = false;
  let lastPointerMove = performance.now();
  let activeIndex = 0;
  let detailOpen = false;

  /* ---------------------------------------------------------------- i18n -- */

  const faDigits = (n) => String(n).replace(/\d/g, (d) => "۰۱۲۳۴۵۶۷۸۹"[d]);
  const num = (n) => (lang === "fa" ? faDigits(n) : String(n));
  const t = (obj) => obj[lang] ?? obj.fa;

  function applyLang(next) {
    lang = next;
    document.documentElement.lang = lang;
    document.documentElement.dir = lang === "fa" ? "rtl" : "ltr";
    document.title =
      lang === "fa" ? "گاماس — قفسهٔ مطالعه" : "Gamas — the study shelf";
    document.querySelectorAll("[data-fa]").forEach((node) => {
      const value = node.dataset[lang];
      if (value != null) node.textContent = value;
    });
    el.langToggle.textContent = lang === "fa" ? "EN" : "فا";
    el.curLabel.textContent = lang === "fa" ? "باز کن" : "OPEN";
    el.prev.setAttribute("aria-label", lang === "fa" ? "قبلی" : "Previous");
    el.next.setAttribute("aria-label", lang === "fa" ? "بعدی" : "Next");
    el.play.setAttribute("aria-label", lang === "fa" ? "باز کردن جزوه" : "Open the booklet");
    el.detailClose.setAttribute("aria-label", lang === "fa" ? "بستن" : "Close");
    buildTabs();
    buildShelf();
    setCaption(activeIndex, 1);
  }

  /* --------------------------------------------------------------- tabs -- */

  function buildTabs() {
    el.tabs.querySelectorAll(".tab").forEach((n) => n.remove());
    SUBJECTS.forEach((subject) => {
      const button = document.createElement("button");
      button.className = "tab";
      button.type = "button";
      button.role = "tab";
      button.dataset.subject = subject.id;
      button.textContent = t(subject);
      button.setAttribute("aria-selected", String(subject.id === filter));
      button.addEventListener("click", () => {
        filter = subject.id;
        el.tabs.querySelectorAll(".tab").forEach((n) => {
          n.setAttribute("aria-selected", String(n.dataset.subject === filter));
        });
        moveIndicator();
        list = filter === "all" ? ITEMS.slice() : ITEMS.filter((i) => i.subject === filter);
        const counter = document.getElementById("shelfCount");
        if (counter) counter.textContent = num(list.length);
        s = 0;
        T = 0;
        activeIndex = 0;
        buildShelf();
        setCaption(0, 1);
      });
      el.tabs.appendChild(button);
    });
    requestAnimationFrame(moveIndicator);
  }

  function moveIndicator() {
    const active = el.tabs.querySelector('.tab[aria-selected="true"]');
    if (!active) return;
    el.tabIndicator.style.left = `${active.offsetLeft}px`;
    el.tabIndicator.style.width = `${active.offsetWidth}px`;
    el.tabIndicator.style.height = `${active.offsetHeight}px`;
  }

  /* -------------------------------------------------------------- shelf -- */

  function spineHtml(item) {
    const style = SPINES[item.spine] ?? SPINES.paper;
    return `
      <div class="tape-face sp" style="--spine-bg:${style.bg};--spine-ink:${style.ink}">
        <span class="sp-subject">${t(subjectOf(item))}</span>
        <span class="sp-rule"></span>
        <span class="sp-title">${t(item.title)}</span>
        <span class="sp-rule"></span>
        <span class="sp-foot">GAMAS</span>
      </div>`;
  }

  function coverHtml(item) {
    const meta =
      lang === "fa"
        ? `${num(item.pages)} صفحه · ${num(item.questions)} پرسش`
        : `${item.pages} pages · ${item.questions} questions`;
    return `
      <div class="tape-face cv">
        <div class="cv-top"><span>${lang === "fa" ? "جزوهٔ منبع‌دار" : "sourced booklet"}</span><span class="mark">GAMAS</span></div>
        <span class="cv-emblem"><img src="${EMBLEM_DIR}${item.emblem}.webp" alt="" /></span>
        <span class="cv-title">${t(item.title)}</span>
        <span class="cv-meta">${meta}</span>
        <svg class="cv-ecg" viewBox="0 0 480 12" preserveAspectRatio="none" aria-hidden="true">
          <path d="${ECG_PATH}" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" vector-effect="non-scaling-stroke" />
        </svg>
      </div>`;
  }

  function subjectOf(item) {
    return SUBJECTS.find((x) => x.id === item.subject) ?? SUBJECTS[0];
  }

  function buildShelf() {
    el.stage.innerHTML = "";
    tapes = [];
    const copies = 3;
    const len = list.length;
    for (let copy = 0; copy < copies; copy += 1) {
      list.forEach((item, i) => {
        const tape = document.createElement("div");
        tape.className = "tape";
        tape.innerHTML = spineHtml(item) + coverHtml(item);
        tape.addEventListener("pointerenter", () => {
          hoverIndex = copy * len + i;
        });
        tape.addEventListener("pointerleave", () => {
          if (hoverIndex === copy * len + i) hoverIndex = -1;
        });
        tape.addEventListener("click", () => {
          if (dragDistance > 5) {
            dragDistance = 0;
            return;
          }
          const v = copy * len + i;
          const r = relativeIndex(v);
          if (Math.abs(r) < 0.5) openDetail();
          else T = Math.round(T + r);
        });
        el.stage.appendChild(tape);
        tapes.push({
          el: tape,
          sp: tape.querySelector(".sp"),
          cv: tape.querySelector(".cv"),
          v: copy * len + i,
        });
      });
    }
    measure();
  }

  function measure() {
    const probe = document.createElement("div");
    probe.style.cssText =
      "position:absolute;visibility:hidden;height:var(--H);width:0;pointer-events:none";
    el.stage.appendChild(probe);
    const H = Math.max(120, probe.getBoundingClientRect().height);
    probe.remove();
    const ws = H * 0.21;
    const d = H * (474 / 900);
    const gap = H * 0.04;
    el.stage.style.setProperty("--ws", `${ws}px`);
    el.stage.style.setProperty("--d", `${d}px`);
    el.stage.style.setProperty("--gap", `${gap}px`);
    return { H, ws, d, gap };
  }

  function relativeIndex(v) {
    const total = list.length * 3;
    let r = (v - s) % total;
    if (r < 0) r += total;
    if (r > total / 2) r -= total;
    return r;
  }

  function smoothstep(x) {
    const t = Math.min(1, Math.max(0, x));
    return t * t * (3 - 2 * t);
  }

  function stepB(r) {
    if (Math.abs(r) < 1) return (r + Math.sin(Math.PI * r) / Math.PI) / 2;
    return r > 0 ? 0.5 : -0.5;
  }

  function damp(current, target, lambda, dt) {
    return current + (target - current) * (1 - Math.exp(-lambda * dt));
  }

  function render(dt) {
    const { H, ws, d, gap } = measureCache;
    const shelfRect = el.shelf.getBoundingClientRect();
    const cx = shelfRect.left + shelfRect.width / 2;
    const half = window.innerWidth / 2 + 1.5 * d;

    let activeTape = null;

    for (const tape of tapes) {
      const r = relativeIndex(tape.v);
      const x = r * (ws + gap) + (d - ws + 1.6 * gap) * stepB(r);
      if (Math.abs(x) > half) {
        tape.el.style.visibility = "hidden";
        continue;
      }
      tape.el.style.visibility = "visible";

      const o = smoothstep(Math.max(0, 1 - Math.abs(r)));
      const lift = hoverIndex === tape.v && Math.abs(r) > 0.5 ? 1 : 0;
      const y = -o * 0.025 * H - lift * 0.045 * H;
      const z = o * 0.2 * H;
      const rotY = -90 * o + tiltY * o;
      const rotX = tiltX * o;
      const rotZ = -4.5 * o;

      tape.el.style.transform = `translate3d(${x.toFixed(2)}px, ${y.toFixed(2)}px, ${z.toFixed(2)}px) rotateZ(${rotZ}deg) rotateX(${rotX}deg) rotateY(${rotY}deg)`;
      tape.el.style.zIndex = String(Math.round(100 - Math.abs(r) * 4));
      tape.sp.style.setProperty("--shade", (o * 0.55).toFixed(3));
      tape.cv.style.setProperty("--shade", ((1 - o) * 0.5).toFixed(3));

      if (Math.abs(r) < 0.5 && !activeTape) activeTape = tape;
    }

    // The active tape: caption, tilt, play ring.
    const index = ((Math.round(s) % list.length) + list.length) % list.length;
    if (index !== activeIndex) {
      activeIndex = index;
      setCaption(index, T - s >= 0 ? 1 : -1);
    }

    const active = tapes.find((tape) => {
      const r = relativeIndex(tape.v);
      return Math.abs(r) < 0.5;
    });

    if (active) {
      const rect = active.cv.getBoundingClientRect();
      const onCover =
        pointerInside &&
        mx >= rect.left - rect.width * 0.18 &&
        mx <= rect.right + rect.width * 0.18 &&
        my >= rect.top - rect.height * 0.12 &&
        my <= rect.bottom + rect.height * 0.12;

      if (onCover) {
        tiltY = ((mx - (rect.left + rect.width / 2)) / (rect.width * 0.55)) * 9;
        tiltX = -((my - (rect.top + rect.height / 2)) / (rect.height * 0.55)) * 6;
      } else {
        tiltY = damp(tiltY, ((mx - window.innerWidth / 2) / window.innerWidth) * 5, 7, dt);
        tiltX = damp(tiltX, 0, 7, dt);
      }
      tiltY = Math.max(-9, Math.min(9, tiltY));
      tiltX = Math.max(-6, Math.min(6, tiltX));

      // Play ring on the open cover.
      const settled = smoothstep(Math.max(0, 1 - Math.abs(T - s) * 3));
      const shelfTop = shelfRect.top;
      const ringX = lang === "fa" ? rect.right - 28 : rect.left + 28;
      el.play.style.left = `${ringX - shelfRect.left}px`;
      el.play.style.top = `${rect.bottom - 30 - shelfTop}px`;
      el.play.style.opacity = String(settled);
      el.play.style.transform = `scale(${settled})`;
      el.play.style.pointerEvents = settled > 0.6 ? "auto" : "none";

      // Cursor state.
      if (finePointer) {
        const on = onCover;
        el.cursor.classList.toggle("on-open", on);
        el.cursor.classList.toggle("on-spine", !on && hoverIndex >= 0);
      }
    }
  }

  /* ------------------------------------------------------------ caption -- */

  function swapLine(node, text, dir) {
    const fresh = document.createElement("span");
    fresh.textContent = text;
    node.appendChild(fresh);
    const siblings = Array.from(node.querySelectorAll("span"));
    const leaving = siblings.slice(0, -1);
    const distance = reduceMotion ? 0 : 105;

    fresh.animate(
      [
        { transform: `translateY(${dir * distance}%)`, opacity: distance ? 1 : 1 },
        { transform: "translateY(0)", opacity: 1 },
      ],
      { duration: reduceMotion ? 1 : 650, easing: "cubic-bezier(.2,.8,.2,1)", fill: "both" }
    );

    leaving.forEach((node2, i) => {
      node2.animate(
        [
          { transform: "translateY(0)", opacity: 1 },
          { transform: `translateY(${-dir * distance}%)`, opacity: 1 },
        ],
        {
          duration: reduceMotion ? 1 : 650,
          easing: "cubic-bezier(.2,.8,.2,1)",
          fill: "both",
          delay: reduceMotion ? 0 : i * 40,
        }
      );
      setTimeout(() => node2.remove(), reduceMotion ? 0 : 700 + i * 40);
    });
  }

  function setCaption(index, dir) {
    const item = list[index];
    if (!item) return;
    const subject = subjectOf(item);
    swapLine(el.capTitle, t(item.title), dir);
    swapLine(el.capSub, t(subject), dir);
    const meta =
      lang === "fa"
        ? `${t(item.source)} · ${num(item.pages)} صفحه · ${num(item.questions)} پرسش`
        : `${t(item.source)} · ${item.pages} pages · ${item.questions} questions`;
    swapLine(el.capMeta, meta, dir);
  }

  /* ------------------------------------------------------------- detail -- */

  function posterSvg(item) {
    const lines = item.lines[lang] ?? item.lines.fa;
    const subject = subjectOf(item);
    const meta =
      lang === "fa"
        ? `${num(item.pages)} صفحه · ${num(item.questions)} پرسش`
        : `${item.pages} pages · ${item.questions} questions`;
    const titleSize = lines[0].length > 16 ? 34 : 42;
    const blots = [
      [150, 330, 0],
      [340, 600, 120],
      [250, 120, 220],
      [90, 760, 300],
      [400, 250, 360],
      [260, 860, 420],
      [230, 470, 180],
    ];
    return `
      <svg viewBox="0 0 474 900" role="img" aria-label="${t(item.title)}">
        <defs>
          <filter id="ragged" x="-30%" y="-30%" width="160%" height="160%">
            <feTurbulence type="fractalNoise" baseFrequency="0.011" numOctaves="3" seed="7" result="noise" />
            <feDisplacementMap in="SourceGraphic" in2="noise" scale="90" xChannelSelector="R" yChannelSelector="G" />
          </filter>
          <mask id="blotMask" maskUnits="userSpaceOnUse" x="-200" y="-200" width="874" height="1300">
            <g filter="url(#ragged)">
              ${blots
                .map(
                  ([cx, cy]) =>
                    `<circle class="blot" cx="${cx}" cy="${cy}" r="0" fill="#ffffff" data-delay="${
                      blots.find((b) => b[0] === cx && b[1] === cy)[2]
                    }" />`
                )
                .join("")}
            </g>
          </mask>
        </defs>
        <g mask="url(#blotMask)">
          <rect width="474" height="900" fill="#fffdf8" />
          <rect x="18" y="18" width="438" height="864" fill="none" stroke="#1a0e08" stroke-opacity=".12" />
          <text x="428" y="72" text-anchor="end" font-family="Vazirmatn Variable, sans-serif" font-size="15" font-weight="600" fill="#7d695c">${t(
            subject
          )}</text>
          <text x="46" y="72" font-family="Vazirmatn Variable, sans-serif" font-size="15" font-weight="700" letter-spacing="3" fill="#b8400c">GAMAS</text>
          <path d="M46 96 H428" stroke="#1a0e08" stroke-opacity=".14" />
          <image href="${EMBLEM_DIR}${item.emblem}.webp" x="122" y="180" width="230" height="230" />
          <text x="237" y="500" text-anchor="middle" font-family="Lalezar, Vazirmatn Variable, sans-serif" font-size="${titleSize}" fill="#1a0e08">
            ${lines.map((line, i) => `<tspan x="237" dy="${i === 0 ? 0 : titleSize * 1.28}">${line}</tspan>`).join("")}
          </text>
          <path d="M46 620 H428" stroke="#1a0e08" stroke-opacity=".14" />
          <text x="237" y="668" text-anchor="middle" font-family="Vazirmatn Variable, sans-serif" font-size="19" fill="#5c4a40">${meta}</text>
          <text x="237" y="706" text-anchor="middle" font-family="Vazirmatn Variable, sans-serif" font-size="17" fill="#7d695c">${t(
            item.source
          )}</text>
          <svg x="46" y="820" width="382" height="12" viewBox="0 0 480 12" preserveAspectRatio="none">
            <path d="${ECG_PATH}" fill="none" stroke="#b8400c" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" vector-effect="non-scaling-stroke" />
          </svg>
        </g>
      </svg>`;
  }

  function openDetail() {
    const item = list[activeIndex];
    if (!item || detailOpen) return;
    detailOpen = true;

    const active = tapes.find((tape) => Math.abs(relativeIndex(tape.v)) < 0.5);
    const rect = active ? active.cv.getBoundingClientRect() : null;

    el.detailLabel.textContent = t(subjectOf(item));
    el.detailTitle.textContent = t(item.title);
    el.detailMeta.textContent =
      lang === "fa"
        ? `${t(item.source)} · ${num(item.pages)} صفحه · ${num(item.questions)} پرسش مرور`
        : `${t(item.source)} · ${item.pages} pages · ${item.questions} review questions`;
    el.detailText.textContent = t(item.desc);
    el.detailPoster.innerHTML = posterSvg(item);

    el.detail.setAttribute("aria-hidden", "false");
    el.detail.classList.remove("open");
    void el.detail.offsetWidth;
    el.detail.classList.add("open");
    el.detail.style.visibility = "visible";

    const lines = el.detail.querySelectorAll(".rise");
    lines.forEach((line, i) => {
      const span = line.firstElementChild;
      span.style.animationDelay = `${reduceMotion ? 0 : 620 + i * 75}ms`;
    });

    if (rect) {
      const pad = 8;
      const inset = `${Math.max(0, rect.top - pad)}px ${Math.max(
        0,
        window.innerWidth - rect.right - pad
      )}px ${Math.max(0, window.innerHeight - rect.bottom - pad)}px ${Math.max(
        0,
        rect.left - pad
      )}px`;
      el.detail.style.transformOrigin = `${rect.left + rect.width / 2}px ${
        rect.top + rect.height / 2
      }px`;
      el.detail.animate(
        [
          { clipPath: `inset(${inset} round 3px)`, transform: "rotate(-4.5deg)" },
          { clipPath: "inset(0px 0px 0px 0px round 0px)", transform: "rotate(0deg)" },
        ],
        { duration: reduceMotion ? 1 : 1050, easing: "cubic-bezier(.76,0,.18,1)", fill: "both" }
      );
    }

    growBlots();
    el.detailClose.focus();
  }

  function growBlots() {
    const blots = el.detailPoster.querySelectorAll(".blot");
    if (!blots.length) return;
    if (reduceMotion) {
      blots.forEach((b) => b.setAttribute("r", "720"));
      return;
    }
    const start = performance.now();
    const tick = (now) => {
      let done = true;
      blots.forEach((b) => {
        const delay = Number(b.dataset.delay || 0);
        const p = Math.min(1, Math.max(0, (now - start - delay) / 1250));
        if (p < 1) done = false;
        const eased = 1 - Math.pow(1 - p, 3);
        b.setAttribute("r", String(eased * 720));
      });
      if (!done) requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  }

  function closeDetail() {
    if (!detailOpen) return;
    detailOpen = false;
    const animations = el.detail.getAnimations();
    const finish = () => {
      el.detail.setAttribute("aria-hidden", "true");
      el.detail.classList.remove("open");
      el.detail.style.visibility = "hidden";
    };
    if (!animations.length || reduceMotion) {
      finish();
      return;
    }
    const rect = (() => {
      const active = tapes.find((tape) => Math.abs(relativeIndex(tape.v)) < 0.5);
      return active ? active.cv.getBoundingClientRect() : null;
    })();
    if (rect) {
      const pad = 8;
      const inset = `${Math.max(0, rect.top - pad)}px ${Math.max(
        0,
        window.innerWidth - rect.right - pad
      )}px ${Math.max(0, window.innerHeight - rect.bottom - pad)}px ${Math.max(
        0,
        rect.left - pad
      )}px`;
      const animation = el.detail.animate(
        [
          { clipPath: "inset(0px 0px 0px 0px round 0px)", transform: "rotate(0deg)" },
          { clipPath: `inset(${inset} round 3px)`, transform: "rotate(-4.5deg)" },
        ],
        { duration: 850, easing: "cubic-bezier(.76,0,.18,1)", fill: "both" }
      );
      animation.onfinish = finish;
    } else {
      finish();
    }
  }

  /* ------------------------------------------------------------- inputs -- */

  function step(direction) {
    T = Math.round(T) + direction;
  }

  el.prev.addEventListener("click", () => step(lang === "fa" ? 1 : -1));
  el.next.addEventListener("click", () => step(lang === "fa" ? -1 : 1));
  el.play.addEventListener("click", (event) => {
    event.stopPropagation();
    openDetail();
  });
  el.detailClose.addEventListener("click", closeDetail);
  el.langToggle.addEventListener("click", () => applyLang(lang === "fa" ? "en" : "fa"));

  el.shelf.addEventListener(
    "wheel",
    (event) => {
      if (Math.abs(event.deltaX) <= Math.abs(event.deltaY)) return;
      event.preventDefault();
      T += (event.deltaX / (measureCache.ws + measureCache.gap)) * 0.9;
      lastPointerMove = performance.now();
    },
    { passive: false }
  );

  el.shelf.addEventListener("pointerdown", (event) => {
    dragging = false;
    dragDistance = 0;
    dragStart = event.clientX;
    dragOrigin = T;
  });

  el.shelf.addEventListener("pointermove", (event) => {
    const dx = event.clientX - dragStart;
    if (!dragging && Math.abs(dx) > 5) {
      dragging = true;
      try {
        el.shelf.setPointerCapture(event.pointerId);
      } catch {
        /* capture is a nicety, not a requirement */
      }
    }
    if (dragging) {
      dragDistance = dx;
      T = dragOrigin - dx / (measureCache.ws + measureCache.gap);
    }
  });

  el.shelf.addEventListener("pointerup", (event) => {
    if (dragging) {
      T = Math.round(T);
      dragging = false;
      try {
        el.shelf.releasePointerCapture(event.pointerId);
      } catch {
        /* already released */
      }
    }
  });

  window.addEventListener("pointermove", (event) => {
    mx = event.clientX;
    my = event.clientY;
    pointerInside = true;
    lastPointerMove = performance.now();
    if (finePointer) {
      el.cursor.style.transform = `translate3d(${mx}px, ${my}px, 0)`;
    }
  });

  document.addEventListener("pointerleave", () => {
    pointerInside = false;
  });

  window.addEventListener("blur", () => {
    pointerInside = false;
  });

  document.querySelectorAll("a, button").forEach((node) => {
    node.addEventListener("pointerenter", () => {
      if (finePointer) {
        el.cursor.classList.add("on-btn");
        el.cursor.classList.remove("on-open", "on-spine");
      }
    });
    node.addEventListener("pointerleave", () => {
      if (finePointer) el.cursor.classList.remove("on-btn");
    });
  });

  window.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      closeDetail();
      return;
    }
    if (detailOpen) return;
    if (event.key === "ArrowLeft") step(lang === "fa" ? 1 : -1);
    if (event.key === "ArrowRight") step(lang === "fa" ? -1 : 1);
    if (event.key === "Enter") openDetail();
  });

  window.addEventListener("resize", () => {
    measureCache = measure();
    moveIndicator();
  });

  /* ---------------------------------------------------------------- loop -- */

  let measureCache = measure();

  function frame(now) {
    const dt = Math.min(0.05, (now - last) / 1000);
    last = now;

    const k = reduceMotion ? 1 : dragging ? 18 : 5.2;
    s += (T - s) * (1 - Math.exp(-k * dt));
    if (Math.abs(T - s) < 1e-4) s = T;

    // Idle sweep: after a few seconds without pointer movement a virtual
    // cursor drifts along the row so the shelf keeps breathing.
    if (!reduceMotion && finePointer && now - lastPointerMove > 4000) {
      const u = (Math.sin(now * 0.00045) + 1) / 2;
      hoverIndex = Math.round(u * (list.length * 3 - 1));
    }

    render(dt);
    requestAnimationFrame(frame);
  }

  /* --------------------------------------------------------------- boot -- */

  applyLang("fa");
  requestAnimationFrame(frame);
})();
