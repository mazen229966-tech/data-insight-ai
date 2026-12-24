# DEPLOYMENT — التشغيل والنشر

ثلاثة مسارات تشغيل، من الأسرع إلى الأكمل:

| المسار | الوقت | يحتاج | يصلح لـ |
|---|---|---|---|
| **A · عرض سريع (SQLite)** | دقيقتان | Python فقط | تجربة الواجهة والوكلاء محليًا |
| **B · PostgreSQL محلي** | 10 دقائق | Python + PostgreSQL | المشروع الحقيقي على جهازك |
| **C · Docker كامل** | 5 دقائق | Docker | PostgreSQL + n8n + الواجهة بأمر واحد |

---

## A · عرض سريع — SQLite (بدون تثبيت قاعدة بيانات)

```bash
cd data-insight-ai
python3 -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python3 scripts/init_db.py --sqlite
cd backend && python3 -m uvicorn app:app --host 0.0.0.0 --port 8000
```

افتح http://localhost:8000 · للتحقق: `python3 tests/test_api.py` (من جذر المشروع).

> الواجهة والـ API على نفس المنفذ، لذلك لا تحتاج أي إعداد CORS، ولا تحتاج n8n.
> ملف `frontend/js/demo-data.js` يحتوي لقطة حقيقية من تشغيل سابق، فتعمل الصفحات حتى لو فُتح `index.html` بلا خادم (تُظهر شارة «وضع العرض»).

---

## B · PostgreSQL محلي (المسار الموصى به للمناقشة)

### 1. إنشاء قاعدة وبيانات

```bash
createdb data_insight
export DATABASE_URL="postgresql://postgres:postgres@localhost:5432/data_insight"
python3 scripts/init_db.py --postgres
```

> **مهم**: يجب أن تكون قاعدة البيانات `UTF8` (الافتراضي في التثبيتات الحديثة وNeon/Supabase). إن ظهر `UnicodeEncodeError` فالسبب ترميز القاعدة، والحل:
> ```sql
> CREATE DATABASE data_insight ENCODING 'UTF8' TEMPLATE template0;
> ```

### 2. دور القراءة فقط

```sql
CREATE ROLE analyst_ro LOGIN PASSWORD 'CHANGE_ME';
GRANT CONNECT ON DATABASE data_insight TO analyst_ro;
GRANT USAGE ON SCHEMA public TO analyst_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO analyst_ro;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO analyst_ro;
-- الحاجة الوحيدة للكتابة: حفظ التقارير والسجلات
GRANT INSERT ON reports, query_logs TO analyst_ro;
GRANT USAGE, SELECT ON SEQUENCE reports_id_seq, query_logs_id_seq TO analyst_ro;
```

### 3. المتغيرات والتشغيل

```bash
cp .env.example .env
# عدّل: DATABASE_URL, GEMINI_API_KEY (اختياري), CURRENCY, COMPANY_NAME_AR
cd backend && python3 -m uvicorn app:app --host 0.0.0.0 --port 8000
```

### 4. التحقق

```bash
python3 tests/test_postgres.py      # يجب أن يطبع نفس أرقام العرض
curl -s localhost:8000/api/health | python3 -m json.tool
```

---

## C · Docker Compose (PostgreSQL + n8n + الواجهة)

```bash
cp .env.example .env      # أضف GEMINI_API_KEY إن توفر
docker compose up -d --build
docker compose ps
```

| الخدمة | الرابط | ملاحظات |
|---|---|---|
| الواجهة + API | http://localhost:8000 | `AGENT_MODE=n8n` افتراضيًا |
| n8n | http://localhost:5678 | admin / admin (غيّرها) |
| PostgreSQL | localhost:5432 | insight / insight · تُهيّأ تلقائيًا |

بعد أول تشغيل: استورد الـ workflows داخل n8n واربط الوكلاء ([N8N_SETUP.md](N8N_SETUP.md) §2–3).

**جعل الوكلاء محليين داخل Docker** (بدون n8n): ضع في `.env` → `AGENT_MODE=local` ثم `docker compose up -d api`.

---

## D · n8n Cloud + قاعدة سحابية (العرض الرسمي)

