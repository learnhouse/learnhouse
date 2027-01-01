"""Swedish nudge copy."""

STRINGS: dict[str, str] = {
    "nudge.common.unsubscribe": "Avsluta prenumerationen på de här utskicken",
    "nudge.common.footer": "Du får det här eftersom du är administratör för {org_name}.",

    # Stat-strip labels. A label beside a bare number needs no plural
    # agreement, which is why the figures are not written into prose.
    "nudge.stat.courses": "Kurser",
    "nudge.stat.chapters": "Kapitel",
    "nudge.stat.lessons": "Lektioner",
    "nudge.stat.members": "Medlemmar",
    "nudge.stat.learners": "Deltagare",
    "nudge.stat.completed": "Slutförda",

    # -- activation --------------------------------------------------------
    "nudge.activation.first_course_d1.subject": "Din första kurs i {org_name}",
    "nudge.activation.first_course_d1.heading": "Redo när du är det",
    "nudge.activation.first_course_d1.body": "{org_name} är på plats och väntar på sin första kurs. De flesta börjar i liten skala: ett ämne, några lektioner. Du kan alltid bygga på senare.",
    "nudge.activation.first_course_d1.cta": "Skapa din första kurs",

    "nudge.activation.come_back_d2.subject": "Fortsätt där du slutade",
    "nudge.activation.come_back_d2.heading": "Din uppsättning väntar fortfarande",
    "nudge.activation.come_back_d2.body": "Du satte upp {org_name} och har inte varit tillbaka sedan dess. Allt finns kvar, och det tar ungefär tio minuter att få en första kurs på plats.",
    "nudge.activation.come_back_d2.cta": "Gå till din kontrollpanel",

    "nudge.activation.ai_course_help_d4.subject": "Det tomma bladet är det svåra",
    "nudge.activation.ai_course_help_d4.heading": "Låt AI skriva dispositionen",
    "nudge.activation.ai_course_help_d4.body": "Om {org_name} fortfarande är tomt för att du inte vet var du ska börja, beskriv ditt ämne så tar AI fram ett utkast till kapitel och lektioner. Sedan redigerar du därifrån.",
    "nudge.activation.ai_course_help_d4.cta": "Skapa ett kursutkast med AI",

    "nudge.activation.import_existing_d5.subject": "Ta med det du redan har",
    "nudge.activation.import_existing_d5.heading": "Du behöver inte börja från noll",
    "nudge.activation.import_existing_d5.body": "Om ditt material redan finns som dokument, presentationer eller en export från en annan plattform kan du föra in det i {org_name} i stället för att skriva om det.",
    "nudge.activation.import_existing_d5.cta": "Importera ditt material",

    "nudge.activation.whats_blocking_d14.subject": "Vad kom i vägen?",
    "nudge.activation.whats_blocking_d14.heading": "Får vi fråga vad som stoppade dig?",
    "nudge.activation.whats_blocking_d14.body": "Du satte upp {org_name} för ett par veckor sedan och har inte lagt till någon kurs än. Om något var otydligt eller saknades vill vi gärna veta det: svara på det här e-postmeddelandet så kommer det direkt till oss.",

    "nudge.activation.last_call_d30.subject": "Sista e-postmeddelandet om {org_name}",
    "nudge.activation.last_call_d30.heading": "Det här är det sista",
    "nudge.activation.last_call_d30.body": "Det har varit tyst i {org_name} i en månad, så vi slutar skicka de här utskicken. Ditt konto och allt i det finns kvar. Om du kommer tillbaka ligger allt där du lämnade det.",
    "nudge.activation.last_call_d30.cta": "Öppna din kontrollpanel",

    # -- content -----------------------------------------------------------
    "nudge.content.course_no_chapter_d1.subject": "{course_name} behöver sitt första kapitel",
    "nudge.content.course_no_chapter_d1.heading": "Ett kapitel kvar",
    "nudge.content.course_no_chapter_d1.body": "{course_name} finns men har inga kapitel än, så det finns inget för någon att öppna. Kapitel är bara avsnitt, ett per ämne fungerar bra.",
    "nudge.content.course_no_chapter_d1.cta": "Lägg till ett kapitel",

    "nudge.content.chapter_no_activity_d1.subject": "Lägg till din första lektion i {course_name}",
    "nudge.content.chapter_no_activity_d1.heading": "Kapitlen är klara",
    "nudge.content.chapter_no_activity_d1.body": "{course_name} har kapitel men inget innehåll i dem än. En lektion kan vara en textsida, en video, ett quiz, det som passar ämnet.",
    "nudge.content.chapter_no_activity_d1.cta": "Lägg till en lektion",

    "nudge.content.activity_unpublished_d2.subject": "Dina lektioner i {course_name} syns inte än",
    "nudge.content.activity_unpublished_d2.heading": "Lektionerna är fortfarande dolda",
    "nudge.content.activity_unpublished_d2.body": "Du har skrivit lektioner i {course_name}, men ingen är publicerad, så deltagarna ser en tom kurs. Publicering låser ingenting, du kan fortsätta redigera efteråt.",
    "nudge.content.activity_unpublished_d2.cta": "Publicera dina lektioner",

    "nudge.content.course_draft_d3.subject": "{course_name} är fortfarande ett utkast",
    "nudge.content.course_draft_d3.heading": "{course_name} är nästan klar",
    "nudge.content.course_draft_d3.body": "Du har lagt till lektioner i {course_name}, men kursen är inte publicerad än, så ingen kan öppna den. Den behöver inte vara färdig. Publicering gör den bara synlig, och du kan fortsätta redigera efteråt.",
    "nudge.content.course_draft_d3.cta": "Publicera",

    "nudge.content.course_draft_d10.subject": "{course_name} har varit ett utkast ett tag",
    "nudge.content.course_draft_d10.heading": "Den är nog redo",
    "nudge.content.course_draft_d10.body": "{course_name} har legat opublicerad i över en vecka. En kurs känns sällan färdig. Publicering gör den synlig, och du kan fortsätta förbättra den medan folk redan läser.",
    "nudge.content.course_draft_d10.cta": "Publicera",

    "nudge.content.thin_course_d5.subject": "{course_name} skulle må bra av lite till",
    "nudge.content.thin_course_d5.heading": "En lektion eller två så här långt",
    "nudge.content.thin_course_d5.body": "{course_name} har ett par lektioner hittills. Kurser brukar landa bättre med några fler, och AI kan ta fram utkast till nästa utifrån det som redan finns.",
    "nudge.content.thin_course_d5.cta": "Lägg till fler lektioner",

    "nudge.content.assignment_no_submissions_d5.subject": "Inga inlämningar än i {org_name}",
    "nudge.content.assignment_no_submissions_d5.heading": "Ingen har lämnat in något",
    "nudge.content.assignment_no_submissions_d5.body": "Du har skapat en uppgift i {org_name}, men ingenting har lämnats in. Kontrollera gärna att den är publicerad och att dina deltagare kommer åt kursen den hör till.",
    "nudge.content.assignment_no_submissions_d5.cta": "Kontrollera dina uppgifter",

    # -- audience ----------------------------------------------------------
    "nudge.audience.published_no_members_d1.subject": "{course_name} är publicerad, men ingen är där än",
    "nudge.audience.published_no_members_d1.heading": "Dags att bjuda in någon",
    "nudge.audience.published_no_members_d1.body": "{course_name} är publicerad och redo att läsas. {org_name} har inga deltagare än, så nästa steg är att bjuda in dem du skrev den för.",
    "nudge.audience.published_no_members_d1.cta": "Bjud in deltagare",

    "nudge.audience.published_no_members_d7.subject": "{course_name} har fortfarande inga deltagare",
    "nudge.audience.published_no_members_d7.heading": "En vecka publicerad, ingen läser",
    "nudge.audience.published_no_members_d7.body": "{course_name} har varit publicerad i en vecka och {org_name} har fortfarande inga deltagare. Du kan bjuda in personer en i taget, klistra in en lista eller bara dela inbjudningslänken.",
    "nudge.audience.published_no_members_d7.cta": "Bjud in personer",

    "nudge.audience.members_no_enrollment_d3.subject": "Dina deltagare har inte börjat än",
    "nudge.audience.members_no_enrollment_d3.heading": "De har gått med men inte öppnat något",
    "nudge.audience.members_no_enrollment_d3.body": "Personer har gått med i {org_name}, men ingen har börjat på en kurs. Ett kort meddelande med en direktlänk brukar räcka. De flesta har helt enkelt inte hittat in än.",
    "nudge.audience.members_no_enrollment_d3.cta": "Visa dina medlemmar",

    "nudge.audience.share_public_page_d14.subject": "Din kurssida är offentlig: här är länken",
    "nudge.audience.share_public_page_d14.heading": "Alla med länken kan läsa den",
    "nudge.audience.share_public_page_d14.body": "{course_name} är offentlig, så du kan dela den var som helst utan att någon behöver en inbjudan först. Länken nedan är den du ska skicka.",
    "nudge.audience.share_public_page_d14.cta": "Visa den offentliga sidan",

    "nudge.audience.stalled_learners_d14.subject": "Några deltagare har stannat halvvägs",
    "nudge.audience.stalled_learners_d14.heading": "Några har kört fast",
    "nudge.audience.stalled_learners_d14.body": "Några deltagare i {org_name} har börjat på en kurs och inte kommit tillbaka på ett par veckor. Det är ofta värt att skicka ett meddelande eller titta på var de stannade.",
    "nudge.audience.stalled_learners_d14.cta": "Se hur det går för dina deltagare",

    # -- monetization ------------------------------------------------------
    "nudge.monetization.course_limit_d1.subject": "Du har använt alla kurser i planen {plan_name}",
    "nudge.monetization.course_limit_d1.heading": "Du har nått kursgränsen",
    "nudge.monetization.course_limit_d1.body": "{org_name} har planen {plan_name} och har använt alla kurser som ingår. Om du uppgraderar till {next_plan} försvinner den gränsen, så att du kan fortsätta bygga.",
    "nudge.monetization.course_limit_d1.cta": "Visa planer",

    "nudge.monetization.member_limit_near.subject": "Du närmar dig medlemsgränsen i {plan_name}",
    "nudge.monetization.member_limit_near.heading": "Nästan vid medlemsgränsen",
    "nudge.monetization.member_limit_near.body": "{org_name} närmar sig det antal medlemmar som planen {plan_name} tillåter. Med {next_plan} höjs gränsen, så att ingen nekas mitt i sin registrering.",
    "nudge.monetization.member_limit_near.cta": "Visa planer",

    "nudge.monetization.ai_credits_low.subject": "Dina AI-krediter är nästan slut",
    "nudge.monetization.ai_credits_low.heading": "Ont om AI-krediter",
    "nudge.monetization.ai_credits_low.body": "{org_name} har använt det mesta av de AI-krediter som ingår i planen {plan_name}. Planen {next_plan} har fler, om AI har blivit en del av hur du bygger kurser.",
    "nudge.monetization.ai_credits_low.cta": "Visa planer",

    "nudge.monetization.upgrade_recap_d21.subject": "Det här skulle {next_plan} ge {org_name}",
    "nudge.monetization.upgrade_recap_d21.heading": "Du har byggt något på riktigt",
    "nudge.monetization.upgrade_recap_d21.body": "{org_name} har publicerade kurser och personer som läser dem. Planen {next_plan} ger utrymme att växa och några saker som inte ingår i {plan_name}. Värt en titt om du planerar att expandera.",
    "nudge.monetization.upgrade_recap_d21.cta": "Jämför planer",

    # -- dormancy ----------------------------------------------------------
    "nudge.dormancy.no_login_14d.subject": "Det har varit tyst i {org_name}",
    "nudge.dormancy.no_login_14d.heading": "Det har gått ett par veckor",
    "nudge.dormancy.no_login_14d.body": "Ingenting har ändrats i {org_name} sedan du var här senast. Om du höll på med något ligger det precis där du lämnade det.",
    "nudge.dormancy.no_login_14d.cta": "Öppna din kontrollpanel",

    "nudge.dormancy.no_login_30d.subject": "Dina kurser i {org_name} finns kvar",
    "nudge.dormancy.no_login_30d.heading": "Det har gått några veckor",
    "nudge.dormancy.no_login_30d.body": "Ingenting har ändrats medan du varit borta: {org_name} och allt innehåll ligger precis där du lämnade det. Det tar ett klick att fortsätta.",
    "nudge.dormancy.no_login_30d.cta": "Öppna din kontrollpanel",

    "nudge.dormancy.no_login_60d.subject": "Sista avstämningen om {org_name}",
    "nudge.dormancy.no_login_60d.heading": "Vi låter dig vara i fred",
    "nudge.dormancy.no_login_60d.body": "Det har varit tyst i {org_name} i ett par månader, så det här är det sista utskicket för nu. Allt du byggt finns kvar precis som det är, till när du vill ha det.",
    "nudge.dormancy.no_login_60d.cta": "Öppna din kontrollpanel",

    "nudge.dormancy.winback_q.subject": "Nytt sedan du senast var i {org_name}",
    "nudge.dormancy.winback_q.heading": "Några saker har ändrats",
    "nudge.dormancy.winback_q.body": "Det var ett tag sedan du var i {org_name}. Produkten har utvecklats en hel del sedan dess, och allt du byggt finns kvar.",
    "nudge.dormancy.winback_q.cta": "Ta en titt",

    # -- milestone ---------------------------------------------------------
    "nudge.milestone.first_course_published.subject": "{course_name} är publicerad",
    "nudge.milestone.first_course_published.heading": "Du har publicerat din första kurs",
    "nudge.milestone.first_course_published.body": "{course_name} är publicerad och går att läsa. Nästa sak som gör skillnad är att någon läser den, även om det bara är en eller två personer till att börja med.",
    "nudge.milestone.first_course_published.cta": "Bjud in dina första deltagare",

    "nudge.milestone.first_learner_enrolled.subject": "Någon har börjat på {course_name}",
    "nudge.milestone.first_learner_enrolled.heading": "Din första deltagare är här",
    "nudge.milestone.first_learner_enrolled.body": "Någon har för första gången börjat på en kurs i {org_name}. Du kan följa hur det går från din kontrollpanel.",
    "nudge.milestone.first_learner_enrolled.cta": "Visa framstegen",

    "nudge.milestone.first_completion.subject": "Någon har slutfört en kurs i {org_name}",
    "nudge.milestone.first_completion.heading": "Första slutförda kursen",
    "nudge.milestone.first_completion.body": "En deltagare har slutfört en hel kurs i {org_name}. Vill du uppmärksamma det ordentligt kan du lägga till ett certifikat eller börja bygga nästa steg.",
    "nudge.milestone.first_completion.cta": "Öppna din kontrollpanel",

    # -- reactivation ------------------------------------------------------
    "nudge.reactivation.opener.subject": "Din akademi i {org_name} finns kvar",
    "nudge.reactivation.opener.heading": "Finns kvar, precis som du lämnade den",
    "nudge.reactivation.opener.body": "Ingen har rört {org_name} sedan du var inne senast: varje kurs, kapitel och lektion ligger där du lämnade dem. Vill du fortsätta tar det bara ett klick.",
    "nudge.reactivation.opener.cta": "Öppna din kontrollpanel",
    "nudge.reactivation.whats_changed.subject": "Några saker har ändrats på LearnHouse",
    "nudge.reactivation.whats_changed.heading": "Sedan du var här senast",
    "nudge.reactivation.whats_changed.body": "Produkten har utvecklats en hel del medan det varit tyst i {org_name}: redigeraren, kursverktygen och hur deltagare arbetar med material har alla fått ett rejält lyft. Allt du byggt fungerar precis som förut.",
    "nudge.reactivation.whats_changed.cta": "Se vad som är nytt",
    "nudge.reactivation.need_a_hand.subject": "Behöver du hjälp att komma igång med {org_name} igen?",
    "nudge.reactivation.need_a_hand.heading": "Är det något som står i vägen?",
    "nudge.reactivation.need_a_hand.body": "Om det fanns en anledning till att det stannade av i {org_name} (något otydligt, något som saknades eller bara tidsbrist) vill vi verkligen höra det. Svara på det här e-postmeddelandet så kommer det direkt till oss.",
    "nudge.reactivation.closing.subject": "En sista rad om {org_name}",
    "nudge.reactivation.closing.heading": "Vi slutar här",
    "nudge.reactivation.closing.body": "Det här är det sista utskicket. {org_name} finns kvar precis som det är och ingenting går ut. Om du någon gång vill komma tillbaka väntar allt på dig.",
    "nudge.reactivation.closing.cta": "Öppna din kontrollpanel",
}
