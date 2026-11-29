# ai-cli

[![CI](https://github.com/legolasoriginall/ai-cli/actions/workflows/ci.yml/badge.svg)](https://github.com/legolasoriginall/ai-cli/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![License](https://img.shields.io/badge/license-MIT-green)

یک ابزار هوش مصنوعی رایگان و محلی برای محیط CLI لینوکس (Bash) — مبتنی بر مدلهای Hugging Face.

## هوش مصنوعی رایگان OpenCode (جدید!)
```bash
# لیست ۱۱ مدل کاملاً رایگان (بدون API key)
ai models

# استفاده از مدل رایگان (بدون --provider — تشخیص خودکار)
ai -m opencode/big-pickle "سلام، لینوکس رو توضیح بده"
ai --provider opencode "..."   # یا با فلگ صریح
ai -m opencode/deepseek-v4.1-flash-free --provider opencode "..."
```
> مدلهای رایگان از طریق CLI نصبشدهی OpenCode (`opencode2`) کار میکنن — هزینه صفر، نیاز به کلید نیست.

## تنظیمات پایدار (Config)
```bash
# ~/.ai-cli.json بسازید تا هر بار فلگها رو تکرار نکنید
cat > ~/.ai-cli.json <<'EOF'
{
  "provider": "opencode",
  "model": "opencode/big-pickle",
  "temperature": 0.7,
  "system": "Answer in Persian"
}
EOF

ai "سلام"     # حالا خودکار از مدل رایگان استفاده میکند
```

## مدل پیشفرض
`Qwen/Qwen2.5-0.5B-Instruct` — پشتیبانی از فارسی، انگلیسی و مفاهیم فنی لینوکس.

## قابلیتها
- تولید متن، چت.this this تعاملی، عامل خودکار (Agent)، خروجی لحظهبهمحظه (Streaming)
- **عامل متخصص لینوکس** (`ai linux`) — کشف خودکار سیستم + دانش کامل ابزارها + اجرای دستورات
- **سرور دائمی مدل** (`ai serve`) — مدل یک بار لود میشه؛ agentها ~۱۲ برابر سریعتر.step برمیدارن (`ai stop` برای توقف)
- **کش پاسخ LRU** (`ai cache`) —prompt تکراری در ~۰.۰۶ ثانیه جواب میده (۴۰۰ برابر سریعتر) 🐇
- **حافظه چت کامل** —サーバ_history رو حفظ میکنه، دیگه context از دست نمیره ✅
- اجرای دستورات Bash تولیدشده توسط مدل
- پشتیبانی از system prompt و خروجی JSON
- نصب تکدستوره، CI تست و پکیجینگ استاندارد
- کپی از ابزار [llmfit](https://github.com/AlexsJones/llmfit) برای تشخیص سختافزار

## 🚀 شروع سریع — فقط یه دستور!

```bash
# نصب + تنظیم خودکار + منو
curl -fsSL https://raw.githubusercontent.com/legolasoriginall/ai-cli/main/install.sh | bash

# یا بعد از کلون:
./run              # منو باز میشه — choice کن
./run "سلام"       # مستقیم با AI حرف بزن
./run --menu       # منو
./run --help       #全部的 دستورات
```

**دیگه لازم نیست بدونی کدوم فایل رو اجرا کنی — `./run` هر چی لازم باشهself-تشخیص میده!**

## نصب سریع (دستی)
```bash
git clone https://github.com/legolasoriginall/ai-cli.git
cd ai-cli
bash install.sh
```

نصب دستی (توصیه میشود از install.sh استفاده کنید — یک venv جدا میسازد):
```bash
python3 -m venv ~/.local/lib/ai-cli/venv
# مهم: torch رو از ایندکس CPU بگیرید (نسخه PyPI حدود ۴.۵GB CUDA اضافه دانلود میکند)
~/.local/lib/ai-cli/venv/bin/pip install --index-url https://download.pytorch.org/whl/cpu torch
~/.local/lib/ai-cli/venv/bin/pip install --ignore-installed -r requirements.txt
# از pip install --break-system-packages استفاده نکنید — Debian/Ubuntu
# خطای uninstall-no-record-file میدهد (مثلاً для regex).
# همیشه از venv یا install.sh استفاده کنید.

💡 صرفهجویی اینترنت: install.sh فقط نسخه CPU(torch 2.15.0+cpu، ~180MB) رو میگیره.
نسخه پیشفرض PyPI حدود ۴.۵GB بسته CUDA اضافه دانلود میکرد (روی گوشی بیکار).
حجم کل venv: ~1.1GB به جای 5.7GB. installer روی شبکه ناپایدار تا ۴ بارillation تلاش میکنه.
cp ai /usr/local/bin/ai
mkdir -p /usr/local/lib/ai
cp ai_engine.py ai_utils.py /usr/local/lib/ai/
chmod +x /usr/local/bin/ai
```

## الهام گرفته از AlphaCode

```bash
# چک سلامت کامل سیستم (الهام از alphacode doctor)
ai doctor

# جلسات چت پایدار — save خودکار + بازیابی بعد از crash
ai chat
ai session list
ai --resume default
```

##}c栈 قابلیتهای پیشرفته

```bash
# اندازهگیریreal عملکرد (ذخیره محلی، بدون آپلود)
ai bench 64

# integration با shell (aliasها + تکمیلself تاریخچه)
ai shell bash > ~/.ai-cli.sh && echo 'source ~/.ai-cli.sh' >> ~/.bashrc

# ایندکس offline کمک ۱۱۰ دستور (بدون نیاز به man لحظهای)
ai kb build
ai kb show

# مشاهده دستور بدون اجرا / پیشنمایش ایمن
ai --command-only "نمایش کرنل"
ai --execute --dry-run "نمایش کرنل"
```

## استفاده

```bash
# تولید ساده
ai "سیستم عامل لینوکس رو توضیح بده"

# انتخاب مدل و system prompt
ai -m Qwen/Qwen2.5-0.5B-Instruct -s "پاسخ به فارسی" -p "TCP چیه؟"

# خروجی JSON (مناسب اسکریپتها)
ai -p "سلام" --json | jq .generated_text

# چت تعاملی
ai chat

# عامل متخصص لینوکس (کشف سیستم + اجرای دستورات)
ai linux "نمایش مصرف دیسک و نسخه کرنل"

# عامل خودکار با حداکثر 5 تکرار
ai agent "یه فایل تست بساز" --agent-max-iter 5

# خروجی لحظهای
ai -p "Write a Python script" --max-tokens 30 --stream

# اجرای دستور productionشده
ai --execute "لیست پروسههای پایتون"

# stdin
echo "سلام" | ai
```

## گزینهها
| گزینه | توضیح | پیشفرض |
|---|---|---|
| `-m, --model` | شناسه مدل Hugging Face | `Qwen/Qwen2.5-0.5B-Instruct` |
| `-p, --prompt` | متن ورودی | از stdin |
| `-s, --system` | دستورالعمل سیستم | — |
| `--max-tokens` | حداکثر توکنها | `150` |
| `--temperature` | دمای نمونهگیری | `0.8` |
| `--top-p` | top-p sampling | `0.95` |
| `--stream` | خروجی لحظهای | خاموش |
| `--execute` | اجرای دستور Bash | خاموش |
| `--json` | خروجی JSON | خاموش |
| `--agent-max-iter` | حداکثر تکرار Agent | `10` |
| `-v, --version` | نمایش نسخه | — |

## توسعه
```bash
make check   # بررسی syntax
make test    # اجرای تستها
```

## ساختار
```
ai              اسکریپت اصلی CLI
ai_engine.py    موتور production (transformers)
ai_utils.py     توابع خالص و قابل تست
linux_expert.py ماژول متخصص لینوکس (کشف سیستم + مستندات ابزارها)
linux_kb.py     پایگاه دانش ۱۱۰ دستور لینوکس در ۱۳ دسته + retrieval⟩
ai_server.py    سرور مدل دائمی (HTTP محلی)
ai_client.py    کلاینت سرور (stdlib)
tests/          تستهای واحد
llmfit/         کپی ابزار llmfit
.github/        GitHub Actions CI
```

## مجوز
MIT
