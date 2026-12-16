# ai-cli

[![CI](https://github.com/legolasoriginall/ai-cli/actions/workflows/ci.yml/badge.svg)](https://github.com/legolasoriginall/ai-cli/actions/workflows/ci.yml)
[![Pages](https://github.com/legolasoriginall/ai-cli/actions/workflows/pages.yml/badge.svg)](https://legolasoriginall.github.io/ai-cli/)
![Version](https://img.shields.io/badge/version-6.2.0-blue)
![Python](https://img.shields.io/badge/python-3.11%2B-blue)
![License](https://img.shields.io/badge/license-MIT-green)

دستیار خط فرمان برای لینوکس — مدل محلی (Hugging Face) یا مدل‌های ابری رایگان.
بدون کلید API، بدون ثبت‌نام، بدون ارسال داده به بیرون (در حالت `local`).

**[صفحه وب پروژه](https://legolasoriginall.github.io/ai-cli/)** — معرفی کامل و نصب سریع؛ در همان صفحه با دکمهٔ «گفتگو با هوش مصنوعی» می‌توانید مستقیم با یک مدل زنده چت کنید (بدون کلید؛ یا با نود محلی `ai node` خودتان).

```bash
ai "چطور فایل‌های بزرگ‌تر از ۱ گیگ را پیدا کنم؟"
ai --command-only "لیست پورت‌های باز TCP"
ai --execute --dry-run "نمایش مصرف دیسک /var"
```

## عامل کدنویسی (`ai code`)

 با اجرای `ai` (یا `ai code`) وارد یک محیط تعاملی به سبک Claude Code میشوید:
 کار را به زبان ساده مینویسید و مدل فایلهارا میخواند، تغییر میدهد و دستورات
 امن را اجرا میکند — بدون منوی شمارهدار و بدون پرامپت گیجکننده.

```
❯ پیدا کن کدوم تستها به wifi مربوطن و یه خلاصه بده

  Read(tests/test_wifi_pentest.py)
  Bash(python3 -m pytest -q tests/test_wifi_pentest.py)

  ...خلاصهٔ مدل
```

ابزارها: `read`، `list`، `grep` (جستجوی regex درونپروژه)، `bash`، `batch`، `webfetch`، `websearch`، `session_search`، `mcp`، `discover_tools`، `bg`، `jobs`، `write`، `edit`، `multiedit`، `todo`. هر تغییر فایل قبل از نوشتن
backup میگیرد (`ai recover <path>`). دستورات خطرناک قبل از اجرا تأیید میخواهند
(`/yes` آنها را تأیید خودکار میکند). مسیرهای خارج از پوشهٔ پروژه نیاز به
`ai grant <path> [read|write]` دارند. بلوک‌های JSON ساخت‌یافته هم در کنار
بلوک‌های fenced قدیمی پذیرفته می‌شوند؛ مثلاً `{"tool": "read", "path": "x.py"}`
(برای `write` فیلد `content`، برای `edit` فیلدهای `old`/`new` و برای `bash`
فیلد `command`). فراخوانی‌های متوالی فقط‌خواندنی (`read`/`list`/`grep`/`discover_tools`/`jobs`/`session_search`) در یک پاسخ مدل به‌صورت موازی (حداکثر ۴ worker) اجرا می‌شوند و ترتیب خروجی/رویدادهای نمایش‌داده‌شده بدون تغییر می‌ماند.

دستورات داخلی: `/help`، `/model <id>`، `/provider <name>`، `/cwd <path>`،
`/yes`، `/grant <path>`، `/diff`، `/compact`، `/skills [name]`، `/memory [query|add text]`، `/short`، `/clear`، `/resume <name>`، `/exit`.

عامل بعد از تغییر فایلها تلاش میکند تستهای مربوطه را با `bash` اجرا و نتیجهٔ واقعی
را بخواند، سپس در سه خط «تغییرات / تأییدشده / باقیمانده» گزارش دهد (الهامگرفته از
حلقهٔ AlphaCode: درک → اقدام → مشاهده → تأیید). `/diff` تغییرات git را نشان میدهد.

برای اجرای یک کار و خروج: `ai code "task"` یا `ai run "task"`.
ادامهٔ جلسه: `ai code --resume [name]`.

برای مدلهای رایگان ضعیفتر از `ai code --short` استفاده کنید: پرامپت سیستم به سه ابزار `read` / `write` / `bash` محدود میشود و قالب ابزارها کوتاهتر است (داخل REPL با `/short` تغییر میدهد). `/skills` فهرست مهارتها را نشان میدهد و `/skills <name>` متن کامل مهارت را وارد context مدل میکند؛ `/memory add <text>` یک واقعیت را ذخیره میکند و `/memory <query>` خاطرات مرتبط را بازیابی میکند.

برای CI و اسکریپتها: `ai code --json "task"` یک JSON معتبر شامل رویدادهای `tool`، `final` و `error` چاپ میکند و `ai code --ndjson "task"` هر رویداد را در یک خط جداگانه پخش میکند. خروجی انسانی در این حالتها ساکت است و کد خروجی ۱ به معنای خطای مدل است.

**مثال JSON:**
```bash
ai code --json "ایجاد یک فایل hello.py که Hello World چاپ کند"
```
خروجی:
```json
{"event":"tool","tool":"write","target":"hello.py","result":"Wrote 28 bytes to hello.py (backup saved)"}
{"event":"tool","tool":"bash","target":"python3 hello.py","result":"Hello World\n[exit 0]"}
{"event":"final","text":"Task complete. Created hello.py and verified it runs."}
```

**مثال NDJSON (برای streaming در CI):**
```bash
ai code --ndjson "ایجاد یک اسکریپت ساده" | while IFS= read -r line; do
  echo "Event: $line"
done
```
هر خط یک JSON معتبر است:
```json
{"event":"tool","tool":"write","target":"script.py","result":"Wrote 45 bytes..."}
{"event":"tool","tool":"bash","target":"python3 script.py","result":"Output...\n[exit 0]"}
{"event":"final","text":"Done."}
```

**پارسی در اسکریپت:**
```bash
ai code --json "task" | jq -r 'select(.event=="final") | .text'
```

عامل قبل از هر کار بهطور خودکار context را جمع میکند: انتهای جلسهٔ ذخیرهشده،
خاطرات مرتبط، فهرست مهارتها و لیست `todo` را وارد پرامپت میکند — بنابراین
`ai code --resume [name]` واقعاً continuity دارد. جلسه بعد از هر turn هم ذخیره
میشود، نه فقط هنگام خروج. `ai code --resume` (بدون نام) آخرین جلسه را برمیدارد
و `ai repl` معادل `ai code` است.

حلقهٔ AlphaCode کاملتر شد: `/plan` از مدل یک نقشهٔ کوتاه میگیرد و آنرا وارد
context میکند، ابزار `todo` چکلیست مراحل را نگه میدارد، و `/poke` مدل را وادار
به ادامه و تأیید کار میکند. `/swarm "<goal>"`، `/doctor`، `/models` و `/sessions`
دستورات موجود `ai` را از داخل REPL و از همان گیت امنیتی اجرا میکنند. ابزار
`webfetch` صفحات عمومی را میخواند و با بررسی IP، مانع هدفهای لوکال/خصوصی و
redirect به آنها میشود (SSRF heuristic).

رنگ خروجی شبیه AlphaCode با نقطهٔ رنگی قبل از هر ابزار (`● Read`) نمایش داده
میشود؛ `/theme color` و `/theme plain` آنرا کنترل میکنند (`NO_COLOR` هم رعایت
میشود). `/tools [filter]` فهرست ابزارها را میدهد، `bg` دستورات طولانی را در
پسزمینه اجرا میکند و `/jobs` خروجی آنها را نشان میدهد، و `/initiative` از مدل
میخواهد ۱ تا ۳ گام بعدی را پیشنهاد دهد. حجم context هم بهطور خودکار محدود میشود
(۱۲ هزار کاراکتر در حالت عادی و ۴ هزار در حالت `--short`) تا پرامپتهای طولانی
مدلهای رایگان را خفه نکنند.

ابزار `websearch` بدون کلید API جستجوی عمومی میکند (endpoint رایگان DuckDuckGo،
با fallback به Instant Answer) و نتایج را همانند `/websearch` وارد context مدل
میکند. تمام درخواستها از همان `safe_url` میگذرند: فقط http(s) عمومی، بدون
credential، و مسدودکردن IP لوکال/خصوصی حتی بعد از redirect.

ابزار `mcp` سرورهای پیکربندیشدهٔ MCP را از همان مسیر امن `ai mcp call` فراخوانی
میکند (`/mcp` فهرست آنها را نشان میدهد)، `session_search` در جلسههای قدیمی جستجو
میکند، `batch` چند دستور را پشت سر هم و هرکدام از گیت امنیتی عبور میدهد و
`multiedit` چند ویرایش را یکجا اعمال میکند (هرکدام backup جداگانه دارد).

چهار قابلیت دیگه از AlphaCode اضافه شدند:

- **هوکهای چرخهٔ حیات** — در `~/.ai-cli.json` یک بلوک `hooks` با `turn_start`،
  `pre_tool`، `post_tool`، `turn_end` و `pre_tool_timeout_ms` تعریف کنید. تمام
  هوکها از همان گیت مجوز و لاگ audit عبور میکنند و محیط ترمینال را به ارث
  میبرند. `pre_tool` یک دروازه است: خروج ناصفر ابزار را مسدود میکند، ولی در
  صورت timeout fail-open میشود تا عامل گیر نکند. `/hooks` فهرست آنها را نشان
  میدهد و رویداد `hook` در خروجی JSON/NDJSON هم منتشر میشود.
- **وظایف زمانبندیشده** — `ai schedule create "task" --in-minutes 15` یک کار
  یکباره و `--every-minutes 1440` یک کار تکرارشونده میسازد (`--at` هم timestamps
  RFC 3339 میپذیرد). `ai schedule list|pause|resume|cancel` آنها را مدیریت
  میکند و `ai schedule run-due` هر کار سررسیدشده را با یک جلسهٔ تازه اجرا
  میکند. داخل REPL ابزار `schedule` و دستور `/schedule` همین کارها را میکنند.
  هر اجرا قبل از شروع ثبت میشود تا در صورت سقوط سیستم کار تکرار نشود.
- **خود-review.diff** — `/review` تفاوت git را میخواند، از مدل میخواهد آنرا
  بررسی کند و نتیجه را وارد context میکند.
- **خود-پیک (auto-poke)** — وقتی Report میگوید `Remaining:` چیزی باقی مانده،
  عامل تا دو بار بهطور خودکار کار را ادامه میدهد. پیشفرض خاموش است؛ با
  `/autopoke` یا `features.auto_poke` در تنظیمات روشن میشود.

سه قابلیت بعدی که ریشه در مستندات AlphaCode دارند:

- **`apply_patch`** — یک بلوک patch یونیکس‌مانند (`*** Begin Patch` /
  `*** Update File:` / `*** Add File:` / `*** Delete File:` / `*** End Patch`)
  را در یک قدم اعمال می‌کند. هر فایل قبل از نوشتن backup میشود، افزودن روی فایل
  موجود و حذف فایل ناموجود رد میشود، و مسیرها از همان `resolve_path` عبور
  می‌کنند (خارج از پروژه بدون `ai grant` ممکن نیست). برخلاف `edit`/`multiedit`
  که فقط جای‌گذاری متن‌اند، این ابزار می‌تواند فایل بسازد و حذف کند.
- **دفتر شواهد تأیید (evidence ledger)** — هر دستور بررسی‌ای که اجرا شود
  (`pytest`، `pyflakes`، `ruff`، `cargo test`، `bash -n`، `review_gate.py` و…)
  با اثر انگشت وضعیت درخت ثبت می‌شود. هر ویرایش بعدی (از طریق
  `write`/`edit`/`multiedit`/`apply_patch`) آن شواهد را **کهنه** می‌کند، پس ادعای
  `Verified:` هرگز به اجرایی که قبل از آخرین تغییر بوده اشاره نمی‌کند. بلوک
  شواهد خودکار وارد context مدل می‌شود و `/evidence` وضعیت را نشان می‌دهد.
- **محافظ تکرار خطا** — اگر همان دستور با همان خطا سه بار پشت سر هم شکست بخورد،
  حلقه متوقف می‌شود و پیام «تغییر رویکرد بده» چاپ می‌شود، به‌جای سوزاندن
  iterationهای باقی‌مانده روی کاری که نمی‌تواند موفق شود. یک اجرای موفق شمارنده
  را صفر می‌کند.

`./run` هم اکنون مستقیم وارد همین عامل میشود؛ منوی قدیمی با `./run --menu` دردسترس است.

## شروع سریع (تک‌دستور)

```bash
curl -fsSL https://raw.githubusercontent.com/legolasoriginall/ai-cli/main/install.sh | bash
```

یا پس از کلون، منوی تعاملی `./run` همه‌چیز را تشخیص می‌دهد (`./run --help`).

---

## نصب

```bash
git clone https://github.com/legolasoriginall/ai-cli.git
cd ai-cli
bash install.sh          # venv مستقل می‌سازد + همه ماژول‌ها را نصب می‌کند
ai --version
```

نصب بدون root: `PREFIX=$HOME/.local bash install.sh` (مسیر `~/.local/bin` را به `PATH` اضافه کنید).

اگر نصب پیغام `No module named pip` داد، نصاب به طور خودکار pip را داخل همان venv
بازسازی میکند (اول `ensurepip`، سپس `get-pip.py`، سپس pip میزبان). اگر هر سه شکست کردند،
یعنی پشتیبانی venv در سیستم ناقص است: `apt install python3-venv python3-pip`، سپس
`rm -rf ~/.local/lib/ai-cli/venv` و دوباره نصاب را اجرا کنید. دلیل تکرار چهارباره خطا
در نسخههای قدیمی همین بود که pip نبود و نصاب بدون بررسی، همان دستور را چهار بار تکرار میکرد.

**نصب سریع (روی اتصال کند یا پروکسی):** بلوک torch/transformers (~۲۳۰MB) مخصوص
مدلهای محلی است و برای بقیه دستورها لازم نیست. حالت لیت فقط ماژولها و مهارتها
را نصب میکند و در چند ثانیه تمام میشود:

```bash
curl -fsSL https://raw.githubusercontent.com/legolasoriginall/ai-cli/main/install.sh | AI_CLI_LITE=1 bash
# یا از روی کپی محلی:
PREFIX=$HOME/.local AI_CLI_LITE=1 bash install.sh
```
نصاب در حالت عادی هم اگر یکی از آینهها در دسترس نباشد خودکار به همین حالت
می‌افتد. برای اضافه کردن مدلهای محلی بعداً، دو خطی که انتهای نصب چاپ می‌شود اجرا
کنید. آرشیو سورس هم کوچک شد: `.gitattributes` پروژهٔ Rust (`llmfit/`, ۳۵MB) و
تستها را از آرشیو GitHub حذف می‌کند (۳۹MB → حدود ۱MB)، چون نصاب اصلاً از آنها
استفاده نمی‌کند. دانلود آرشیو حالا محدودیت ۸ثانیه‌ای ندارد، قطع‌شده را ادامه
می‌دهد و از آینهٔ `codeload.github.com` هم پشتیبانی می‌کند.

**نصب با پشتیبانی مدل‌های محلی (اختیاری):** اگر می‌خواهید مدل‌های Hugging Face را
به‌صورت محلی اجرا کنید، optional dependency `local` را نصب کنید:

```bash
pip install -e .[local]
# یا اگر در محیط توسعه هستید:
pip install -e .[local,dev]
```

این دستور `torch`، `transformers`، `huggingface-hub` و وابستگی‌های مرتبط را
نصب می‌کند (حدود ۲۳۰MB). بدون این بسته، CLI همچنان برای تمام دستورات دیگر
(ابزارها، مهارت‌ها، سرور، کلاینت، و...) کار می‌کند — فقط `ai generate` با
`--provider local` و `ai node` نیاز به این وابستگی‌ها دارد.

نصاب پیش از دانلود، یکبار آینه CPU torch و PyPI را چک می‌کند؛ اگر هر دو در دسترس
نباشند زود پیام میدهد تا تلاشهای طولانی صرف نشود. تعداد تلاشها پیشفرض ۲ بار و
سقف هر تلاش ۳۰۰ ثانیه است (`AI_CLI_DEP_ATTEMPTS`, `AI_CLI_PIP_TIMEOUT`).
روی شبکههایی که pip از طریق پروکسی کار میکند ولی curl نمیتواند آینه را ببیند،
`AI_CLI_SKIP_PREFLIGHT=1` این چک را رد میکند. اگر `max-time = 8` در `~/.curlrc`
 یا یک پروکسی تنظیم شده، `--max-time` صریح نصاب روی آن غالب میشود.

آینهٔ دلخواه PyPI: `AI_CLI_PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple bash install.sh`.

در پایان نصب، ایندکس آفلاین راهنما (`help_index.json`) یک‌بار ساخته می‌شود و
`AI_KB_PATH` در `env.sh` ست می‌شود؛ بنابراین `ai kb show` از همان اجرای اول پر است
و `ai doctor` تعداد دستورهای ایندکس‌شده را نشان می‌دهد.

بعد از نصب:
```bash
ai init          # ویزارد: انتخاب provider، مدل، زبان پاسخ
ai doctor        # گزارش سلامت: حافظه، ماژول‌ها، سرور، ایندکس دانش، ابزارها
ai node          # گره P2P برای ابر هوش مصنوعی رایگان (Tor-like)
ai --provider distributed "hi"   # استفاده از ابر P2P
```

> **صادقانه درباره‌ی مدل محلی:** مدل `Qwen2.5-0.5B` روی CPU سریع است ولی پاسخ‌های فارسی‌اش
> بی‌معنی و نامنسجم است. پیش‌فرض پروژه `Qwen/Qwen2.5-1.5B-Instruct` است که برای مکالمه‌ی
> کوتاه انگلیسی و تولید دستور bash قابل قبول است (روی ۴ هسته: ~۰.۶ ثانیه تا اولین توکن).
> اگر فارسیِ روان می‌خواهید، از مدل ابری رایگان یا یک مدل بزرگ‌تر محلی استفاده کنید:
> ```bash
> ai config set model Qwen/Qwen2.5-3B-Instruct   # کیفیت بهتر، چند برابر کندتر روی CPU
> ai -m opencode/big-pickle "..."                # ابری رایگان، نیازمند CLI ‏opencode
> ```


<details>
<summary>نصب دستی (بدون install.sh)</summary>

```bash
python3 -m venv ~/.local/lib/ai-cli/venv
~/.local/lib/ai-cli/venv/bin/pip install --index-url https://download.pytorch.org/whl/cpu torch
~/.local/lib/ai-cli/venv/bin/pip install -r requirements.txt
```

`install.sh` فقط نسخه CPU را می‌گیرد (~۱۸۰MB به‌جای ~۴.۵GB بسته‌های CUDA).
از `pip install --break-system-packages` استفاده نکنید؛ روی Debian/Ubuntu خطای
`uninstall-no-record-file` می‌دهد.
</details>

---

## دستورهای اصلی

| دستور | کار |
|---|---|
| `ai "سؤال"` | یک پرسش، یک پاسخ |
| `ai chat` | چت تعاملی؛ تاریخچه خودکار ذخیره می‌شود (`ai --resume default` برای ادامه) |
| `ai agent "کار"` | عامل مرحله‌به‌مرحله: دستور می‌سازد، اجرا می‌کند، خروجی را می‌خواند |
| `ai linux "کار"` | مثل agent، ولی ابتدا سیستم شما را شناسایی می‌کند |
| `ai auto "کار" [n]` | کاملاً خودکار تا n گام (checkpoint دارد؛ `ai resume` ادامه می‌دهد) |
| `echo "متن" \| ai` | خواندن prompt از stdin |
| `ai -f notes.md -p "خلاصه کن"` | پیوست کردن فایل به prompt |
| `ai free "سؤال"` | پیدا کردن خودکار بهترین مدل رایگان موجود و استفاده از آن |
| `ai tools [query]` | جستجو در دانشنامه ۲۳۲ ابزار لینوکس |
| `ai tool <name>` | راهنمای تخصصی: موارد استفاده، دامها، ایمنی و مثال |
| `ai do "کار" [--yes] [--free]` | واقعاً انجام بده: plan → اجرا → تأیید (`--free` برای استفاده از مدل رایگان) |
| `ai wifi <init\|scan\|audit\|hints>` | ارزیابی غیرفعال و مجاز وای فای |

---

### دستور تولیدشده را کجا اجرا کنم؟


```bash
ai --command-only "..."        # فقط دستور را چاپ کن (بدون اجرا) — امن‌ترین حالت
ai --execute --dry-run "..."   # نشان بده چه چیزی اجرا می‌شود
ai --execute "..."             # اجرا کن (خروجی کد دستور را برمی‌گرداند)
```

هیچ چیز بدون `--execute` اجرا نمی‌شود.

## مهارت‌ها (Skills)

مهارت یک پوشه است با یک فایل `SKILL.md`: دستورالعمل‌های تخصصی برای یک کار
تکرارشونده (دیسک پر شده، سرویس بالا نمی‌آید، DNS کار نمی‌کند…). مدل قبل از
دست‌زدن به سیستم، مهارت مربوط را می‌خواند و طبق آن عمل می‌کند.

```bash
ai skills list                     # فهرست مهارت‌ها
ai skills show disk-triage         # متن کامل یک مهارت
ai skills match "disk is full"     # کدام مهارت به این کار می‌خورد
ai skills run disk-triage "چرا / پر شده؟"   # اجرای مهارت روی یک کار مشخص
ai skills install ./my-skill       # نصب مهارت خودتان (--force برای جایگزینی)
ai skills remove my-skill          # حذف مهارت نصب‌شده
ai skills dir                      # مسیرهای جست‌وجو
```

هشت مهارت همراه پروژه می‌آید: `disk-triage`، `service-triage`، `log-dig`،
`network-triage`، `package-repair`، `backup-restore`، `llmfit-advisor`، `pentest`.

مهارت‌ها هم با `install.sh` نصب می‌شوند و هم با `pip install .` داخل پکیج
می‌آیند؛ در هر دو حالت `ai skills list` همان هشت مورد را نشان می‌دهد.

در حالت `agent`، مدل با دیدن فهرست مهارت‌ها می‌تواند خودش بنویسد
`LOAD_SKILL disk-triage` و بعد دستورها را مرحله‌به‌مرحله اجرا کند.

### تست نفوذ (pentest)

یک اسکنر واقعی، غیرمخرب و **محدود به scope** که داخل خود ابزار است. برخلاف
دستورهای دیگر، این یکی فقط با *«دستور چه کاری میکند»* محافظت نمیشود؛ باید با
*«چه چیزی را لمس میکند»* هم محدود شود، چون `curl` روی سرور خودتان بیخطر و روی
سرور دیگری جرم است.

```bash
ai pentest init --host 10.0.0.0/24 --by "علی رضایی، مدیر سیستم (تیکت ۴۱۲)" \
                --note "فقط staging"
ai pentest targets 10.0.0.0/28       # expand without sending packets
ai pentest run 10.0.0.7 --advanced
ai pentest run 10.0.0.7:8080 --advanced    # پورت غیراستاندارد، همان اسکن
ai pentest scan 10.0.0.0/28 --advanced --concurrency 8 --delay 0.5 --audit
ai pentest run 10.0.0.7 --format markdown --output report.md
ai pentest run 10.0.0.7 --format sarif --output report.sarif
ai pentest run 10.0.0.7 --fail-on high     # خروج ۱ برای CI
printf 'Cookie: session=...\n' > auth.txt && chmod 600 auth.txt
ai pentest run 10.0.0.7 --auth-file auth.txt --advanced   # اسکن پشت لاگین
ai pentest diff before.json after.json
```

**هدف با پورت:** `host:port`، `https://host:port/path` و `[::1]:8443` هر سه
پذیرفته میشوند. پورتِ نامبردهشده به فهرست اسکن اضافه میشود و scheme از خود
آدرس میآید (`https://host:8080` یعنی TLS روی ۸۰۸۰)، ولی **گیت scope همچنان
روی هاست** بررسی میشود — یک سوکت مجوز نیست.

**گیت scope** قبل از ارسال هر بسته اجرا میشود و دور زدن ندارد:

- بدون فایل scope هیچ چیز اسکن نمیشود (نه «allow»، بلکه «unknown»).
- `169.254.169.254` و متادیتای ابری حتی اگر در scope باشند رد میشوند.
- scope پهنتر از `/16` (و `/48` برای IPv6) رد میشود؛ `0.0.0.0/0` یعنی
  «کل اینترنت» و این مجوز نیست، اشتباه تایپی است.
- یک هدف گسترش‌یافته بیش از ۲۵۶ هاست رد میشود — حتی اگر scope آن را پوشش دهد.
- هر هاست جداگانه دوباره چک میشود؛ یک رنج مجاز به معنای مجوز بیقید و شرط نیست.
- `authorised_by` اجباری است و فایل با مجوز `600` ذخیره میشود.
- `--force` فقط فایل scope را بازنویسی میکند، هرگز اسکن را نمیشکند.

**اسکن پایه:** پورتهای پرخطر، مسیرهای حساس (`.git`، `.env`، `backup.sql`)،
هدرهای امنیتی، ریدایرکت به متادیتا/شبکه خصوصی، نسخه TLS، انقضای گواهی و بنر
سرور. اسکن پورت با ۱۶ اتصال همزمان (قابل تنظیم) انجام میشود.

**اسکن لاگین‌شده:** `--auth-file` هدرها را (مثل `Cookie:` یا `Authorization:`)
روی تمام درخواستها میفرستد؛ فایل باید `600` باشد وگرنه هشدار میدهد. اگر سرور
جلسه را رد کند یا به صفحهٔ لاگین هدایت کند، یک یافته میگوید که نتایج مربوط به
نمای مهمان است و چیزی پشت لاگین بررسی نشده. اسکن رنج یک جدول تجمیعی چاپ میکند
و کنار فایلهای تکهاست، `scan-summary.json` مینویسد.

**اسکن `--advanced`** (همچنان فقط خواندنی): کوکی‌ها، تحلیل CSP، HSTS، متدهای
HTTP، CORS، open redirect با مقدار بی‌ضرر، فایل‌های پشتیبان، endpointهای دیباگ،
SPF/DMARC، CNAME معلق (subdomain takeover)، کلید ضعیف و امضای SHA-1.

**صداقت گزارش، نه حدس:** هر یافته باید *مشاهده* شده باشد. اگر `dig` نصب نباشد،
بررسی DNS فقط یک خط info می‌دهد («انجام نشد»)، نه «این دامنه SPF ندارد». سیاست
DMARC از خود رکورد خوانده می‌شود، پس `p=reject` دیگر به‌عنوان `p=none` گزارش
نمی‌شود و `sp=none` جداگانه دیده می‌شود؛ چند رکورد SPF هم تخلف است و گزارش
می‌شود. کوکی‌های `__Host-`/`__Secure-` که قرارداد پیشوند را نقض می‌کنند (و
مرورگر بی‌صدا دور می‌ریزد) هم پیدا می‌شوند.

دو نکتهٔ دقت: CSP با `strict-dynamic` هم بررسی می‌شود (فقط `unsafe-inline`
نادیده گرفته می‌شود، نه `unsafe-eval` یا wildcard؛ `*.example.com` هم wildcard
محسوب نمی‌شود)، و `Access-Control-Allow-Origin: *`
همراه با `Allow-Credentials: true` به‌عنوان «پیکربندی خراب» با شدت low گزارش
می‌شود نه «دسترسی باز» — مرورگر چنین پاسخی را رد می‌کند.

**خروجی برای CI:** `--fail-on none|info|low|medium|high|critical` (پیش‌فرض
`high`) کد خروج را تعیین می‌کند. در اسکن یک رنج، `--output` برای هر هاست یک
فایل جدا می‌نویسد (`report-01-10.0.0.5.json`) تا گزارش آخر جای بقیه را نگیرد.
مسیرهای حساس و پشتیبان‌ها با یک استخر کوچک (۸ اتصال) موازی بررسی می‌شوند:
۳۲ درخواست سریال با timeout سه‌ثانیه‌ای روی هاستی که مسیر ناشناس را می‌بلعد
بیش از یک دقیقه طول می‌کشید.

**گزارشها:** متن، JSON، Markdown، HTML مستقل و SARIF 2.1.0. تمام خروجیها قبل از
نوشتن، مقادیر شبیه رمز عبور را پاک میکنند. هر گزارش دارای امتیاز ریسک ۰-۱۰۰ است
(فقط روند re-test، نه CVSS). `ai pentest diff` موارد «رفعشده / جدید / تغییر
شدت» را جداگانه نشان میدهد.

**تغییرات تازه:** فیلد `exclude` در scope اجازه میدهد یک هاست داخل رنج مجاز را
مستثنی کنید (`ai pentest init --host 10.0.0.0/24 --exclude 10.0.0.7 --by "..."`);
حل hostname با کش ۵ دقیقهای انجام میشود تا اسکن رنجها کند و پایدار بماند؛ و
`ai pentest hints` با تشخیص http/https دستور درست nuclei را چاپ میکند.
برای اندازهگیری واقعی سود موازیسازی:

```bash
python3 scripts/bench_pentest.py 127.0.0.1 --concurrency 1,8,16,32
```

این اسکنر هم مثل بقیه ابزارها قبل از ارسال بسته scope را چک میکند.

> فقط سیستمهایی را تست کنید که مالک آن هستید یا اجازه کتبی دارید.

### تسلط بر ابزارهای لینوکس

دو لایه دانش وجود دارد: کاتالوگ `linux_kb` با ۲۳۲ دستور واقعی (با پرچمها و
مثال)، و `linux_guides` با ۳۲ راهنمای تخصصی و ۷ playbook برای کارهای رایج.
عامل `ai linux` هنگام شروع کار، guidance مربوط به همان تسک را به context مدل
اضافه میکند — یعنی فقط «دستور وجود دارد» نیست، «کجا گیر میکند و چه چیزی ایمن است»
هم هست.

```bash
ai tools                       # فهرست دستهها و تعداد ابزارها
ai tools "disk full"           # جستجو
ai tool rsync                  # راهنمای کامل: دامها، ایمنی، مثال، ابزارهای مرتبط
ai tool rm                     # راهنمای اختصاصی ابزارهای خطرناک: rm, mkfs, cryptsetup, nft
ai linux "disk is full"        # عامل، با playbook و guidance در context
ai do "nginx را راه اندازی کن" --yes   # واقعاً اجرا میکند و سپس تأیید میکند
```

`ai do` نام دیگر `ai auto` است: مراحل خطرناک بدون `--yes` اجرا نمیشوند، هر فرمان
از همان gate مجوزها میگذرد و در `~/.ai-cli/audit.jsonl` ثبت میشود. خروجی موفق
تنها زمانی است که تأیید واقعی (`--verify` پیشفرض) هم pass کند.

**انتخاب مدل برای `ai do` / `ai auto`:** پیشفرض مدل محلی است. اگر مدل محلی گیر کرد
یا خیلی کند بود، `--free` مسیر generation را به همان کشف خودکار `ai free` وصل
میکند (failover بین ارائهدهندگان رایگان هم خودکار است):

```bash
ai do "nginx را راه اندازی کن" --yes --free   #generation با ارائهدهنده رایگان
ai auto "task" --free --dry-run               #پیشنمایش با مسیر رایگان
ai auto "task" --local                        #برگشت صریح به مدل محلی
```

`--free` **opt-in** است چون در هر گام، هدف و خروجی دستور اجراشده نزد ارائهدهنده
رایگان ارسال میشود. با `AI_AUTO_FREE=1` میشود آن را پیشفرض کرد؛ `--local` همیشه
برتر است. مدل محلی هم اگر ظرف `AUTO_TIMEOUT` (پیشفرض ۱۲۰ ثانیه) جواب ندهد، با
پیامی که `--free` را پیشنهاد میکند متوقف میشود تا اجرا بی نقص متوقف نشود.

### ارزیابی امنیتی وای فای (wifi)

یک اسکنر وای فای **غیرفعال و محدود به scope** — مشکل اسکنر/network اینجاست که
یک فریم deauth برخلاف `curl` آدمها را از شبکه جدا میکند. به همین دلیل این ماژول
عمداً فقط کاری را میکند که خود AP تبلیغ میکند:

```bash
ai wifi init --ssid "HomeNet" --by "صاحب شبکه"
ai wifi scan                        # غیرفعال: فقط iw dev scan، بدون تزریق
ai wifi audit HomeNet
ai wifi hints HomeNet               # دستورهای عمیقتر برای اجرای دستی
ai wifi diff old-scan.txt   # مقایسه با اسکن فعلی: بهبود یا بدتر شدن؟
ai wifi diff before.json after.txt --json
```

| بررسی | چه چیزی پیدا میکند |
|---|---|
| Encryption | شبکه باز، WEP، WPA/TKIP؛ WPA3 وضعیت مطلوب است |
| WPS | فعال بودن WPS (حمله PIN) |
| PMF | نبود 802.11w، یا «capable ولی نه required» (قابل downgrade) |
| SSID مخفی | اطلاعاتی، نه یک کنترل امنیتی |

اگر بیش از یک اینترفیس بی‌سیم داشته باشید (`wlan0` و `wlan1`، یا یک رادیو در
حالت monitor)، `ai wifi scan` حدس نمی‌زند کدام را اسکن کند: لیست را نشان می‌دهد
و `--iface` می‌خواهد — اسکن رادیوی اشتباه یعنی گزارش شبکه‌ای که قصد بررسی‌اش را نداشتید.

**گیت scope** دقیقاً مثل `ai pentest`: بدون فایل مجوز هیچ چیز بررسی نمیشود، فایل
با مجوز `600` ذخیره میشود، و نام شبکه خارج از scope رد میشود. `deauth`، تزریق
فریم، استخراج PMKID و شکستن کلید **پیادهسازی نشدهاند** و `ai wifi active` صریحاً
میگوید چرا — برای آنها باید خودتان با مجوز کتبی از aircrack-ng استفاده کنید.
اسکن passive هم(scope هر شبکه را علامت میزند) فقط روی شبکههای مجاز تحلیل میشود.

> فقط شبکههایی را ارزیابی کنید که مالک آن هستید یا اجازه کتبی دارید.

### ساخت مهارت خودتان

```
~/.ai-cli/skills/my-skill/SKILL.md
scripts/check.sh          # اختیاری
```

```markdown
---
name: my-skill
description: یک خط توضیح (همین در فهرست مدل دیده می‌شود).
when_to_use: عبارت‌هایی که کاربر می‌گوید
metadata:
  requires:
    bins: [curl, jq]
    os: [linux]
---

# عنوان

متن دستورالعمل‌ها. داخل متن می‌توانید از `{SKILL_DIR}` و `{AI_BIN}` استفاده کنید:

```bash
bash {SKILL_DIR}/scripts/check.sh
```
```

اگر `bins` نصب نباشد، مهارت در فهرست با برچسب «unavailable» نشان داده می‌شود و
مدل سراغش نمی‌رود. `AI_SKILLS_OFF=1` تزریق فهرست را کامل خاموش می‌کند (prompt
کوتاه‌تر، توکن کمتر)، و `AI_SKILLS_DIR=/path` پوشه اضافه معرفی می‌کند.

### گزینه‌های مدل

```bash
ai -m <model>              # شناسه Hugging Face یا مدل ابری
ai --provider local|opencode|blockrun
ai --max-tokens 400        # پیش‌فرض ۳۰۰
ai --temperature 0         # ۰ = قطعی (بهترین برای دستور bash)
ai --stream                # چاپ توکن‌به‌توکن
ai --json                  # خروجی ماشین‌خوان: {"model", "prompt", "generated_text", "elapsed_seconds"}
ai --no-failover           # اگر مدل محلی شکست خورد، به ابری سوییچ نکن
```

### سرور دائمی (یک بار لود، بارها استفاده)

```bash
ai serve         # مدل را یک بار در حافظه لود می‌کند (پورت ۸۷۸۷، فقط 127.0.0.1)
ai stop
ai cache         # آمار کش پاسخ
ai cache clear
```

`ai serve` سرور را بلافاصله بالا می‌آورد و مدل را در پس‌زمینه لود می‌کند؛ `/health` تا آماده
شدن مدل وضعیت `loading` برمی‌گرداند. `ai chat/agent/linux` خودشان در صورت نبود سرور آن را
استارت می‌زنند.

مسیرهای HTTP سرور: `POST /generate`، `POST /generate/batch` (حداکثر ۳۲ prompt)،
`POST /generate/stream` و `POST /embeddings`. استریم توکنی خروجی را به‌صورت NDJSON
برمی‌گرداند — خط‌های `{"token": ...}` و در پایان `{"done": true}` — و embeddingها
بردارهای L2-نرمال‌شده می‌دهند (حداکثر ۲۵۶ متن در هر درخواست). درخواست‌های هم‌زمان یکسان به `POST /generate` (coalescing) یک تولید واحد را به اشتراک می‌گذارند و بقیه پاسخ لیدر را می‌گیرند — برای کلاینت نامرئی است و فقط تأخیر/محاسبه را کم می‌کند. کش معنایی اختیاری است: `AI_SEMANTIC_CACHE=1` آن را روشن می‌کند (پیش‌فرض خاموش)، `AI_SEMANTIC_THRESHOLD` آستانهٔ cosine با پیش‌فرض `0.99` است و پاسخ کش معنایی `"cached": true` به‌همراه `"semantic": true` دارد. کش embedding هر متن پشت `POST /embeddings` یک LRU است که با `AI_EMBED_CACHE_SIZE` (پیش‌فرض `512`) محدود می‌شود:

```bash
curl -N -H "Authorization: Bearer $(cat ~/.cache/ai-cli/server.token)" -H 'Content-Type: application/json' -d '{"prompt":"سلام"}' http://127.0.0.1:8787/generate/stream
curl -H "Authorization: Bearer $(cat ~/.cache/ai-cli/server.token)" -H 'Content-Type: application/json' -d '{"texts":["متن اول","متن دوم"]}' http://127.0.0.1:8787/embeddings
```

```python
from ai_client import generate_stream, embeddings  # نسخه‌های async: generate_stream_async / embeddings_async

for tok in generate_stream({"prompt": "سلام"}):
    print(tok, end="")
vectors = embeddings(["متن اول", "متن دوم"])  # -> {"embeddings": [[...]], "count": 2} از سرور
```

### تنظیمات پایدار

```bash
ai config show
ai config set model Qwen/Qwen2.5-1.5B-Instruct
ai config set temperature 0.4
ai config set language Persian
```

فایل `~/.ai-cli.json` (یا `AI_CONFIG_FILE`). متغیرهای محیطی (`AI_MODEL`, `AI_PROVIDER`,
`AI_TEMPERATURE`, `AI_MAX_TOKENS`, `AI_LANGUAGE`, ...) روی فایل اولویت دارند و فلگ‌های
خط فرمان روی هر دو.

### مدل‌های ابری رایگان — کشف خودکار

لازم نیست بدانید کدام سرویس رایگان الان در دسترس است. `ai free` همه ارائهدهندگان
ثبتشده را probing میکند، کاتالوگ زنده مدلها را میخواند، تأخیر را اندازه میگیرد،
و بهترین گزینه قابل دسترس را انتخاب میکند؛ اگر آن مدل در حین کار با خطای سقف مصرف رایگان
مواجه شد، به طور خودکار به گزینه بعدی سوییچ میکند.

```bash
ai free --list                 # وضعیت، تأخیر و تعداد مدلها (بدون ارسال prompt)
ai free --list --refresh       # نادیده گرفتن کش ۳۰ دقیقهای کشف
ai free "سؤال شما"             # استفاده خودکار از بهترین مدل رایگان
ai models                      # فهرست ساده مدلها
ai do "task" --free            # همان کشف خودکار، برای generation مراحل ai do
ai -m opencode/big-pickle "..."                      # نیازمند CLI ‏opencode
ai -m blockrun/nvidia/nemotron-3.5-lightning "..."   # نیازی به کلید ندارد
```

همچنین وقتی مدل محلی شکست بخورد، مسیر پیشفرض به جای اینکه فقط سراغ OpenCode
برود، از همان کشف خودکار استفاده میکند — یعنی روی ماشینی که CLI ‏opencode ندارد ولی
به BlockRun دسترسی دارد، باز هم پاسخ میگیرید. `ai route` هم ترتیب کشفشده را به
کار میگیرد (مدل محلی همچنان اولویت دارد چون آفلاین و رایگان است).

نتایج کشف در `~/.cache/ai-cli/free-ai-providers.json` با TTL ‏۳۰ دقیقه ذخیره
می‌شود. `AI_OFFLINE=1` هیچ کاوش شبکه‌ای انجام نمی‌دهد و فقط از کش یا بررسی‌های محلی
استفاده میکند. این پرچم شامل مدل محلی هم میشود: مدلی که در کش نیست فوراً رد میشود
(بدون تلاش برای دانلود) و مدل کششده معمولی کار میکند. آمار موفقیت/شکست همان آمار
`ai usage` است.
`ai explain` هم همین قرارداد را رعایت می‌کند: اول provider و مدلِ پیکربندی‌شده،
و در حالت `AI_OFFLINE=1` هیچ فراخوانی ابری انجام نمی‌شود.

هشدار: در حالت ابری prompt شما از دستگاه خارج میشود و برخی سرویسهای رایگان
ممکن است از آن برای بهبود سرویس استفاده کنند. برای دادههای حساس از `local`
استفاده کنید (`ai --provider local`).

---

## ابزارهای جانبی

```bash
ai explain "tar -xzf"       # توضیح یک دستور (پایگاه دانش محلی + مدل)
ai kb show                  # ایندکس آفلاین ۲۳۲ دستور؛ نصاب از قبل می‌سازد
ai kb build                 # بازسازی دستی؛ AI_KB_PATH مسیر را تغییر می‌دهد
                            # (فقط دستورهای موجود در PATH متن --help می‌گیرند)
ai bench 64                 # اندازه‌گیری واقعی tok/s
ai shell bash > ~/.ai-cli.sh && echo 'source ~/.ai-cli.sh' >> ~/.bashrc
ai session list|show|delete
ai prompt save review "Review this diff: {{diff}}"
ai prompt run review diff=@changes.patch
ai memory add "روی این سرور از systemd استفاده می‌کنم"
ai mcp list|add|call         # ابزارهای MCP (stdio یا HTTP)
ai plugins list|run          # اسکریپت‌های خودتان در ~/.ai-cli/tools/
ai usage                     # آمار موفقیت/شکست هر provider
ai test                      # اجرای تست‌های همراه پروژه
```

### Kilo Code (زیرماژول `kilocode/`)

مخزن رسمی [Kilo Code](https://github.com/Kilo-Org/kilocode) به‌صورت git submodule
روی شاخهٔ `v2` (خط توسعهٔ فعال آپ‌استریم؛ `main` دیگر فیچر جدید نمی‌پذیرد) با یک
commit مشخص پین شده و کنار ai-cli زندگی می‌کند — ابزار مکمل است، وابستگی ai-cli نیست:

```bash
git submodule update --init --depth 1 kilocode   # دریافت نخستین (~۲۰۰MB درخت)
git submodule update --remote kilocode           # جابه‌جایی پین به تازه‌ترین v2
cd kilocode && bun install                       # توسعه/اجرای خود Kilo Code
```

کد Kilo Code جزو wheel پایتون، تست‌ها و گیت‌های ai-cli نیست (مثل `llmfit/` از اسکن
`scripts/review_gate.py` مستثناست و CI آن را دریافت نمی‌کند). لایسنس آپ‌استریم: MIT.

### پیش از ویرایش‌های خطرناک

```bash
ai protect /etc/nginx/nginx.conf --keep 5   # نسخه‌برداری
ai backups /etc/nginx/nginx.conf            # فهرست نسخه‌ها
ai recover /etc/nginx/nginx.conf            # بازگردانی آخرین نسخه
ai verify /etc/nginx/nginx.conf             # بررسی سلامت
```

`recover` فقط چیزی را برمی‌گرداند که **قبلاً نسخه‌برداری شده باشد**. داده‌ی پاک‌شده بدون
نسخه‌ی پشتیبان قابل بازسازی نیست — این محدودیت واقعی است، نه تبلیغ.

### مجوزهای فایل

```bash
ai grant ~/projects read          # اجازه‌ی خواندن برای عامل
ai grant ~/scratch write
ai revoke ~/projects
ai perms
```

این مجوزها برای هماهنگی عامل است؛ دسترسی واقعی همان چیزی است که سیستم‌عامل به کاربر
شما می‌دهد.

---

## متغیرهای محیطی

| متغیر | کار |
|---|---|
| `AI_CONFIG_FILE` | مسیر فایل تنظیمات (پیش‌فرض `~/.ai-cli.json`) |
| `AI_PYTHON` / `AI_ENGINE` | مفسر و مسیر موتور (توسط `install.sh` تنظیم می‌شود) |
| `AI_KB_PATH` | مسیر ایندکس آفلاین `ai kb` (پیشفرض `~/.local/share/ai-cli/help_index.json`) |
| `AI_SERVER_PORT` / `AI_SERVER_URL` | پورت/آدرس سرور محلی |
| `AI_SERVER_TOKEN` | توکن احراز هویت سرور (خالی = هر کسی مجاز است) |
| `AI_RATE_LIMIT_ENABLED` | فعال/غیرفعال کردن محدودیت نرخ (پیش‌فرض `1` = فعال) |
| `AI_RATE_LIMIT_WINDOW` | بازه زمانی س.window (ثانیه، پیش‌فرض `60`) |
| `AI_RATE_LIMIT_MAX_REQUESTS` | حداکثر درخواست در هر بازه (پیش‌فرض `10`) |
| `AI_MODEL`, `AI_PROVIDER`, `AI_TEMPERATURE`, `AI_TOP_P`, `AI_MAX_TOKENS`, `AI_SYSTEM`, `AI_LANGUAGE` | پیش‌فرض‌ها |
| `AI_DTYPE` | `float32` (پیش‌فرض) یا `bfloat16` (فقط با سخت‌افزار پشتیبان) |
| `AI_CACHE_SIZE` | اندازه‌ی کش پاسخ در سرور (پیش‌فرض ۱۲۸) |
| `AI_SESSION_DIR`, `AI_PROMPT_DIR`, `AI_PERMS_FILE`, `AI_BACKUP_DIR` | مسیرهای ذخیره‌سازی |
| `HF_TOKEN` | برای دانلود سریع‌تر و بدون محدودیت از Hugging Face |

---

## نمونه‌های بیشتر

```bash
# تولید ساده
ai "سیستم عامل لینوکس رو توضیح بده"

# انتخاب مدل و system prompt
ai -m Qwen/Qwen2.5-0.5B-Instruct -s "پاسخ به فارسی" -p "TCP چیه؟"

# خروجی JSON (مناسب اسکریپت‌ها)
ai -p "سلام" --json | jq .generated_text

# چت تعاملی
ai chat

# عامل متخصص لینوکس (کشف سیستم + اجرای دستورات)
ai linux "نمایش مصرف دیسک و نسخه کرنل"

# عامل خودکار با حداکثر ۵ تکرار
ai agent "یه فایل تست بساز" --agent-max-iter 5

# اجرای خودکار کامل، با پیش‌نمایش بدون اجرا
ai auto "پاکسازی فایل‌های موقت" 12
ai auto "نصب یک پکیج" --dry-run
ai auto "راه‌اندازی nginx" --max-time 300   # سقف زمان اجرا (ثانیه)
ai auto "کار موردنظر" --no-verify           # پذیرش TASK_COMPLETE بدون بررسی
```

# خروجی لحظه‌ای
ai -p "Write a Python script" --max-tokens 30 --stream

# اجرای دستور تولیدشده
ai --execute "لیست پروسه‌های پایتون"

# stdin
echo "سلام" | ai
```

## ایمنی و کنترل اجرای خودکار

```bash
# دسترسی مسیرها را صریح بده؛ وقتی فایل permissions ساخته شود، ai auto/agent/linux آن را enforce می‌کنند
ai grant ~/projects read
ai grant ~/projects write
ai perms list

# پیش‌نمایش بدون اجرای هیچ دستوری
ai auto "پاکسازی فایل‌های موقت" --dry-run

# تأیید خودکار فقط برای دستورهای خطرناک (با احتیاط)
ai auto "کار موردنظر" --yes
```

- دستورهای خطرناک (مثل `rm -rf /`، `sudo`، `mkfs`، `dd of=/dev/...`، `curl | bash`) قبل از اجرا تأیید می‌خواهند.
- **دستورهای خطرناک پشت لایه‌های پنهان‌کننده هم شناسایی می‌شوند.** `bash -c 'rm -rf /'`، `eval "$(curl ...)"`، `curl … | base64 -d | sh`، `find / -exec rm -rf {} +`، `xargs rm -rf`، `cp /dev/zero /dev/sda` و `python3 -c 'os.system(...)'` همه پیش از اجرا تأیید می‌خواهند.
- **ادعای اتمام بررسی می‌شود.** وقتی مدل `TASK_COMPLETE` می‌گوید، `ai auto` یک دستور *فقط‌خواندنی* می‌خواهد که موفقیت را ثابت کند و آن را اجرا می‌کند؛ اگر کد خروج غیرصفر باشد، کار ادامه پیدا می‌کند. ادعای اتمام در گام اول (وقتی هیچ دستوری اجرا نشده) رد می‌شود. با `--no-verify` می‌توان این بررسی را خاموش کرد.
- **حلقه و شکست تشخیص داده می‌شود.** دستور یکسانی که سه بار شکست بخورد دوباره اجرا نمی‌شود، و پنج شکست پشت‌سرهم اجرا را با گزارش `STOPPED` متوقف می‌کند. خطاها دسته‌بندی می‌شوند (ابزار نصب‌نشده، مجوز، دیسک پر، شبکه، مسیر ناموجود) تا مدل رویکرد را عوض کند، نه اینکه همان دستور را تکرار کند.
- هر اقدام در `~/.ai-cli/audit.jsonl` ثبت می‌شود (شامل `allow`، `blocked`، `shell` با کد خروج و `verify`). این فایل با مجوز `0600` ساخته می‌شود و مقادیر حساس (رمز، توکن، کلید) در آن **ماسک** می‌شوند.
- اگر فایل `~/.ai-cli/permissions.json` وجود نداشته باشد، محدودیت مسیر اعمال نمی‌شود (رفتار پیش‌فرض قبلی).
- بررسی مسیرها **ایستا و best-effort** است: `cd`، متغیرهای غیرمنتظره، command substitution، `bash -c`، اسکریپت‌ها و برنامه‌هایی که خودشان فایل می‌نویسند به‌طور کامل ردیابی نمی‌شوند. مرز واقعی همچنان دسترسی سیستم‌عاملی کاربر است.

### امنیت سرور محلی و MCP

- **سرور مدل توکن می‌خواهد.** `ai-server` روی `127.0.0.1` هر درخواستی را می‌پذیرفت؛ اکنون هر درخواست باید هدر `Authorization: Bearer <token>` داشته باشد. توکن در `~/.cache/ai-cli/server.token` با مجوز `0600` ساخته می‌شود. هدر `Host` غیر-loopback با `403` و بدنه‌ی بزرگ‌تر از ۲ مگابایت با `413` رد می‌شود. `--no-auth` فقط با `--host` لوپ‌بک پذیرفته می‌شود.
- **آدرس‌های MCP در برابر SSRF بررسی می‌شوند.** فقط `http`/`https` مجاز است؛ آدرس‌های متادیتای ابری و بازه‌های خصوصی/link-local رد می‌شوند مگر `AI_MCP_ALLOW_PRIVATE=1` تنظیم شود. ریدایرکت دنبال نمی‌شود.

گزارش کامل ارزیابی امنیتی، مدل تهدید و ریسک‌های باقی‌مانده در [`SECURITY.md`](SECURITY.md) است.

## گزینه‌ها

| گزینه | توضیح | پیش‌فرض |
|---|---|---|
| `-m, --model` | شناسه مدل Hugging Face | `Qwen/Qwen2.5-0.5B-Instruct` |
| `-p, --prompt` | متن ورودی | از stdin |
| `-f, --file` | پیوست‌کردن محتوای فایل به prompt | — |
| `--output` | نوشتن پاسخ در فایل | stdout |
| `-s, --system` | دستورالعمل سیستم | — |
| `--max-tokens` | حداکثر توکن‌های جدید | `150` |
| `--temperature` | دمای نمونه‌گیری | `0.8` |
| `--top-p` | top-p sampling | `0.95` |
| `--stream` | خروجی لحظه‌ای (provider محلی) | خاموش |
| `--provider` | `local` \| `opencode` \| `blockrun` | `local` |
| `--session` | شناسه session در OpenCode | — |
| `--no-failover` | غیرفعال‌کردن fallback ابری | خاموش |
| `--execute` | اجرای دستور Bash تولیدشده | خاموش |
| `--command-only` | فقط چاپ دستور | خاموش |
| `--dry-run` | پیش‌نمایش با `--execute` یا `ai auto` | خاموش |
| `--yes, -y` | تأیید دستورهای خطرناک در `ai auto` | خاموش |
| `--sandbox` | اجرای فرمان‌های مدل در sandbox سیستم‌عامل (bwrap/systemd/rlimit) | خاموش |
| `--no-sandbox` | اجبار خاموش‌کردن sandbox (روی `AI_SANDBOX` غلبه می‌کند) | — |
| `--free` / `--local` | منبع generation در `ai do` / `ai auto` | محلی |
| `--json` | خروجی JSON (provider محلی) | خاموش |
| `--agent-max-iter` | حداکثر تکرار Agent | `10` |
| `-v, --version` | نمایش نسخه | — |

---

## توسعه

```bash
make check                      # bash -n + py_compile
make test                       # pytest
make test-all                   # review_gate کامل: pyflakes + flake8 + mypy + pytest + bash -n
make hooks                      # نصب pre-commit hook (اجرای review_gate قبل از هر commit)
python3 -m pyflakes *.py tests/*.py
bash ai --version               # smoke test without installing
```

## API ماژول توزیع‌شده (`distributed_ai`)

وابستگی‌های این بخش اختیاری‌اند و جدا نصب می‌شوند:

```bash
pip install -e .[distributed]   # aiohttp + cryptography (بازار و مشوق‌ها)
```

| ماژول | کلاس‌های کلیدی | کاربرد |
|---|---|---|
| `distributed_ai.marketplace` | `ModelMarketplace`, `ModelMetadata`, `MarketplaceAPI` | انتشار/جستجوی مدل، نقد و بررسی، خرید و اشتراک؛ `MarketplaceAPI` فقط با aiohttp در دسترس است و بقیه ماژول بدون آن هم import می‌شود |
| `distributed_ai.incentives` | `TokenEconomy`, `IncentiveManager`, `Transaction`, `Block` | اقتصاد توکنی شبکه: حساب، انتقال، stake/unstake/slash، پاداش compute/storage/bandwidth و تولید بلاک |
| `distributed_ai.sharding` | `ModelSharder`, `ModelRegistry` | تقسیم مدل به shard و رجیستری مکان shardها روی نودها |
| `distributed_ai.network` | `P2PNetwork`, `NodeInfo`, `NodeRole` | شبکه همتا‌به‌همتا و اطلاعات نودها |
| `distributed_ai.inference` | `ShardInferenceEngine`, `ModelManager` | استنتاج توزیع‌شده روی shardها (نیازمند torch/transformers) |
| `distributed_ai.coordinator` | `InferenceCoordinator` | هماهنگی pipeline استنتاج بین نودها |

نمونه سریع بازار و مشوق‌ها:

```python
from distributed_ai.incentives import TokenEconomy
from distributed_ai.marketplace import ModelMarketplace, ModelMetadata, ModelCategory, ModelFormat, LicenseType

economy = TokenEconomy()
market = ModelMarketplace(economy, network, storage_dir="./marketplace")
market.publish_model(ModelMetadata(
    model_id="tiny-1", name="Tiny", description="…", version="1.0",
    author="alice", author_address="aiAlice", category=ModelCategory.LLM,
    format=ModelFormat.GGUF, license=LicenseType.MIT,
))
print(market.search_models(query="tiny"))
print(economy.get_balance("genesis"))
```

## ساختار

```
ai                  لانچر bash (تجزیه آرگومان‌ها، stdin، اجرا)
ai_engine.py        موتور محلی: chat template، streaming، JSON
ai_utils.py         توابع خالص (استخراج دستور، تاریخچه، prompt)
ai_server.py        سرور HTTP محلی (کش LRU، health، shutdown)
ai_client.py        کلاینت سرور (stdlib)
ai_helper.py        عملیات کوتاه پایتونی برای لانچر (config، session، perms، ...)
ai_config.py        فایل تنظیمات + متغیرهای محیطی
wizard.py           ویزارد `ai init`
doctor.py           گزارش سلامت
linux_expert.py     شناسایی سیستم + راهنمای ابزارها
linux_kb.py         پایگاه دانش ۱۱۰+ دستور
skills.py           بارگذاری مهارت‌ها (فرانت‌متر، فهرست، نصب)
skills/             مهارت‌های همراه: SKILL.md + scripts/
pentest.py          تست نفوذ غیرمخرب با گیت scope
pentest_probes.py   پروبهای پیشرفته (CORS, CSP, DNS, TLS crypto)
pentest_report.py   امتیاز ریسک، Markdown/HTML/SARIF، diff
free_ai.py          کشف و انتخاب خودکار ارائهدهندگان رایگان
linux_kb_extra.py   کاتالوگ گسترده ابزارها (۲۳۲ دستور)
linux_guides.py     راهنمایی تخصصی، دامها و playbookها
wifi_pentest.py     ارزیابی غیرفعال وای فای با گیت scope
autopilot.py        حالت `ai auto` با checkpoint
recover*.py         نسخه‌برداری و بازیابی
tests/              تست‌های واحد + تست‌های واقعی لانچر
permissions.py      مجوز مسیرهای خواندن/نوشتن
sandbox.py          sandbox سیستم‌عامل برای فرمان‌های مدل (bwrap/systemd/rlimit)
audit.py            لاگ JSONL اقدام‌ها
tests/              تست‌های واحد + تست‌های واقعی لانچر
llmfit/             کپی ابزار llmfit برای تشخیص سخت‌افزار
.github/            GitHub Actions CI (lint → test → smoke → package)
```

## مجوز

MIT
