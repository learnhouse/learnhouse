"""Persian nudge copy."""

STRINGS: dict[str, str] = {
    "nudge.common.unsubscribe": "لغو اشتراک این ایمیل‌ها",
    "nudge.common.footer": "این ایمیل را دریافت می‌کنید چون مدیر {org_name} هستید.",

    # Stat-strip labels. A label beside a bare number needs no plural
    # agreement, which is why the figures are not written into prose.
    "nudge.stat.courses": "دوره‌ها",
    "nudge.stat.chapters": "فصل‌ها",
    "nudge.stat.lessons": "درس‌ها",
    "nudge.stat.members": "اعضا",
    "nudge.stat.learners": "یادگیرندگان",
    "nudge.stat.completed": "تکمیل‌شده",

    # -- activation --------------------------------------------------------
    "nudge.activation.first_course_d1.subject": "اولین دوره شما در {org_name}",
    "nudge.activation.first_course_d1.heading": "هر وقت آماده بودید",
    "nudge.activation.first_course_d1.body": "{org_name} راه‌اندازی شده و منتظر اولین دوره است. بیشتر افراد کوچک شروع می‌کنند: یک موضوع و چند درس. بعداً همیشه می‌توانید به آن اضافه کنید.",
    "nudge.activation.first_course_d1.cta": "اولین دوره خود را ایجاد کنید",

    "nudge.activation.come_back_d2.subject": "از همان جایی که مانده بودید ادامه دهید",
    "nudge.activation.come_back_d2.heading": "راه‌اندازی شما هنوز منتظر است",
    "nudge.activation.come_back_d2.body": "شما {org_name} را راه‌اندازی کردید و از آن پس برنگشته‌اید. همه چیز همان‌جاست و آماده کردن اولین دوره حدود ده دقیقه طول می‌کشد.",
    "nudge.activation.come_back_d2.cta": "رفتن به داشبورد",

    "nudge.activation.ai_course_help_d4.subject": "سخت‌ترین قسمت، صفحه خالی است",
    "nudge.activation.ai_course_help_d4.heading": "بگذارید AI سرفصل‌ها را بنویسد",
    "nudge.activation.ai_course_help_d4.body": "اگر {org_name} هنوز خالی است چون نمی‌دانید از کجا شروع کنید، موضوع خود را توضیح دهید تا AI پیش‌نویس فصل‌ها و درس‌ها را بنویسد. از آنجا به بعد خودتان ویرایش می‌کنید.",
    "nudge.activation.ai_course_help_d4.cta": "نوشتن پیش‌نویس دوره با AI",

    "nudge.activation.import_existing_d5.subject": "آنچه دارید را بیاورید",
    "nudge.activation.import_existing_d5.heading": "لازم نیست از صفر شروع کنید",
    "nudge.activation.import_existing_d5.body": "اگر مطالب شما به شکل سند، اسلاید یا خروجی از پلتفرم دیگری موجود است، می‌توانید آن‌ها را به {org_name} بیاورید و دوباره تایپ نکنید.",
    "nudge.activation.import_existing_d5.cta": "درون‌ریزی مطالب",

    "nudge.activation.whats_blocking_d14.subject": "چه چیزی مانع شد؟",
    "nudge.activation.whats_blocking_d14.heading": "می‌توانیم بپرسیم چه چیزی متوقفتان کرد؟",
    "nudge.activation.whats_blocking_d14.body": "شما چند هفته پیش {org_name} را راه‌اندازی کردید و هنوز دوره‌ای اضافه نکرده‌اید. اگر چیزی گیج‌کننده بود یا کم بود، دوست داریم بدانیم: به همین ایمیل پاسخ دهید تا مستقیم به دست ما برسد.",

    "nudge.activation.last_call_d30.subject": "آخرین ایمیل درباره {org_name}",
    "nudge.activation.last_call_d30.heading": "این آخرین پیام است",
    "nudge.activation.last_call_d30.body": "{org_name} یک ماه است که فعالیتی ندارد، بنابراین دیگر این ایمیل‌ها را نمی‌فرستیم. حساب شما و همه چیز داخل آن سر جایش می‌ماند؛ اگر برگردید، همه چیز را همان‌طور که گذاشته بودید می‌یابید.",
    "nudge.activation.last_call_d30.cta": "باز کردن داشبورد",

    # -- content -----------------------------------------------------------
    "nudge.content.course_no_chapter_d1.subject": "دوره {course_name} به اولین فصل خود نیاز دارد",
    "nudge.content.course_no_chapter_d1.heading": "فقط یک فصل مانده",
    "nudge.content.course_no_chapter_d1.body": "دوره {course_name} ساخته شده اما هنوز فصلی ندارد، پس چیزی برای باز کردن وجود ندارد. فصل‌ها همان بخش‌های دوره هستند؛ یک فصل برای هر موضوع خوب جواب می‌دهد.",
    "nudge.content.course_no_chapter_d1.cta": "افزودن فصل",

    "nudge.content.chapter_no_activity_d1.subject": "اولین درس را به {course_name} اضافه کنید",
    "nudge.content.chapter_no_activity_d1.heading": "فصل‌ها آماده‌اند",
    "nudge.content.chapter_no_activity_d1.body": "دوره {course_name} فصل دارد اما هنوز چیزی در آن‌ها نیست. درس می‌تواند یک صفحه متن، یک ویدئو، یک آزمون یا هر چیزی باشد که به موضوع بخورد.",
    "nudge.content.chapter_no_activity_d1.cta": "افزودن درس",

    "nudge.content.activity_unpublished_d2.subject": "درس‌های شما در {course_name} هنوز دیده نمی‌شوند",
    "nudge.content.activity_unpublished_d2.heading": "درس‌ها هنوز پنهان‌اند",
    "nudge.content.activity_unpublished_d2.body": "شما در {course_name} درس نوشته‌اید، اما هیچ‌کدام منتشر نشده است، پس یادگیرندگان دوره‌ای خالی می‌بینند. انتشار چیزی را قفل نمی‌کند؛ بعد از آن هم می‌توانید ویرایش کنید.",
    "nudge.content.activity_unpublished_d2.cta": "انتشار درس‌ها",

    "nudge.content.course_draft_d3.subject": "دوره {course_name} هنوز پیش‌نویس است",
    "nudge.content.course_draft_d3.heading": "دوره {course_name} تقریباً آماده است",
    "nudge.content.course_draft_d3.body": "شما به {course_name} درس اضافه کرده‌اید، اما هنوز منتشر نشده و کسی نمی‌تواند آن را باز کند. لازم نیست کامل باشد؛ انتشار فقط آن را قابل مشاهده می‌کند و بعد از آن هم می‌توانید ویرایش کنید.",
    "nudge.content.course_draft_d3.cta": "منتشرش کنید",

    "nudge.content.course_draft_d10.subject": "دوره {course_name} مدتی است پیش‌نویس مانده",
    "nudge.content.course_draft_d10.heading": "احتمالاً آماده است",
    "nudge.content.course_draft_d10.body": "دوره {course_name} بیش از یک هفته است که منتشرنشده مانده. یک دوره به‌ندرت تمام‌شده به نظر می‌رسد؛ انتشار آن را قابل مشاهده می‌کند و می‌توانید در حالی که دیگران می‌خوانند، بهترش کنید.",
    "nudge.content.course_draft_d10.cta": "منتشرش کنید",

    "nudge.content.thin_course_d5.subject": "دوره {course_name} کمی محتوای بیشتر لازم دارد",
    "nudge.content.thin_course_d5.heading": "یکی دو درس آماده است",
    "nudge.content.thin_course_d5.body": "دوره {course_name} تا اینجا فقط یکی دو درس دارد. دوره‌ها معمولاً با چند درس بهتر نتیجه می‌دهند و AI می‌تواند از روی مطالب موجود، پیش‌نویس درس‌های بعدی را بنویسد.",
    "nudge.content.thin_course_d5.cta": "افزودن درس‌های بیشتر",

    "nudge.content.assignment_no_submissions_d5.subject": "هنوز تحویلی در {org_name} ثبت نشده",
    "nudge.content.assignment_no_submissions_d5.heading": "هنوز کسی چیزی تحویل نداده است",
    "nudge.content.assignment_no_submissions_d5.body": "شما در {org_name} تکلیفی تعیین کرده‌اید اما چیزی ارسال نشده است. بهتر است بررسی کنید که منتشر شده باشد و یادگیرندگانتان به دوره مربوط به آن دسترسی داشته باشند.",
    "nudge.content.assignment_no_submissions_d5.cta": "بررسی تکالیف",

    # -- audience ----------------------------------------------------------
    "nudge.audience.published_no_members_d1.subject": "دوره {course_name} منتشر شده، اما هنوز کسی آنجا نیست",
    "nudge.audience.published_no_members_d1.heading": "وقت دعوت کردن است",
    "nudge.audience.published_no_members_d1.body": "دوره {course_name} منتشر شده و آماده خواندن است. {org_name} هنوز یادگیرنده‌ای ندارد، پس قدم بعدی دعوت از کسانی است که دوره را برایشان نوشته‌اید.",
    "nudge.audience.published_no_members_d1.cta": "دعوت یادگیرندگان",

    "nudge.audience.published_no_members_d7.subject": "دوره {course_name} هنوز یادگیرنده‌ای ندارد",
    "nudge.audience.published_no_members_d7.heading": "یک هفته از انتشار گذشته و کسی نمی‌خواند",
    "nudge.audience.published_no_members_d7.body": "دوره {course_name} یک هفته است منتشر شده و {org_name} هنوز یادگیرنده‌ای ندارد. می‌توانید افراد را یکی‌یکی دعوت کنید، فهرستی جای‌گذاری کنید یا فقط پیوند عضویت را به اشتراک بگذارید.",
    "nudge.audience.published_no_members_d7.cta": "دعوت افراد",

    "nudge.audience.members_no_enrollment_d3.subject": "یادگیرندگان شما هنوز شروع نکرده‌اند",
    "nudge.audience.members_no_enrollment_d3.heading": "پیوسته‌اند اما چیزی باز نکرده‌اند",
    "nudge.audience.members_no_enrollment_d3.body": "افرادی به {org_name} پیوسته‌اند اما کسی دوره‌ای را شروع نکرده است. معمولاً یک پیام کوتاه با پیوند مستقیم کافی است؛ بیشتر افراد فقط هنوز راه ورود را پیدا نکرده‌اند.",
    "nudge.audience.members_no_enrollment_d3.cta": "مشاهده اعضا",

    "nudge.audience.share_public_page_d14.subject": "صفحه دوره شما عمومی است: این هم پیوندش",
    "nudge.audience.share_public_page_d14.heading": "هر کسی با پیوند می‌تواند آن را بخواند",
    "nudge.audience.share_public_page_d14.body": "دوره {course_name} عمومی است، بنابراین می‌توانید آن را هر جا به اشتراک بگذارید، بدون اینکه کسی اول دعوت‌نامه لازم داشته باشد. پیوند زیر همان است که باید بفرستید.",
    "nudge.audience.share_public_page_d14.cta": "مشاهده صفحه عمومی",

    "nudge.audience.stalled_learners_d14.subject": "برخی یادگیرندگان در نیمه راه متوقف شدند",
    "nudge.audience.stalled_learners_d14.heading": "چند نفر متوقف مانده‌اند",
    "nudge.audience.stalled_learners_d14.body": "برخی یادگیرندگان در {org_name} دوره‌ای را شروع کرده‌اند و چند هفته است برنگشته‌اند. اغلب ارزش دارد پیامی برایشان بفرستید یا ببینید کجا متوقف شده‌اند.",
    "nudge.audience.stalled_learners_d14.cta": "پیگیری یادگیرندگان",

    # -- monetization ------------------------------------------------------
    "nudge.monetization.course_limit_d1.subject": "از همه دوره‌های طرح {plan_name} استفاده کرده‌اید",
    "nudge.monetization.course_limit_d1.heading": "به سقف تعداد دوره رسیده‌اید",
    "nudge.monetization.course_limit_d1.body": "{org_name} از طرح {plan_name} استفاده می‌کند و همه دوره‌های موجود در آن را مصرف کرده است. اگر می‌خواهید به ساختن ادامه دهید، ارتقا به {next_plan} این محدودیت را برمی‌دارد.",
    "nudge.monetization.course_limit_d1.cta": "مشاهده طرح‌ها",

    "nudge.monetization.member_limit_near.subject": "به سقف اعضای طرح {plan_name} نزدیک شده‌اید",
    "nudge.monetization.member_limit_near.heading": "تقریباً به سقف اعضا رسیده‌اید",
    "nudge.monetization.member_limit_near.body": "{org_name} به تعداد اعضای مجاز در طرح {plan_name} نزدیک می‌شود. رفتن به {next_plan} این سقف را بالا می‌برد تا کسی در میانه ثبت‌نام رد نشود.",
    "nudge.monetization.member_limit_near.cta": "مشاهده طرح‌ها",

    "nudge.monetization.ai_credits_low.subject": "اعتبار AI شما تقریباً تمام شده است",
    "nudge.monetization.ai_credits_low.heading": "اعتبار AI رو به پایان است",
    "nudge.monetization.ai_credits_low.body": "{org_name} بیشتر اعتبار AI طرح {plan_name} را مصرف کرده است. اگر AI بخشی از روش دوره‌سازی شما شده، طرح {next_plan} اعتبار بیشتری دارد.",
    "nudge.monetization.ai_credits_low.cta": "مشاهده طرح‌ها",

    "nudge.monetization.upgrade_recap_d21.subject": "طرح {next_plan} چه چیزی به {org_name} اضافه می‌کند",
    "nudge.monetization.upgrade_recap_d21.heading": "چیزی واقعی ساخته‌اید",
    "nudge.monetization.upgrade_recap_d21.body": "{org_name} دوره‌های منتشرشده دارد و کسانی آن‌ها را می‌خوانند. طرح {next_plan} فضای رشد و چند امکان دیگر اضافه می‌کند که در طرح {plan_name} نیست. اگر قصد گسترش دارید، نگاهی به آن بیندازید.",
    "nudge.monetization.upgrade_recap_d21.cta": "مقایسه طرح‌ها",

    # -- dormancy ----------------------------------------------------------
    "nudge.dormancy.no_login_14d.subject": "{org_name} مدتی است ساکت است",
    "nudge.dormancy.no_login_14d.heading": "چند هفته‌ای گذشته است",
    "nudge.dormancy.no_login_14d.body": "از آخرین باری که اینجا بودید چیزی در {org_name} تغییر نکرده است. اگر وسط کاری بودید، دقیقاً همان‌جا که رهایش کردید مانده است.",
    "nudge.dormancy.no_login_14d.cta": "باز کردن داشبورد",

    "nudge.dormancy.no_login_30d.subject": "دوره‌های شما در {org_name} هنوز اینجا هستند",
    "nudge.dormancy.no_login_30d.heading": "چند هفته گذشته است",
    "nudge.dormancy.no_login_30d.body": "در مدتی که نبودید چیزی تغییر نکرده است: {org_name} و همه چیز داخل آن دقیقاً همان‌طور است که گذاشتید. از سر گرفتن آن فقط یک کلیک است.",
    "nudge.dormancy.no_login_30d.cta": "باز کردن داشبورد",

    "nudge.dormancy.no_login_60d.subject": "آخرین احوال‌پرسی درباره {org_name}",
    "nudge.dormancy.no_login_60d.heading": "شما را به حال خود می‌گذاریم",
    "nudge.dormancy.no_login_60d.body": "{org_name} چند ماهی است ساکت است، پس فعلاً این آخرین پیام از این دست است. هر آنچه ساخته‌اید دقیقاً همان‌طور می‌ماند، برای هر وقت که بخواهید.",
    "nudge.dormancy.no_login_60d.cta": "باز کردن داشبورد",

    "nudge.dormancy.winback_q.subject": "تازه‌ها از آخرین باری که به {org_name} سر زدید",
    "nudge.dormancy.winback_q.heading": "چند چیز تغییر کرده است",
    "nudge.dormancy.winback_q.body": "مدتی است به {org_name} سر نزده‌اید. محصول از آن زمان خیلی پیش رفته و همه چیزهایی که ساخته‌اید هنوز آنجاست.",
    "nudge.dormancy.winback_q.cta": "نگاهی بیندازید",

    # -- milestone ---------------------------------------------------------
    "nudge.milestone.first_course_published.subject": "دوره {course_name} منتشر شد",
    "nudge.milestone.first_course_published.heading": "اولین دوره خود را منتشر کردید",
    "nudge.milestone.first_course_published.body": "دوره {course_name} منتشر شده و قابل خواندن است. قدم بعدی که تفاوت ایجاد می‌کند، داشتن کسی است که آن را بخواند، برای شروع حتی یکی دو نفر.",
    "nudge.milestone.first_course_published.cta": "اولین یادگیرندگان را دعوت کنید",

    "nudge.milestone.first_learner_enrolled.subject": "کسی دوره {course_name} را شروع کرد",
    "nudge.milestone.first_learner_enrolled.heading": "اولین یادگیرنده شما آمد",
    "nudge.milestone.first_learner_enrolled.body": "برای اولین بار کسی دوره‌ای را در {org_name} شروع کرده است. می‌توانید روند پیشرفتش را از داشبورد دنبال کنید.",
    "nudge.milestone.first_learner_enrolled.cta": "مشاهده پیشرفت",

    "nudge.milestone.first_completion.subject": "کسی دوره‌ای را در {org_name} تمام کرد",
    "nudge.milestone.first_completion.heading": "اولین تکمیل دوره",
    "nudge.milestone.first_completion.body": "یک یادگیرنده دوره‌ای را در {org_name} از ابتدا تا انتها تمام کرده است. اگر می‌خواهید آن را به‌درستی گرامی بدارید، می‌توانید گواهینامه اضافه کنید یا ساختن بخش بعدی را شروع کنید.",
    "nudge.milestone.first_completion.cta": "باز کردن داشبورد",

    # -- reactivation ------------------------------------------------------
    "nudge.reactivation.opener.subject": "آکادمی شما در {org_name} هنوز اینجاست",
    "nudge.reactivation.opener.heading": "هنوز اینجاست، دقیقاً همان‌طور که گذاشتید",
    "nudge.reactivation.opener.body": "از آخرین باری که سر زدید کسی به {org_name} دست نزده است: همه دوره‌ها، فصل‌ها و درس‌ها همان‌جایی هستند که گذاشتید. اگر بخواهید دوباره ادامه دهید، فقط یک کلیک لازم است.",
    "nudge.reactivation.opener.cta": "باز کردن داشبورد",
    "nudge.reactivation.whats_changed.subject": "چند چیز در LearnHouse تغییر کرده است",
    "nudge.reactivation.whats_changed.heading": "از آخرین باری که اینجا بودید",
    "nudge.reactivation.whats_changed.body": "در مدتی که {org_name} ساکت بود، محصول خیلی پیش رفته است: ویرایشگر، ابزارهای دوره و شیوه کار یادگیرندگان با مطالب، همگی جدی بهبود یافته‌اند. هر آنچه ساخته‌اید مثل قبل کار می‌کند.",
    "nudge.reactivation.whats_changed.cta": "تازه‌ها را ببینید",
    "nudge.reactivation.need_a_hand.subject": "برای برگشتن به {org_name} کمک لازم دارید؟",
    "nudge.reactivation.need_a_hand.heading": "چیزی سر راه است؟",
    "nudge.reactivation.need_a_hand.body": "اگر دلیلی برای توقف {org_name} وجود داشته (چیزی گیج‌کننده، چیزی که کم بود یا فقط نداشتن وقت)، واقعاً دوست داریم بشنویم. به همین ایمیل پاسخ دهید تا مستقیم به دست ما برسد.",
    "nudge.reactivation.closing.subject": "آخرین یادداشت درباره {org_name}",
    "nudge.reactivation.closing.heading": "همین‌جا تمام می‌کنیم",
    "nudge.reactivation.closing.body": "این آخرین پیام از این دست است. {org_name} دقیقاً همان‌طور که هست می‌ماند و چیزی منقضی نمی‌شود؛ اگر روزی بخواهید برگردید، همه چیز منتظر شماست.",
    "nudge.reactivation.closing.cta": "باز کردن داشبورد",
}
