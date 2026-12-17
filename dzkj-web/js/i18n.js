// UI strings. Persian is the second language of the original project, so the
// app ships both and flips `dir` when the language changes.

const EN = {
  'app.sub': 'PhoneRepairTools',
  'nav.catalog': 'Catalog',
  'nav.plans': 'Plans',
  'nav.admin': 'Admin',

  'catalog.eyebrow': 'Mobile motherboard studio',
  'catalog.title': 'BoardView catalog',
  'catalog.lede':
    'Pick a board, inspect its parts and nets, read the repair cases and run a symptom diagnosis. Everything runs offline in your browser.',
  'catalog.search': 'Search model, board number or SoC',
  'catalog.allBrands': 'All brands',
  'catalog.sortNew': 'Newest first',
  'catalog.sortOld': 'Oldest first',
  'catalog.sortAz': 'Model A–Z',
  'catalog.empty': 'No board matches that search.',
  'catalog.count': '{n} boards',

  'card.open': 'Open board',
  'card.bookmark': 'Bookmark',

  'badge.free': 'free',
  'badge.vip': 'vip',

  'wb.back': 'Back to catalog',
  'wb.cases': 'Repair cases',
  'wb.inspector': 'Inspector',
  'wb.symptoms': 'Fault symptoms',
  'wb.symptomsHint': 'e.g. no power, no charge, no display',
  'wb.save': 'Save note',
  'wb.diagnose': 'Intelligent diagnosis',
  'wb.filterParts': 'Filter components',
  'wb.selectHint': 'Select a component or pad',
  'wb.parts': 'Parts',
  'wb.nets': 'Nets',
  'wb.pads': 'Pads',
  'wb.sourceAuthored': 'authored board',
  'wb.sourceGenerated': 'illustrative layout',
  'wb.noteSaved': 'Note saved for {ref}.',
  'wb.noteGeneral': 'general',
  'wb.diagEmpty': 'Describe the symptoms first.',
  'wb.diagNoMatch': 'No case matches those symptoms yet.',
  'wb.diagFound': '{n} matching case(s)',
  'wb.locked': 'This board needs an active Pro or VIP plan.',
  'wb.unlock': 'View plans',

  'plans.title': 'Plans & subscription',
  'plans.lede': 'Payments run through a local mock gateway — no card data leaves the device.',
  'plans.current': 'Current plan',
  'plans.choose': 'Choose plan',
  'plans.active': 'Active',
  'plans.free': 'Included',
  'plans.days': '{n} days access',
  'plans.forever': 'no expiry',
  'plans.history': 'Transactions',
  'plans.empty': 'No transactions yet.',
  'plans.mock': 'Mock gateway',
  'plans.confirm': 'Confirm payment',
  'plans.cancel': 'Cancel',
  'plans.paid': 'Payment approved — {plan} is active.',
  'plans.amount': 'Amount',
  'plans.status': 'Status',
  'plans.plan': 'Plan',
  'plans.date': 'Date',
  'plans.approved': 'approved',

  'admin.title': 'Admin studio',
  'admin.lede': 'Import a BoardView file or review what this browser has stored.',
  'admin.import': 'BoardView import',
  'admin.importHint':
    'Paste a BoardView text (PARTS / PINS / NETS sections) or a DZKJ CAD JSON bundle.',
  'admin.importBtn': 'Import board',
  'admin.importOk': 'Imported {parts} parts, {nets} nets, {pads} pads.',
  'admin.importErr': 'Import failed: {msg}',
  'admin.sample': 'Load sample',
  'admin.stats': 'Local data',
  'admin.devices': 'Catalogue size',
  'admin.notes': 'Saved notes',
  'admin.bookmarks': 'Bookmarks',
  'admin.plan': 'Plan',
  'admin.reset': 'Reset local data',
  'admin.resetConfirm': 'Delete notes, bookmarks, transactions and imports?',
  'admin.imported': 'Imported boards',
  'admin.none': 'nothing yet',
};

