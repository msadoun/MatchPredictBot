# Arabic UI strings

DRAW = "تعادل"
VS = "ضد"

STATUS_OPEN = "مفتوحة"
STATUS_CLOSED = "مغلقة"
KICKOFF = "موعد البداية"
RESULT = "النتيجة"
POINTS_SHORT = "نقطة"
PREDICTIONS = "توقعات"

START_TEXT = "مرحباً بك في بوت توقعات كأس العالم! ⚽\n\nاختر من الأزرار أدناه:"

BTN_MATCHES = "📅 مباريات اليوم"
BTN_PREDICT = "⚽ توقع مباراة"
BTN_CANCEL = "❌ إلغاء التوقع"
BTN_MY_PREDICTIONS = "📋 توقعاتي"
BTN_LEADERBOARD = "🏆 المتصدرين"
BTN_HELP = "❓ المساعدة"
BTN_BACK_MENU = "↩️ القائمة الرئيسية"
BTN_BACK_MATCHES = "↩️ اختيار مباراة أخرى"
BTN_BACK_WINNER = "↩️ تغيير الفائز"

GROUP_WELCOME = (
    "أهلاً بالجميع! أنا بوت توقعات كأس العالم 2026 ⚽\n\n"
    "📩 جميع الردود تصلك في رسالة خاصة فقط — ولن تزعج المجموعة.\n"
    "افتح محادثة خاصة معي واضغط /start للبدء."
)

DM_REQUIRED = (
    "لاستخدام البوت من المجموعة، افتح محادثة خاصة معي أولاً واضغط /start:\n"
    "@{bot}"
)

DM_REQUIRED_ALERT = "افتح محادثة خاصة مع @{bot} واضغط /start أولاً"

MATCHES_USAGE = (
    "الاستخدام: /matches [YYYY-MM-DD]\n"
    "مثال: /matches 2026-06-18"
)

NO_MATCHES_DATE = (
    "لا توجد مباريات مفتوحة في {date}.\n"
    "جرّب تاريخاً آخر، مثال: /matches 2026-06-18"
)

OPEN_MATCHES_HEADER = "المباريات المفتوحة في {date}:\n"
SHOWING_MATCHES = "\nيعرض {shown} من {total} مباراة لهذا التاريخ."

NO_MATCHES_TODAY = (
    "لا توجد مباريات مفتوحة اليوم ({date}).\n"
    "جرّب /matches 2026-06-18 أو /predict <رقم_المباراة>"
)

UPCOMING_OPEN_MATCHES = "لا توجد مباريات اليوم. المباريات المفتوحة القادمة:\n"
CHOOSE_MATCH_UPCOMING = "لا توجد مباريات اليوم. اختر مباراة مفتوحة:"
NO_OPEN_MATCHES = (
    "لا توجد مباريات مفتوحة للتوقع حالياً.\n"
    "تظهر المباريات قبل انطلاقها بـ ٧٢ ساعة."
)

CHOOSE_MATCH = "اختر مباراة للتوقع ({date}):"
CHOOSE_MATCH_LEAGUE = (
    "اختر مباراة للتوقع — المباريات خلال الـ ٧٢ ساعة القادمة "
    "(الدوري أو دوري أبطال أوروبا):"
)
WHO_WINS = "من سيفوز؟"
MATCH_HEADER = "المباراة #{id}\n{home} {vs} {away}"

PREDICT_USAGE = (
    "الاستخدام: /predict [رقم_المباراة] [النتيجة]\n"
    "مثال: /predict 18 4-0 — ثم اختر الفائز (الرقم الأعلى له)"
)

SCORING_RULES = (
    "📊 نظام النقاط:\n"
    "• 3 نقاط — النتيجة الدقيقة\n"
    "• 2 نقطة — الفائز + عدد أهداف الفائز صحيح\n"
    "• 1 نقطة — الفائز فقط، أو التعادل بنتيجة مختلفة\n"
    "• 0 — توقع خاطئ\n\n"
    "⭐ أدوار الإقصاء: يمكنك مضاعفة نصف مباريات كل دور "
    "(والنهائي ومباراة المركز الثالث بالكامل).\n"
    "المضاعفة = 6 نقاط للنتيجة الدقيقة فقط، وإلا 0."
)

