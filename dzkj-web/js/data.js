// DZKJ PhoneRepairTools — offline dataset.
//
// Mirrors the domain model of the original Flask app: devices belong to brands,
// a device owns components/nets/pads, and repair cases reference components by
// refdes. Boards for the three signature models are hand-authored; every other
// board is generated deterministically and is illustrative training data, not a
// verified schematic (same disclaimer the original project ships).

export const BRANDS = [
  { slug: 'apple', name: 'Apple', glyph: '\uf8ff' },
  { slug: 'samsung', name: 'Samsung', glyph: '\u25c8' },
  { slug: 'xiaomi', name: 'Xiaomi', glyph: '\u25cf' },
  { slug: 'google', name: 'Google', glyph: 'G' },
  { slug: 'oneplus', name: 'OnePlus', glyph: '1+' },
  { slug: 'huawei', name: 'Huawei', glyph: 'H' },
  { slug: 'nokia', name: 'Nokia', glyph: 'N' },
  { slug: 'motorola', name: 'Motorola', glyph: 'M' },
  { slug: 'sony', name: 'Sony', glyph: 'S' },
  { slug: 'lg', name: 'LG', glyph: 'L' },
  { slug: 'htc', name: 'HTC', glyph: 'H' },
];

// brand, model, codename, board label, year, radio, SoC, tier, board w/h (mm)
const RAW = [
  ['apple', 'iPhone 14 Pro', 'D73AP', '820-02568-A', 2022, '5G NR', 'Apple A16 Bionic', 'free', 68, 110],
  ['samsung', 'Galaxy S23 Ultra', 'dm3q', 'SM-S918B-REV0.8', 2023, '5G NR', 'Snapdragon 8 Gen 2 for Galaxy', 'vip', 72, 145],
  ['xiaomi', 'Redmi Note 12 Pro 5G', 'ruby', 'RUBY-MB-V1.2', 2022, '5G NR', 'MediaTek Dimensity 1080', 'free', 70, 145],
  ['apple', 'iPhone 15 Pro', 'iPhone16,1', '820-02750', 2023, '5G NR', 'Apple A17 Pro', 'free', 70, 135],
  ['apple', 'iPhone 16 Pro', 'iPhone17,1', '820-03078', 2024, '5G NR', 'Apple A18 Pro', 'free', 70, 138],
  ['apple', 'iPhone 13', 'iPhone14,5', '820-02100', 2021, '5G NR', 'Apple A15 Bionic', 'free', 68, 132],
  ['apple', 'iPhone 12', 'iPhone13,2', '820-01987', 2020, '5G NR', 'Apple A14 Bionic', 'free', 68, 130],
  ['apple', 'iPhone X', 'iPhone10,3', '820-00840', 2017, '4G LTE', 'Apple A11 Bionic', 'free', 66, 126],
  ['apple', 'iPhone 6s', 'iPhone8,1', '820-5500', 2015, '4G LTE', 'Apple A9', 'free', 66, 122],
  ['samsung', 'Galaxy S24 Ultra', 'e3q', 'SM-S928B', 2024, '5G NR', 'Snapdragon 8 Gen 3 for Galaxy', 'free', 72, 145],
  ['samsung', 'Galaxy S21 Ultra', 'p3s', 'SM-G998B', 2021, '5G NR', 'Samsung Exynos 2100', 'free', 72, 145],
  ['samsung', 'Galaxy S10', 'beyond1', 'SM-G973F', 2019, '4G LTE', 'Samsung Exynos 9820', 'free', 70, 138],
  ['samsung', 'Galaxy S8', 'dreamlte', 'SM-G950F', 2017, '4G LTE', 'Samsung Exynos 8895', 'free', 68, 135],
  ['samsung', 'Galaxy A52', '', '', 2021, '4G LTE', 'Snapdragon 720G', 'free', 70, 140],
  ['samsung', 'Galaxy Z Flip 5', '', '', 2023, '5G NR', 'Snapdragon 8 Gen 2 for Galaxy', 'vip', 70, 145],
  ['xiaomi', 'Xiaomi 13', '', '', 2022, '5G NR', 'Snapdragon 8 Gen 2', 'free', 70, 140],
  ['xiaomi', 'Poco F3', '', '', 2021, '5G NR', 'Snapdragon 870', 'free', 70, 140],
  ['google', 'Pixel 8 Pro', '', '', 2023, '5G NR', 'Google Tensor G3', 'free', 70, 140],
  ['google', 'Pixel 6', 'oriole', 'GB7N6', 2021, '5G NR', 'Google Tensor GS101', 'free', 70, 138],
  ['google', 'Pixel 4', '', '', 2019, '4G LTE', 'Snapdragon 855', 'free', 68, 130],
  ['oneplus', 'OnePlus 11', 'salami', 'CPH2449', 2023, '5G NR', 'Snapdragon 8 Gen 2', 'free', 72, 142],
  ['oneplus', 'OnePlus 9', '', '', 2021, '5G NR', 'Snapdragon 888', 'free', 70, 140],
  ['huawei', 'Huawei P30 Pro', 'VOG', 'VOG-L29', 2019, '4G LTE', 'HiSilicon Kirin 980', 'free', 70, 138],
  ['huawei', 'Huawei Mate 20 Pro', '', '', 2018, '4G LTE', 'HiSilicon Kirin 980', 'free', 70, 140],
  ['nokia', 'Nokia 3310', 'NHM-5', 'NSM-6', 2000, '2G GSM', 'Nokia custom platform', 'free', 58, 115],
  ['nokia', 'Nokia N95', 'RM-159', 'N95-1', 2007, '3G WCDMA', 'TI OMAP 2420', 'free', 65, 125],
  ['motorola', 'Motorola Razr 5G', 'smith', 'XT2071', 2020, '5G NR', 'Snapdragon 765G', 'free', 70, 140],
  ['motorola', 'Moto G (1st gen)', 'falcon', 'XT1032', 2013, '3G HSPA', 'Snapdragon 400', 'free', 66, 125],
  ['sony', 'Sony Xperia 1 V', 'pdx234', 'XQ-DQ54', 2023, '5G NR', 'Snapdragon 8 Gen 2', 'free', 70, 140],
  ['lg', 'LG V20', 'h910', 'H910', 2016, '4G LTE', 'Snapdragon 820', 'free', 68, 132],
  ['htc', 'HTC U11', '', '', 2017, '4G LTE', 'Snapdragon 835', 'free', 68, 132],
];

