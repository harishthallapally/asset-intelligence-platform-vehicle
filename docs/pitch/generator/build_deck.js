const pptxgen = require('pptxgenjs');
const path = require('path');

const ICON_DIR = path.join(__dirname, 'icons');
const icon = (name, color) => path.join(ICON_DIR, `${name}_${color}.png`);
const ASSET_DIR = path.join(__dirname, 'assets');
const LOGO_CC = path.join(ASSET_DIR, 'circumcircle-logo.png');   // 312 x 107   (2.916:1)
const LOGO_SM = path.join(ASSET_DIR, 'sunmobility-logo.png');    // 3222 x 1046 (3.081:1)

// ---- Palette ----------------------------------------------------------
// Lifted from the circumcircle.in design tokens (:root in style.css) so the
// deck and the website read as one identity.
//   --brand #38160d espresso · --beige #dfc3b8 · --cream-2 #fbf8f6
//   --ink #2a1610 · --muted #6b5750 · --accent #d99a2b · --accent-2 #c56a3e
// Variable names are the original layout slots; only the values changed.
const NAVY = '38160D';       // espresso — dominant dark background
const NAVY_MID = '4A2015';   // brand-700 — cards sitting on the dark background
const TEAL = 'C56A3E';       // terracotta — primary accent on light backgrounds
const AMBER = 'D99A2B';      // warm amber — accent on dark backgrounds / risk cues
const RED = 'B3341F';        // critical (kept warm so it stays inside the family)
const WHITE = 'FFFFFF';
const OFFWHITE = 'FBF8F6';   // --cream-2
const CREAM = 'F4F2F2';      // --cream
const BEIGE = 'DFC3B8';      // --beige
const SLATE = '6B5750';      // --muted
const SLATE_DARK = '4E3A33';
const TEXT_DARK = '2A1610';  // --ink
const BORDER = 'E8DCD6';     // rgba(56,22,13,.1) flattened onto white
const GREEN = '4F7C4A';      // muted olive — "healthy / online"

// circumcircle.in sets `* { font-family: "Montserrat" }`, so the deck uses it
// throughout rather than the previous serif/sans pairing.
const FONT_HEAD = 'Montserrat';
const FONT_BODY = 'Montserrat';

const pres = new pptxgen();
pres.layout = 'LAYOUT_WIDE'; // 13.333 x 7.5
const PW = 13.333, PH = 7.5;

// ---- Helpers ------------------------------------------------------------

function freshShadow(opts) {
  return Object.assign({ type: 'outer', color: '38160D', opacity: 0.18, blur: 8, offset: 3, angle: 90 }, opts || {});
}

function addPageNum(slide, n, dark) {
  slide.addText(String(n).padStart(2, '0'), {
    x: PW - 0.85, y: PH - 0.5, w: 0.6, h: 0.3,
    fontFace: FONT_BODY, fontSize: 10, color: dark ? 'B79C92' : 'A89189',
    align: 'right', margin: 0,
  });
  slide.addText('CIRCUMCIRCLE INNOVATIONS', {
    x: 0.6, y: PH - 0.5, w: 4, h: 0.3,
    fontFace: FONT_BODY, fontSize: 8.5, color: dark ? '8A6E63' : 'C7B4AC',
    charSpacing: 1.5, margin: 0,
  });
}

function addIconBadge(slide, name, x, y, d, circleColor, iconColor) {
  slide.addShape(pres.ShapeType.ellipse, {
    x, y, w: d, h: d, fill: { color: circleColor }, line: { type: 'none' },
  });
  const pad = d * 0.24;
  slide.addImage({ path: icon(name, iconColor || 'white'), x: x + pad, y: y + pad, w: d - 2 * pad, h: d - 2 * pad });
}

// Both brand logos are dark artwork on transparency, so on the espresso
// backgrounds they need a light plate behind them to stay legible.
const CC_RATIO = 312 / 107;    // circumcircle wordmark
const SM_RATIO = 3222 / 1046;  // SUN Mobility lockup
const PLATE_PAD = 0.19;

function plateWidth(ratio, plateH, pad) {
  const p = pad === undefined ? PLATE_PAD : pad;
  return (plateH - 2 * p) * ratio + 2 * (p + 0.03);
}

function logoPlate(slide, imgPath, ratio, x, y, plateH, pad) {
  const p = pad === undefined ? PLATE_PAD : pad;
  const imgH = plateH - 2 * p;
  const imgW = imgH * ratio;
  slide.addShape(pres.ShapeType.roundRect, {
    x, y, w: imgW + 2 * (p + 0.03), h: plateH, rectRadius: 0.08,
    fill: { color: OFFWHITE }, line: { type: 'none' },
  });
  slide.addImage({ path: imgPath, x: x + p + 0.03, y: y + p, w: imgW, h: imgH });
}

// Draws a "browser window" chrome frame; returns the inner content box.
function addBrowserFrame(slide, x, y, w, h, urlLabel) {
  slide.addShape(pres.ShapeType.roundRect, {
    x, y, w, h, rectRadius: 0.07,
    fill: { color: WHITE }, line: { color: BORDER, width: 1 },
    shadow: freshShadow({ opacity: 0.22, blur: 10, offset: 4 }),
  });
  const barH = 0.36;
  slide.addShape(pres.ShapeType.roundRect, {
    x, y, w, h: barH * 1.4, rectRadius: 0.07,
    fill: { color: 'F0E8E4' }, line: { type: 'none' },
  });
  slide.addShape(pres.ShapeType.rect, { x, y: y + barH * 0.55, w, h: barH * 0.85, fill: { color: 'F0E8E4' }, line: { type: 'none' } });
  const dotColors = ['FF5F56', 'FFBD2E', '27C93F'];
  dotColors.forEach((c, i) => {
    slide.addShape(pres.ShapeType.ellipse, { x: x + 0.18 + i * 0.2, y: y + barH / 2 - 0.05, w: 0.1, h: 0.1, fill: { color: c }, line: { type: 'none' } });
  });
  slide.addShape(pres.ShapeType.roundRect, {
    x: x + 0.95, y: y + 0.065, w: 3.6, h: barH - 0.13, rectRadius: 0.04,
    fill: { color: WHITE }, line: { color: BORDER, width: 0.75 },
  });
  slide.addText(urlLabel, {
    x: x + 1.02, y: y + 0.065, w: 3.5, h: barH - 0.13,
    fontFace: FONT_BODY, fontSize: 8.5, color: SLATE, valign: 'middle', margin: 0,
  });
  // cy+ch is held constant so anything anchored to the frame's bottom (the map
  // legend) stays put while the top gains breathing room under the chrome bar.
  return { cx: x + 0.3, cy: y + barH + 0.26, cw: w - 0.6, ch: h - barH - 0.46 };
}

function kpiCard(slide, x, y, w, h, value, label, sub, accentColor) {
  slide.addShape(pres.ShapeType.roundRect, {
    x, y, w, h, rectRadius: 0.06, fill: { color: OFFWHITE }, line: { color: BORDER, width: 1 },
  });
  slide.addShape(pres.ShapeType.rect, { x, y, w: 0.06, h, fill: { color: accentColor }, line: { type: 'none' } });
  slide.addText(value, { x: x + 0.2, y: y + 0.1, w: w - 0.4, h: h * 0.5, fontFace: FONT_HEAD, bold: true, fontSize: 26, color: TEXT_DARK, margin: 0, valign: 'bottom' });
  slide.addText(label, { x: x + 0.2, y: y + h * 0.58, w: w - 0.4, h: h * 0.22, fontFace: FONT_BODY, bold: true, fontSize: 11.5, color: SLATE_DARK, margin: 0 });
  if (sub) slide.addText(sub, { x: x + 0.2, y: y + h * 0.78, w: w - 0.4, h: h * 0.2, fontFace: FONT_BODY, fontSize: 9.5, color: SLATE, margin: 0 });
}

function sectionKicker(slide, text, x, y, color) {
  slide.addText(text.toUpperCase(), {
    x, y, w: 6, h: 0.35, fontFace: FONT_BODY, bold: true, fontSize: 12,
    color: color || TEAL, charSpacing: 2, margin: 0,
  });
}

// ==========================================================================
// SLIDE 1 — Cover
// ==========================================================================
{
  const s = pres.addSlide();
  s.background = { color: NAVY };
  s.addShape(pres.ShapeType.ellipse, { x: 10.6, y: -2.2, w: 6.5, h: 6.5, fill: { color: NAVY_MID }, line: { type: 'none' } });
  s.addShape(pres.ShapeType.ellipse, { x: -2.4, y: 4.6, w: 5.4, h: 5.4, fill: { color: NAVY_MID }, line: { type: 'none' } });

  logoPlate(s, LOGO_CC, CC_RATIO, 0.85, 0.6, 0.95);

  s.addText('AI ASSET INTELLIGENCE PLATFORM  ·  PHASE 1 POC', {
    x: 0.9, y: 2.55, w: 11.5, h: 0.4, fontFace: FONT_BODY, bold: true, fontSize: 13,
    color: AMBER, charSpacing: 2.5, margin: 0,
  });
  s.addText('Predictive Intelligence for Every Swap Station', {
    x: 0.85, y: 2.95, w: 11.6, h: 1.7, fontFace: FONT_HEAD, bold: true, fontSize: 44,
    color: WHITE, margin: 0, lineSpacing: 48,
  });
  s.addText('From reactive monitoring to predictive, explainable action — a working platform built for SUN Mobility’s field operations team.', {
    x: 0.9, y: 4.55, w: 9.8, h: 0.8, fontFace: FONT_BODY, fontSize: 16, color: 'DFC3B8', margin: 0, lineSpacing: 22,
  });

  s.addShape(pres.ShapeType.line, { x: 0.9, y: 6.2, w: 11.5, h: 0, line: { color: '5C2C1C', width: 1 } });
  s.addText('Prepared for', { x: 0.9, y: 6.32, w: 3, h: 0.28, fontFace: FONT_BODY, fontSize: 10, color: 'A98C80', margin: 0 });
  logoPlate(s, LOGO_SM, SM_RATIO, 0.9, 6.6, 0.6, 0.13);
  s.addText('Field Operations Team', { x: 2.5, y: 6.6, w: 5, h: 0.6, fontFace: FONT_BODY, bold: true, fontSize: 14, color: WHITE, valign: 'middle', margin: 0 });
  s.addText('Presented by', { x: 8.3, y: 6.32, w: 4, h: 0.28, fontFace: FONT_BODY, fontSize: 10, color: 'A98C80', margin: 0, align: 'right' });
  s.addText('Circumcircle Innovations Pvt. Ltd.', { x: 6.3, y: 6.6, w: 6, h: 0.6, fontFace: FONT_BODY, bold: true, fontSize: 14, color: WHITE, valign: 'middle', margin: 0, align: 'right' });
}

