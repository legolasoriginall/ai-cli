# ai-cli

[![CI](https://github.com/legolasoriginall/ai-cli/actions/workflows/ci.yml/badge.svg)](https://github.com/legolasoriginall/ai-cli/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![License](https://img.shields.io/badge/license-MIT-green)

دستیار خط فرمان برای لینوکس — مدل محلی (Hugging Face) یا مدل‌های ابری رایگان.
بدون کلید API، بدون ثبت‌نام، بدون ارسال داده به بیرون (در حالت `local`).

```bash
ai "چطور فایل‌های بزرگ‌تر از ۱ گیگ را پیدا کنم؟"
ai --command-only "لیست پورت‌های باز TCP"
ai --execute --dry-run "نمایش مصرف دیسک /var"
```

---

## نصب

```bash
git clone https://github.com/legolasoriginall/ai-cli.git
cd ai-cli
bash install.sh          # venv مستقل می‌سازد + همه ماژول‌ها را نصب می‌کند
ai --version
```

نصب بدون root: `PREFIX=$HOME/.local bash install.sh` (مسیر `~/.local/bin` را به `PATH` اضافه کنید).

بعد از نصب:
```bash
ai init          # ویزارد: انتخاب provider، مدل، زبان پاسخ
ai doctor        # گزارش سلامت: حافظه، ماژول‌ها، سرور، ابزارها
```

> **صادقانه درباره‌ی مدل محلی:** مدل `Qwen2.5-0.5B` روی CPU سریع است ولی پاسخ‌های فارسی‌اش
> بی‌معنی و نامنسجم است. پیش‌فرض پروژه `Qwen/Qwen2.5-1.5B-Instruct` است که برای مکالمه‌ی
> کوتاه انگلیسی و تولید دستور bash قابل قبول است (روی ۴ هسته: ~۰.۶ ثانیه تا اولین توکن).
> اگر فارسیِ روان می‌خواهید، از مدل ابری رایگان یا یک مدل بزرگ‌تر محلی استفاده کنید:
> ```bash
> ai config set model Qwen/Qwen2.5-3B-Instruct   # کیفیت بهتر، چند برابر کندتر روی CPU
> ai -m opencode/big-pickle "..."                # ابری رایگان، نیازمند CLI ‏opencode
> ```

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

هفت مهارت همراه پروژه می‌آید: `disk-triage`، `service-triage`، `log-dig`،
`network-triage`، `package-repair`، `backup-restore`، `llmfit-advisor`.

مهارت‌ها هم با `install.sh` نصب می‌شوند و هم با `pip install .` داخل پکیج
می‌آیند؛ در هر دو حالت `ai skills list` همان هفت مورد را نشان می‌دهد.

در حالت `agent`، مدل با دیدن فهرست مهارت‌ها می‌تواند خودش بنویسد
`LOAD_SKILL disk-triage` و بعد دستورها را مرحله‌به‌مرحله اجرا کند.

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

### مدل‌های ابری رایگان

```bash
ai models                                            # فهرست مدل‌های رایگان
ai -m opencode/big-pickle "..."                      # نیازمند CLI ‏opencode روی سیستم
ai -m blockrun/nvidia/nemotron-3.5-lightning "..."   # نیازی به کلید ندارد
```

هشدار: در حالت ابری prompt شما از دستگاه خارج می‌شود. برای داده‌های حساس از `local`
استفاده کنید (`ai --provider local`).

---

## ابزارهای جانبی

```bash
ai explain "tar -xzf"       # توضیح یک دستور (پایگاه دانش محلی + مدل)
ai kb build                 # ایندکس آفلاین راهنمای ۱۱۰+ دستور
ai kb show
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
| `AI_SERVER_PORT` / `AI_SERVER_URL` | پورت/آدرس سرور محلی |
| `AI_MODEL`, `AI_PROVIDER`, `AI_TEMPERATURE`, `AI_TOP_P`, `AI_MAX_TOKENS`, `AI_SYSTEM`, `AI_LANGUAGE` | پیش‌فرض‌ها |
| `AI_DTYPE` | `float32` (پیش‌فرض) یا `bfloat16` (فقط با سخت‌افزار پشتیبان) |
| `AI_CACHE_SIZE` | اندازه‌ی کش پاسخ در سرور (پیش‌فرض ۱۲۸) |
| `AI_SESSION_DIR`, `AI_PROMPT_DIR`, `AI_PERMS_FILE`, `AI_BACKUP_DIR` | مسیرهای ذخیره‌سازی |
| `HF_TOKEN` | برای دانلود سریع‌تر و بدون محدودیت از Hugging Face |

---

## توسعه

```bash
make check     # bash -n + py_compile
make test      # pytest
python3 -m pyflakes *.py tests/*.py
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
autopilot.py        حالت `ai auto` با checkpoint
recover*.py         نسخه‌برداری و بازیابی
tests/              تست‌های واحد + تست‌های واقعی لانچر
llmfit/             کپی ابزار llmfit برای تشخیص سخت‌افزار
```

## مجوز

MIT