export const DEVICES = RAW.map((r, i) => ({
  id: i + 1,
  brand: r[0],
  model: r[1],
  codename: r[2],
  board: r[3],
  year: r[4],
  radio: r[5],
  soc: r[6],
  tier: r[7],
  w: r[8],
  h: r[9],
  brandName: (BRANDS.find((b) => b.slug === r[0]) || {}).name || r[0],
}));

export const PLANS = [
  {
    code: 'free',
    name_en: 'Free',
    name_fa: 'رایگان',
    price_irr: 0,
    days: 0,
    perks_en: ['Full free catalog', 'BoardView viewer', 'Local notes'],
    perks_fa: ['کاتالوگ رایگان', 'نمایش BoardView', 'یادداشت محلی'],
  },
  {
    code: 'pro',
    name_en: 'Pro monthly',
    name_fa: 'حرفه‌ای ماهانه',
    price_irr: 4500000,
    days: 30,
    perks_en: ['Every VIP board', 'Repair case library', 'Diagnosis engine'],
    perks_fa: ['همهٔ بردهای VIP', 'کتابخانهٔ کیس‌ها', 'موتور تشخیص'],
  },
  {
    code: 'vip',
    name_en: 'VIP annual',
    name_fa: 'وی‌آی‌پی سالانه',
    price_irr: 39000000,
    days: 365,
    perks_en: ['Everything in Pro', 'BoardView import', 'Priority cases'],
    perks_fa: ['همهٔ امکانات حرفه‌ای', 'ورود BoardView', 'کیس‌های ویژه'],
  },
];

