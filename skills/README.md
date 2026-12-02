# مهارت‌ها / Skills

هر مهارت یک پوشه است با `SKILL.md` (فرانت‌متر + دستورالعمل) و اختیاری `scripts/`.

```bash
ai skills list
ai skills show disk-triage
ai skills run disk-triage "چرا / پر شده؟"
ai skills install ./my-skill     # نصب در ~/.ai-cli/skills/
```

مسیر جست‌وجو (به ترتیب اولویت): `$AI_SKILLS_DIR` → `~/.ai-cli/skills/` → `skills/` همین مخزن.

| مهارت | چه وقت |
|---|---|
| `disk-triage` | دیسک پر شده، du با df نمی‌خواند |
| `service-triage` | systemd: سرویس بالا نمی‌آید / ری‌استارت لوپ |
| `log-dig` | پیدا کردن خطای واقعی در لاگ بزرگ |
| `network-triage` | قطعی شبکه، DNS، پورت |
| `package-repair` | apt/dnf/pacman خراب، lock، NO_PUBKEY |
| `backup-restore` | اسنپ‌شات و برگشت قبل از تغییر پرخطر |
| `llmfit-advisor` | انتخاب مدل محلی متناسب با سخت‌افزار |
| `pentest` | تست نفوذ مجاز و غیرمخرب، محدود به scope |

قالب `SKILL.md`:

```markdown
---
name: my-skill
description: یک خط توضیح
when_to_use: عبارت‌هایی که کاربر می‌گوید
metadata:
  requires:
    bins: [curl, jq]
---

متن دستورالعمل. `{SKILL_DIR}` و `{AI_BIN}` جایگزین می‌شوند.
```