// ==========================================================================
// SLIDE 2 — Agenda
// ==========================================================================
{
  const s = pres.addSlide();
  s.background = { color: WHITE };
  sectionKicker(s, 'Agenda', 0.9, 0.55, TEAL);
  s.addText('What We’ll Cover', { x: 0.85, y: 0.85, w: 10, h: 0.8, fontFace: FONT_HEAD, bold: true, fontSize: 36, color: TEXT_DARK, margin: 0 });

  const items = [
    ['LuTriangleAlert', 'The Challenge', 'Why field operations need to move beyond reactive monitoring'],
    ['LuTrendingUp', 'Our Approach', 'Reactive → Proactive → Predictive → Recommended Action'],
    ['LuWorkflow', 'How It Works', 'One intelligence pipeline across stations, chargers and batteries'],
    ['LuLayoutDashboard', 'Live Product Walkthrough', 'Every screen, live on real infrastructure today'],
    ['LuCircleCheck', 'What We’ve Delivered', 'Mapped against the Phase 1 requirement document'],
    ['LuGauge', 'Business Impact', 'What field operations gains — and what it saves, in numbers'],
    ['LuRocket', 'Roadmap & Next Steps', 'Getting from POC to a production rollout'],
  ];
  const startY = 2.05, rowH = 0.72;
  items.forEach((it, i) => {
    const y = startY + i * rowH;
    s.addText(String(i + 1).padStart(2, '0'), { x: 0.9, y, w: 0.7, h: rowH - 0.1, fontFace: FONT_HEAD, bold: true, fontSize: 20, color: BORDER, margin: 0, valign: 'middle' });
    addIconBadge(s, it[0], 1.65, y + 0.06, 0.5, i % 2 === 0 ? NAVY : TEAL, 'white');
    s.addText(it[1], { x: 2.4, y, w: 4.4, h: rowH - 0.1, fontFace: FONT_BODY, bold: true, fontSize: 15, color: TEXT_DARK, valign: 'middle', margin: 0 });
    s.addText(it[2], { x: 6.9, y, w: 5.7, h: rowH - 0.1, fontFace: FONT_BODY, fontSize: 12.5, color: SLATE, valign: 'middle', margin: 0 });
    if (i < items.length - 1) s.addShape(pres.ShapeType.line, { x: 0.9, y: y + rowH - 0.06, w: 11.5, h: 0, line: { color: BORDER, width: 0.75 } });
  });
  addPageNum(s, 2, false);
}

// ==========================================================================
// SLIDE 3 — The Challenge
// ==========================================================================
{
  const s = pres.addSlide();
  s.background = { color: OFFWHITE };
  sectionKicker(s, 'The Challenge', 0.9, 0.6, TEAL);
  s.addText('Field Operations Today Are Reactive', { x: 0.85, y: 0.9, w: 7, h: 1.3, fontFace: FONT_HEAD, bold: true, fontSize: 32, color: TEXT_DARK, margin: 0, lineSpacing: 36 });
  s.addText('A dock, charger or battery fails silently — and the first signal your team gets is a rider complaint or a truck roll.', {
    x: 0.9, y: 2.15, w: 6.4, h: 0.9, fontFace: FONT_BODY, fontSize: 14.5, color: SLATE_DARK, margin: 0, lineSpacing: 20,
  });

  const pains = [
    ['LuTriangleAlert', 'Faults are discovered after they happen', 'By the time an alert fires, the swap or charge has already failed.'],
    ['LuUsers', 'Engineers diagnose blind, on-site', 'No early signal, no checklist — troubleshooting starts from zero.'],
    ['LuNetwork', 'No single view across asset types', 'Stations, chargers and batteries are tracked in disconnected silos.'],
    ['LuGauge', 'Thousands of assets, manual triage', 'No consistent way to know which of 3,000+ batteries to act on first.'],
  ];
  const colW = 2.85, gap = 0.2, startX = 0.9, y0 = 3.35;
  pains.forEach((p, i) => {
    const x = startX + i * (colW + gap);
    s.addShape(pres.ShapeType.roundRect, { x, y: y0, w: colW, h: 2.85, rectRadius: 0.07, fill: { color: WHITE }, line: { color: BORDER, width: 1 }, shadow: freshShadow() });
    addIconBadge(s, p[0], x + 0.28, y0 + 0.28, 0.62, NAVY, 'amber');
    s.addText(p[1], { x: x + 0.28, y: y0 + 1.05, w: colW - 0.56, h: 0.75, fontFace: FONT_BODY, bold: true, fontSize: 13.5, color: TEXT_DARK, margin: 0, lineSpacing: 17, valign: 'top' });
    s.addText(p[2], { x: x + 0.28, y: y0 + 1.82, w: colW - 0.56, h: 0.9, fontFace: FONT_BODY, fontSize: 11, color: SLATE, margin: 0, lineSpacing: 15, valign: 'top' });
  });
  addPageNum(s, 3, false);
}

// ==========================================================================
// SLIDE 4 — Our Approach (dark, big flow)
// ==========================================================================
{
  const s = pres.addSlide();
  s.background = { color: NAVY };
  sectionKicker(s, 'Our Approach', 0.9, 0.6, AMBER);
  s.addText('From Reactive to Predictive', { x: 0.85, y: 0.9, w: 10, h: 0.8, fontFace: FONT_HEAD, bold: true, fontSize: 34, color: WHITE, margin: 0 });
  s.addText('This is the shift Predict Plus is built to deliver — for every station, charger and battery pack.', {
    x: 0.9, y: 1.6, w: 10.5, h: 0.5, fontFace: FONT_BODY, fontSize: 14, color: 'D8C2B8', margin: 0,
  });

  const steps = [
    ['LuEye', 'Reactive Monitoring', 'Find out after it fails'],
    ['LuActivity', 'Proactive Detection', 'Spot the deviation early'],
    ['LuTrendingUp', 'Predictive Risk', 'Know what’s likely, and when'],
    ['LuClipboardCheck', 'Recommended Action', 'Tell the field exactly what to do'],
  ];
  const n = steps.length, boxW = 2.55, gap = (11.5 - n * boxW) / (n - 1), y0 = 3.1, boxH = 2.3;
  steps.forEach((st, i) => {
    const x = 0.9 + i * (boxW + gap);
    const isLast = i === n - 1;
    s.addShape(pres.ShapeType.roundRect, {
      x, y: y0, w: boxW, h: boxH, rectRadius: 0.09,
      fill: { color: isLast ? TEAL : NAVY_MID }, line: { type: 'none' },
      shadow: freshShadow({ color: '000000', opacity: 0.35 }),
    });
    addIconBadge(s, st[0], x + boxW / 2 - 0.35, y0 + 0.3, 0.7, isLast ? WHITE : TEAL, isLast ? 'teal' : 'white');
    s.addText(st[1], { x: x + 0.15, y: y0 + 1.25, w: boxW - 0.3, h: 0.6, fontFace: FONT_BODY, bold: true, fontSize: 14.5, color: WHITE, align: 'center', margin: 0, lineSpacing: 17 });
    s.addText(st[2], { x: x + 0.15, y: y0 + 1.85, w: boxW - 0.3, h: 0.4, fontFace: FONT_BODY, fontSize: 10.5, color: isLast ? '5C2C1C' : 'D8C2B8', align: 'center', margin: 0 });
    if (!isLast) {
      addIconBadge(s, 'LuArrowRight', x + boxW + gap / 2 - 0.22, y0 + boxH / 2 - 0.22, 0.44, AMBER, 'navy');
    }
  });
  s.addText('Sense  →  Understand  →  Predict  →  Decide  →  Act', {
    x: 0.9, y: 5.85, w: 11.5, h: 0.5, fontFace: FONT_HEAD, italic: true, fontSize: 16, color: 'B79C92', align: 'center', margin: 0,
  });
  addPageNum(s, 4, true);
}