// Repair cases: `tags` drive the symptom matcher, `refs` highlight components.
export const CASES = [
  {
    id: 'c1',
    title_en: 'No power — dead board',
    title_fa: 'روشن نمی‌شود — برد مرده',
    snippet_en: 'Check PP_VCC_MAIN for a short to ground, then verify the main PMIC rails come up in order.',
    snippet_fa: 'ابتدا PP_VCC_MAIN را از نظر اتصال کوتاه به زمین بررسی کنید، سپس ترتیب بالا آمدن ریل‌های PMIC را چک کنید.',
    tags: ['no power', 'dead', 'not booting', 'روشن', 'مرده', 'بوت'],
    refs: ['U2700', 'U3100', 'C1200'],
  },
  {
    id: 'c2',
    title_en: 'No charge — VBUS present, no current',
    title_fa: 'شارژ نمی‌شود — VBUS هست، جریان نیست',
    snippet_en: 'Measure VBUS at the port flex, then the charging IC output. A shorted boost coil kills the rail.',
    snippet_fa: 'VBUS را روی فلکس پورت و سپس خروجی آی‌سی شارژ اندازه بگیرید. سیم‌پیچ بوست اتصال‌کوتاه، ریل را از کار می‌اندازد.',
    tags: ['no charge', 'charging', 'charge', 'شارژ', 'جریان'],
    refs: ['U3300', 'L2900', 'J4500'],
  },
  {
    id: 'c3',
    title_en: 'No display — backlight but black image',
    title_fa: 'تصویر ندارد — بک‌لایت هست، تصویر نیست',
    snippet_en: 'Confirm the display connector is seated, then probe the display PMIC rails and the MIPI pair.',
    snippet_fa: 'اتصال کانکتور نمایشگر را بررسی کنید، سپس ریل‌های PMIC نمایشگر و جفت MIPI را اندازه بگیرید.',
    tags: ['no display', 'black screen', 'display', 'screen', 'تصویر', 'صفحه'],
    refs: ['J4300', 'U4600'],
  },
  {
    id: 'c4',
    title_en: 'Liquid damage — corroded pads',
    title_fa: 'آب‌خوردگی — پدهای خورده',
    snippet_en: 'Ultrasonic clean, then inspect the shield frames. Reball the SoC only after the rails are stable.',
    snippet_fa: 'شست‌وشوی اولتراسونیک، سپس بازرسی فریم‌های شیلد. ریبال SoC فقط بعد از پایدار شدن ریل‌ها.',
    tags: ['water', 'liquid', 'corrosion', 'آب', 'رطوبت', 'خورده'],
    refs: ['U1000', 'U2700'],
  },
  {
    id: 'c5',
    title_en: 'No audio on earpiece',
    title_fa: 'صدای گوشی قطع است',
    snippet_en: 'Swap the earpiece first, then check the audio codec supply and the speaker amp output.',
    snippet_fa: 'ابتدا اسپیکر گوشی را تعویض کنید، سپس تغذیهٔ کدک صدا و خروجی آمپلی‌فایر را بررسی کنید.',
    tags: ['audio', 'sound', 'speaker', 'earpiece', 'صدا', 'اسپیکر'],
    refs: ['U4900'],
  },
  {
    id: 'c6',
    title_en: 'No cellular service',
    title_fa: 'آنتن / سرویس ندارد',
    snippet_en: 'Check the antenna spring contacts and the RF transceiver supply; a lifted pad is the usual culprit.',
    snippet_fa: 'کنتاکت‌های فنری آنتن و تغذیهٔ ترنسیور RF را بررسی کنید؛ معمولاً پد بلندشده مقصر است.',
    tags: ['no service', 'signal', 'antenna', 'sim', 'آنتن', 'سیمکارت', 'شبکه'],
    refs: ['U7000', 'FL2600'],
  },
  {
    id: 'c7',
    title_en: 'Battery drains fast / gets hot',
    title_fa: 'باتری سریع خالی می‌شود / داغ می‌کند',
    snippet_en: 'Measure standby current, then thermal-cam the board. A leaky cap on a PMIC rail is common.',
    snippet_fa: 'جریان آماده‌به‌کار را اندازه بگیرید، سپس با دوربین حرارتی برد را بررسی کنید. خازن نشتی روی ریل PMIC شایع است.',
    tags: ['battery', 'drain', 'hot', 'heat', 'باتری', 'داغ', 'خالی'],
    refs: ['J4200', 'U2700', 'C1201'],
  },
  {
    id: 'c8',
    title_en: 'No camera / rear camera fails',
    title_fa: 'دوربین کار نمی‌کند',
    snippet_en: 'Reseat the camera flex, verify its supply rail, then test with a known-good module.',
    snippet_fa: 'فلکس دوربین را دوباره جا بزنید، ریل تغذیهٔ آن را بررسی و با ماژول سالم تست کنید.',
    tags: ['camera', 'cam', 'دوربین'],
    refs: ['J4400'],
  },
  {
    id: 'c9',
    title_en: 'Touch not responding',
    title_fa: 'تاچ کار نمی‌کند',
    snippet_en: 'Check the touch flex and its I2C lines; a failed pull-up resistor reads open.',
    snippet_fa: 'فلکس تاچ و خطوط I2C آن را بررسی کنید؛ مقاومت پول‌آپ سوخته به‌صورت باز خوانده می‌شود.',
    tags: ['touch', 'digitizer', 'تاچ', 'لمس'],
    refs: ['J4300', 'U4600'],
  },
  {
    id: 'c10',
    title_en: 'Boot loop / restarts',
    title_fa: 'ری‌استارت می‌شود / بوت‌لوپ',
    snippet_en: 'Watch the PMIC sequence for a rail that drops. NAND corruption shows the same symptom.',
    snippet_fa: 'ترتیب PMIC را زیر نظر بگیرید تا ریل افت‌کننده را بیابید. خرابی NAND هم همین نشانه را دارد.',
    tags: ['boot loop', 'restart', 'reboot', 'ری‌استارت', 'بوت'],
    refs: ['U2700', 'U5200'],
  },
];