BTN_DOUBLE_POINTS = "⭐ مضاعفة النقاط"
BTN_DOUBLE_POINTS_ON = "⭐ مضاعفة النقاط ✓"
BTN_DOUBLE_POINTS_OFF = "❌ إلغاء مضاعفة النقاط"
KNOCKOUT_DOUBLE_HINT = "⭐ يمكنك مضاعفة {remaining} من {limit} مباراة في {stage}"
KNOCKOUT_DOUBLE_PICKER_HINT = (
    "⭐ أدوار الإقصاء: يمكنك تفعيل «مضاعفة النقاط» قبل التوقع "
    "(٦ للنتيجة الدقيقة فقط). يمكنك إلغاؤها لاحقاً."
)
DOUBLE_ACTIVE_HINT = (
    "مضاعفة مفعّلة: النتيجة الدقيقة = ٦ نقاط، وإلا ٠\n"
    "اضغط «إلغاء مضاعفة النقاط» لإلغائها."
)
DOUBLE_DEACTIVATED = "تم إلغاء مضاعفة النقاط."
DOUBLE_ACTIVATED = "تم تفعيل مضاعفة النقاط."
DOUBLE_LIMIT_REACHED = "استخدمت كل مضاعفاتك في {stage}"
DOUBLE_SAVED_NOTE = "⭐ مضاعفة النقاط مفعّلة على هذه المباراة (٦ للنتيجة الدقيقة فقط)"
DOUBLE_SAVED_DEACTIVATED = "تم إلغاء مضاعفة النقاط على هذه المباراة."
DOUBLE_STATUS_ACTIVE = "⭐ مضاعفة: ٦ نقاط للنتيجة الدقيقة فقط، وإلا ٠"
DOUBLE_ALREADY_OFF = "المضاعفة غير مفعّلة على هذه المباراة."
DOUBLE_NOT_KNOCKOUT = "المضاعفة متاحة فقط في أدوار الإقصاء."
DOUBLE_NOT_AVAILABLE_STAGE = "لا توجد مضاعفات متاحة في هذا الدور."

MATCH_ID_NOT_NUMBER = "رقم المباراة يجب أن يكون رقماً."
MATCH_NOT_FOUND = "المباراة #{id} غير موجودة."
MATCH_CLOSED = "المباراة #{id} مغلقة. لم يعد بإمكانك التوقع."
MATCH_NO_LONGER_OPEN = "هذه المباراة بدأت أو أُغلقت — لم يعد بإمكانك التوقع."

PICK_WINNER_PROMPT = (
    "المباراة #{id}: {home} {vs} {away}\n"
    "توقعك: {winner}\n\n"
    "أدخل النتيجة برقمين مفصولين بشرطة.\n"
    "الرقم الأعلى يُحسب للفائز الذي اخترته.\n\n"
    "أمثلة:\n"
    "• 4-0\n"
    "• 2-1\n\n"
    "أرسل /cancel للإلغاء."
)

PICK_DRAW_PROMPT = (
    "المباراة #{id}: {home} {vs} {away}\n"
    "توقعك: {draw}\n\n"
    "أدخل النتيجة برقمين متساويين مفصولين بشرطة.\n\n"
    "أمثلة:\n"
    "• 0-0\n"
    "• 1-1\n"
    "• 2-2\n\n"
    "أرسل /cancel للإلغاء."
)

GROUP_SCORE_REPLY = "{name}، أدخل النتيجة هنا (مثال: 2-1):"

INVALID_SCORE_FORMAT = (
    "صيغة غير صحيحة. أدخل النتيجة مثل 2-1 أو 4-0.\n"
    "أرسل /cancel للإلغاء."
)

DRAW_SCORES_MUST_EQUAL = "للتعادل، يجب أن يكون الرقمان متساويين (مثال: 1-1)."
UNEAQUAL_SCORES_FOR_WINNER = "أدخل رقماً مختلفين — الأعلى يُحسب للفائز (مثال: 4-0)."
SEND_CANCEL = "أرسل /cancel للإلغاء."

PREDICTION_SAVED = "تم حفظ التوقع — {home} {vs} {away}\n{outcome}: {score}"
PREDICTION_UPDATED = "تم تحديث توقعك — {home} {vs} {away}\n{outcome}: {score}"
PREDICTION_ONCE_NOTE = "توقعك واحد لكل مباراة ويُحسب في جميع المجموعات."

NOTHING_TO_CANCEL = "لا يوجد توقع لإلغائه."
PREDICTION_CANCELLED = "تم إلغاء التوقع."

