# إرشادات المستودع

- تطبيق Android يستخدم Capacitor فوق واجهة عربية RTL؛ معرّف الحزمة الثابت هو `ai.thyqora.app`.
- لا تضع `THYQORA_API_TOKEN` أو أي سر داخل ملفات الواجهة أو الحزمة. خزن الرمز في إعدادات المستخدم المحلية فقط، وأبقِ `THYQORA_ALLOWED_ORIGINS` محددًا للأصول المطلوبة دون wildcard.
- لا تفتح أو تقرأ يدويًا أو تطبع أو ترفع ملفات keystore أو `keystore.properties` أو `*.pem` أو كلمات المرور. مفاتيح التوقيع خارج المستودع: `/root/.config/thyqora/ota-ed25519.pem` و`~/thyqora-signing/release.keystore`. أدوات البناء/التوقيع المعتمدة فقط تستهلكها دون تسجيل محتواها.
- قبل stage/commit، تحقق من `.gitignore` ومن تجاهل `*.aab` و`*.apk` و`android/app/build/` و`local.properties` و`keystore.properties` وملفات المفاتيح. لا ترفع أي artifacts أو أسرار.
- أبقِ `backend/updates/` و`updates/` متطابقين في `manifest.json` والحزمة. يجب أن يطابق `sha256` و`size_bytes` البايتات، وأن يحمل manifest توقيع Ed25519 صالحًا. ارفض التحديثات غير الموقعة أو المعدلة بفشل مغلق (HTTP 503)، ولا تزل استرجاع الواجهة السابقة.
- تنفيذ أوامر حساسة عبر `subprocess` يتطلب موافقة صريحة لمرة واحدة؛ لا تتجاوز قيمة الرفض الافتراضية.
- ملفات npm وCapacitor موجودة في جذر المستودع (`package.json`, `package-lock.json`, `capacitor.config.json`). نفّذ `npm ci` و`npx cap sync android` من الجذر؛ `frontend/` يحتوي ملفات الويب فقط.
- يستخدم بناء Actions Node 24 لأن `@capacitor/cli` الحالي يتطلب Node 24 أو أحدث؛ لا تخفّضه إلى Node 20 إلا بعد تبديل إصدار Capacitor وفحص توافقه وتدقيق تبعياته.