// ---------------------------------------------------------------- boards

const NET_BOOK = {
  PP_VCC_MAIN: { category: 'power', v: 4.2, diode: 0.42, ohm: 120 },
  PP1V8: { category: 'power', v: 1.8, diode: 0.38, ohm: 240 },
  PP3V0: { category: 'power', v: 3.0, diode: 0.4, ohm: 180 },
  VBUS: { category: 'power', v: 5.0, diode: 0.55, ohm: 90 },
  GND: { category: 'ground', v: 0, diode: 0.0, ohm: 0 },
  I2C_SCL: { category: 'clock', v: 1.8, diode: 0.62, ohm: 1200 },
  I2C_SDA: { category: 'data', v: 1.8, diode: 0.62, ohm: 1200 },
  DISP_RST: { category: 'data', v: 1.8, diode: 0.6, ohm: 900 },
  CAM_MIPI: { category: 'data', v: 1.2, diode: 0.58, ohm: 760 },
  BAT_NTC: { category: 'data', v: 1.1, diode: 0.7, ohm: 10000 },
  SPK_L: { category: 'data', v: 0, diode: 0.5, ohm: 8 },
  RF_IN: { category: 'rf', v: 0, diode: 0.45, ohm: 50 },
  NC: { category: 'nc', v: null, diode: null, ohm: null },
};

const PAD_NETS = ['PP_VCC_MAIN', 'PP1V8', 'GND', 'GND', 'PP3V0', 'I2C_SCL', 'I2C_SDA', 'NC'];