NOT_JOINED = "لم تسجّل بعد. استخدم /start أولاً."
NO_PREDICTIONS = "لم تقم بأي توقعات بعد."
MY_PREDICTIONS_RECENT_HEADER = "📋 توقعاتك الأخيرة"
MY_PREDICTIONS_RECENT_TEAM = "▪️ {team}"
MY_PREDICTIONS_BTN_ARCHIVE = "🗂 أرشيف التوقعات"
MY_PREDICTIONS_BTN_RECENT = "↩️ رجوع للتوقعات الأخيرة"
MY_PREDICTIONS_ARCHIVE_PICK_TEAM = "🗂 أرشيف التوقعات\n\nاختر فريقاً:"
MY_PREDICTIONS_ARCHIVE_PICK_MONTH = "🗂 أرشيف — {team}\n\nاختر الشهر:"
MY_PREDICTIONS_ARCHIVE_EMPTY = "لا توجد توقعات قديمة في الأرشيف."
MY_PREDICTIONS_ARCHIVE_TEAM_EMPTY = "لا توجد توقعات مؤرشفة لـ {team}."
MY_PREDICTIONS_PICK_TEAM = "📋 توقعاتك\n\nاختر فريقاً لعرض توقعات مبارياته:"
MY_PREDICTIONS_PICK_MONTH = "📋 توقعاتك — {team}\n\nاختر الشهر:"
MY_PREDICTIONS_TEAM_HEADER = "📋 توقعاتك — {team}"
MY_PREDICTIONS_MONTH_HEADER = "🗂 أرشيف — {team} · {month}"
MY_PREDICTIONS_TEAM_EMPTY = "لا توجد توقعات لمباريات {team}."
MY_PREDICTIONS_MONTH_EMPTY = "لا توجد توقعات مؤرشفة لـ {team} في {month}."
MY_PREDICTIONS_BTN_TEAMS = "↩️ رجوع لأرشيف الفرق"
MY_PREDICTIONS_BTN_MONTHS = "↩️ رجوع للأشهر"
PREDICTION_SAVE_FAILED = (
    "تعذّر حفظ التوقع. تأكد أن البوت يعمل على قاعدة بيانات دائمة، ثم حاول مرة أخرى."
)
YOUR_PREDICTIONS = "توقعاتك:\n"
YOUR_PICK = "توقعك"
ACTUAL = "النتيجة الفعلية"
POINTS_LABEL = "النقاط"
POINTS_PENDING = "⏳ بانتظار النتيجة"

LEADERBOARD_TITLE = "🏆 لوحة متصدرين كأس العالم 2026\n"
LEADERBOARD_TITLE_GROUP = "🏆 لوحة متصدرين المجموعة\n"
LEADERBOARD_TITLE_GROUP_NAMED = "🏆 لوحة متصدرين: {group}\n"
CHOOSE_GROUP_LEADERBOARD = "اختر مجموعة لعرض لوحة المتصدرين:"
BTN_SWITCH_GROUP = "🔄 تغيير المجموعة"
BTN_BACK_LEADERBOARD = "↩️ رجوع للوحة المتصدرين"
LEADERBOARD_PRIVATE_ONLY = (
    "لا توجد مجموعة مرتبطة بحسابك.\n"
    "استخدم البوت من مجموعة تيليغرام أو توقع من داخل المجموعة أولاً."
)
LEADERBOARD_EMPTY = "لا توجد توقعات بعد. كن الأول — استخدم /predict!"
LEADERBOARD_ROW = "{medal} {name} — {points} نقطة"
LEADERBOARD_TOP_N = "\nيعرض أفضل {shown} من {total} لاعب."
YOUR_RANK = "\n📍 ترتيبك: #{rank} · {points} نقطة"

ADMIN_ONLY = "هذا الأمر للمسؤولين فقط."
BROADCAST_USAGE = (
    "📢 إرسال رسالة لجميع مستخدمي البوت ({count} مستخدم)\n\n"
    "الاستخدام:\n"
    "/broadcast confirm <الرسالة>\n\n"
    "لإرسال صورة: أرسل الصورة مع تعليق\n"
    "/broadcast confirm <نص اختياري>\n"
    "أو ردّ على الصورة واكتب:\n"
    "/broadcast confirm\n\n"
    "تحذير: تُرسل الرسالة في المحادثة الخاصة مع كل مستخدم."
)
BROADCAST_EMPTY = "اكتب الرسالة بعد confirm، أو أرفق/ردّ على صورة."
BROADCAST_STARTED = "⏳ جارٍ الإرسال إلى {total} مستخدم..."
BROADCAST_DONE = (
    "✅ انتهى الإرسال.\n"
    "• وصلت: {sent}\n"
    "• حظر البوت: {blocked}\n"
    "• فشل: {failed}\n"
    "• الإجمالي: {total}"
)
SENDUSER_USAGE = (
    "الاستخدام: /senduser <مستخدم> <الرسالة>\n"
    "مثال: /senduser @username مرحباً!\n"
    "أو: /senduser 123456789 مرحباً\n\n"
    "لإرسال صورة: أرسل الصورة مع تعليق\n"
    "/senduser <مستخدم> <نص اختياري>\n"
    "أو ردّ على الصورة: /senduser <مستخدم>"
)
SENDUSER_NOT_FOUND = "المستخدم غير موجود في قاعدة البوت."
SENDUSER_SENT = "تم إرسال الرسالة إلى {name}."
SENDUSER_BLOCKED = "المستخدم حظر البوت أو لم يفتح محادثة خاصة."
SENDUSER_FAILED = "تعذّر إرسال الرسالة."