// ==========================================================================
// SLIDE 5 — Five Questions
// ==========================================================================
{
  const s = pres.addSlide();
  s.background = { color: WHITE };
  sectionKicker(s, 'Product Philosophy', 0.9, 0.6, TEAL);
  s.addText('Every Screen Answers Five Questions', { x: 0.85, y: 0.9, w: 11, h: 0.8, fontFace: FONT_HEAD, bold: true, fontSize: 32, color: TEXT_DARK, margin: 0 });

  const qs = [
    ['LuEye', 'What is happening?', 'Real-time telemetry across every station, charger and battery.'],
    ['LuTriangleAlert', 'What is abnormal?', 'Behaviour that deviates from an asset’s own healthy baseline.'],
    ['LuTrendingUp', 'What is likely to happen?', 'A predictive risk score with a defined time window.'],
    ['LuBrain', 'Why does the AI think this?', 'The exact signals and dimensions driving the score.'],
    ['LuClipboardCheck', 'What should the field team do?', 'A prioritized, actionable checklist — not just a number.'],
  ];
  const colW = 2.18, gap = 0.16, startX = 0.9, y0 = 2.25;
  qs.forEach((q, i) => {
    const x = startX + i * (colW + gap);
    s.addShape(pres.ShapeType.roundRect, { x, y: y0, w: colW, h: 2.95, rectRadius: 0.07, fill: { color: i % 2 === 0 ? OFFWHITE : WHITE }, line: { color: BORDER, width: 1 } });
    addIconBadge(s, q[0], x + colW / 2 - 0.33, y0 + 0.3, 0.66, NAVY, 'amber');
    s.addText(String(i + 1), { x: x + colW - 0.55, y: y0 + 0.14, w: 0.4, h: 0.4, fontFace: FONT_HEAD, bold: true, fontSize: 15, color: BORDER, margin: 0 });
    s.addText(q[1], { x: x + 0.16, y: y0 + 1.12, w: colW - 0.32, h: 0.85, fontFace: FONT_BODY, bold: true, fontSize: 13, color: TEXT_DARK, align: 'center', margin: 0, lineSpacing: 16, valign: 'top' });
    s.addText(q[2], { x: x + 0.16, y: y0 + 2.0, w: colW - 0.32, h: 1.25, fontFace: FONT_BODY, fontSize: 10.5, color: SLATE, align: 'center', margin: 0, lineSpacing: 14, valign: 'top' });
  });
  addPageNum(s, 5, false);
}

// ==========================================================================
// SLIDE 6 — How It Works (pipeline)
// ==========================================================================
{
  const s = pres.addSlide();
  s.background = { color: OFFWHITE };
  sectionKicker(s, 'How It Works', 0.9, 0.6, TEAL);
  s.addText('One Intelligence Pipeline, Every Asset Type', { x: 0.85, y: 0.9, w: 11, h: 0.8, fontFace: FONT_HEAD, bold: true, fontSize: 30, color: TEXT_DARK, margin: 0 });
  s.addText('The same pipeline runs independently for Docks, Chargers, Batteries and Stations — not a single bolted-on model.', {
    x: 0.9, y: 1.65, w: 10.8, h: 0.5, fontFace: FONT_BODY, fontSize: 13.5, color: SLATE, margin: 0,
  });

  const stages = [
    ['LuDatabase', 'Telemetry'],
    ['LuCpu', 'Data Processing'],
    ['LuActivity', 'Anomaly + Health'],
    ['LuTarget', 'Predictive Risk'],
    ['LuClipboardCheck', 'Recommended Action'],
    ['LuLayoutDashboard', 'Dashboard'],
    ['LuMessageCircle', 'AI Copilot'],
  ];
  const n = stages.length, boxW = 1.4, gap = (11.5 - n * boxW) / (n - 1), y0 = 2.75;
  stages.forEach((st, i) => {
    const x = 0.9 + i * (boxW + gap);
    s.addShape(pres.ShapeType.roundRect, { x, y: y0, w: boxW, h: 1.7, rectRadius: 0.08, fill: { color: WHITE }, line: { color: BORDER, width: 1 }, shadow: freshShadow() });
    addIconBadge(s, st[0], x + boxW / 2 - 0.3, y0 + 0.22, 0.6, i >= 3 ? TEAL : NAVY, 'white');
    s.addText(st[1], { x: x + 0.06, y: y0 + 0.98, w: boxW - 0.12, h: 0.6, fontFace: FONT_BODY, bold: true, fontSize: 10.5, color: TEXT_DARK, align: 'center', margin: 0, lineSpacing: 12 });
    if (i < n - 1) addIconBadge(s, 'LuArrowRight', x + boxW + gap / 2 - 0.17, y0 + 0.68, 0.34, 'FFFFFF', 'navy');
  });

  const covers = ['Docks', 'Chargers', 'Batteries', 'Stations'];
  covers.forEach((c, i) => {
    const x = 0.9 + i * 2.9;
    s.addShape(pres.ShapeType.roundRect, { x, y: 5.05, w: 2.65, h: 0.55, rectRadius: 0.28, fill: { color: NAVY }, line: { type: 'none' } });
    s.addText(c, { x, y: 5.05, w: 2.65, h: 0.55, fontFace: FONT_BODY, bold: true, fontSize: 12.5, color: WHITE, align: 'center', valign: 'middle', margin: 0 });
  });
  s.addText('Independent scoring engines running today, in production, for all four asset types.', {
    x: 0.9, y: 5.95, w: 10.8, h: 0.5, fontFace: FONT_BODY, italic: true, fontSize: 12, color: SLATE, margin: 0,
  });
  addPageNum(s, 6, false);
}

// ==========================================================================
// SLIDE 7 — Transition: this is live
// ==========================================================================
{
  const s = pres.addSlide();
  s.background = { color: NAVY };
  s.addShape(pres.ShapeType.ellipse, { x: 4.3, y: 2.6, w: 4.7, h: 4.7, fill: { color: NAVY_MID }, line: { type: 'none' } });
  addIconBadge(s, 'LuSparkles', PW / 2 - 0.45, 1.2, 0.9, AMBER, 'navy');
  s.addText('Everything On the Next Slides Is Live, Right Now', {
    x: 1.4, y: 2.5, w: 10.5, h: 1.3, fontFace: FONT_HEAD, bold: true, fontSize: 32, color: WHITE, align: 'center', margin: 0, lineSpacing: 36,
  });
  s.addText('Deployed and running 24/7, backed by a real API and a real scoring engine across 26 stations, 390 chargers and 3,124 batteries — not static screens.', {
    x: 2.4, y: 3.75, w: 8.5, h: 0.9, fontFace: FONT_BODY, fontSize: 14, color: 'D8C2B8', align: 'center', margin: 0, lineSpacing: 19,
  });
  s.addShape(pres.ShapeType.roundRect, { x: 3.9, y: 4.9, w: 5.5, h: 0.65, rectRadius: 0.33, fill: { color: NAVY_MID }, line: { color: AMBER, width: 1.25 } });
  s.addText('asset-intelligence-platform-silk.vercel.app', {
    x: 3.9, y: 4.9, w: 5.5, h: 0.65, fontFace: FONT_BODY, bold: true, fontSize: 13.5, color: AMBER, align: 'center', valign: 'middle', margin: 0,
  });
  addPageNum(s, 7, true);
}

// ==========================================================================
// SLIDE 8 — Screen: Command Center
// ==========================================================================
{
  const s = pres.addSlide();
  s.background = { color: OFFWHITE };
  sectionKicker(s, 'Live Product Walkthrough', 0.9, 0.42, TEAL);
  s.addText('Command Center — One View, Every Asset Type', { x: 0.85, y: 0.76, w: 8.5, h: 0.52, fontFace: FONT_HEAD, bold: true, fontSize: 22, color: TEXT_DARK, margin: 0 });

  const f = addBrowserFrame(s, 0.9, 1.42, 11.5, 5.45, 'asset-intelligence-platform-silk.vercel.app/dashboard');
  s.addText('P1 – BAT02153 needs attention — 87% predictive risk (critical), cell voltage imbalance — 4 other assets also flagged', {
    x: f.cx, y: f.cy, w: f.cw, h: 0.4, fontFace: FONT_BODY, bold: true, fontSize: 10.5, color: '8A5A1B', fill: { color: 'F7E9D3' }, margin: 6, valign: 'middle',
  });
  const cardY = f.cy + 0.55, cardH = 1.5, cardW = (f.cw - 0.4) / 3;
  kpiCard(s, f.cx, cardY, cardW, cardH, '26', 'Stations', '24 online · 2 offline', TEAL);
  kpiCard(s, f.cx + cardW + 0.2, cardY, cardW, cardH, '390', 'Chargers', '349 online · 41 offline · 29 faulty', AMBER);
  kpiCard(s, f.cx + 2 * (cardW + 0.2), cardY, cardW, cardH, '3,124', 'Batteries', 'Health 94.6/100 · 481 high risk · 108 predicted', NAVY);

  // Two side-by-side panels; each column's cells are positioned relative to
  // its own panel origin so the value/severity columns can't drift into the
  // neighbouring panel or off the frame.
  const tblY = cardY + cardH + 0.35;
  const panelW = (f.cw - 0.35) / 2, panelH = 2.15;
  const pLx = f.cx, pRx = f.cx + panelW + 0.35;
  [[pLx, 'TOP RISK ASSETS (ALL ASSET TYPES)'], [pRx, 'TOP CRITICAL ALERTS']].forEach(([px, label]) => {
    s.addShape(pres.ShapeType.roundRect, { x: px, y: tblY, w: panelW, h: panelH, rectRadius: 0.06, fill: { color: WHITE }, line: { color: BORDER, width: 1 } });
    s.addText(label, { x: px + 0.18, y: tblY + 0.12, w: panelW - 0.36, h: 0.28, fontFace: FONT_BODY, bold: true, fontSize: 9.5, color: SLATE, charSpacing: 1, margin: 0 });
  });

  const risks = [['QIS015', 'Station offline · avg health 77.9', '100%'], ['QIS016', 'Station offline · avg health 77.2', '100%'], ['QIS017', '14 high-risk of 15 docks', '100%']];
  risks.forEach((r, i) => {
    const y = tblY + 0.5 + i * 0.5;
    s.addText(r[0], { x: pLx + 0.18, y, w: 1.05, h: 0.42, fontFace: FONT_BODY, bold: true, fontSize: 10.5, color: NAVY, valign: 'middle', margin: 0 });
    s.addText(r[1], { x: pLx + 1.25, y, w: panelW - 2.35, h: 0.42, fontFace: FONT_BODY, fontSize: 9.5, color: SLATE, valign: 'middle', margin: 0 });
    s.addText(r[2], { x: pLx + panelW - 1.05, y, w: 0.87, h: 0.42, fontFace: FONT_BODY, bold: true, fontSize: 10.5, color: RED, align: 'right', valign: 'middle', margin: 0 });
  });
  const alerts = [['Charger communication timeout', 'Critical'], ['Battery cell voltage imbalance', 'Warning'], ['Swap mechanism fault', 'Warning']];
  alerts.forEach((a, i) => {
    const y = tblY + 0.5 + i * 0.5;
    s.addText(a[0], { x: pRx + 0.18, y, w: panelW - 1.35, h: 0.42, fontFace: FONT_BODY, fontSize: 9.5, color: TEXT_DARK, valign: 'middle', margin: 0 });
    s.addText(a[1], { x: pRx + panelW - 1.15, y, w: 0.97, h: 0.42, fontFace: FONT_BODY, bold: true, fontSize: 9, color: a[1] === 'Critical' ? RED : AMBER, align: 'right', valign: 'middle', margin: 0 });
  });
  addPageNum(s, 8, false);
}