function hash(str) {
  let h = 2166136261;
  for (let i = 0; i < str.length; i += 1) {
    h ^= str.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return h >>> 0;
}

function rng(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

// Hand-authored signature boards, in the spirit of the original DEMO_PARTS.
const HAND_BOARDS = {
  'iPhone 14 Pro': [
    ['U1000', 'SoC A16', 'APL1W10', 'BGA', 'top', 34, 38],
    ['U2700', 'Main PMIC', '338S00843', 'BGA', 'top', 47, 46],
    ['U3300', 'Charging IC', 'SN2611A0', 'QFN', 'top', 17, 88],
    ['U3100', 'Boost IC', 'TPS61280', 'QFN', 'top', 21, 68],
    ['U4600', 'Display PMIC', '338S00762', 'QFN', 'bottom', 52, 96],
    ['U4900', 'Audio codec', '338S00537', 'BGA', 'bottom', 46, 78],
    ['U5200', 'NAND', 'KICM223', 'BGA', 'top', 24, 22],
    ['U7000', 'RF transceiver', '338S00772', 'BGA', 'top', 56, 20],
    ['J4200', 'Battery connector', '', 'FPC', 'bottom', 12, 104],
    ['J4300', 'Display connector', '', 'FPC', 'bottom', 60, 104],
    ['J4400', 'Rear camera', '', 'FPC', 'top', 58, 60],
    ['J4500', 'Charge port flex', '', 'FPC', 'bottom', 26, 106],
    ['FL2600', 'RF filter', '', 'SOT', 'top', 62, 30],
    ['L2900', 'Boost coil', '', 'SMD2', 'top', 16, 76],
    ['TP100', 'VBUS test point', '', 'TESTPOINT', 'top', 20, 96],
  ],
  'Galaxy S23 Ultra': [
    ['U1000', 'SoC 8 Gen 2', 'SM8550', 'BGA', 'top', 36, 52],
    ['U2700', 'Main PMIC', 'PM8550', 'BGA', 'top', 50, 60],
    ['U3300', 'Charging IC', 'S2MPS23', 'QFN', 'top', 18, 118],
    ['U3100', 'Boost IC', 'S2MPS22', 'QFN', 'top', 24, 96],
    ['U4600', 'Display PMIC', 'S2DOS05', 'QFN', 'bottom', 54, 128],
    ['U4900', 'Audio codec', 'CS47L93', 'BGA', 'bottom', 44, 104],
    ['U5200', 'UFS storage', 'KLUDG4', 'BGA', 'top', 26, 30],
    ['U6100', 'Wi-Fi / BT', 'BCM4389', 'BGA', 'top', 60, 26],
    ['U7000', 'RF transceiver', 'S5123', 'BGA', 'top', 62, 44],
    ['J4200', 'Battery connector', '', 'FPC', 'bottom', 14, 138],
    ['J4300', 'Display connector', '', 'FPC', 'bottom', 62, 138],
    ['J4400', 'Rear camera', '', 'FPC', 'top', 60, 78],
    ['J4500', 'Charge port flex', '', 'FPC', 'bottom', 28, 140],
    ['FL2600', 'RF filter', '', 'SOT', 'top', 66, 34],
    ['L2900', 'Boost coil', '', 'SMD2', 'top', 16, 104],
    ['TP100', 'VBUS test point', '', 'TESTPOINT', 'top', 22, 130],
  ],
  'Redmi Note 12 Pro 5G': [
    ['U1000', 'SoC Dimensity 1080', 'MT6877', 'BGA', 'top', 35, 60],
    ['U2700', 'Main PMIC', 'MT6360', 'BGA', 'top', 49, 68],
    ['U3300', 'Charging IC', 'MT6360', 'QFN', 'top', 18, 120],
    ['U3100', 'Boost IC', 'SGM41513', 'QFN', 'top', 25, 100],
    ['U4600', 'Display PMIC', 'MT6373', 'QFN', 'bottom', 52, 128],
    ['U4900', 'Audio codec', 'MT6359', 'BGA', 'bottom', 43, 106],
    ['U5200', 'UFS storage', 'KM8F8001', 'BGA', 'top', 25, 34],
    ['U6100', 'Wi-Fi / BT', 'MT7921', 'BGA', 'top', 58, 30],
    ['U7000', 'RF transceiver', 'MT6177', 'BGA', 'top', 60, 48],
    ['J4200', 'Battery connector', '', 'FPC', 'bottom', 14, 138],
    ['J4300', 'Display connector', '', 'FPC', 'bottom', 60, 138],
    ['J4400', 'Rear camera', '', 'FPC', 'top', 58, 80],
    ['J4500', 'Charge port flex', '', 'FPC', 'bottom', 27, 140],
    ['FL2600', 'RF filter', '', 'SOT', 'top', 64, 38],
    ['L2900', 'Boost coil', '', 'SMD2', 'top', 16, 108],
    ['TP100', 'VBUS test point', '', 'TESTPOINT', 'top', 21, 132],
  ],
};

const PKG_SIZE = {
  BGA: [7, 7],
  QFN: [5, 5],
  SMD2: [3, 2],
  FPC: [9, 4],
  SOT: [2.4, 1.6],
  TESTPOINT: [1.6, 1.6],
};

const GENERIC_PARTS = [
  ['U1000', 'SoC', 'BGA'],
  ['U2700', 'Main PMIC', 'BGA'],
  ['U3300', 'Charging IC', 'QFN'],
  ['U3100', 'Boost IC', 'QFN'],
  ['U4600', 'Display PMIC', 'QFN'],
  ['U4900', 'Audio codec', 'BGA'],
  ['U5200', 'Storage', 'BGA'],
  ['U6100', 'Wi-Fi / BT', 'BGA'],
  ['U7000', 'RF transceiver', 'BGA'],
  ['J4200', 'Battery connector', 'FPC'],
  ['J4300', 'Display connector', 'FPC'],
  ['J4400', 'Rear camera', 'FPC'],
  ['J4500', 'Charge port flex', 'FPC'],
  ['FL2600', 'RF filter', 'SOT'],
  ['L2900', 'Boost coil', 'SMD2'],
  ['C1200', 'Bulk cap', 'SMD2'],
  ['C1201', 'Decoupling cap', 'SMD2'],
  ['TP100', 'VBUS test point', 'TESTPOINT'],
];

/**
 * Build a CAD bundle for a device.
 * Shape matches the original /api/devices/<id>/cad payload so the renderer and
 * the inspector can be swapped between the two implementations.
 */
export function buildBoard(device) {
  const board = { w: device.w, h: device.h };
  const hand = HAND_BOARDS[device.model];
  const rand = rng(hash(`${device.brand}:${device.model}`));
  const components = [];
  const pads = [];

  const layout = hand
    ? hand.map((p) => ({ ref: p[0], name: p[1], code: p[2], pkg: p[3], side: p[4], x: p[5], y: p[6] }))
    : GENERIC_PARTS.map((p) => {
        const pkg = p[2];
        const [pw, ph] = PKG_SIZE[pkg];
        const margin = 10;
        return {
          ref: p[0],
          name: p[1],
          code: '',
          pkg,
          side: pkg === 'FPC' ? 'bottom' : 'top',
          x: margin + rand() * (board.w - margin * 2 - pw),
          y: margin + rand() * (board.h - margin * 2 - ph),
        };
      });

  layout.forEach((c, ci) => {
    const [pw, ph] = PKG_SIZE[c.pkg] || [4, 4];
    const id = ci + 1;
    components.push({
      id,
      ref_des: c.ref,
      name: c.name,
      ic_code: c.code || null,
      package_type: c.pkg,
      side: c.side,
      x_mm: round(c.x),
      y_mm: round(c.y),
      width_mm: pw,
      height_mm: ph,
      rotation_deg: c.pkg === 'FPC' ? 90 : 0,
    });

    const count = c.pkg === 'BGA' ? 8 : c.pkg === 'QFN' ? 6 : c.pkg === 'FPC' ? 6 : 2;
    for (let i = 0; i < count; i += 1) {
      const netName = PAD_NETS[(ci + i) % PAD_NETS.length];
      const col = i % 3;
      const row = Math.floor(i / 3);
      pads.push({
        id: pads.length + 1,
        component_id: id,
        pin_number: String(i + 1),
        pin_name: netName === 'GND' ? 'GND' : netName,
        net_name: netName,
        rel_x_mm: round((col - 1) * (pw / 3)),
        rel_y_mm: round((row - 0.5) * (ph / 3)),
        diameter_mm: 0.32,
      });
    }
  });

  const nets = Object.keys(NET_BOOK)
    .filter((n) => pads.some((p) => p.net_name === n))
    .map((name, i) => ({
      id: i + 1,
      name,
      category: NET_BOOK[name].category,
      nominal_voltage: NET_BOOK[name].v,
      diode_reading: NET_BOOK[name].diode,
      resistance_ohm: NET_BOOK[name].ohm,
    }));

  return {
    source: hand ? 'authored' : 'generated',
    device: {
      ...device,
      board_width_mm: board.w,
      board_height_mm: board.h,
    },
    components,
    nets,
    pads,
  };
}

function round(v) {
  return Math.round(v * 10) / 10;
}

/**
 * BoardView importer — accepts the same PARTS / PINS / NETS text the original
 * Flask app parses in app/parsers.py.
 * @returns {{components: Array, pads: Array, nets: Array}}
 */
export function parseBoardView(text) {
  if (typeof text !== 'string') throw new Error('BoardView input must be text');
  if (text.length > 4 * 1024 * 1024) throw new Error('BoardView input too large');

  const trimmed = text.trim();
  if (trimmed.startsWith('{')) {
    const data = JSON.parse(trimmed);
    const comps = data.parts || data.components;
    if (!Array.isArray(comps)) throw new Error('Invalid CAD JSON bundle');
    return {
      components: comps.map((p, i) => ({
        id: i + 1,
        ref_des: p.ref_des || p.ref || p.name || `U${i}`,
        name: p.name || p.ref_des || `U${i}`,
        ic_code: p.ic_code || null,
        package_type: p.package_type || 'SMD2',
        side: p.side === 'bottom' ? 'bottom' : 'top',
        x_mm: num(p.x_mm, 0),
        y_mm: num(p.y_mm, 0),
        width_mm: Math.max(0.8, num(p.width_mm, 0.8)),
        height_mm: Math.max(0.8, num(p.height_mm, 0.8)),
        rotation_deg: num(p.rotation_deg, 0),
      })),
      pads: (data.pins || data.pads || []).map((p, i) => ({
        id: i + 1,
        ref_des: p.ref_des || p.component || p.ref || '',
        pin_number: String(p.pin_number || p.pin || '1'),
        pin_name: p.pin_name || '',
        net_name: p.net_name || p.net || 'NC',
        rel_x_mm: num(p.rel_x_mm ?? p.x, 0),
        rel_y_mm: num(p.rel_y_mm ?? p.y, 0),
        diameter_mm: Math.max(0.1, num(p.diameter_mm ?? p.diameter, 0.3)),
      })),
      nets: (data.nets || []).map((n, i) => ({ id: i + 1, name: n.name || `NET${i}`, ...n })),
    };
  }

  if (!/^\s*(BRDOUT|PARTS|NAILS|PINS)\b/im.test(text)) {
    throw new Error('No BRDOUT/PARTS/PINS or NAILS sections found');
  }

  const section = (name) => {
    const m = new RegExp(`^\\s*${name}\\s*:?\\s*$`, 'im').exec(text);
    if (!m) return '';
    const tail = text.slice(m.index + m[0].length);
    const next = /^\s*(BRDOUT|PARTS|PINS|NAILS|NETS|END)\s*:?\s*$/im.exec(tail);
    return next ? tail.slice(0, next.index) : tail;
  };

  const parts = new Map();
  const nets = new Map();
  const pads = [];

  for (const line of section('PARTS').split('\n')) {
    const s = line.trim();
    if (!s || s.startsWith('#') || s.startsWith(';')) continue;
    const tok = s.split(/[\s,|]+/);
    if (['refdes', 'part', 'name'].includes(tok[0].toLowerCase())) continue;
    if (tok.length < 2) continue;
    parts.set(tok[0], {
      ref_des: tok[0],
      name: tok[1],
      ic_code: tok[2] && tok[2] !== '-' ? tok[2] : null,
      package_type: 'BGA',
      side: 'top',
      x_mm: num(tok[3], 0),
      y_mm: num(tok[4], 0),
      width_mm: Math.max(0.8, num(tok[5], 0.8)),
      height_mm: Math.max(0.8, num(tok[6], 0.8)),
      rotation_deg: 0,
    });
  }

  const netSection = section('NETS') || section('BRDOUT');
  for (const line of netSection.split('\n')) {
    const s = line.trim();
    if (!s || s.startsWith('#') || s.startsWith(';')) continue;
    const tok = s.split(/[\s,|]+/);
    const name = tok[0];
    if (!name || ['net', 'netname', 'name', 'brdout'].includes(name.toLowerCase())) continue;
    if (['PARTS', 'PINS', 'NAILS'].includes(name)) continue;
    nets.set(name, {
      name,
      category: /^GND|^GROUND$/i.test(name)
        ? 'ground'
        : /^(PP|VCC|VBUS)/i.test(name)
          ? 'power'
          : 'data',
      nominal_voltage: null,
      diode_reading: null,
      resistance_ohm: null,
    });
  }

  for (const line of (section('PINS') || section('NAILS')).split('\n')) {
    const s = line.trim();
    if (!s || s.startsWith('#') || s.startsWith(';')) continue;
    const tok = s.split(/[\s,|]+/);
    if (['part', 'refdes', 'pin', 'pin_number'].includes(tok[0].toLowerCase())) continue;
    if (tok.length < 3) continue;
    let ref;
    let pin;
    let net;
    if (parts.has(tok[0])) {
      [ref, pin, net] = tok;
    } else if (parts.has(tok[1])) {
      [pin, ref, net] = tok;
    } else {
      [ref, pin, net] = tok;
    }
    if (!parts.has(ref)) {
      parts.set(ref, {
        ref_des: ref,
        name: ref,
        ic_code: null,
        package_type: 'SMD2',
        side: 'top',
        x_mm: 0,
        y_mm: 0,
        width_mm: 1,
        height_mm: 1,
        rotation_deg: 0,
      });
    }
    if (!nets.has(net)) {
      nets.set(net, {
        name: net,
        category: /^GND$/i.test(net) ? 'ground' : /^(PP|VCC|VBUS)/i.test(net) ? 'power' : 'data',
        nominal_voltage: null,
        diode_reading: null,
        resistance_ohm: null,
      });
    }
    pads.push({
      ref_des: ref,
      pin_number: String(pin),
      pin_name: String(pin),
      net_name: net,
      rel_x_mm: num(tok[3], 0),
      rel_y_mm: num(tok[4], 0),
      diameter_mm: Math.max(0.1, num(tok[5], 0.3)),
    });
  }

  if (!parts.size) throw new Error('No parts parsed from PARTS section');

  const components = [...parts.values()].map((p, i) => ({ id: i + 1, ...p }));
  const byRef = new Map(components.map((c) => [c.ref_des, c.id]));
  return {
    components,
    pads: pads.map((p, i) => ({ id: i + 1, component_id: byRef.get(p.ref_des), ...p })),
    nets: [...nets.values()].map((n, i) => ({ id: i + 1, ...n })),
  };
}

function num(v, fallback = 0) {
  const n = Number.parseFloat(v);
  return Number.isFinite(n) ? n : fallback;
}