REMINDGROUP_USAGE = (
    "📢 تذكير المجموعة بالتوقع\n\n"
    "الاستخدام:\n"
    "/remindgroup — المباريات المفتوحة ومواعيدها فقط\n"
    "/remindgroup <نص> — ملاحظة قصيرة ثم المباريات\n\n"
    "تُرسل الرسالة إلى مجموعة الكورة معنا (ليس محادثة خاصة)."
)
REMINDGROUP_NO_GROUP = (
    "لم يُعثر على مجموعة لإرسال التذكير.\n"
    "تأكد من ALKORAM3NA_GROUP_CHAT_ID أو أن البوت مضاف للمجموعة."
)
REMINDGROUP_HEADER = "⏰ توقع:"
REMINDGROUP_NO_MATCHES = "لا توجد مباريات مفتوحة للتوقع حالياً."
REMINDGROUP_SENT = "✅ تم إرسال التذكير إلى المجموعة."
REMINDGROUP_FAILED = "تعذّر إرسال الرسالة إلى المجموعة: {error}"
BTN_REMIND_GROUP = "📢 تذكير المجموعة بالتوقع"
BTN_OPEN_PREDICT = "⚽ توقع الآن"
POSTKICKOFF_USAGE = (
    "⚽ إرسال توقعات المباراة للمجموعة عند الانطلاق\n\n"
    "الاستخدام:\n"
    "/postkickoff <رقم_المباراة> — أرسل توقعات هذه المباراة للمجموعة الآن\n\n"
    "ملاحظة: البوت يرسل التوقعات تلقائياً فور انطلاق المباراة "
    "(خلال أقل من دقيقة). هذا إعلان فقط ولا يغيّر لوحة المتصدرين."
)
POSTKICKOFF_SENT = "✅ تم إرسال توقعات المباراة #{id} إلى المجموعة."
POSTKICKOFF_FAILED = "تعذّر إرسال توقعات المباراة إلى المجموعة: {error}"
POSTKICKOFF_ALREADY = "تم إرسال توقعات هذه المباراة للمجموعة مسبقاً."
POSTKICKOFF_NO_PREDICTIONS = "لا توجد توقعات لهذه المباراة لإرسالها."
ADDMATCH_USAGE = (
    "الاستخدام: /addmatch <فريق_المنزل> <فريق_الضيف> [الموعد]\n"
    'مثال: /addmatch "ريال مدريد" برشلونة "2026-06-20 20:00"'
)
MATCH_CREATED = "تم إنشاء المباراة.\n\n{match}\n\nيمكن للمشاركين التوقع عبر:\n/predict {id}"

SETRESULT_USAGE = (
    "الاستخدام: /setresult <رقم_المباراة> <أهداف_المنزل> <أهداف_الضيف>\n"
    "مثال: /setresult 1 2 1"
)
SCORES_MUST_BE_NUMBERS = "رقم المباراة والأهداف يجب أن تكون أرقاماً."
RESULT_RECORDED = (
    "تم تسجيل النتيجة وتحديث النقاط.\n"
    "• توقعات حُسبت لهذه المباراة: {scored}\n\n"
    "{match}"
)

SETPREDICTION_USAGE = (
    "الاستخدام: /setprediction <telegram_id> <رقم_المباراة> <النتيجة>\n"
    "مثال: /setprediction 10140530 35 3-0"
)
PREDICTION_SET = "تم تعيين التوقع — {home} {vs} {away}: {score} ({points} نقطة)"
USER_NOT_FOUND = "المستخدم غير موجود."

SYNCSCORES_DONE = (
    "تم تحديث النقاط لجميع المستخدمين.\n"
    "• نتائج جديدة من ESPN (الدوري الإسباني / الإنجليزي / أبطال أوروبا): {results_updated}\n"
    "• توقعات أُعيد حسابها: {predictions_scored}\n"
    "• توقعات بلا نقاط رغم وجود نتيجة: {predictions_unscored}\n"
    "• مباريات بدأت بلا نتيجة مسجّلة: {matches_missing_results}\n"
    "• مباريات بدون تطابق ESPN: {espn_skipped}\n\n"
    "النتائج تُستورد تلقائياً كل دقيقة بعد انتهاء المباراة — لا حاجة لـ /setresult."
)

