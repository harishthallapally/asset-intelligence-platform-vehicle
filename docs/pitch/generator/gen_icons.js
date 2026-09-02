const React = require('react');
const ReactDOMServer = require('react-dom/server');
const sharp = require('sharp');
const fs = require('fs');
const path = require('path');
const lu = require('react-icons/lu');

const ICONS = [
  'LuEye', 'LuTriangleAlert', 'LuTrendingUp', 'LuBrain', 'LuClipboardCheck',
  'LuDatabase', 'LuActivity', 'LuHeartPulse', 'LuTarget', 'LuLayoutDashboard',
  'LuMessageCircle', 'LuMapPin', 'LuBell', 'LuCircleCheck', 'LuRocket',
  'LuShieldCheck', 'LuUsers', 'LuBuilding2', 'LuCalendarClock', 'LuMail',
  'LuBatteryCharging', 'LuCpu', 'LuWorkflow', 'LuArrowRight', 'LuGauge',
  'LuWrench', 'LuClock', 'LuGlobe', 'LuNetwork', 'LuSparkles', 'LuLightbulb',
  'LuZap', 'LuServer', 'LuLayers',
];

// Circumcircle brand palette (circumcircle.in design tokens).
// Names are historical slots; values are the espresso/terracotta/amber identity.
const COLORS = {
  white: 'FFFFFF',
  navy: '38160D',   // --brand espresso
  teal: 'C56A3E',   // --accent-2 terracotta
  amber: 'D99A2B',  // --accent warm amber
};

const outDir = path.join(__dirname, 'icons');
if (!fs.existsSync(outDir)) fs.mkdirSync(outDir, { recursive: true });

async function run() {
  for (const name of ICONS) {
    const Icon = lu[name];
    if (!Icon) { console.error('missing', name); continue; }
    for (const [colorName, hex] of Object.entries(COLORS)) {
      // Render the icon component to full SVG markup. react-icons emits a root
      // <svg> carrying fill="none" stroke="currentColor" stroke-width=... —
      // those attributes ARE the icon. Stripping the root tag (an earlier bug
      // here) left bare <path> elements, which default to fill:black and no
      // stroke, so every icon rasterized as a solid black blob.
      let svg = ReactDOMServer.renderToStaticMarkup(
        React.createElement(Icon, { color: `#${hex}`, size: 512, strokeWidth: 2 })
      );
      // react-icons already emits xmlns/width/height/viewBox on the root svg —
      // re-injecting them makes libxml reject the doc ("Attribute width
      // redefined"). Only substitute currentColor, which is the one thing
      // that won't resolve outside a DOM.
      svg = svg.replace(/currentColor/g, `#${hex}`);
      const outPath = path.join(outDir, `${name}_${colorName}.png`);
      await sharp(Buffer.from(svg), { density: 384 }).resize(512, 512, { fit: 'contain', background: { r: 0, g: 0, b: 0, alpha: 0 } }).png().toFile(outPath);
    }
  }
  console.log('done, wrote', ICONS.length * Object.keys(COLORS).length, 'icons');
}

run().catch((e) => { console.error(e); process.exit(1); });
