"""Slovak nudge copy."""

STRINGS: dict[str, str] = {
    "nudge.common.unsubscribe": "Odhlásiť sa z týchto e-mailov",
    "nudge.common.footer": "Tento e-mail dostávate, pretože ste administrátorom organizácie {org_name}.",

    # Stat-strip labels. A label beside a bare number needs no plural
    # agreement, which is why the figures are not written into prose.
    "nudge.stat.courses": "Kurzy",
    "nudge.stat.chapters": "Kapitoly",
    "nudge.stat.lessons": "Lekcie",
    "nudge.stat.members": "Členovia",
    "nudge.stat.learners": "Študenti",
    "nudge.stat.completed": "Dokončené",

    # -- activation --------------------------------------------------------
    "nudge.activation.first_course_d1.subject": "Váš prvý kurz v organizácii {org_name}",
    "nudge.activation.first_course_d1.heading": "Môžeme začať, keď budete chcieť",
    "nudge.activation.first_course_d1.body": "Organizácia {org_name} je nastavená a čaká na prvý kurz. Väčšina ľudí začína v malom: jedna téma, niekoľko lekcií. Neskôr môžete kedykoľvek niečo pridať.",
    "nudge.activation.first_course_d1.cta": "Vytvoriť prvý kurz",

    "nudge.activation.come_back_d2.subject": "Pokračujte tam, kde ste skončili",
    "nudge.activation.come_back_d2.heading": "Vaše nastavenie stále čaká",
    "nudge.activation.come_back_d2.body": "Organizáciu {org_name} ste nastavili a odvtedy ste sa nevrátili. Všetko tam stále je a pripraviť prvý kurz zaberie približne desať minút.",
    "nudge.activation.come_back_d2.cta": "Prejsť na nástenku",

    "nudge.activation.ai_course_help_d4.subject": "Najťažšia je prázdna stránka",
    "nudge.activation.ai_course_help_d4.heading": "Nechajte osnovu napísať AI",
    "nudge.activation.ai_course_help_d4.body": "Ak je organizácia {org_name} stále prázdna, lebo neviete, kde začať, opíšte svoju tému a AI navrhne kapitoly a lekcie. Ďalej ich už len upravíte.",
    "nudge.activation.ai_course_help_d4.cta": "Navrhnúť kurz s AI",

    "nudge.activation.import_existing_d5.subject": "Prineste, čo už máte",
    "nudge.activation.import_existing_d5.heading": "Nemusíte začínať od nuly",
    "nudge.activation.import_existing_d5.body": "Ak už máte materiály ako dokumenty, prezentácie alebo export z inej platformy, môžete ich preniesť do organizácie {org_name} a nemusíte ich prepisovať.",
    "nudge.activation.import_existing_d5.cta": "Importovať materiály",

    "nudge.activation.whats_blocking_d14.subject": "Čo vám stálo v ceste?",
    "nudge.activation.whats_blocking_d14.heading": "Môžeme sa opýtať, čo vás zastavilo?",
    "nudge.activation.whats_blocking_d14.body": "Organizáciu {org_name} ste nastavili pred niekoľkými týždňami a zatiaľ ste nepridali žiadny kurz. Ak bolo niečo mätúce alebo niečo chýbalo, radi sa to dozvieme: odpovedzte na tento e-mail a dostane sa priamo k nám.",

    "nudge.activation.last_call_d30.subject": "Posledný e-mail o organizácii {org_name}",
    "nudge.activation.last_call_d30.heading": "Toto je posledný",
    "nudge.activation.last_call_d30.body": "V organizácii {org_name} je už mesiac ticho, preto tieto e-maily prestaneme posielať. Váš účet a všetko v ňom zostáva na mieste; ak sa vrátite, nájdete všetko tak, ako ste to nechali.",
    "nudge.activation.last_call_d30.cta": "Otvoriť nástenku",

    # -- content -----------------------------------------------------------
    "nudge.content.course_no_chapter_d1.subject": "Kurz {course_name} potrebuje prvú kapitolu",
    "nudge.content.course_no_chapter_d1.heading": "Chýba už len kapitola",
    "nudge.content.course_no_chapter_d1.body": "Kurz {course_name} existuje, ale zatiaľ nemá žiadne kapitoly, takže nikto nemá čo otvoriť. Kapitoly sú len časti kurzu; dobre funguje jedna na každú tému.",
    "nudge.content.course_no_chapter_d1.cta": "Pridať kapitolu",

    "nudge.content.chapter_no_activity_d1.subject": "Pridajte prvú lekciu do kurzu {course_name}",
    "nudge.content.chapter_no_activity_d1.heading": "Kapitoly sú pripravené",
    "nudge.content.chapter_no_activity_d1.body": "Kurz {course_name} má kapitoly, ale zatiaľ v nich nič nie je. Lekciou môže byť stránka textu, video, kvíz, čokoľvek, čo sa k téme hodí.",
    "nudge.content.chapter_no_activity_d1.cta": "Pridať lekciu",

    "nudge.content.activity_unpublished_d2.subject": "Vaše lekcie v kurze {course_name} ešte nie sú viditeľné",
    "nudge.content.activity_unpublished_d2.heading": "Lekcie sú stále skryté",
    "nudge.content.activity_unpublished_d2.body": "V kurze {course_name} ste napísali lekcie, ale žiadna nie je publikovaná, takže študenti vidia prázdny kurz. Publikovaním sa nič neuzamkne; upravovať môžete aj potom.",
    "nudge.content.activity_unpublished_d2.cta": "Publikovať lekcie",

    "nudge.content.course_draft_d3.subject": "Kurz {course_name} je stále koncept",
    "nudge.content.course_draft_d3.heading": "Kurz {course_name} je takmer hotový",
    "nudge.content.course_draft_d3.body": "Do kurzu {course_name} ste pridali lekcie, ale ešte nie je publikovaný, takže ho nikto nemôže otvoriť. Nemusí byť dokončený; publikovaním sa len zviditeľní a upravovať ho môžete aj potom.",
    "nudge.content.course_draft_d3.cta": "Publikovať",

    "nudge.content.course_draft_d10.subject": "Kurz {course_name} je už dlhšie konceptom",
    "nudge.content.course_draft_d10.heading": "Pravdepodobne je pripravený",
    "nudge.content.course_draft_d10.body": "Kurz {course_name} čaká na publikovanie už viac ako týždeň. Kurz len zriedka pôsobí hotovo; publikovaním sa zviditeľní a môžete ho ďalej vylepšovať, kým ho ľudia už čítajú.",
    "nudge.content.course_draft_d10.cta": "Publikovať",

    "nudge.content.thin_course_d5.subject": "Kurzu {course_name} by prospelo o niečo viac obsahu",
    "nudge.content.thin_course_d5.heading": "Prvé lekcie sú na mieste",
    "nudge.content.thin_course_d5.body": "Kurz {course_name} má zatiaľ iba pár lekcií. Kurzy zvyčajne fungujú lepšie, keď ich majú aspoň niekoľko, a AI môže navrhnúť ďalšie z toho, čo tam už je.",
    "nudge.content.thin_course_d5.cta": "Pridať ďalšie lekcie",

    "nudge.content.assignment_no_submissions_d5.subject": "V organizácii {org_name} zatiaľ nie sú žiadne odovzdania",
    "nudge.content.assignment_no_submissions_d5.heading": "Nikto zatiaľ nič neodovzdal",
    "nudge.content.assignment_no_submissions_d5.body": "V organizácii {org_name} ste vytvorili zadanie, ale nič sa neodovzdalo. Oplatí sa skontrolovať, či je publikované a či sa vaši študenti dostanú ku kurzu, do ktorého patrí.",
    "nudge.content.assignment_no_submissions_d5.cta": "Skontrolovať zadania",

    # -- audience ----------------------------------------------------------
    "nudge.audience.published_no_members_d1.subject": "Kurz {course_name} je zverejnený, ale zatiaľ tam nikto nie je",
    "nudge.audience.published_no_members_d1.heading": "Čas niekoho pozvať",
    "nudge.audience.published_no_members_d1.body": "Kurz {course_name} je publikovaný a pripravený na čítanie. Organizácia {org_name} zatiaľ nemá žiadnych študentov, takže ďalším krokom je pozvať ľudí, pre ktorých ste ho napísali.",
    "nudge.audience.published_no_members_d1.cta": "Pozvať študentov",

    "nudge.audience.published_no_members_d7.subject": "Kurz {course_name} stále nemá žiadnych študentov",
    "nudge.audience.published_no_members_d7.heading": "Týždeň zverejnený, nikto nečíta",
    "nudge.audience.published_no_members_d7.body": "Kurz {course_name} je publikovaný už týždeň a organizácia {org_name} stále nemá žiadnych študentov. Ľudí môžete pozývať po jednom, vložiť celý zoznam alebo len zdieľať odkaz na pripojenie.",
    "nudge.audience.published_no_members_d7.cta": "Pozvať ľudí",

    "nudge.audience.members_no_enrollment_d3.subject": "Vaši študenti ešte nezačali",
    "nudge.audience.members_no_enrollment_d3.heading": "Pridali sa, ale nič neotvorili",
    "nudge.audience.members_no_enrollment_d3.body": "K organizácii {org_name} sa pridali ľudia, ale nikto ešte nezačal kurz. Zvyčajne pomôže krátka správa s priamym odkazom; väčšina ľudí jednoducho ešte nenašla cestu dnu.",
    "nudge.audience.members_no_enrollment_d3.cta": "Zobraziť členov",

    "nudge.audience.share_public_page_d14.subject": "Stránka vášho kurzu je verejná: tu je odkaz",
    "nudge.audience.share_public_page_d14.heading": "Prečítať si ju môže každý, kto má odkaz",
    "nudge.audience.share_public_page_d14.body": "Kurz {course_name} je verejný, takže ho môžete zdieľať kdekoľvek bez toho, aby ľudia najprv potrebovali pozvánku. Posielajte odkaz uvedený nižšie.",
    "nudge.audience.share_public_page_d14.cta": "Zobraziť verejnú stránku",

    "nudge.audience.stalled_learners_d14.subject": "Niektorí študenti skončili v polovici cesty",
    "nudge.audience.stalled_learners_d14.heading": "Niekoľko ľudí sa zaseklo",
    "nudge.audience.stalled_learners_d14.body": "Niektorí študenti v organizácii {org_name} začali kurz a už pár týždňov sa nevrátili. Často sa oplatí poslať im správu alebo sa pozrieť, kde skončili.",
    "nudge.audience.stalled_learners_d14.cta": "Skontrolovať študentov",

    # -- monetization ------------------------------------------------------
    "nudge.monetization.course_limit_d1.subject": "Využili ste všetky kurzy v pláne {plan_name}",
    "nudge.monetization.course_limit_d1.heading": "Dosiahli ste limit kurzov",
    "nudge.monetization.course_limit_d1.body": "Organizácia {org_name} má plán {plan_name} a využila všetky kurzy, ktoré zahŕňa. Ak chcete tvoriť ďalej, prechod na plán {next_plan} tento limit zvýši.",
    "nudge.monetization.course_limit_d1.cta": "Zobraziť plány",

    "nudge.monetization.member_limit_near.subject": "Blížite sa k limitu členov v pláne {plan_name}",
    "nudge.monetization.member_limit_near.heading": "Limit členov je takmer dosiahnutý",
    "nudge.monetization.member_limit_near.body": "Organizácia {org_name} sa blíži k počtu členov, ktorý povoľuje plán {plan_name}. Prechod na plán {next_plan} ho zvýši, takže nikoho neodmietne uprostred registrácie.",
    "nudge.monetization.member_limit_near.cta": "Zobraziť plány",

    "nudge.monetization.ai_credits_low.subject": "Vaše AI kredity sú takmer vyčerpané",
    "nudge.monetization.ai_credits_low.heading": "AI kredity dochádzajú",
    "nudge.monetization.ai_credits_low.body": "Organizácia {org_name} využila väčšinu AI kreditov zahrnutých v pláne {plan_name}. Plán {next_plan} ich ponúka viac, ak sa AI stala súčasťou toho, ako tvoríte kurzy.",
    "nudge.monetization.ai_credits_low.cta": "Zobraziť plány",

    "nudge.monetization.upgrade_recap_d21.subject": "Čo by plán {next_plan} priniesol organizácii {org_name}",
    "nudge.monetization.upgrade_recap_d21.heading": "Vytvorili ste niečo skutočné",
    "nudge.monetization.upgrade_recap_d21.body": "Organizácia {org_name} má publikované kurzy a ľudí, ktorí ich čítajú. Plán {next_plan} pridáva priestor na rast a niekoľko vecí, ktoré plán {plan_name} nezahŕňa. Oplatí sa naň pozrieť, ak sa chystáte rozširovať.",
    "nudge.monetization.upgrade_recap_d21.cta": "Porovnať plány",

    # -- dormancy ----------------------------------------------------------
    "nudge.dormancy.no_login_14d.subject": "V organizácii {org_name} je ticho",
    "nudge.dormancy.no_login_14d.heading": "Prešlo už pár týždňov",
    "nudge.dormancy.no_login_14d.body": "Od vašej poslednej návštevy sa v organizácii {org_name} nič nezmenilo. Ak ste mali niečo rozrobené, je to presne tam, kde ste to nechali.",
    "nudge.dormancy.no_login_14d.cta": "Otvoriť nástenku",

    "nudge.dormancy.no_login_30d.subject": "Vaše kurzy v organizácii {org_name} sú stále tu",
    "nudge.dormancy.no_login_30d.heading": "Prešlo už niekoľko týždňov",
    "nudge.dormancy.no_login_30d.body": "Kým ste boli preč, nič sa nezmenilo: organizácia {org_name} a všetko v nej je presne tak, ako ste to nechali. Vrátiť sa k tomu môžete jedným kliknutím.",
    "nudge.dormancy.no_login_30d.cta": "Otvoriť nástenku",

    "nudge.dormancy.no_login_60d.subject": "Posledné ozvanie ohľadom organizácie {org_name}",
    "nudge.dormancy.no_login_60d.heading": "Necháme to na vás",
    "nudge.dormancy.no_login_60d.body": "V organizácii {org_name} je už pár mesiacov ticho, preto je toto zatiaľ posledný takýto e-mail. Všetko, čo ste vytvorili, zostáva presne tak, ako to je, kedykoľvek sa k tomu budete chcieť vrátiť.",
    "nudge.dormancy.no_login_60d.cta": "Otvoriť nástenku",

    "nudge.dormancy.winback_q.subject": "Čo je nové od vašej poslednej návštevy organizácie {org_name}",
    "nudge.dormancy.winback_q.heading": "Niekoľko vecí sa zmenilo",
    "nudge.dormancy.winback_q.body": "Od vašej poslednej návštevy organizácie {org_name} už uplynul nejaký čas. Produkt sa odvtedy poriadne posunul a všetko, čo ste vytvorili, je stále tam.",
    "nudge.dormancy.winback_q.cta": "Pozrieť sa",

    # -- milestone ---------------------------------------------------------
    "nudge.milestone.first_course_published.subject": "Kurz {course_name} je zverejnený",
    "nudge.milestone.first_course_published.heading": "Publikovali ste svoj prvý kurz",
    "nudge.milestone.first_course_published.body": "Kurz {course_name} je zverejnený a dá sa čítať. Ďalšia vec, ktorá urobí rozdiel, je mať niekoho, kto ho bude čítať, na začiatok stačí aj jeden či dvaja ľudia.",
    "nudge.milestone.first_course_published.cta": "Pozvať prvých študentov",

    "nudge.milestone.first_learner_enrolled.subject": "Niekto začal kurz {course_name}",
    "nudge.milestone.first_learner_enrolled.heading": "Máte prvého študenta",
    "nudge.milestone.first_learner_enrolled.body": "V organizácii {org_name} niekto po prvýkrát začal kurz. Ako mu to ide, môžete sledovať na nástenke.",
    "nudge.milestone.first_learner_enrolled.cta": "Zobraziť postup",

    "nudge.milestone.first_completion.subject": "V organizácii {org_name} niekto dokončil kurz",
    "nudge.milestone.first_completion.heading": "Prvé dokončenie",
    "nudge.milestone.first_completion.body": "Jeden zo študentov v organizácii {org_name} dokončil celý kurz od začiatku do konca. Ak to chcete poriadne oceniť, môžete pridať certifikát alebo začať tvoriť ďalší obsah.",
    "nudge.milestone.first_completion.cta": "Otvoriť nástenku",

    # -- reactivation ------------------------------------------------------
    "nudge.reactivation.opener.subject": "Vaša akadémia v organizácii {org_name} je stále tu",
    "nudge.reactivation.opener.heading": "Stále tu, presne ako ste ju nechali",
    "nudge.reactivation.opener.body": "Od vašej poslednej návštevy sa organizácie {org_name} nikto nedotkol: každý kurz, kapitola a lekcia sú tam, kde ste ich nechali. Ak chcete pokračovať, stačí jedno kliknutie.",
    "nudge.reactivation.opener.cta": "Otvoriť nástenku",
    "nudge.reactivation.whats_changed.subject": "V LearnHouse sa niekoľko vecí zmenilo",
    "nudge.reactivation.whats_changed.heading": "Od vašej poslednej návštevy",
    "nudge.reactivation.whats_changed.body": "Kým bolo v organizácii {org_name} ticho, produkt sa poriadne posunul: na editore, nástrojoch pre kurzy aj na tom, ako študenti prechádzajú materiálmi, sa výrazne pracovalo. Všetko, čo ste vytvorili, stále funguje ako predtým.",
    "nudge.reactivation.whats_changed.cta": "Pozrieť novinky",
    "nudge.reactivation.need_a_hand.subject": "Potrebujete pomôcť s návratom do organizácie {org_name}?",
    "nudge.reactivation.need_a_hand.heading": "Stojí vám niečo v ceste?",
    "nudge.reactivation.need_a_hand.body": "Ak sa organizácia {org_name} zastavila z nejakého dôvodu (niečo mätúce, niečo chýbajúce alebo len nedostatok času), naozaj radi si ho vypočujeme. Odpovedzte na tento e-mail a dostane sa priamo k nám.",
    "nudge.reactivation.closing.subject": "Posledná správa o organizácii {org_name}",
    "nudge.reactivation.closing.heading": "Tu skončíme",
    "nudge.reactivation.closing.body": "Toto je posledný takýto e-mail. Organizácia {org_name} zostáva presne taká, aká je, a nič nevyprší; ak sa budete chcieť vrátiť, všetko bude čakať.",
    "nudge.reactivation.closing.cta": "Otvoriť nástenku",
}
