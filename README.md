# ai-cli

[![CI](https://github.com/legolasoriginall/ai-cli/actions/workflows/ci.yml/badge.svg)](https://github.com/legolasoriginall/ai-cli/actions/workflows/ci.yml)
![Version](https://img.shields.io/badge/version-5.17.0-blue)
![Python](https://img.shields.io/badge/python-3.11%2B-blue)
![License](https://img.shields.io/badge/license-MIT-green)

یک ابزار هوش مصنوعی رایگان و محلی برای محیط CLI لینوکس (Bash) — مبتنی بر مدل‌های Hugging Face.

> نسخه فعلی: **5.17.0** — نیازمند Python 3.11 یا بالاتر (به دلیل `torch 2.15`).

## هوش مصنوعی رایگان OpenCode (جدید!)
```bash
# لیست ۱۱ مدل کاملاً رایگان (بدون API key)
ai models

# استفاده از مدل رایگان (بدون --provider — تشخیص خودکار)
ai -m opencode/big-pickle "سلام، لینوکس رو توضیح بده"
ai --provider opencode "..."   # یا با فلگ صریح
ai -m opencode/deepseek-v4.1-flash-free --provider opencode "..."
```
> مدل‌های رایگان از طریق CLI نصب‌شده‌ی OpenCode (`opencode2`) کار می‌کنند — هزینه صفر، نیاز به کلید نیست.

## تنظیمات پایدار (Config)
```bash
# ~/.ai-cli.json بسازید تا هر بار فلگ‌ها را تکرار نکنید
cat > ~/.ai-cli.json <<'EOF'
{
  "provider": "opencode",
  "model": "opencode/big-pickle",
  "temperature": 0.7,
  "system": "Answer in Persian"
}
EOF

ai "سلام"     # حالا خودکار از مدل رایگان استفاده می‌کند
```

## مدل پیش‌فرض
`Qwen/Qwen2.5-0.5B-Instruct` — پشتیبانی از فارسی، انگلیسی و مفاهیم فنی لینوکس.

## قابلیت‌ها
- تولید متن، چت تعاملی، عامل خودکار (Agent)، خروجی لحظه‌به‌لحظه (Streaming)
- **عامل متخصص لینوکس** (`ai linux`) — کشف خودکار سیستم + دانش کامل ابزارها + اجرای دستورات
- **سرور دائمی مدل** (`ai serve`) — مدل یک بار لود می‌شود؛ agent‌ها ~۱۲ برابر سریع‌تر هر مرحله را انجام می‌دهند (`ai stop` برای توقف)
- **کش پاسخ LRU** (`ai cache`) — prompt تکراری در ~۰.۰۶ ثانیه جواب می‌دهد (۴۰۰ برابر سریع‌تر) 🐇
- **حافظه چت کامل** — history سرور را حفظ می‌کند، دیگر context از دست نمی‌رود ✅
- اجرای دستورات Bash تولیدشده توسط مدل
- پشتیبانی از system prompt و خروجی JSON
- نصب تک‌دستوره، CI تست و پکیجینگ استاندارد
- **بکاپ نسخه‌دار و بازیابی** (`ai protect` / `ai recover` / `ai verify`) با audit زنجیره‌ای
- **کنترل ایمنی در `ai auto`** — بررسی مجوز مسیرها، تأیید دستورهای خطرناک و حالت `--dry-run`

## 🚀 شروع سریع — فقط یه دستور!

```bash
# نصب + تنظیم خودکار + منو
curl -fsSL https://raw.githubusercontent.com/legolasoriginall/ai-cli/main/install.sh | bash

# یا بعد از کلون:
./run              # منو باز می‌شود — انتخاب کن
./run "سلام"       # مستقیم با AI حرف بزن
./run --menu       # منو
./run --help       # همه دستورات
```

**دیگه لازم نیست بدونی کدوم فایل رو اجرا کنی — `./run` هر چی لازم باشه رو خودش تشخیص می‌دهد!**

## نصب سریع (دستی)
```bash
git clone https://github.com/legolasoriginall/ai-cli.git
cd ai-cli
bash install.sh
```

نصب دستی (توصیه می‌شود از `install.sh` استفاده کنید — یک venv جدا می‌سازد):
```bash
python3 -m venv ~/.local/lib/ai-cli/venv
# torch را از ایندکس CPU نصب کنید (نسخه PyPI حدود ۴.۵GB کتابخانه CUDA اضافه دانلود می‌کند)
~/.local/lib/ai-cli/venv/bin/pip install --index-url https://download.pytorch.org/whl/cpu torch
~/.local/lib/ai-cli/venv/bin/pip install -r requirements.txt
```

💡 صرفه‌جویی اینترنت: `install.sh` فقط نسخه CPU (`torch 2.15.0+cpu`، حدود ۱۸۰MB) را می‌گیرد. نسخه پیش‌فرض PyPI حدود ۴.۵GB بسته CUDA اضافه دانلود می‌کرد (روی گوشی بیکار). حجم کل venv حدود ۱.۱GB به جای ۵.۷GB است و نصب‌کننده روی شبکه ناپایدار تا ۴ بار تلاش می‌کند.

> از `pip install --break-system-packages` استفاده نکنید — Debian/Ubuntu خطای `uninstall-no-record-file` می‌دهد (مثلاً برای `regex`). همیشه از venv یا `install.sh` استفاده کنید.

## الهام گرفته از AlphaCode

```bash
# چک سلامت کامل سیستم (الهام از alphacode doctor)
ai doctor

# جلسات چت پایدار — save خودکار + بازیابی بعد از crash
ai chat
ai session list
ai --resume default
```

## قابلیت‌های پیشرفته

```bash
# اندازه‌گیری عملکرد واقعی (ذخیره محلی، بدون آپلود)
ai bench 64

# یکپارچه‌سازی با shell (alias‌ها + تکمیل تاریخچه)
ai shell bash > ~/.ai-cli.sh && echo 'source ~/.ai-cli.sh' >> ~/.bashrc

# ایندکس offline کمک برای ۱۱۰ دستور (بدون نیاز به man لحظه‌ای)
ai kb build
ai kb show

# مشاهده دستور بدون اجرا / پیش‌نمایش ایمن
ai --command-only "نمایش کرنل"
ai --execute --dry-run "نمایش کرنل"
```

## استفاده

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
- هر اقدام در `~/.ai-cli/audit.jsonl` ثبت می‌شود (شامل `allow`، `blocked` و `shell` با کد خروج).
- اگر فایل `~/.ai-cli/permissions.json` وجود نداشته باشد، محدودیت مسیر اعمال نمی‌شود (رفتار پیش‌فرض قبلی).
- بررسی مسیرها **ایستا و best-effort** است: `cd`، متغیرهای غیرمنتظره، command substitution، `bash -c`، اسکریپت‌ها و برنامه‌هایی که خودشان فایل می‌نویسند به‌طور کامل ردیابی نمی‌شوند. مرز واقعی همچنان دسترسی سیستم‌عاملی کاربر است.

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
| `--json` | خروجی JSON (provider محلی) | خاموش |
| `--agent-max-iter` | حداکثر تکرار Agent | `10` |
| `-v, --version` | نمایش نسخه | — |

## توسعه
```bash
make check   # بررسی syntax
make test    # اجرای تست‌ها
```

## ساختار
```
ai              اسکریپت اصلی CLI
ai_engine.py    موتور تولید متن (transformers)
ai_utils.py     توابع خالص و قابل تست
autopilot.py    اجرای خودکار + بررسی مجوز/تأیید + audit
permissions.py  مجوز مسیرهای خواندن/نوشتن
audit.py        لاگ JSONL اقدام‌ها
linux_expert.py ماژول متخصص لینوکس (کشف سیستم + مستندات ابزارها)
linux_kb.py     پایگاه دانش ۱۱۰ دستور لینوکس در ۱۳ دسته + بازیابی
ai_server.py    سرور مدل دائمی (HTTP محلی)
ai_client.py    کلاینت سرور (stdlib)
recover.py      بکاپ نسخه‌دار و بازیابی
tests/          تست‌های واحد
llmfit/         کپی ابزار llmfit (Rust؛ در کد Python استفاده نمی‌شود)
.github/        GitHub Actions CI
```

## مجوز
MIT