// ==========================================================================
// SLIDE 9 — Screen: Live Monitoring
// ==========================================================================
{
  const s = pres.addSlide();
  s.background = { color: OFFWHITE };
  sectionKicker(s, 'Live Product Walkthrough', 0.9, 0.42, TEAL);
  s.addText('Live Telemetry — Updated Every 3 Seconds', { x: 0.85, y: 0.76, w: 9, h: 0.52, fontFace: FONT_HEAD, bold: true, fontSize: 22, color: TEXT_DARK, margin: 0 });

  const f = addBrowserFrame(s, 0.9, 1.42, 11.5, 5.45, 'asset-intelligence-platform-silk.vercel.app/live-monitoring');
  const cardW = (f.cw - 0.6) / 4;
  const kpis = [['11,240', 'Reporting Now', 'No signal: 1,080', TEAL], ['5,174', 'Charging', 'Swapping: 1,355', GREEN], ['144', 'Faulty Chargers', 'Stations offline: 22', RED], ['841', 'On Watch List', 'Critical: 58', AMBER]];
  kpis.forEach((k, i) => kpiCard(s, f.cx + i * (cardW + 0.2), f.cy, cardW, 1.35, k[0], k[1], k[2], k[3]));

  const tY = f.cy + 1.55;
  s.addText('Telemetry Stream', { x: f.cx, y: tY, w: 4, h: 0.3, fontFace: FONT_BODY, bold: true, fontSize: 11, color: TEXT_DARK, margin: 0 });
  // "live" pill sits immediately after the heading - a bare dot parked in the
  // middle of the frame (the first version) read as a stray artifact.
  s.addShape(pres.ShapeType.roundRect, { x: f.cx + 1.45, y: tY + 0.01, w: 1.15, h: 0.26, rectRadius: 0.13, fill: { color: 'EDF2E8' }, line: { type: 'none' } });
  s.addShape(pres.ShapeType.ellipse, { x: f.cx + 1.56, y: tY + 0.1, w: 0.08, h: 0.08, fill: { color: GREEN }, line: { type: 'none' } });
  s.addText('live · every 3s', { x: f.cx + 1.68, y: tY + 0.01, w: 0.9, h: 0.26, fontFace: FONT_BODY, bold: true, fontSize: 7.5, color: '3E6139', valign: 'middle', margin: 0 });

  const hdr = ['BATTERY', 'STATION', 'TEMP', 'CURRENT', 'CHARGE TIME', 'LINK', 'RISK'];
  const colX = [0, 1.7, 3.6, 4.7, 5.9, 7.3, 8.4];
  hdr.forEach((h, i) => s.addText(h, { x: f.cx + colX[i], y: tY + 0.38, w: 1.6, h: 0.3, fontFace: FONT_BODY, bold: true, fontSize: 8.5, color: SLATE, margin: 0 }));
  s.addShape(pres.ShapeType.line, { x: f.cx, y: tY + 0.68, w: f.cw, h: 0, line: { color: BORDER, width: 0.75 } });
  const rows = [
    ['BAT-10234', 'ST-0456 Delhi', '44.6°C', '11.2 A', '95 min', 'Stable', '99%'],
    ['BAT-11033', 'ST-0751 Delhi', '33.1°C', '9.8 A', '94 min', 'Stable', '99%'],
    ['BAT-20286', 'ST-0485 Chennai', '45.0°C', '9.3 A', '97 min', 'Stable', '97%'],
    ['BAT-17723', 'ST-0596 Bengaluru', '43.4°C', '9.9 A', '93 min', 'Stable', '97%'],
    ['BAT-09566', 'ST-0984 Chennai', '32.4°C', '10.2 A', '91 min', 'Stable', '97%'],
    ['BAT-13129', 'ST-0906 Delhi', '42.6°C', '10.8 A', '93 min', 'Stable', '97%'],
    ['BAT-19699', 'ST-0785 Bengaluru', '32.0°C', '9.8 A', '90 min', 'Stable', '97%'],
    ['BAT-15257', 'ST-0104 Delhi', '33.2°C', '10.2 A', '86 min', 'Stable', '95%'],
  ];
  rows.forEach((r, ri) => {
    const y = tY + 0.74 + ri * 0.315;
    r.forEach((c, ci) => {
      const isRisk = ci === 6;
      s.addText(c, { x: f.cx + colX[ci], y, w: 1.6, h: 0.3, fontFace: FONT_BODY, fontSize: 9, bold: ci === 0 || isRisk, color: ci === 0 ? NAVY : (isRisk ? RED : TEXT_DARK), valign: 'middle', margin: 0 });
    });
  });
  addPageNum(s, 9, false);
}

// ==========================================================================
// SLIDE 10 — Screen: AI Predictions
// ==========================================================================
{
  const s = pres.addSlide();
  s.background = { color: OFFWHITE };
  sectionKicker(s, 'Live Product Walkthrough', 0.9, 0.42, TEAL);
  s.addText('Predictive Risk Register — Ranked, Not Random', { x: 0.85, y: 0.76, w: 9.5, h: 0.52, fontFace: FONT_HEAD, bold: true, fontSize: 22, color: TEXT_DARK, margin: 0 });

  const f = addBrowserFrame(s, 0.9, 1.42, 11.5, 5.45, 'asset-intelligence-platform-silk.vercel.app/predictions');
  const cardW = (f.cw - 0.4) / 3;
  kpiCard(s, f.cx, f.cy, cardW, 1.3, '279', 'High Risk Assets', '2.3% of total fleet', RED);
  kpiCard(s, f.cx + cardW + 0.2, f.cy, cardW, 1.3, '562', 'Maintenance Due', '4.6% of total fleet', AMBER);
  kpiCard(s, f.cx + 2 * (cardW + 0.2), f.cy, cardW, 1.3, '58', 'Predicted Failures (48h)', '0.5% of total fleet', NAVY);

  const tY = f.cy + 1.6;
  s.addText('AT-RISK ASSETS (841 FLAGGED)', { x: f.cx, y: tY, w: 6, h: 0.3, fontFace: FONT_BODY, bold: true, fontSize: 10, color: SLATE, charSpacing: 1, margin: 0 });
  const hdr = ['BATTERY', 'STATION', 'RISK', 'ISSUE', 'WINDOW', 'PRIORITY'];
  const colX = [0, 1.6, 3.7, 4.7, 6.7, 7.7];
  const colW = [1.6, 2.1, 1.0, 2.0, 1.0, 1.0];
  hdr.forEach((h, i) => s.addText(h, { x: f.cx + colX[i], y: tY + 0.36, w: colW[i], h: 0.3, fontFace: FONT_BODY, bold: true, fontSize: 8.5, color: SLATE, margin: 0 }));
  s.addShape(pres.ShapeType.line, { x: f.cx, y: tY + 0.66, w: f.cw, h: 0, line: { color: BORDER, width: 0.75 } });
  const rows = [
    ['BAT-10234', 'ST-0456 Delhi', '99%', 'High Temperature', '48h', 'P1'],
    ['BAT-11033', 'ST-0751 Delhi', '99%', 'Cell Imbalance', '48h', 'P1'],
    ['BAT-20286', 'ST-0485 Chennai', '99%', 'High Temperature', '48h', 'P1'],
    ['BAT-17723', 'ST-0596 Bengaluru', '97%', 'High Temperature', '48h', 'P1'],
    ['BAT-09566', 'ST-0984 Chennai', '97%', 'Cell Imbalance', '48h', 'P1'],
    ['BAT-13129', 'ST-0906 Delhi', '97%', 'High Temperature', '48h', 'P1'],
    ['BAT-19699', 'ST-0785 Bengaluru', '97%', 'Cell Imbalance', '48h', 'P1'],
    ['BAT-15257', 'ST-0104 Delhi', '95%', 'Cell Imbalance', '48h', 'P1'],
  ];
  rows.forEach((r, ri) => {
    const y = tY + 0.72 + ri * 0.315;
    s.addShape(pres.ShapeType.roundRect, { x: f.cx + colX[2] - 0.05, y: y + 0.01, w: 0.65, h: 0.27, rectRadius: 0.05, fill: { color: 'F6E1DB' }, line: { type: 'none' } });
    r.forEach((c, ci) => {
      s.addText(c, { x: f.cx + colX[ci], y, w: colW[ci], h: 0.3, fontFace: FONT_BODY, fontSize: 9, bold: ci === 0 || ci === 2 || ci === 5, color: ci === 0 ? NAVY : (ci === 2 ? RED : (ci === 5 ? RED : TEXT_DARK)), valign: 'middle', margin: 0 });
    });
  });
  addPageNum(s, 10, false);
}

