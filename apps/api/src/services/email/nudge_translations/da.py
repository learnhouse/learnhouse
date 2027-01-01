"""Danish nudge copy."""

STRINGS: dict[str, str] = {
    "nudge.common.unsubscribe": "Afmeld disse e-mails",
    "nudge.common.footer": "Du får denne e-mail, fordi du er administrator for {org_name}.",

    # Stat-strip labels. A label beside a bare number needs no plural
    # agreement, which is why the figures are not written into prose.
    "nudge.stat.courses": "Kurser",
    "nudge.stat.chapters": "Kapitler",
    "nudge.stat.lessons": "Lektioner",
    "nudge.stat.members": "Medlemmer",
    "nudge.stat.learners": "Deltagere",
    "nudge.stat.completed": "Gennemført",

    # -- activation --------------------------------------------------------
    "nudge.activation.first_course_d1.subject": "Dit første kursus i {org_name}",
    "nudge.activation.first_course_d1.heading": "Klar, når du er",
    "nudge.activation.first_course_d1.body": "{org_name} er sat op og venter på sit første kursus. De fleste starter i det små: ét emne, et par lektioner. Du kan altid bygge videre senere.",
    "nudge.activation.first_course_d1.cta": "Opret dit første kursus",

    "nudge.activation.come_back_d2.subject": "Fortsæt, hvor du slap",
    "nudge.activation.come_back_d2.heading": "Din opsætning venter stadig",
    "nudge.activation.come_back_d2.body": "Du oprettede {org_name} og har ikke været tilbage siden. Det hele er der stadig, og det tager omkring ti minutter at få et første kursus på plads.",
    "nudge.activation.come_back_d2.cta": "Gå til dit kontrolpanel",

    "nudge.activation.ai_course_help_d4.subject": "Det tomme ark er det svære",
    "nudge.activation.ai_course_help_d4.heading": "Lad AI skrive dispositionen",
    "nudge.activation.ai_course_help_d4.body": "Hvis {org_name} stadig er tom, fordi du ikke ved, hvor du skal starte, så beskriv dit emne, og AI laver et udkast til kapitler og lektioner. Derfra redigerer du selv.",
    "nudge.activation.ai_course_help_d4.cta": "Lav et kursusudkast med AI",

    "nudge.activation.import_existing_d5.subject": "Tag det med, du allerede har",
    "nudge.activation.import_existing_d5.heading": "Du behøver ikke starte fra bunden",
    "nudge.activation.import_existing_d5.body": "Hvis dit materiale allerede findes som dokumenter, slides eller en eksport fra en anden platform, kan du få det ind i {org_name} i stedet for at skrive det om.",
    "nudge.activation.import_existing_d5.cta": "Importer dit materiale",

    "nudge.activation.whats_blocking_d14.subject": "Hvad kom i vejen?",
    "nudge.activation.whats_blocking_d14.heading": "Må vi spørge, hvad der stoppede dig?",
    "nudge.activation.whats_blocking_d14.body": "Du oprettede {org_name} for et par uger siden og har ikke tilføjet et kursus endnu. Hvis noget var uklart eller manglede, vil vi gerne vide det: Svar på denne e-mail, så går den direkte til os.",

    "nudge.activation.last_call_d30.subject": "Sidste e-mail om {org_name}",
    "nudge.activation.last_call_d30.heading": "Det her er den sidste",
    "nudge.activation.last_call_d30.body": "Der har været stille i {org_name} i en måned, så vi holder op med at sende disse e-mails. Din konto og alt i den bliver, hvor det er. Hvis du kommer tilbage, ligger det hele, hvor du efterlod det.",
    "nudge.activation.last_call_d30.cta": "Åbn dit kontrolpanel",

    # -- content -----------------------------------------------------------
    "nudge.content.course_no_chapter_d1.subject": "{course_name} mangler sit første kapitel",
    "nudge.content.course_no_chapter_d1.heading": "Du mangler ét kapitel",
    "nudge.content.course_no_chapter_d1.body": "{course_name} findes, men har ingen kapitler endnu, så der er ikke noget, nogen kan åbne. Kapitler er bare afsnit, og ét pr. emne fungerer fint.",
    "nudge.content.course_no_chapter_d1.cta": "Tilføj et kapitel",

    "nudge.content.chapter_no_activity_d1.subject": "Tilføj din første lektion til {course_name}",
    "nudge.content.chapter_no_activity_d1.heading": "Kapitlerne er klar",
    "nudge.content.chapter_no_activity_d1.body": "{course_name} har kapitler, men der er ikke noget i dem endnu. En lektion kan være en side med tekst, en video, en quiz, hvad der nu passer til emnet.",
    "nudge.content.chapter_no_activity_d1.cta": "Tilføj en lektion",

    "nudge.content.activity_unpublished_d2.subject": "Dine lektioner i {course_name} er ikke synlige endnu",
    "nudge.content.activity_unpublished_d2.heading": "Lektionerne er stadig skjulte",
    "nudge.content.activity_unpublished_d2.body": "Du har skrevet lektioner i {course_name}, men ingen af dem er udgivet, så deltagerne ser et tomt kursus. Udgivelse låser ikke noget, du kan blive ved med at redigere bagefter.",
    "nudge.content.activity_unpublished_d2.cta": "Udgiv dine lektioner",

    "nudge.content.course_draft_d3.subject": "{course_name} er stadig en kladde",
    "nudge.content.course_draft_d3.heading": "{course_name} er næsten i mål",
    "nudge.content.course_draft_d3.body": "Du har tilføjet lektioner til {course_name}, men kurset er ikke udgivet endnu, så ingen kan åbne det. Det behøver ikke være færdigt. Udgivelse gør det kun synligt, og du kan blive ved med at redigere bagefter.",
    "nudge.content.course_draft_d3.cta": "Udgiv det",

    "nudge.content.course_draft_d10.subject": "{course_name} har været en kladde et stykke tid",
    "nudge.content.course_draft_d10.heading": "Det er nok klar",
    "nudge.content.course_draft_d10.body": "{course_name} har ligget uudgivet i over en uge. Et kursus føles sjældent færdigt. Udgivelse gør det synligt, og du kan blive ved med at forbedre det, mens folk allerede læser med.",
    "nudge.content.course_draft_d10.cta": "Udgiv det",

    "nudge.content.thin_course_d5.subject": "{course_name} kunne godt bruge lidt mere",
    "nudge.content.thin_course_d5.heading": "En lektion eller to indtil nu",
    "nudge.content.thin_course_d5.body": "{course_name} har et par lektioner indtil videre. Kurser fungerer som regel bedre med nogle flere, og AI kan lave udkast til de næste ud fra det, der allerede er der.",
    "nudge.content.thin_course_d5.cta": "Tilføj flere lektioner",

    "nudge.content.assignment_no_submissions_d5.subject": "Ingen afleveringer endnu i {org_name}",
    "nudge.content.assignment_no_submissions_d5.heading": "Ingen har afleveret noget",
    "nudge.content.assignment_no_submissions_d5.body": "Du har oprettet en opgave i {org_name}, men der er ikke afleveret noget. Det er værd at tjekke, at den er udgivet, og at dine deltagere har adgang til det kursus, den hører til.",
    "nudge.content.assignment_no_submissions_d5.cta": "Tjek dine opgaver",

    # -- audience ----------------------------------------------------------
    "nudge.audience.published_no_members_d1.subject": "{course_name} er udgivet, men der er ingen endnu",
    "nudge.audience.published_no_members_d1.heading": "Tid til at invitere nogen",
    "nudge.audience.published_no_members_d1.body": "{course_name} er udgivet og klar til at blive læst. {org_name} har ingen deltagere endnu, så næste skridt er at invitere dem, du har skrevet det til.",
    "nudge.audience.published_no_members_d1.cta": "Inviter deltagere",

    "nudge.audience.published_no_members_d7.subject": "{course_name} har stadig ingen deltagere",
    "nudge.audience.published_no_members_d7.heading": "En uge udgivet, ingen læsere",
    "nudge.audience.published_no_members_d7.body": "{course_name} har været udgivet i en uge, og {org_name} har stadig ingen deltagere. Du kan invitere folk enkeltvis, indsætte en liste eller bare dele tilmeldingslinket.",
    "nudge.audience.published_no_members_d7.cta": "Inviter personer",

    "nudge.audience.members_no_enrollment_d3.subject": "Dine deltagere er ikke gået i gang endnu",
    "nudge.audience.members_no_enrollment_d3.heading": "De er kommet ind, men har ikke åbnet noget",
    "nudge.audience.members_no_enrollment_d3.body": "Folk er blevet medlemmer af {org_name}, men ingen er begyndt på et kursus. En kort besked med et direkte link er som regel nok. De fleste har simpelthen ikke fundet vej ind.",
    "nudge.audience.members_no_enrollment_d3.cta": "Se dine medlemmer",

    "nudge.audience.share_public_page_d14.subject": "Din kursusside er offentlig: her er linket",
    "nudge.audience.share_public_page_d14.heading": "Alle med linket kan læse den",
    "nudge.audience.share_public_page_d14.body": "{course_name} er offentligt, så du kan dele det hvor som helst, uden at folk først skal have en invitation. Linket herunder er det, du skal sende.",
    "nudge.audience.share_public_page_d14.cta": "Se den offentlige side",

    "nudge.audience.stalled_learners_d14.subject": "Nogle deltagere er stoppet undervejs",
    "nudge.audience.stalled_learners_d14.heading": "Et par stykker er gået i stå",
    "nudge.audience.stalled_learners_d14.body": "Nogle deltagere i {org_name} er begyndt på et kursus og har ikke været tilbage i et par uger. Det er ofte en god idé at sende en besked eller se, hvor de stoppede.",
    "nudge.audience.stalled_learners_d14.cta": "Se, hvordan det går dine deltagere",

    # -- monetization ------------------------------------------------------
    "nudge.monetization.course_limit_d1.subject": "Du har brugt alle kurser i planen {plan_name}",
    "nudge.monetization.course_limit_d1.heading": "Du har nået kursusgrænsen",
    "nudge.monetization.course_limit_d1.body": "{org_name} har planen {plan_name} og har brugt alle de kurser, den indeholder. En opgradering til {next_plan} fjerner den grænse, hvis du vil bygge videre.",
    "nudge.monetization.course_limit_d1.cta": "Se planer",

    "nudge.monetization.member_limit_near.subject": "Du er tæt på medlemsgrænsen i {plan_name}",
    "nudge.monetization.member_limit_near.heading": "Tæt på medlemsgrænsen",
    "nudge.monetization.member_limit_near.body": "{org_name} nærmer sig det antal medlemmer, som planen {plan_name} tillader. Med {next_plan} hæves grænsen, så ingen bliver afvist midt i deres tilmelding.",
    "nudge.monetization.member_limit_near.cta": "Se planer",

    "nudge.monetization.ai_credits_low.subject": "Dine AI-kreditter er næsten brugt op",
    "nudge.monetization.ai_credits_low.heading": "Snart ikke flere AI-kreditter",
    "nudge.monetization.ai_credits_low.body": "{org_name} har brugt de fleste af de AI-kreditter, der følger med planen {plan_name}. Planen {next_plan} har flere, hvis AI er blevet en del af den måde, du bygger kurser på.",
    "nudge.monetization.ai_credits_low.cta": "Se planer",

    "nudge.monetization.upgrade_recap_d21.subject": "Det kunne {next_plan} give {org_name}",
    "nudge.monetization.upgrade_recap_d21.heading": "Du har bygget noget rigtigt",
    "nudge.monetization.upgrade_recap_d21.body": "{org_name} har udgivne kurser og folk, der læser dem. Planen {next_plan} giver plads til at vokse og et par ting, som {plan_name} ikke indeholder. Værd at kigge på, hvis du planlægger at udvide.",
    "nudge.monetization.upgrade_recap_d21.cta": "Sammenlign planer",

    # -- dormancy ----------------------------------------------------------
    "nudge.dormancy.no_login_14d.subject": "Der har været stille i {org_name}",
    "nudge.dormancy.no_login_14d.heading": "Der er gået et par uger",
    "nudge.dormancy.no_login_14d.body": "Intet er ændret i {org_name}, siden du sidst var her. Hvis du var midt i noget, ligger det stadig præcis, hvor du efterlod det.",
    "nudge.dormancy.no_login_14d.cta": "Åbn dit kontrolpanel",

    "nudge.dormancy.no_login_30d.subject": "Dine kurser i {org_name} er her stadig",
    "nudge.dormancy.no_login_30d.heading": "Der er gået nogle uger",
    "nudge.dormancy.no_login_30d.body": "Intet er ændret, mens du har været væk: {org_name} og alt indholdet ligger præcis, hvor du efterlod det. Det tager ét klik at tage fat igen.",
    "nudge.dormancy.no_login_30d.cta": "Åbn dit kontrolpanel",

    "nudge.dormancy.no_login_60d.subject": "Sidste opfølgning om {org_name}",
    "nudge.dormancy.no_login_60d.heading": "Vi lader dig være i fred",
    "nudge.dormancy.no_login_60d.body": "Der har været stille i {org_name} i et par måneder, så det her er den sidste af disse e-mails for nu. Alt, du har bygget, bliver præcis, som det er, til når du får brug for det.",
    "nudge.dormancy.no_login_60d.cta": "Åbn dit kontrolpanel",

    "nudge.dormancy.winback_q.subject": "Nyt, siden du sidst var i {org_name}",
    "nudge.dormancy.winback_q.heading": "Der er sket et par ændringer",
    "nudge.dormancy.winback_q.body": "Det er et stykke tid siden, du var i {org_name}. Produktet har udviklet sig en del siden da, og alt, du har bygget, er der stadig.",
    "nudge.dormancy.winback_q.cta": "Tag et kig",

    # -- milestone ---------------------------------------------------------
    "nudge.milestone.first_course_published.subject": "{course_name} er udgivet",
    "nudge.milestone.first_course_published.heading": "Du har udgivet dit første kursus",
    "nudge.milestone.first_course_published.body": "{course_name} er udgivet og kan læses. Det næste, der gør en forskel, er at have nogen til at læse det, også selv om det kun er en eller to til at starte med.",
    "nudge.milestone.first_course_published.cta": "Inviter dine første deltagere",

    "nudge.milestone.first_learner_enrolled.subject": "Nogen er begyndt på {course_name}",
    "nudge.milestone.first_learner_enrolled.heading": "Din første deltager er kommet",
    "nudge.milestone.first_learner_enrolled.body": "For første gang er nogen begyndt på et kursus i {org_name}. Du kan følge med i, hvordan det går, fra dit kontrolpanel.",
    "nudge.milestone.first_learner_enrolled.cta": "Se deres fremskridt",

    "nudge.milestone.first_completion.subject": "Nogen har gennemført et kursus i {org_name}",
    "nudge.milestone.first_completion.heading": "Første gennemførelse",
    "nudge.milestone.first_completion.body": "En deltager har gennemført et helt kursus i {org_name}. Hvis du vil markere det ordentligt, kan du tilføje et certifikat eller begynde at bygge det næste.",
    "nudge.milestone.first_completion.cta": "Åbn dit kontrolpanel",

    # -- reactivation ------------------------------------------------------
    "nudge.reactivation.opener.subject": "Dit akademi i {org_name} er her stadig",
    "nudge.reactivation.opener.heading": "Stadig her, præcis som du efterlod det",
    "nudge.reactivation.opener.body": "Ingen har rørt {org_name}, siden du sidst var inde: hvert kursus, kapitel og hver lektion ligger, hvor du efterlod dem. Vil du tage fat igen, tager det ét klik.",
    "nudge.reactivation.opener.cta": "Åbn dit kontrolpanel",
    "nudge.reactivation.whats_changed.subject": "Der er sket nogle ændringer på LearnHouse",
    "nudge.reactivation.whats_changed.heading": "Siden du sidst var her",
    "nudge.reactivation.whats_changed.body": "Produktet har udviklet sig en del, mens der har været stille i {org_name}: Editoren, kursusværktøjerne og måden, deltagerne arbejder med materialet på, har alle fået et ordentligt løft. Alt, du har bygget, virker præcis som før.",
    "nudge.reactivation.whats_changed.cta": "Se, hvad der er nyt",
    "nudge.reactivation.need_a_hand.subject": "Brug for en hånd til at komme i gang med {org_name} igen?",
    "nudge.reactivation.need_a_hand.heading": "Er der noget, der står i vejen?",
    "nudge.reactivation.need_a_hand.body": "Hvis der var en grund til, at det gik i stå i {org_name} (noget uklart, noget der manglede eller bare tidsmangel), vil vi oprigtigt gerne høre det. Svar på denne e-mail, så går den direkte til os.",
    "nudge.reactivation.closing.subject": "En sidste hilsen om {org_name}",
    "nudge.reactivation.closing.heading": "Vi stopper her",
    "nudge.reactivation.closing.body": "Det her er den sidste af disse e-mails. {org_name} bliver præcis, som den er, og intet udløber. Hvis du en dag vil tilbage, venter det hele på dig.",
    "nudge.reactivation.closing.cta": "Åbn dit kontrolpanel",
}