BTN_ADMIN_PREDICTIONS = "⚙️ لوحة المسؤول"
ADMIN_PREDICTIONS_MENU = (
    "⚙️ لوحة المسؤول\n\n"
    "💾 Excel — اختر فريقاً: ملف واحد وورقة لكل مباراة\n"
    "📋 جدول توقعات — المباريات المتاحة الآن، والأرشيف للمباريات السابقة\n"
    "أو قائمة الأوامر:"
)
BTN_ADMIN_COMMANDS = "📖 أوامر المسؤول"
ADMIN_COMMANDS_TEXT = (
    "📖 أوامر المسؤول\n\n"
    "⚽ المباريات والنتائج\n"
    "• /setresult <رقم> <منزل> <ضيف> — تسجيل نتيجة\n"
    "• /allmatches — عرض كل المباريات\n"
    "• /closematch <رقم> — إغلاق مباراة\n"
    "• /openmatch <رقم> [clear] — فتح مباراة\n"
    "• /addmatch <منزل> <ضيف> [موعد] — إضافة مباراة\n"
    "• /loadworldcup — تحميل مباريات كأس العالم\n"
    "• /loadseason confirm — دوري جديد (7 أندية، تصفير النقاط)\n"
    "• /syncscores — مزامنة نتائج ESPN (تلقائية كل دقيقة)\n\n"
    "📋 التوقعات والتقارير\n"
    "• /adminpredictions — هذه اللوحة\n"
    "• /adminhelp — عرض هذه القائمة\n"
    "• /matchtable [رقم] — جدول توقعات مباراة\n"
    "• /matchphoto [رقم] — نفس جدول المباراة\n"
    "• /setprediction <telegram_id> <رقم> <نتيجة> — تعيين توقع\n"
    "• /importexcel — استيراد من Excel\n\n"
    "📊 النقاط\n"
    "• /setpoints <مستخدم> <نقاط> — نقاط أساسية\n"
    "• /setpoints total <مستخدم> <إجمالي>\n"
    "• /setpoints add <مستخدم> <نقاط>\n"
    "• /setgrouppoints <مجموعة> <مستخدم> <نقاط>\n"
    "• /setgrouppoints load alkoram3na — تحميل نقاط المجموعة\n"
    "• /userpoints <مستخدم> — تفصيل النقاط\n"
    "• /resetpoints confirm — تصفير نقاط الجميع\n\n"
    "💾 النسخ الاحتياطي\n"
    "• /backuppredictions — نسخ التوقعات\n"
    "• /restorepredictions — استرجاع توقعات\n\n"
    "📢 المراسلة\n"
    "• /remindgroup [نص] — تذكير المجموعة بالتوقع\n"
    "• /postkickoff <رقم> — إرسال توقعات مباراة للمجموعة\n"
    "• /broadcast confirm <رسالة> — للجميع (نص أو صورة)\n"
    "• /senduser <مستخدم> <رسالة> — لمستخدم واحد (نص أو صورة)\n\n"
    "🛠 صيانة\n"
    "• /cleargroups confirm — حذف المجموعات\n"
    "• /clearuserdata confirm — إعادة ضبط كاملة\n"
    "• /resetall confirm — نفس إعادة الضبط\n"
    "• /factoryreset confirm — نفس إعادة الضبط"
)
BACKUP_PREDICTIONS_DONE = (
    "تم حفظ نسخة احتياطية ({count} توقع).\n"
    "الملف: {filename}"
)
ADMIN_PREDICTIONS_BY_DAY = "📅 حسب اليوم"
ADMIN_PREDICTIONS_BY_STAGE = "🏆 حسب المرحلة/المجموعة"
ADMIN_PREDICTIONS_GROUP_STAGE = "⚽ دور المجموعات (كامل)"
ADMIN_PREDICTIONS_SAVED = "💾 التقارير المحفوظة"
ADMIN_PREDICTIONS_PICK_DAY = "اختر يوم المباريات:"
ADMIN_PREDICTIONS_PICK_STAGE = "اختر المرحلة أو المجموعة:"
ADMIN_PREDICTIONS_PICK_TEAM = "اختر الفريق:"
ADMIN_PREDICTIONS_SCOPE_HEADER = "{summary}\n\nاختر إجراء:"
ADMIN_PREDICTIONS_BTN_VIEW = "👁 عرض في المحادثة"
ADMIN_PREDICTIONS_BTN_SAVE = "💾 حفظ وإرسال ملف Excel (ورقة لكل مباراة)"
ADMIN_PREDICTIONS_BTN_BACK = "↩️ رجوع"
ADMIN_PREDICTIONS_SAVED_EMPTY = "لا توجد تقارير محفوظة بعد."
ADMIN_PREDICTIONS_SAVED_LIST = "💾 التقارير المحفوظة:\n"
ADMIN_PREDICTIONS_SAVED_ROW = "#{id} · {label} · {users} لاعب · {predictions} توقع · {saved_at}"
ADMIN_PREDICTIONS_EXPORT_DONE = (
    "✅ تم حفظ التقرير (ورقة Excel لكل مباراة).\n\n"
    "{summary}\n\n"
    "📁 الملف: {filename}"
)
ADMIN_PREDICTIONS_FILE_CAPTION = "تقرير توقعات — {label}"