// ==========================================================================
// SLIDE 11 — Screen: Asset 360
// ==========================================================================
{
  const s = pres.addSlide();
  s.background = { color: OFFWHITE };
  sectionKicker(s, 'Live Product Walkthrough', 0.9, 0.42, TEAL);
  s.addText('From Signal to Action — Asset 360', { x: 0.85, y: 0.76, w: 9, h: 0.52, fontFace: FONT_HEAD, bold: true, fontSize: 22, color: TEXT_DARK, margin: 0 });

  const f = addBrowserFrame(s, 0.9, 1.42, 11.5, 5.45, 'asset-intelligence-platform-silk.vercel.app/batteries/BAT02153');
  s.addText('BAT02153', { x: f.cx, y: f.cy, w: 3, h: 0.35, fontFace: FONT_HEAD, bold: true, fontSize: 17, color: TEXT_DARK, margin: 0 });
  const statY = f.cy + 0.42;
  const stats = [['Condition', 'Critical', RED], ['Health Score', '33.7/100', RED], ['Anomaly', '100 Critical', RED], ['Predictive Risk', '87% Critical', RED], ['Priority', 'P1', AMBER], ['Window', '48 hours', SLATE_DARK]];
  const sW = f.cw / stats.length;
  stats.forEach((st, i) => {
    s.addText(st[0].toUpperCase(), { x: f.cx + i * sW, y: statY, w: sW - 0.1, h: 0.25, fontFace: FONT_BODY, fontSize: 8, color: SLATE, margin: 0 });
    s.addText(st[1], { x: f.cx + i * sW, y: statY + 0.24, w: sW - 0.1, h: 0.3, fontFace: FONT_BODY, bold: true, fontSize: 11.5, color: st[2], margin: 0 });
  });

  const colY = statY + 0.72, colH = 3.5, colGap = 0.25, colW2 = (f.cw - 2 * colGap) / 3;
  // Health dimensions
  s.addShape(pres.ShapeType.roundRect, { x: f.cx, y: colY, w: colW2, h: colH, rectRadius: 0.05, fill: { color: WHITE }, line: { color: BORDER, width: 1 } });
  s.addText('HEALTH DIMENSIONS', { x: f.cx + 0.15, y: colY + 0.1, w: colW2 - 0.3, h: 0.25, fontFace: FONT_BODY, bold: true, fontSize: 9, color: SLATE, margin: 0 });
  const dims = [['Thermal', 33], ['Cell Balance', 0], ['Capacity', 0], ['Charging Electrical', 89], ['Operational', 50]];
  dims.forEach((d, i) => {
    const y = colY + 0.5 + i * 0.6;
    s.addText(d[0], { x: f.cx + 0.15, y, w: colW2 - 0.3, h: 0.22, fontFace: FONT_BODY, fontSize: 9.5, color: TEXT_DARK, margin: 0 });
    s.addText(`${d[1]}/100`, { x: f.cx + 0.15, y: y + 0.02, w: colW2 - 0.3, h: 0.22, fontFace: FONT_BODY, bold: true, fontSize: 9, color: d[1] < 40 ? RED : (d[1] < 75 ? AMBER : GREEN), align: 'right', margin: 0 });
    s.addShape(pres.ShapeType.rect, { x: f.cx + 0.15, y: y + 0.26, w: colW2 - 0.3, h: 0.06, fill: { color: BORDER }, line: { type: 'none' } });
    s.addShape(pres.ShapeType.rect, { x: f.cx + 0.15, y: y + 0.26, w: (colW2 - 0.3) * (d[1] / 100), h: 0.06, fill: { color: d[1] < 40 ? RED : (d[1] < 75 ? AMBER : GREEN) }, line: { type: 'none' } });
  });

  // Detected signals
  const x2 = f.cx + colW2 + colGap;
  s.addShape(pres.ShapeType.roundRect, { x: x2, y: colY, w: colW2, h: colH, rectRadius: 0.05, fill: { color: WHITE }, line: { color: BORDER, width: 1 } });
  s.addText('DETECTED SIGNALS', { x: x2 + 0.15, y: colY + 0.1, w: colW2 - 0.3, h: 0.25, fontFace: FONT_BODY, bold: true, fontSize: 9, color: SLATE, margin: 0 });
  const sigs = ['Battery temperature increasing', 'Cell voltage imbalance increasing', 'State of health declining', 'BMS fault events increasing', 'Temperature trend rising', 'Cell imbalance trend rising', 'Efficiency trend declining'];
  // indent/marginPt keep the text tight to its bullet - pptxgenjs's default
  // hanging indent otherwise pushes the text ~0.4" right of the glyph.
  const sigItems = sigs.map((t, i) => ({ text: t, options: { bullet: { code: '25CF', indent: 12 }, color: AMBER, fontFace: FONT_BODY, fontSize: 9.5, breakLine: i < sigs.length - 1, paraSpaceAfter: 7 } }));
  s.addText(sigItems, { x: x2 + 0.15, y: colY + 0.42, w: colW2 - 0.3, h: colH - 0.55, color: TEXT_DARK, margin: 0, valign: 'top' });

  // AI insight + action
  const x3 = f.cx + 2 * (colW2 + colGap);
  s.addShape(pres.ShapeType.roundRect, { x: x3, y: colY, w: colW2, h: colH, rectRadius: 0.05, fill: { color: NAVY }, line: { type: 'none' } });
  s.addText('AI INSIGHT', { x: x3 + 0.15, y: colY + 0.1, w: colW2 - 0.3, h: 0.25, fontFace: FONT_BODY, bold: true, fontSize: 9, color: TEAL, margin: 0 });
  s.addText('Cell voltage imbalance', { x: x3 + 0.15, y: colY + 0.4, w: colW2 - 0.3, h: 0.3, fontFace: FONT_BODY, bold: true, fontSize: 11, color: WHITE, margin: 0 });
  s.addText('Predictive risk / early warning estimate based on current health and anomaly signals. This is not a confirmed failure prediction.', {
    x: x3 + 0.15, y: colY + 0.72, w: colW2 - 0.3, h: 0.85, fontFace: FONT_BODY, italic: true, fontSize: 9, color: 'DFC3B8', margin: 0, lineSpacing: 12,
  });
  s.addText('BUSINESS IMPACT', { x: x3 + 0.15, y: colY + 1.62, w: colW2 - 0.3, h: 0.2, fontFace: FONT_BODY, bold: true, fontSize: 8, color: TEAL, margin: 0 });
  s.addText('High · SLA within 12 hours', { x: x3 + 0.15, y: colY + 1.82, w: colW2 - 0.3, h: 0.25, fontFace: FONT_BODY, bold: true, fontSize: 10, color: WHITE, margin: 0 });
  s.addText('RECOMMENDED FIELD ACTION', { x: x3 + 0.15, y: colY + 2.18, w: colW2 - 0.3, h: 0.2, fontFace: FONT_BODY, bold: true, fontSize: 8, color: TEAL, margin: 0 });
  const actions = ['Run a cell-balancing cycle', 'Inspect BMS cell-balancing circuit', 'Check individual cell voltages', 'Review recent error codes'];
  const actItems = actions.map((t, i) => ({ text: t, options: { bullet: { code: '2022', indent: 12 }, color: WHITE, fontFace: FONT_BODY, fontSize: 9, breakLine: i < actions.length - 1, paraSpaceAfter: 6 } }));
  s.addText(actItems, { x: x3 + 0.15, y: colY + 2.4, w: colW2 - 0.3, h: colH - 2.5, color: WHITE, margin: 0, valign: 'top' });

  addPageNum(s, 11, false);
}

