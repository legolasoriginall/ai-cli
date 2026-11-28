# ai-cli

یک ابزار هوش مصنوعی رایگان و محلی برای محیط CLI لینوکس (Bash) — مبتنی بر مدل‌های Hugging Face.

## مدل پیشفرض
- `Qwen/Qwen2.5-0.5B-Instruct` — پشتیبانی از فارسی، انگلیسی و مفاهیم فنی لینوکس

## ویژگیها
- اتصال به مدلهای [Hugging Face](https://huggingface.co) و اجرای محلی (`transformers` + `torch`)
- حالتهای Generate، Chat، Agent، Streaming و Execute
- قابلیت اجرای خودکار دستورات Bash

## نصب
```bash
pip install --break-system-packages torch --index-url https://download.pytorch.org/whl/cpu
pip install --break-system-packages transformers
cp ai /usr/local/bin/ai
cp ai_engine.py /usr/local/lib/ai/ai_engine.py
chmod +x /usr/local/bin/ai /usr/local/lib/ai/ai_engine.py
```

## استفاده

```bash
# تولید تکمتنه
ai "سیستم عامل لینوکس رو توضیح بده"

# Wahl مدل دلخواه
ai -m Qwen/Qwen2.5-0.5B-Instruct -p "سلام"

# حالت چت اینترکتیو
ai chat

# Agent خودکار (اجرا + observation + تکرار)
ai agent "یه فایل تست بساز" --agent-max-iter 10

# خروجی لحظهبهلحظه (streaming)
ai -p "Write a Python script" --max-tokens 30 --stream

# تولید دستور و اجرای آن
ai --execute "لیست تمام پروسههای پایتون"

# ورودی از stdin
echo "سلام" | ai
```

## گزینهها
| گزینه | توضیح | پیشفرض |
|---|---|---|
| `-m, --model` | شناسه مدل Hugging Face | `Qwen/Qwen2.5-0.5B-Instruct` |
| `-p, --prompt` | متن ورودی (از stdin خوانده میشود اگر خالی باشد) | — |
| `--max-tokens` | حداکثر توکنهای تولیدی | `150` |
| `--temperature` | دمای نمونهگیری | `0.8` |
| `--top-p` | top-p sampling | `0.95` |
| `--stream` | نمایش توکنها لحظهبهلحظه | خاموش |
| `--execute` | اجرای دستور Bash تولیدشده | خاموش |
| `--agent-max-iter` | حداکثر تکرار Agent | `10` |

## ابزار همراه
پوشه `llmfit/` شامل کپی از پروژه [llmfit](https://github.com/AlexsJones/llmfit) است — ابزاری برای تشخیص سختافزار و پیشنهاد مدلهای قابل اجرا.

## مجوز
MIT — همان مجوز پروژه اصلی llmfit و کتابخانههای مورد استفاده.