1. قاعدة مجانية على Neon/Supabase → `python3 scripts/init_db.py --postgres` بـ `DATABASE_URL` الخاص بها.
2. n8n Cloud: استورد 5 ملفات → اربط الاعتمادات (`Postgres - Analytics Read-Only` + `Gemini API Key`) → اربط الـ `Execute Workflow` → Activate.
3. محليًا: `.env` فيه `DATABASE_URL` (نفس القاعدة) + `AGENT_MODE=n8n` + `N8N_WEBHOOK_URL` (Production URL).
4. شغّل الخادم المحلي وافتح الواجهة.

> لماذا يبقى الخادم محليًا مع n8n السحابي؟ لأنه يقدّم الواجهة **و** يمرّر الطلبات إلى n8n (حل CORS + إخفاء الرمز) **و** يخدم لوحات المؤشرات والتقارير من نفس القاعدة.

---

## E · الوصول من هاتف على نفس الشبكة

```bash
cd backend && python3 -m uvicorn app:app --host 0.0.0.0 --port 8000
# من الهاتف: http://<IP-الجهاز>:8000
```
إن استخدمت الميكروفون من الهاتف فالمتصفحات تتطلب HTTPS أو `localhost`؛ عمليًا: استخدم رفع ملف صوتي أو جرّب عبر نفق HTTPS.

---

## F · النشر على خادم (VPS)

```bash
sudo apt install python3.12-venv postgresql nginx
# 1) كود المشروع في /opt/data-insight-ai
# 2) .env بالإعدادات السابقة
# 3) خدمة systemd:
sudo tee /etc/systemd/system/data-insight.service <<'EOF'
[Unit]
Description=DATA INSIGHT AI API
After=network.target postgresql.service

[Service]
User=www-data
WorkingDirectory=/opt/data-insight-ai/backend
EnvironmentFile=/opt/data-insight-ai/.env
ExecStart=/opt/data-insight-ai/.venv/bin/uvicorn app:app --host 127.0.0.1 --port 8000
Restart=always

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl enable --now data-insight
```

nginx (المسار `/` → 8000) + شهادة Let's Encrypt، ثم n8n المحلي كخدمة Docker.

---

## G · قائمة تحقق قبل التسليم

- [ ] `python3 tests/test_api.py` → 37/37
- [ ] `python3 tests/validate_workflows.py` → 85 عقدة، بلا مشاكل
- [ ] `python3 tests/test_postgres.py` → تطابق الأرقام
- [ ] `/api/health` → `database.ok = true`
- [ ] سؤال في الواجهة يعيد أرقامًا من القاعدة (وليس من LLM)
- [ ] لوحة الشفافية تعرض `Primary SQL` + `execution mode`
- [ ] تصدير CSV يفتح بالعربية سليمًا
- [ ] زر PDF يطبع النتيجة كاملة
- [ ] تبديل اللغة (AR/EN) يعمل في كل الصفحات
- [ ] عرض الهاتف (414px) سليم
- [ ] `.env` غير مرفوع إلى Git (`.gitignore` يغطيه)

---

## H · نسخ احتياطي وإعادة تهيئة

```bash
# نسخة احتياطية
pg_dump "$DATABASE_URL" -Fc > backup_$(date +%F).dump
# استعادة
pg_restore -d "$DATABASE_URL" backup_yyyy-mm-dd.dump

# إعادة تهيئة البيانات التجريبية (يمسح ويعيد)
python3 scripts/init_db.py --postgres     # أو --sqlite
python3 scripts/build_demo_data.py        # يحدّث لقطة الواجهة المحلية
```

## I · متغيرات بيئة إضافية مفيدة

| المتغير | الأثر |
|---|---|
| `HOST` / `PORT` | عنوان ومنفذ الخادم |
| `QUERY_ROW_LIMIT` | سقف الصفوف لكل استعلام |
| `LLM_TIMEOUT_SECONDS` | مهلة نداء Gemini |
| `STT_MAX_MB` | أقصى حجم صوت |
| `API_TOKEN` | إن ضُبط، يجب إرسال `X-Api-Token` مع كل طلب API |
| `LOG_LEVEL` | `INFO` / `DEBUG` |