// ==========================================================================
// SLIDE 12 — Screen: AI Copilot
// ==========================================================================
{
  const s = pres.addSlide();
  s.background = { color: OFFWHITE };
  sectionKicker(s, 'Live Product Walkthrough', 0.9, 0.42, TEAL);
  s.addText('Ask It Anything — Grounded, Never Guessing', { x: 0.85, y: 0.76, w: 9.5, h: 0.52, fontFace: FONT_HEAD, bold: true, fontSize: 22, color: TEXT_DARK, margin: 0 });

  // Left: chat mockup
  const f = addBrowserFrame(s, 0.9, 1.42, 6.6, 5.45, 'AI Operations Copilot');
  s.addShape(pres.ShapeType.roundRect, { x: f.cx + f.cw - 3.6, y: f.cy, w: 3.6, h: 0.55, rectRadius: 0.12, fill: { color: NAVY }, line: { type: 'none' } });
  s.addText('What should the field engineer check on BAT001?', { x: f.cx + f.cw - 3.5, y: f.cy, w: 3.4, h: 0.55, fontFace: FONT_BODY, fontSize: 9, color: WHITE, valign: 'middle', margin: 4, align: 'right' });

  const ay = f.cy + 0.75;
  s.addShape(pres.ShapeType.roundRect, { x: f.cx, y: ay, w: f.cw - 0.5, h: 3.5, rectRadius: 0.12, fill: { color: WHITE }, line: { color: BORDER, width: 1 } });
  s.addText('Highest-priority pack is BAT02153 — ask me “what should the engineer check on BAT02153?” for its checklist.', {
    x: f.cx + 0.2, y: ay + 0.15, w: f.cw - 0.9, h: 0.55, fontFace: FONT_BODY, fontSize: 9.5, color: TEXT_DARK, margin: 0, lineSpacing: 12,
  });
  const top5 = [
    'BAT02153 — 87% risk (critical), health 33.7/100',
    'BAT02808 — 86% risk (critical), health 34.2/100',
    'BAT02868 — 86% risk (critical), health 35.4/100',
    'BAT02665 — 86% risk (critical), health 35.8/100',
    'BAT01925 — 85% risk (critical), health 36.4/100',
  ];
  const t5Items = top5.map((t, i) => ({ text: t, options: { bullet: { code: '2022', indent: 12 }, color: TEXT_DARK, fontFace: FONT_BODY, fontSize: 9, breakLine: i < top5.length - 1, paraSpaceAfter: 8 } }));
  s.addText(t5Items, { x: f.cx + 0.2, y: ay + 0.8, w: f.cw - 0.9, h: 1.7, margin: 0, valign: 'top' });
  s.addShape(pres.ShapeType.line, { x: f.cx + 0.2, y: ay + 2.55, w: f.cw - 0.9, h: 0, line: { color: BORDER, width: 0.75 } });
  s.addText('SOURCE DATA', { x: f.cx + 0.2, y: ay + 2.65, w: 2, h: 0.2, fontFace: FONT_BODY, bold: true, fontSize: 7.5, color: SLATE, margin: 0 });
  s.addText('Battery fleet register  ·  BAT02153', { x: f.cx + 0.2, y: ay + 2.85, w: f.cw - 0.9, h: 0.25, fontFace: FONT_BODY, fontSize: 8.5, color: TEAL, margin: 0 });
  s.addText('Predictive risk / early warning from current health and anomaly signals — not a confirmed failure.', {
    x: f.cx + 0.2, y: ay + 3.1, w: f.cw - 0.9, h: 0.35, fontFace: FONT_BODY, italic: true, fontSize: 8, color: SLATE, margin: 0, lineSpacing: 10,
  });

  // Right: architecture / trust note
  const rx = 7.85, rw = 4.55;
  s.addText('WHY THIS MATTERS', { x: rx, y: 1.55, w: rw, h: 0.3, fontFace: FONT_BODY, bold: true, fontSize: 11, color: AMBER, charSpacing: 1.5, margin: 0 });
  s.addText('The LLM never calculates risk.', { x: rx, y: 1.9, w: rw, h: 0.7, fontFace: FONT_HEAD, bold: true, fontSize: 19, color: TEXT_DARK, margin: 0, lineSpacing: 22 });
  s.addText('It only explains what the rules and ML engines have already computed — so answers stay grounded in real fleet data, every time.', {
    x: rx, y: 2.55, w: rw, h: 0.85, fontFace: FONT_BODY, fontSize: 12, color: SLATE_DARK, margin: 0, lineSpacing: 16,
  });

  const chain = ['User', 'Copilot', 'Tool / API Layer', 'Operational Data', 'ML / Rules', 'Structured Result', 'LLM', 'Explanation'];
  chain.forEach((c, i) => {
    const y = 3.65 + i * 0.42;
    s.addShape(pres.ShapeType.roundRect, { x: rx, y, w: rw, h: 0.34, rectRadius: 0.17, fill: { color: i === 6 ? TEAL : (i === 4 ? AMBER : WHITE) }, line: { color: BORDER, width: i === 6 || i === 4 ? 0 : 1 } });
    s.addText(c, { x: rx, y, w: rw, h: 0.34, fontFace: FONT_BODY, bold: true, fontSize: 9.5, color: (i === 6 || i === 4) ? WHITE : TEXT_DARK, align: 'center', valign: 'middle', margin: 0 });
  });
  addPageNum(s, 12, false);
}

// ==========================================================================
// SLIDE 13 — Map + Alerts
// ==========================================================================
{
  const s = pres.addSlide();
  s.background = { color: OFFWHITE };
  sectionKicker(s, 'Live Product Walkthrough', 0.9, 0.42, TEAL);
  s.addText('One Map, Every Hub Across India', { x: 0.85, y: 0.76, w: 9, h: 0.52, fontFace: FONT_HEAD, bold: true, fontSize: 22, color: TEXT_DARK, margin: 0 });

  const f = addBrowserFrame(s, 0.9, 1.42, 6.9, 5.45, 'asset-intelligence-platform-silk.vercel.app/map');

  // Approximate India silhouette as a closed custom-geometry polygon, in the
  // frame's own coordinate space. A plain scatter of dots on empty white
  // (the first version here) read as a broken/unrendered map in QA — the
  // outline is what makes the geography legible at a glance.
  const mapX = f.cx + 0.55, mapY = f.cy + 0.12, mapW = 3.5, mapH = 3.55;
  const indiaPts = [
    [0.46, 0.00], [0.55, 0.03], [0.62, 0.02], [0.66, 0.06], [0.74, 0.05], [0.79, 0.09],
    [0.85, 0.12], [0.90, 0.18], [0.96, 0.24], [1.00, 0.32], [0.95, 0.37], [0.90, 0.40],
    [0.86, 0.46], [0.83, 0.53], [0.80, 0.60], [0.75, 0.66], [0.70, 0.72], [0.64, 0.80],
    [0.58, 0.88], [0.53, 0.95], [0.49, 1.00], [0.44, 0.94], [0.40, 0.86], [0.36, 0.78],
    [0.31, 0.70], [0.27, 0.62], [0.22, 0.55], [0.17, 0.48], [0.12, 0.42], [0.08, 0.36],
    [0.05, 0.30], [0.09, 0.25], [0.14, 0.22], [0.18, 0.17], [0.24, 0.14], [0.30, 0.10],
    [0.36, 0.06], [0.41, 0.02],
  ];
  s.addShape(pres.ShapeType.custGeom, {
    x: mapX, y: mapY, w: mapW, h: mapH,
    fill: { color: 'F1E7E2' }, line: { color: 'DCC9C1', width: 1 },
    points: indiaPts.map(([px, py], i) => ({
      x: px * mapW, y: py * mapH, ...(i === 0 ? { moveTo: true } : {}),
    })).concat([{ close: true }]),
  });

  // Fractions of the silhouette box, so markers stay glued to the outline.
  // Last field is label side: 'l' places the caption left of the dot, used
  // where a right-side caption would collide with the next city's marker
  // (Bengaluru/Chennai sit close together in the southern tip).
  const cities = [
    ['Delhi', 0.36, 0.20, GREEN, 'r'], ['Kolkata', 0.72, 0.36, RED, 'r'], ['Ahmedabad', 0.22, 0.36, AMBER, 'r'],
    ['Mumbai', 0.20, 0.52, AMBER, 'r'], ['Pune', 0.25, 0.60, GREEN, 'r'], ['Hyderabad', 0.42, 0.62, AMBER, 'r'],
    ['Bengaluru', 0.34, 0.78, GREEN, 'l'], ['Chennai', 0.50, 0.74, RED, 'r'],
  ];
  cities.forEach((c) => {
    const x = mapX + c[1] * mapW, y = mapY + c[2] * mapH;
    s.addShape(pres.ShapeType.ellipse, { x, y, w: 0.15, h: 0.15, fill: { color: c[3] }, line: { color: WHITE, width: 1.5 } });
    const onLeft = c[4] === 'l';
    s.addText(c[0], {
      x: onLeft ? x - 1.24 : x + 0.19, y: y - 0.04, w: 1.15, h: 0.22,
      fontFace: FONT_BODY, fontSize: 8, color: SLATE_DARK, valign: 'middle',
      align: onLeft ? 'right' : 'left', margin: 0,
    });
  });

  const legend = [['Healthy', GREEN], ['1–2 at risk', AMBER], ['3+ at risk', RED], ['Offline', SLATE]];
  legend.forEach((lg, i) => {
    const lx = f.cx + i * 1.55;
    s.addShape(pres.ShapeType.ellipse, { x: lx, y: f.cy + f.ch - 0.22, w: 0.1, h: 0.1, fill: { color: lg[1] }, line: { type: 'none' } });
    s.addText(lg[0], { x: lx + 0.16, y: f.cy + f.ch - 0.28, w: 1.3, h: 0.22, fontFace: FONT_BODY, fontSize: 8, color: SLATE, valign: 'middle', margin: 0 });
  });

  const rx = 8.1, rw = 4.35;
  s.addText('RISK HOTSPOTS', { x: rx, y: 1.65, w: rw, h: 0.3, fontFace: FONT_BODY, bold: true, fontSize: 10, color: SLATE, charSpacing: 1, margin: 0 });
  const hotspots = [
    ['ST-0144', 'Ahmedabad Swap Hub 18', '5 at risk'], ['ST-0192', 'Delhi Swap Hub 3', '4 at risk'],
    ['ST-0149', 'Bengaluru Swap Hub 20', '4 at risk'], ['ST-0958', 'Kolkata Swap Hub 4', '4 at risk'], ['ST-0107', 'Mumbai Swap Hub 7', '4 at risk'],
  ];
  hotspots.forEach((h, i) => {
    const y = 2.05 + i * 0.6;
    s.addShape(pres.ShapeType.roundRect, { x: rx, y, w: rw, h: 0.5, rectRadius: 0.05, fill: { color: WHITE }, line: { color: BORDER, width: 1 } });
    s.addText(h[0], { x: rx + 0.15, y, w: 1, h: 0.5, fontFace: FONT_BODY, bold: true, fontSize: 10, color: NAVY, valign: 'middle', margin: 0 });
    s.addText(h[1], { x: rx + 1.15, y, w: 2.1, h: 0.5, fontFace: FONT_BODY, fontSize: 8.5, color: SLATE, valign: 'middle', margin: 0 });
    s.addText(h[2], { x: rx + 3.1, y, w: 1.1, h: 0.5, fontFace: FONT_BODY, bold: true, fontSize: 9, color: RED, align: 'right', valign: 'middle', margin: 0 });
  });
  s.addText('LIVE ALERT FEED', { x: rx, y: 5.15, w: rw, h: 0.3, fontFace: FONT_BODY, bold: true, fontSize: 10, color: SLATE, charSpacing: 1, margin: 0 });
  const alerts = [['Battery High Temperature', 'Critical'], ['Station Offline · Ahmedabad', 'High']];
  alerts.forEach((a, i) => {
    const y = 5.5 + i * 0.45;
    s.addText(a[0], { x: rx, y, w: 3, h: 0.35, fontFace: FONT_BODY, fontSize: 9.5, color: TEXT_DARK, valign: 'middle', margin: 0 });
    s.addText(a[1], { x: rx + 3, y, w: 1.35, h: 0.35, fontFace: FONT_BODY, bold: true, fontSize: 8.5, color: a[1] === 'Critical' ? RED : AMBER, align: 'right', valign: 'middle', margin: 0 });
  });
  addPageNum(s, 13, false);
}