BTN_ADMIN_MATCH_TABLE = "📋 جدول توقعات مباراة"
ADMIN_MATCH_TABLE_PICK_AVAILABLE = (
    "📋 جدول توقعات مباراة\n\n"
    "المباريات المتاحة الآن — اختر مباراة:"
)
ADMIN_MATCH_TABLE_AVAILABLE_EMPTY = (
    "📋 جدول توقعات مباراة\n\n"
    "لا توجد مباريات متاحة في نافذة الـ 72 ساعة حالياً."
)
ADMIN_MATCH_TABLE_BTN_ARCHIVE = "🗂 أرشيف المباريات السابقة"
ADMIN_MATCH_TABLE_BTN_AVAILABLE = "↩️ رجوع للمباريات المتاحة"
ADMIN_MATCH_TABLE_ARCHIVE_PICK_TEAM = "🗂 أرشيف التوقعات\n\nاختر فريقاً:"
ADMIN_MATCH_TABLE_ARCHIVE_EMPTY = "لا توجد مباريات سابقة في الأرشيف."
ADMIN_MATCH_TABLE_PICK_STAGE = "📋 جدول توقعات مباراة\n\nاختر الفريق:"
ADMIN_MATCH_TABLE_PICK_TEAM = "📋 جدول توقعات مباراة\n\nاختر الفريق:"
ADMIN_MATCH_TABLE_PICK_MONTH = "🗂 أرشيف — {team}\n\nاختر الشهر:"
ADMIN_MATCH_TABLE_PICK_MATCH = "📋 {stage}\n\nاختر المباراة:"
ADMIN_MATCH_TABLE_PICK_MATCH_MONTH = "🗂 أرشيف — {team} · {month}\n\nاختر المباراة:"
ADMIN_MATCH_TABLE_USAGE = (
    "📋 جدول توقعات مباراة\n\n"
    "الاستخدام:\n"
    "• /matchtable — المباريات المتاحة الآن (والأرشيف للمباريات السابقة)\n"
    "• /matchtable <رقم_المباراة> — عرض الجدول مباشرة"
)
ADMIN_MATCH_TABLE_EMPTY = "لا توجد مباريات في قاعدة البيانات."
ADMIN_MATCH_TABLE_EMPTY_STAGE = "لا توجد مباريات مؤرشفة لـ «{stage}»."
ADMIN_MATCH_TABLE_EMPTY_MONTH = "لا توجد مباريات مؤرشفة لـ {team} في {month}."
ADMIN_MATCH_TABLE_BTN_TEAMS = "↩️ رجوع لأرشيف الفرق"
ADMIN_MATCH_TABLE_BTN_MONTHS = "↩️ رجوع للأشهر"

