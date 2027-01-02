# THYQORA.AI
THYQORA AI — ذكاء اصطناعي متكامل يجمع المحادثة الذكية، الصوت الطبيعي، فهم الصور، إنشاء المحتوى، تحليل الملفات، البحث عبر الإنترنت، والبرمجة في منصة واحدة. مشروع مستقل متعدد المنصات (Android, iOS, Web) يهدف إلى صناعة المستقبل بالذكاء الاصطناعي.

## تشغيل الباك-إند

يحتوي `backend/` على تطبيق FastAPI وملفات Railway. اضبط مجلد الجذر في Railway على `backend` حتى يستخدم `backend/Dockerfile` و`backend/railway.json`. محليًا، أنشئ `.env` من `.env.example` ثم شغّل:

```sh
cd backend
python -m pip install -r requirements.txt
uvicorn app.main:app --reload
```

قبل مشاركة الخدمة مع المختبرين، عيّن `THYQORA_API_TOKEN` إلى قيمة سرية قوية و`THYQORA_ALLOWED_ORIGINS` إلى أصول الواجهة المحددة بدل السماح العام. تُحفظ محادثات الواجهة محليًا في المتصفح، ويظل المزود الخارجي معطّلًا افتراضيًا.

### المصادقة وتنفيذ الكود

كل مسارات `/api` المحمية تحتاج `THYQORA_API_TOKEN`؛ وبدونه يرد الخادم بـ 503. مسارا التحديث `/api/updates/*` و`/health` تبقى عامة. للتطوير المحلي فقط يمكن ضبط `THYQORA_ALLOW_ANONYMOUS=true`، ولا يشمل ذلك إدارة المزودين ولا تنفيذ الكود.

تنفيذ الكود `/api/code/run` معطّل افتراضيًا (403)، ولا يعمل إلا مع `THYQORA_ENABLE_CODE_EXEC=true` ورمز مضبوط. لا تفعّله على خادم عام.

### WebSocket الصوتي

`/ws/voice/{session_id}` معطّل افتراضيًا. يعمل فقط مع `THYQORA_ENABLE_VOICE_WS=true` ورمز مضبوط وOrigin مدرج في `THYQORA_ALLOWED_ORIGINS`. أول رسالة يجب أن تكون `{"type":"auth","token":"..."}` خلال 5 ثوانٍ، ويرد الخادم `{"type":"ready"}` قبل قبول `utterance` و`interrupt`. لا تضع الرمز في العنوان.

الحدود: 8192 بايت للرسالة، و10 اتصالات متزامنة لكل عملية خادم. عند تشغيل Uvicorn بأمر مخصص أضف `--ws-max-size 65536`.

الواجهة الحالية لا تستخدم هذا المسار؛ زر الميكروفون يحوّل الكلام إلى نص في المتصفح ثم يرسله إلى `/api/chat`.

## الاختبارات وOTA

شغّل الاختبارات من `backend/` باستخدام `python -m pytest -q`. يجب أن يطابق `backend/updates/manifest.json` بايتات `index.html`؛ وتوجد نسخة OTA مقابلة في `updates/`.

تطلب الواجهة موافقة صريحة قبل إعادة محاولة الكود الذي ترصده فحوصات الأوامر الحساسة. التنفيذ الحالي subprocess بمهلة زمنية، وليس عزلًا أمنيًا على مستوى نظام التشغيل؛ لذلك لا تعرض تشغيل الكود لمستخدمين غير موثوقين أو للإنترنت العام.

## تطبيق Android

يستخدم التطبيق Capacitor بمعرّف ثابت `ai.thyqora.app`. بعد تثبيت Android SDK وJava:

```sh
npm ci
npm run android:sync
```

عنوان Railway لا يُضمّن افتراضيًا. بعد نشر `/health` أدخل عنوان HTTPS ورمز `THYQORA_API_TOKEN` في تبويب «الذاكرة والربط»؛ يُحفظان محليًا في WebView ولا يُضمّن الرمز في الحزمة. على Railway أبقِ `THYQORA_API_TOKEN` سرًا، واضبط `THYQORA_ALLOWED_ORIGINS` على `https://localhost,capacitor://localhost` وأضف أصل الويب الفعلي عند استخدامه.

لإنشاء keystore جديد لأول إصدار، شغّل `sh scripts/generate-android-keystore.sh` واتبع مطالبات `keytool` التفاعلية. يُحفظ الملف افتراضيًا خارج المستودع في `~/thyqora-signing/release.keystore`. احتفظ بنسخة احتياطية آمنة؛ فقدانه يمنع توقيع تحديثات Android المتوافقة. أدخل كلمات المرور تفاعليًا في الطرفية ثم نفّذ البناء:

```sh
export THYQORA_KEYSTORE_PATH="$HOME/thyqora-signing/release.keystore"
export THYQORA_KEY_ALIAS=thyqora-release
read -r -s -p "Keystore password: " THYQORA_KEYSTORE_PASSWORD; printf '\n'
export THYQORA_KEYSTORE_PASSWORD
read -r -s -p "Key password: " THYQORA_KEY_PASSWORD; printf '\n'
export THYQORA_KEY_PASSWORD
npm run android:aab # أو npm run android:apk
unset THYQORA_KEYSTORE_PASSWORD THYQORA_KEY_PASSWORD
```

يفشل بناء release عند غياب بيانات التوقيع. لا تحفظ هذه القيم في Git أو في إعدادات الحزمة.

يمكن تشغيل البناء من GitHub Actions يدويًا عبر workflow `Android Release`. أضف أسرار المستودع `THYQORA_KEYSTORE_B64` (محتوى keystore بترميز Base64)، و`THYQORA_STORE_PASSWORD`، و`THYQORA_KEY_ALIAS`، و`THYQORA_KEY_PASSWORD`. يولّد workflow ملف الخصائص مؤقتًا وينظّف ملف الخصائص والـkeystore بعد رفع APK/AAB. يستخدم Node 24 لمطابقة الحد الأدنى المطلوب من Capacitor CLI الحالي، وينفّذ `npm ci` و`npx cap sync android` من جذر المستودع حيث توجد ملفات npm وCapacitor.

## توقيع تحديثات OTA

المفتاح العام Ed25519 مثبت داخل التطبيق والخادم، ويُرفض manifest غير الموقّع أو المعدّل قبل إتاحة التحديث أو تثبيته. مفتاح OTA الخاص مستقل عن keystore Android، ويجب أن يبقى خارج المستودع. وقّع النسختين المتطابقتين من manifest بعد تحديث `sha256` و`size_bytes`:

```sh
THYQORA_OTA_PRIVATE_KEY="$HOME/.config/thyqora/ota-ed25519.pem" \
  python backend/scripts/sign_ota_manifests.py
```

يحافظ التثبيت على نسخة الواجهة السابقة للاسترجاع. لا تخلط بين مفتاح OTA ومفتاح Android، وخزّن كليهما في مكان آمن مع نسخ احتياطية.