// ==========================================================================
// SLIDE 14 — Delivered vs Requirements
// ==========================================================================
{
  const s = pres.addSlide();
  s.background = { color: WHITE };
  sectionKicker(s, 'Requirement Alignment', 0.9, 0.6, TEAL);
  s.addText('Phase 1, Fully Delivered — and Then Some', { x: 0.85, y: 0.9, w: 11, h: 0.7, fontFace: FONT_HEAD, bold: true, fontSize: 30, color: TEXT_DARK, margin: 0 });
  s.addText('Mapped directly against the Phase 1 Product & POC Requirement Document.', { x: 0.9, y: 1.55, w: 10, h: 0.4, fontFace: FONT_BODY, fontSize: 13, color: SLATE, margin: 0 });

  const rows = [
    ['Data & Scenarios', 'Realistic multi-station telemetry, 90 days history, 4 controlled failure scenarios'],
    ['AI Engines', 'Health, anomaly, predictive risk & recommendation — across Docks, Chargers, Batteries and Stations, not one asset type'],
    ['Operations Dashboard', 'Command Center, Network/Map View, Asset 360, Predictive View, AI Copilot — all five required screens'],
    ['AI Operations Copilot', 'Natural-language Q&A, grounded in live data, guardrailed against inventing telemetry or confirmed failures'],
    ['Deployment', 'Containerized, live URL, one-command demo reset — accessible today, not just on a laptop'],
  ];
  const y0 = 2.15, rowH = 0.66;
  rows.forEach((r, i) => {
    const y = y0 + i * rowH;
    addIconBadge(s, 'LuCircleCheck', 0.9, y + 0.04, 0.42, GREEN, 'white');
    s.addText(r[0], { x: 1.5, y, w: 2.9, h: rowH - 0.08, fontFace: FONT_BODY, bold: true, fontSize: 13, color: TEXT_DARK, valign: 'middle', margin: 0 });
    s.addText(r[1], { x: 4.5, y, w: 7.9, h: rowH - 0.08, fontFace: FONT_BODY, fontSize: 11, color: SLATE_DARK, valign: 'middle', margin: 0, lineSpacing: 14 });
    if (i < rows.length - 1) s.addShape(pres.ShapeType.line, { x: 0.9, y: y + rowH - 0.04, w: 11.5, h: 0, line: { color: BORDER, width: 0.75 } });
  });

  s.addShape(pres.ShapeType.roundRect, { x: 0.9, y: 6.4, w: 11.5, h: 0.65, rectRadius: 0.08, fill: { color: 'EDF2E8' }, line: { color: 'BBD3B2', width: 1 } });
  s.addText('Beyond scope: dedicated Live Monitoring, Stations, Chargers and Batteries registries, and a real-time telemetry stream — delivered even though not required for Phase 1.', {
    x: 1.15, y: 6.4, w: 11, h: 0.65, fontFace: FONT_BODY, italic: true, fontSize: 10.5, color: '3E6139', valign: 'middle', margin: 0,
  });
  addPageNum(s, 14, false);
}

// ==========================================================================
// SLIDE 15 — Business Impact
// ==========================================================================
{
  const s = pres.addSlide();
  s.background = { color: OFFWHITE };
  sectionKicker(s, 'Business Impact', 0.9, 0.6, TEAL);
  s.addText('What This Means for Your Field Teams', { x: 0.85, y: 0.9, w: 11, h: 0.7, fontFace: FONT_HEAD, bold: true, fontSize: 30, color: TEXT_DARK, margin: 0 });

  const items = [
    ['LuTrendingUp', 'Catch degradation days before failure', 'A 48-hour early-warning window instead of finding out from a field incident.'],
    ['LuGauge', 'A prioritized queue, not manual triage', 'P1–P4 priority across 3,500+ assets — your team always knows what’s next.'],
    ['LuClipboardCheck', 'Engineers arrive knowing what to check', 'AI-generated diagnostic checklists replace on-site guesswork.'],
    ['LuBrain', 'Every prediction is explainable', 'No black-box scores — the dimensions and signals behind every number are visible.'],
    ['LuLayoutDashboard', 'One command center, every asset type', 'Stations, chargers, docks and batteries — no more disconnected silos.'],
    ['LuNetwork', 'Ready for real telemetry, with minimal rework', 'The synthetic data layer is designed to be swapped for live SUN Mobility data.'],
  ];
  const cols = 3, colW = 3.68, rowH = 2.15, gapX = 0.2, gapY = 0.22, x0 = 0.9, y0 = 2.0;
  items.forEach((it, i) => {
    const col = i % cols, row = Math.floor(i / cols);
    const x = x0 + col * (colW + gapX), y = y0 + row * (rowH + gapY);
    s.addShape(pres.ShapeType.roundRect, { x, y, w: colW, h: rowH, rectRadius: 0.07, fill: { color: WHITE }, line: { color: BORDER, width: 1 }, shadow: freshShadow() });
    addIconBadge(s, it[0], x + 0.25, y + 0.25, 0.55, NAVY, 'amber');
    s.addText(it[1], { x: x + 0.25, y: y + 0.95, w: colW - 0.5, h: 0.55, fontFace: FONT_BODY, bold: true, fontSize: 12.5, color: TEXT_DARK, margin: 0, lineSpacing: 15 });
    s.addText(it[2], { x: x + 0.25, y: y + 1.45, w: colW - 0.5, h: 0.6, fontFace: FONT_BODY, fontSize: 10, color: SLATE, margin: 0, lineSpacing: 13 });
  });
  addPageNum(s, 15, false);
}

// ==========================================================================
// SLIDE 16 — Field Operations Impact (the numbers)
// ==========================================================================
{
  const s = pres.addSlide();
  s.background = { color: CREAM };
  sectionKicker(s, 'Field Operations Impact', 0.9, 0.6, TEAL);
  s.addText('What the Field Team Gains, in Numbers', { x: 0.85, y: 0.9, w: 11.5, h: 0.6, fontFace: FONT_HEAD, bold: true, fontSize: 30, color: TEXT_DARK, margin: 0 });
  s.addText('Every figure below comes from the scoring engine running on the POC fleet today — not from a slideware model.', {
    x: 0.9, y: 1.52, w: 11.5, h: 0.35, fontFace: FONT_BODY, fontSize: 12.5, color: SLATE, margin: 0,
  });

  const stats = [
    ['LuWrench', 'Cost saved', '58', 'Truck rolls pre-empted per 48h cycle', 'Each predicted failure is worked in a planned window, not an unplanned site visit.'],
    ['LuBell', 'Escalations reduced', '841 \u2192 279', 'Watch list triaged to a ranked queue', '67% fewer assets to chase — the rest are scheduled, not escalated.'],
    ['LuTrendingUp', 'Business impact', '48 hrs', 'Early warning before the rider feels it', 'Swap availability protected ahead of the complaint, not after it.'],
    ['LuGauge', 'Operations optimized', '3,540', 'Assets ranked in one command center', 'Stations, chargers, docks and batteries on one engine — no silos.'],
  ];
  const cW = 2.71, cGap = 0.22, cY = 2.05, cH = 2.3;
  stats.forEach((st, i) => {
    const x = 0.9 + i * (cW + cGap);
    s.addShape(pres.ShapeType.roundRect, { x, y: cY, w: cW, h: cH, rectRadius: 0.07, fill: { color: WHITE }, line: { color: BORDER, width: 1 }, shadow: freshShadow() });
    addIconBadge(s, st[0], x + 0.25, cY + 0.22, 0.44, NAVY, 'amber');
    s.addText(st[1].toUpperCase(), { x: x + 0.8, y: cY + 0.28, w: cW - 1.0, h: 0.3, fontFace: FONT_BODY, bold: true, fontSize: 8.5, color: TEAL, charSpacing: 1.2, valign: 'middle', margin: 0 });
    s.addText(st[2], { x: x + 0.25, y: cY + 0.78, w: cW - 0.5, h: 0.48, fontFace: FONT_HEAD, bold: true, fontSize: 24, color: TEXT_DARK, margin: 0, valign: 'middle' });
    s.addText(st[3], { x: x + 0.25, y: cY + 1.32, w: cW - 0.45, h: 0.44, fontFace: FONT_BODY, bold: true, fontSize: 11, color: TEXT_DARK, margin: 0, lineSpacing: 13 });
    s.addText(st[4], { x: x + 0.25, y: cY + 1.8, w: cW - 0.45, h: 0.46, fontFace: FONT_BODY, fontSize: 8.5, color: SLATE, margin: 0, lineSpacing: 10.5 });
  });

  // Dark band: the operational mechanisms those numbers actually come from.
  s.addShape(pres.ShapeType.roundRect, { x: 0.9, y: 4.6, w: 11.5, h: 1.55, rectRadius: 0.09, fill: { color: NAVY }, line: { type: 'none' } });
  s.addText('WHERE THE SAVING SHOWS UP', { x: 1.25, y: 4.78, w: 6, h: 0.26, fontFace: FONT_BODY, bold: true, fontSize: 9, color: BEIGE, charSpacing: 1.5, margin: 0 });

  const levers = [
    ['LuWrench', 'Fewer emergency dispatches', 'Failures are handled inside planned maintenance windows.'],
    ['LuClipboardCheck', 'Shorter time to diagnosis', 'Engineers arrive with a checklist instead of a hunch.'],
    ['LuActivity', 'Higher station uptime', 'Docks and chargers are fixed before they drop offline.'],
    ['LuBatteryCharging', 'Longer battery life', 'Cell imbalance is corrected while it is still reversible.'],
  ];
  levers.forEach((lv, i) => {
    const x = 1.25 + i * 2.75;
    addIconBadge(s, lv[0], x, 5.2, 0.32, AMBER, 'navy');
    s.addText(lv[1], { x: x + 0.42, y: 5.12, w: 2.13, h: 0.44, fontFace: FONT_BODY, bold: true, fontSize: 10, color: WHITE, valign: 'middle', margin: 0, lineSpacing: 12 });
    s.addText(lv[2], { x, y: 5.6, w: 2.55, h: 0.46, fontFace: FONT_BODY, fontSize: 8.5, color: 'D8C2B8', margin: 0, lineSpacing: 10.5 });
  });

  s.addText('Modelled on the POC fleet as scored today — 26 stations, 390 chargers and 3,124 batteries. Phase 2 validates every figure against real SUN Mobility telemetry and incident history.', {
    x: 0.9, y: 6.3, w: 11.5, h: 0.42, fontFace: FONT_BODY, italic: true, fontSize: 9.5, color: SLATE, margin: 0, lineSpacing: 12,
  });
  addPageNum(s, 16, false);
}