SETGROUPPOINTS_USAGE = (
    "📊 تعديل النقاط اليدوية (تُضاف فوق نقاط التوقعات الجديدة):\n\n"
    "• /setpoints <مستخدم> <نقاط> — نقاط أساسية (قديمة)\n"
    "• /setpoints total <مستخدم> <نقاط> — إجمالي على اللوحة (أساس + توقعات)\n"
    "• /setpoints add <مستخدم> <نقاط> — إضافة للأساس\n"
    "• /userpoints <مستخدم> — عرض التفصيل\n\n"
    "• /setgrouppoints load alkoram3na — تحميل قائمة الكورة معنا\n"
    "• /setgrouppoints loadtotal alkoram3na — تحميل كإجمالي (وليس أساس فقط)\n"
    "• /setgrouppoints <مجموعة> <مستخدم> <نقاط>\n\n"
    "مثال: /setpoints M2usab 24\n"
    "مثال: /setpoints total M2usab 30 — لو عنده 6 من التوقعات يصبح الأساس 24"
)
SETGROUPPOINTS_USER_NOT_FOUND = (
    "المستخدم غير موجود. اطلب منه /start للبوت، "
    "أو استخدم رقم تيليجرام: /setpoints <telegram_id> <نقاط>"
)
USERPOINTS_BREAKDOWN = (
    "📊 نقاط {name}\n"
    "• نقاط أساسية (قديمة): {manual_base}\n"
    "• نقاط التوقعات: {prediction_points}\n"
    "• الإجمالي على اللوحة: {total}"
)
SETPOINTS_TOTAL_DONE = (
    "تم ضبط {name} على {total} نقطة إجمالي في «{group}».\n"
    "• أساس: {manual_base}\n"
    "• توقعات: {prediction_points}"
)
SETPOINTS_ADD_DONE = (
    "تمت إضافة {delta} نقطة لـ {name}.\n"
    "• أساس جديد: {manual_base}\n"
    "• توقعات: {prediction_points}\n"
    "• إجمالي: {total}"
)
SETGROUPPOINTS_ONE_DONE = (
    "تم تعيين {name}: {points} نقطة أساسية في «{group}».\n"
    "• توقعات حالية: {prediction_points}\n"
    "• إجمالي على اللوحة: {total}"
)
SETGROUPPOINTS_LOAD_DONE = (
    "تم تعيين نقاط المجموعة «{group}».\n\n"
    "✅ تم: {applied_count}\n"
    "❌ غير موجود: {missing_count}"
)
SETGROUPPOINTS_APPLIED_ROW = "• {line}"
SETGROUPPOINTS_MISSING_ROW = "• {ref}"
SETGROUPPOINTS_GROUP_NOT_FOUND = (
    "تعذّر العثور على المجموعة. أضف البوت للمجموعة، أو شغّل الأمر من داخلها، "
    "أو عيّن ALKORAM3NA_GROUP_CHAT_ID."
)
SETGROUPPOINTS_NOTE = (
    "ملاحظة: النقاط اليدوية = نقاط أساسية تُضاف فوق نقاط التوقعات الجديدة. "
    "التوقعات الفعلية وملفات Excel لا تُحذف."
)

CLEAR_USERDATA_DONE = (
    "تمت إعادة ضبط البوت كأول تشغيل.\n"
    "• مستخدمون: {users}\n"
    "• توقعات: {predictions}\n"
    "• أعضاء مجموعات: {group_members}\n"
    "• نقاط يدوية: {manual_points}\n"
    "• مباريات محذوفة: {matches}\n"
    "• مباريات جديدة: {seeded}\n\n"
    "لا مستخدمين ولا توقعات. شغّل /setgrouppoints load alkoram3na عند الحاجة.\n"
    "لاسترجاع نسخة قديمة: /restorepredictions"
)
RESET_POINTS_DONE = (
    "تم تصفير نقاط الجميع.\n"
    "• مستخدمون: {users_zeroed}\n"
    "• توقعات مُصفّرة: {prediction_scores_cleared}\n\n"
    "التوقعات نفسها باقية. لتحميل نقاط الكورة معنا: /setgrouppoints load alkoram3na"
)
RESET_POINTS_CONFIRM = (
    "⚠️ تصفير نقاط الجميع إلى صفر:\n"
    "• النقاط اليدوية (الأساسية)\n"
    "• نقاط التوقعات من المباريات\n\n"
    "المستخدمون والتوقعات لا يُحذفون.\n"
    "أرسل: /resetpoints confirm"
)
CLEAR_GROUPS_DONE = (
    "تم حذف جميع المجموعات من البيانات.\n"
    "• عضويات مجموعات: {group_members}\n"
    "• مجموعات نشطة للمستخدمين: {active_groups_cleared}\n\n"
    "المستخدمون والتوقعات والنقاط باقية.\n"
    "لإعادة تسجيل المجموعة: /setgrouppoints load alkoram3na"
)
CLEAR_GROUPS_CONFIRM = (
    "⚠️ حذف جميع المجموعات من البيانات:\n"
    "• عضويات group_members\n"
    "• المجموعة النشطة لكل مستخدم\n\n"
    "المستخدمون والتوقعات والنقاط لا تُحذف.\n"
    "لن تُعاد المجموعات تلقائياً بعد إعادة التشغيل.\n"
    "أرسل: /cleargroups confirm"
)

CLEAR_USERDATA_USAGE = "الاستخدام: /clearuserdata confirm"
CLEAR_USERDATA_CONFIRM = (
    "⚠️ إعادة ضبط كاملة كأول تشغيل:\n"
    "حذف المستخدمين، المجموعات، التوقعات، والمباريات ثم تحميل مباريات كأس العالم من جديد.\n"
    "أرسل: /clearuserdata confirm"
)