const FA = {
  'app.sub': 'ابزار تعمیر موبایل',
  'nav.catalog': 'کاتالوگ',
  'nav.plans': 'پلن‌ها',
  'nav.admin': 'مدیریت',

  'catalog.eyebrow': 'استودیوی برد موبایل',
  'catalog.title': 'کاتالوگ BoardView',
  'catalog.lede':
    'یک برد انتخاب کنید، قطعات و شبکه‌هایش را ببینید، کیس‌های تعمیر را بخوانید و تشخیص علامت‌محور بگیرید. همه‌چیز آفلاین در مرورگر اجرا می‌شود.',
  'catalog.search': 'جستجوی مدل، شمارهٔ برد یا SoC',
  'catalog.allBrands': 'همهٔ برندها',
  'catalog.sortNew': 'جدیدترین',
  'catalog.sortOld': 'قدیمی‌ترین',
  'catalog.sortAz': 'الفبایی',
  'catalog.empty': 'هیچ بردی با این جستجو پیدا نشد.',
  'catalog.count': '{n} برد',

  'card.open': 'باز کردن برد',
  'card.bookmark': 'نشانه‌گذاری',

  'badge.free': 'رایگان',
  'badge.vip': 'ویژه',

  'wb.back': 'بازگشت به کاتالوگ',
  'wb.cases': 'کیس‌های تعمیر',
  'wb.inspector': 'بازرس',
  'wb.symptoms': 'علائم خرابی',
  'wb.symptomsHint': 'مثلاً روشن نمی‌شود، شارژ نمی‌شود، تصویر ندارد',
  'wb.save': 'ذخیرهٔ یادداشت',
  'wb.diagnose': 'تشخیص هوشمند',
  'wb.filterParts': 'فیلتر قطعات',
  'wb.selectHint': 'یک قطعه یا پد انتخاب کنید',
  'wb.parts': 'قطعات',
  'wb.nets': 'شبکه‌ها',
  'wb.pads': 'پدها',
  'wb.sourceAuthored': 'برد دست‌نویس',
  'wb.sourceGenerated': 'چیدمان نمایشی',
  'wb.noteSaved': 'یادداشت برای {ref} ذخیره شد.',
  'wb.noteGeneral': 'عمومی',
  'wb.diagEmpty': 'اول علائم را بنویسید.',
  'wb.diagNoMatch': 'هنوز کیسی با این علائم پیدا نشد.',
  'wb.diagFound': '{n} کیس مشابه',
  'wb.locked': 'این برد به پلن حرفه‌ای یا ویژهٔ فعال نیاز دارد.',
  'wb.unlock': 'مشاهدهٔ پلن‌ها',

  'plans.title': 'پلن‌ها و اشتراک',
  'plans.lede': 'پرداخت از درگاه شبیه‌سازی‌شدهٔ محلی انجام می‌شود — هیچ دادهٔ کارتی از دستگاه خارج نمی‌شود.',
  'plans.current': 'پلن فعلی',
  'plans.choose': 'انتخاب پلن',
  'plans.active': 'فعال',
  'plans.free': 'شامل',
  'plans.days': '{n} روز دسترسی',
  'plans.forever': 'بدون انقضا',
  'plans.history': 'تراکنش‌ها',
  'plans.empty': 'هنوز تراکنشی ثبت نشده.',
  'plans.mock': 'درگاه شبیه‌سازی',
  'plans.confirm': 'تأیید پرداخت',
  'plans.cancel': 'لغو',
  'plans.paid': 'پرداخت تأیید شد — پلن {plan} فعال است.',
  'plans.amount': 'مبلغ',
  'plans.status': 'وضعیت',
  'plans.plan': 'پلن',
  'plans.date': 'تاریخ',
  'plans.approved': 'تأیید‌شده',

  'admin.title': 'استودیوی مدیریت',
  'admin.lede': 'یک فایل BoardView وارد کنید یا دادهٔ ذخیره‌شده در این مرورگر را ببینید.',
  'admin.import': 'ورود BoardView',
  'admin.importHint': 'متن BoardView (بخش‌های PARTS / PINS / NETS) یا بستهٔ JSON کاد را بچسبانید.',
  'admin.importBtn': 'وارد کردن برد',
  'admin.importOk': '{parts} قطعه، {nets} شبکه و {pads} پد وارد شد.',
  'admin.importErr': 'ورود ناموفق: {msg}',
  'admin.sample': 'بارگذاری نمونه',
  'admin.stats': 'دادهٔ محلی',
  'admin.devices': 'اندازهٔ کاتالوگ',
  'admin.notes': 'یادداشت‌ها',
  'admin.bookmarks': 'نشانه‌ها',
  'admin.plan': 'پلن',
  'admin.reset': 'پاک‌کردن دادهٔ محلی',
  'admin.resetConfirm': 'یادداشت‌ها، نشانه‌ها، تراکنش‌ها و بردهای واردشده حذف شوند؟',
  'admin.imported': 'بردهای واردشده',
  'admin.none': 'هنوز چیزی نیست',
};

const DICT = { en: EN, fa: FA };

let lang = 'en';

export function setLang(next) {
  lang = next === 'fa' ? 'fa' : 'en';
  return lang;
}

export function getLang() {
  return lang;
}

export function t(key, vars) {
  const table = DICT[lang] || EN;
  let out = table[key] ?? EN[key] ?? key;
  if (vars) {
    for (const [k, v] of Object.entries(vars)) out = out.replaceAll(`{${k}}`, String(v));
  }
  return out;
}

export const isRTL = () => lang === 'fa';