// ==========================================================================
// SLIDE 16 — Roadmap
// ==========================================================================
{
  const s = pres.addSlide();
  s.background = { color: NAVY };
  sectionKicker(s, 'Roadmap', 0.9, 0.6, AMBER);
  s.addText('From POC to Production', { x: 0.85, y: 0.9, w: 10, h: 0.7, fontFace: FONT_HEAD, bold: true, fontSize: 32, color: WHITE, margin: 0 });
  s.addText('Once SUN Mobility validates this POC, Phase 2 replaces the synthetic environment with real operational data.', {
    x: 0.9, y: 1.6, w: 10.5, h: 0.5, fontFace: FONT_BODY, fontSize: 13.5, color: 'D8C2B8', margin: 0,
  });

  const steps = [
    ['LuDatabase', 'Real SUN Mobility Telemetry', 'Replace synthetic data with live station, charger and battery feeds'],
    ['LuTarget', 'Model Validation', 'Correlate predictions against real historical incidents'],
    ['LuShieldCheck', 'Production-Grade Prediction', 'Harden failure prediction for live operational use'],
    ['LuUsers', 'Field Service Integration', 'Engineer workflow, ticketing and assignment'],
    ['LuRocket', 'Scale Up', 'Route optimization, remaining-useful-life, mobile field assistant'],
  ];
  // Inset the first/last badge by half a label width so the outer labels stay
  // clear of the slide edges (the last one previously ran to the margin).
  const y0 = 3.15, labelW = 2.1, trackX0 = 0.9 + labelW / 2 - 0.35, trackX1 = 12.43 - labelW / 2 - 0.35;
  const n = steps.length, gap = (trackX1 - trackX0) / (n - 1);
  s.addShape(pres.ShapeType.line, { x: trackX0 + 0.35, y: y0 + 0.35, w: trackX1 - trackX0, h: 0, line: { color: '5C2C1C', width: 2 } });
  steps.forEach((st, i) => {
    const x = trackX0 + i * gap;
    addIconBadge(s, st[0], x, y0, 0.7, i === 0 ? TEAL : NAVY_MID, 'white');
    s.addShape(pres.ShapeType.ellipse, { x: x + 0.28, y: y0 + 0.72, w: 0.14, h: 0.14, fill: { color: AMBER }, line: { color: NAVY, width: 2 } });
    s.addText(st[1], { x: x + 0.35 - labelW / 2, y: y0 + 1.1, w: labelW, h: 0.62, fontFace: FONT_BODY, bold: true, fontSize: 11, color: WHITE, align: 'center', margin: 0, lineSpacing: 13, valign: 'top' });
    s.addText(st[2], { x: x + 0.35 - labelW / 2, y: y0 + 1.75, w: labelW, h: 1.0, fontFace: FONT_BODY, fontSize: 9, color: 'B79C92', align: 'center', margin: 0, lineSpacing: 11, valign: 'top' });
  });

  s.addText('Potential future capabilities: predictive maintenance · remaining useful life · spare-parts prediction · automated ticketing · route optimization · root-cause analysis', {
    x: 0.9, y: 6.55, w: 11.5, h: 0.5, fontFace: FONT_BODY, italic: true, fontSize: 10.5, color: '8E7268', align: 'center', margin: 0,
  });
  addPageNum(s, 17, true);
}

// ==========================================================================
// SLIDE 17 — Why Circumcircle
// ==========================================================================
{
  const s = pres.addSlide();
  s.background = { color: WHITE };
  sectionKicker(s, 'Why Circumcircle', 0.9, 0.6, TEAL);
  s.addText('Built as a Product, Not a Demo', { x: 0.85, y: 0.9, w: 10, h: 0.7, fontFace: FONT_HEAD, bold: true, fontSize: 32, color: TEXT_DARK, margin: 0 });

  const items = [
    ['LuLayers', 'API-first architecture', 'The dashboard and Copilot consume APIs — neither touches the database directly.'],
    ['LuBrain', 'Explainable by design', 'Every prediction has a reason. Every recommendation has a stated cause.'],
    ['LuServer', 'Already live, not a slide-only concept', 'Running today on real infrastructure — you just walked through it.'],
    ['LuWorkflow', 'Modular per asset type', 'Independent engines for docks, chargers, batteries and stations, ready to extend.'],
  ];
  const y0 = 2.05, rowH = 1.15;
  items.forEach((it, i) => {
    const y = y0 + i * rowH;
    addIconBadge(s, it[0], 0.9, y + 0.1, 0.75, i % 2 === 0 ? NAVY : TEAL, 'white');
    s.addText(it[1], { x: 1.95, y, w: 4.3, h: rowH - 0.15, fontFace: FONT_BODY, bold: true, fontSize: 15, color: TEXT_DARK, valign: 'middle', margin: 0, lineSpacing: 18 });
    s.addText(it[2], { x: 6.4, y, w: 6.0, h: rowH - 0.15, fontFace: FONT_BODY, fontSize: 12.5, color: SLATE_DARK, valign: 'middle', margin: 0, lineSpacing: 16 });
  });

  s.addShape(pres.ShapeType.roundRect, { x: 0.9, y: 6.4, w: 11.5, h: 0.55, rectRadius: 0.28, fill: { color: OFFWHITE }, line: { color: BORDER, width: 1 } });
  s.addText('“If this works with our real data, my field team can act before the problem becomes an incident.”', {
    x: 1.2, y: 6.4, w: 11, h: 0.55, fontFace: FONT_BODY, italic: true, fontSize: 11.5, color: SLATE_DARK, valign: 'middle', margin: 0,
  });
  addPageNum(s, 18, false);
}

// ==========================================================================
// SLIDE 18 — Next Steps / Thank You
// ==========================================================================
{
  const s = pres.addSlide();
  s.background = { color: NAVY };
  // Kept above the card row (y + h <= 2.6) so it can't sit behind card 3 and
  // read as a misaligned edge on it.
  s.addShape(pres.ShapeType.ellipse, { x: 10.2, y: -3.3, w: 6.5, h: 6.5, fill: { color: NAVY_MID }, line: { type: 'none' } });

  sectionKicker(s, 'Next Steps', 0.9, 0.75, AMBER);
  s.addText('Let’s Put This in Front of Your Field Team', { x: 0.85, y: 1.05, w: 10.5, h: 1.1, fontFace: FONT_HEAD, bold: true, fontSize: 32, color: WHITE, margin: 0, lineSpacing: 36 });

  const steps = [
    ['1', 'Pilot with real telemetry', 'Connect a handful of live stations and validate against real conditions.'],
    ['2', 'Working session with field ops', 'Review scoring, recommendations and thresholds with your team on the ground.'],
    ['3', 'Phase 2 kickoff', 'Move from POC to a production rollout plan.'],
  ];
  const colW = 3.65, gap = 0.2, y0 = 2.65;
  steps.forEach((st, i) => {
    const x = 0.9 + i * (colW + gap);
    s.addShape(pres.ShapeType.roundRect, { x, y: y0, w: colW, h: 2.15, rectRadius: 0.08, fill: { color: NAVY_MID }, line: { type: 'none' } });
    s.addText(st[0], { x: x + 0.25, y: y0 + 0.2, w: 0.8, h: 0.6, fontFace: FONT_HEAD, bold: true, fontSize: 26, color: AMBER, margin: 0 });
    s.addText(st[1], { x: x + 0.25, y: y0 + 0.85, w: colW - 0.5, h: 0.6, fontFace: FONT_BODY, bold: true, fontSize: 13.5, color: WHITE, margin: 0, lineSpacing: 16 });
    s.addText(st[2], { x: x + 0.25, y: y0 + 1.4, w: colW - 0.5, h: 0.65, fontFace: FONT_BODY, fontSize: 10.5, color: 'D8C2B8', margin: 0, lineSpacing: 13 });
  });

  s.addShape(pres.ShapeType.line, { x: 0.9, y: 5.2, w: 11.5, h: 0, line: { color: '5C2C1C', width: 1 } });
  logoPlate(s, LOGO_CC, CC_RATIO, 0.9, 5.45, 0.9);
  logoPlate(s, LOGO_SM, SM_RATIO, PW - 0.9 - plateWidth(SM_RATIO, 0.9), 5.45, 0.9);
  s.addText('Thank you for your time.', { x: 0.9, y: 6.5, w: 5, h: 0.32, fontFace: FONT_BODY, fontSize: 12, color: 'B79C92', margin: 0 });
  s.addText('asset-intelligence-platform-silk.vercel.app', { x: 6.4, y: 6.5, w: 5.9, h: 0.32, fontFace: FONT_BODY, bold: true, fontSize: 12.5, color: AMBER, align: 'right', valign: 'middle', margin: 0 });
  addPageNum(s, 19, true);
}

pres.writeFile({ fileName: path.join(__dirname, 'CircumCircle_SunMobility_Pitch.pptx') }).then(() => {
  console.log('done');
});