RESTORE_PREDICTIONS_DONE = (
    "تم استرجاع {restored} توقع مفقود. "
    "لم يُمس {skipped} توقع موجود مسبقاً — لا يُحذف أو يُستبدل أي توقع."
)
RESTORE_PREDICTIONS_EMPTY = (
    "لا توجد نسخة احتياطية محلية. "
    "أرسل ملف predictions_*.json أو predictions_*.json.gz مع الأمر أو من رسالة النسخة الاحتياطية في تيليجرام."
)
RESTORE_PREDICTIONS_FILE_FAILED = "تعذّر قراءة ملف النسخة الاحتياطية."
RESTORE_PREDICTIONS_USAGE = (
    "الاستخدام: /restorepredictions\n"
    "أو أرسل /restorepredictions مع ملف JSON أو ردّ على رسالة النسخة الاحتياطية."
)

IMPORT_EXCEL_DONE = (
    "تم استيراد البيانات من Excel (دمج فقط — لم يُحذف أي توقع).\n"
    "• توقعات مضافة: {merged}\n"
    "• نتائج مباريات من Excel: {results_imported}\n"
    "• نقاط محدّثة: {points_updated}\n"
    "• موجود مسبقاً (لم يُمس): {skipped}\n"
    "• نقاط مجموعة أساسية: {group_points}\n"
    "• ملفات: {files}"
)
IMPORT_EXCEL_USERS_MISSING = "لم يُعثر على: {users}"
IMPORT_EXCEL_MATCHES_MISSING = "مباريات غير مطابقة: {matches}"
IMPORT_EXCEL_EMPTY = (
    "لا توجد ملفات Excel في data/imports أو data/exports.\n"
    "أرسل ملف .xlsx مع /importexcel أو ردّ على رسالة الملف."
)
IMPORT_EXCEL_FILE_FAILED = "تعذّر قراءة ملف Excel."
IMPORT_EXCEL_USAGE = (
    "الاستخدام: /importexcel\n"
    "أو أرسل /importexcel مع ملف Excel (.xlsx) أو ردّ على رسالة التقرير.\n"
    "يُدمج التوقعات والنقاط — لا يحذف أي بيانات موجودة."
)
PREDICTIONS_NEVER_DELETED = (
    "التوقعات وملفات Excel محفوظة. "
    "النقاط اليدوية للمجموعة تُضاف فوق نقاط التوقعات."
)

NO_MATCHES_YET = "لم تُنشأ أي مباريات بعد."
ALL_MATCHES = "جميع المباريات:\n"

CLOSEMATCH_USAGE = "الاستخدام: /closematch <رقم_المباراة>"
MATCH_NOW_CLOSED = "المباراة #{id} مغلقة الآن للتوقعات."
OPENMATCH_USAGE = (
    "الاستخدام: /openmatch <رقم_المباراة> [clear]\n"
    "مثال: /openmatch 36 — إعادة فتح مباراة منتهية للتوقعات\n"
    "مثال: /openmatch 36 clear — مسح النتيجة ثم استيرادها من ESPN"
)
MATCH_NOW_OPEN = "المباراة #{id} مفتوحة الآن للتوقعات.\n\n{match}"
MATCH_HAS_RESULT = (
    "المباراة #{id} لها نتيجة ({score}).\n"
    "لإعادة فتحها استخدم: /openmatch {id} clear"
)

WORLDCUP_LOADED = (
    "تم تحميل مباريات كأس العالم 2026.\n\n"
    "أُضيفت: {added}\n"
    "تُخطّت (موجودة مسبقاً): {skipped}\n"
    "مباريات سابقة أُغلقت: {closed}\n"
    "مفتوحة للتوقع: {open}\n\n"
    "يمكن للمشاركين استخدام /matches لعرض مباريات اليوم."
)
LEAGUE_SEASON_CONFIRM = (
    "⚠️ بدء موسم جديد للأندية السبعة:\n"
    "• لكل نادٍ 5 مباريات محلية + 5 في دوري الأبطال\n"
    "• ضد فرق أخرى (لا مواجهات بين الأندية السبعة)\n\n"
    "سيُحذف كل التوقعات والمباريات الحالية ويُصفّر الجميع.\n"
    "70 مباراة إجمالاً (10 لكل نادٍ).\n"
    "المستخدمون يبقون مسجّلين.\n"
    "أرسل: /loadseason confirm"
)
LEAGUE_SEASON_DONE = (
    "✅ تم بدء الموسم الجديد.\n\n"
    "• توقعات محذوفة: {predictions_cleared}\n"
    "• مباريات محذوفة: {matches_cleared}\n"
    "• مستخدمون مُصفّرون: {users_zeroed}\n"
    "• مباريات جديدة: {seeded} (10 لكل نادٍ)\n"
    "• مباريات مفتوحة: {open}\n\n"
    "يمكن للمشاركين استخدام /predict أو /matches."
)
